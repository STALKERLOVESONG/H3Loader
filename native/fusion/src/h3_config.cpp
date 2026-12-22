// H3Loader: in-APK configuration for the FusionCore bootstrap.
// Part of H3Loader, a fork of FusionCore (https://github.com/All-Of-Us-Mods/FusionCore), GPL-3.0.
//
// Upstream FusionCore gets its FusionConfig from a separate launcher app over JNI. H3Loader is patched
// directly into the game APK instead, so the game keeps its own package (VR launch, OBB access and
// platform entitlement all stay the game's own). This file builds the same FusionConfig from inside
// the game process, using the game's Application context.
//
// Device layout (all under the game's external files dir, e.g. /sdcard/Android/data/<pkg>/files):
//   BepInEx/                         BepInEx core, config, plugins, interop
//   dotnet/                          .NET runtime managed libraries (System.Private.CoreLib.dll, ...)
//   gamedata/il2cpp/Metadata/global-metadata.dat   copy of the game's metadata for Cpp2IL / interop
//   H3Loader/                        working dir, logs, optional unity_version.txt, disabled flag
#include <h3_config.h>
#include <libmain.h>
#include <logger.h>
#include <filesystem>
#include <fstream>
#include <string>
#include <sys/stat.h>
#include <unistd.h>

#define TAG "H3Loader"

namespace fs = std::filesystem;

static const char *kDefaultUnityVersion = "6000.3.3f1";

static std::string jstring_to_std(JNIEnv *env, jstring s)
{
    if (!s) return {};
    const char *chars = env->GetStringUTFChars(s, nullptr);
    std::string out = chars ? chars : "";
    if (chars) env->ReleaseStringUTFChars(s, chars);
    return out;
}

static bool clear_exception(JNIEnv *env, const char *what)
{
    if (env->ExceptionCheck())
    {
        env->ExceptionClear();
        log_format(LogLevel::ERROR, TAG, "JNI exception while {}", what);
        return true;
    }
    return false;
}

static jobject current_application(JNIEnv *env)
{
    jclass activityThread = env->FindClass("android/app/ActivityThread");
    if (!activityThread || clear_exception(env, "finding ActivityThread")) return nullptr;
    jmethodID currentApplication = env->GetStaticMethodID(activityThread, "currentApplication",
                                                          "()Landroid/app/Application;");
    if (!currentApplication || clear_exception(env, "finding currentApplication")) return nullptr;
    jobject app = env->CallStaticObjectMethod(activityThread, currentApplication);
    clear_exception(env, "calling currentApplication");
    env->DeleteLocalRef(activityThread);
    return app;
}

// Calls a no-arg method returning java.io.File on obj (optionally with a String/null arg) and returns its absolute path.
static std::string file_method_path(JNIEnv *env, jobject obj, const char *method, bool nullStringArg)
{
    jclass cls = env->GetObjectClass(obj);
    jmethodID mid = env->GetMethodID(cls, method,
                                     nullStringArg ? "(Ljava/lang/String;)Ljava/io/File;" : "()Ljava/io/File;");
    if (!mid || clear_exception(env, method)) { env->DeleteLocalRef(cls); return {}; }
    jobject file = nullStringArg ? env->CallObjectMethod(obj, mid, (jstring) nullptr) : env->CallObjectMethod(obj, mid);
    env->DeleteLocalRef(cls);
    if (!file || clear_exception(env, method)) return {};
    jclass fileCls = env->GetObjectClass(file);
    jmethodID getPath = env->GetMethodID(fileCls, "getAbsolutePath", "()Ljava/lang/String;");
    auto path = (jstring) env->CallObjectMethod(file, getPath);
    std::string out = jstring_to_std(env, path);
    env->DeleteLocalRef(path);
    env->DeleteLocalRef(fileCls);
    env->DeleteLocalRef(file);
    return out;
}

static std::string native_library_dir(JNIEnv *env, jobject app)
{
    jclass ctxCls = env->GetObjectClass(app);
    jmethodID getAppInfo = env->GetMethodID(ctxCls, "getApplicationInfo", "()Landroid/content/pm/ApplicationInfo;");
    jobject info = env->CallObjectMethod(app, getAppInfo);
    env->DeleteLocalRef(ctxCls);
    if (!info || clear_exception(env, "getApplicationInfo")) return {};
    jclass infoCls = env->GetObjectClass(info);
    jfieldID fid = env->GetFieldID(infoCls, "nativeLibraryDir", "Ljava/lang/String;");
    auto dir = (jstring) env->GetObjectField(info, fid);
    std::string out = jstring_to_std(env, dir);
    env->DeleteLocalRef(dir);
    env->DeleteLocalRef(infoCls);
    env->DeleteLocalRef(info);
    return out;
}

static std::string read_first_line(const fs::path &p)
{
    std::ifstream in(p);
    std::string line;
    if (in && std::getline(in, line))
    {
        while (!line.empty() && (line.back() == '\r' || line.back() == '\n' || line.back() == ' ')) line.pop_back();
        return line;
    }
    return {};
}

static bool require(const fs::path &p, const char *what)
{
    std::error_code ec;
    if (fs::exists(p, ec)) return true;
    log_format(LogLevel::ERROR, TAG, "Missing {}: {} (run the H3Loader install step). Starting the game without mods.",
               what, p.string());
    return false;
}

FusionConfig h3_build_config(JNIEnv *env)
{
    FusionConfig config{};
    config.initialized = false;
    config.useOriginalLibUnity = true;
    config.isIl2Cpp2Mono = false;

    jobject app = current_application(env);
    if (!app)
    {
        log(LogLevel::ERROR, TAG, "No Application context; starting without mods.");
        return config;
    }

    const std::string libDir = native_library_dir(env, app);
    const std::string codeCache = file_method_path(env, app, "getCodeCacheDir", false);
    const std::string filesDir = file_method_path(env, app, "getExternalFilesDir", true);
    env->DeleteLocalRef(app);

    if (libDir.empty() || codeCache.empty() || filesDir.empty())
    {
        log_format(LogLevel::ERROR, TAG, "Could not resolve app paths (lib='{}', codeCache='{}', files='{}').",
                   libDir, codeCache, filesDir);
        return config;
    }

    const fs::path files(filesDir);
    const fs::path loaderDir = files / "H3Loader";
    std::error_code ec;
    fs::create_directories(loaderDir, ec);
    libmain_set_log_path((loaderDir / "libmain.log").c_str());
    // Android apps run with umask 077, so files mods create (configs, logs) would be 0600 and invisible
    // to adb. 002 keeps them private to Android/data/<pkg> (the folder itself is still app-only) while
    // letting the backup/update scripts read them.
    umask(0002);
    // Files written before this umask (or by an older build) stay 0600: open them up so the scripts can
    // back up saves and mod configs. Only touches entries this process owns; errors are ignored.
    {
        int opened = 0;
        for (auto it = fs::recursive_directory_iterator(files, fs::directory_options::skip_permission_denied, ec);
             !ec && it != fs::recursive_directory_iterator(); it.increment(ec))
        {
            struct stat st{};
            if (lstat(it->path().c_str(), &st) != 0 || st.st_uid != getuid() || S_ISLNK(st.st_mode)) continue;
            mode_t want = st.st_mode | S_IRGRP | S_IROTH | (S_ISDIR(st.st_mode) ? (S_IXGRP | S_IXOTH) : 0);
            if (want != st.st_mode && chmod(it->path().c_str(), want & 07777) == 0) opened++;
        }
        ec.clear();
        if (opened) log_format(LogLevel::INFO, TAG, "made {} file(s) in files/ readable for backups", opened);
    }

    if (fs::exists(loaderDir / "disabled", ec))
    {
        log(LogLevel::WARN, TAG, "H3Loader/disabled exists: starting the game without mods.");
        return config;
    }

    config.gameLibraryDirectory = libDir;
    config.appLibraryDirectory = libDir;
    config.codeCacheDirectory = codeCache;
    config.appDataDirectory = loaderDir.string();
    config.bepInExDirectory = (files / "BepInEx").string();
    config.dotnetDirectory = (files / "dotnet").string();
    config.unityDataDirectory = (files / "gamedata").string();

    std::string version = read_first_line(loaderDir / "unity_version.txt");
    config.unityVersion = version.empty() ? kDefaultUnityVersion : version;

    const bool ok =
            require(fs::path(libDir) / "libil2cpp.so", "game libil2cpp.so (APK must be installed with extractNativeLibs=true)")
            && require(fs::path(config.dotnetDirectory) / "System.Private.CoreLib.dll", ".NET runtime")
            && require(fs::path(config.bepInExDirectory) / "core" / "BepInEx.Unity.IL2CPP.dll", "BepInEx core")
            && require(fs::path(config.unityDataDirectory) / "il2cpp" / "Metadata" / "global-metadata.dat", "game metadata copy");

    config.initialized = ok;
    log_format(LogLevel::INFO, TAG, "H3Loader config ready={} (unity {}, files {})", ok, config.unityVersion, filesDir);
    return config;
}

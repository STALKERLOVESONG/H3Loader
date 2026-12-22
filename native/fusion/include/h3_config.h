// H3Loader: in-APK configuration for the FusionCore bootstrap (GPL-3.0, fork of FusionCore).
#ifndef H3LOADER_H3_CONFIG_H
#define H3LOADER_H3_CONFIG_H
#include <jni.h>
#include <fusion_config.h>

// Builds the FusionConfig from inside the game process (no launcher app).
// Returns initialized=false (game starts unmodded) if anything required is missing.
FusionConfig h3_build_config(JNIEnv *env);

// Redirect libunity's own dlopen of libil2cpp.so to the hooked code_cache copy (h3_dlopen.cpp).
bool h3_redirect_libunity_il2cpp(const std::string &il2cpp_override_path);

#endif

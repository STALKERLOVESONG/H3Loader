// H3Loader: make libunity load the hooked libil2cpp copy.
//
// Unity 6's libunity dlopen()s libil2cpp.so itself (by its APK lib path) instead of reusing the handle
// libmain loaded, so it would get a second, unhooked copy. We rewrite libunity's own GOT entries for
// dlopen (only libunity's imports; other libraries are untouched) to redirect any ".../libil2cpp.so"
// to the code_cache copy that carries the il2cpp_init hooks.
#include <h3_config.h>
#include <logger.h>
#include <dlfcn.h>
#include <elf.h>
#include <link.h>
#include <sys/mman.h>
#include <unistd.h>
#include <cstring>
#include <string>

#define TAG "H3Loader"

static std::string g_il2cpp_override;

static void *h3_dlopen(const char *path, int flags)
{
    if (path && !g_il2cpp_override.empty())
    {
        size_t n = strlen(path);
        static const char kName[] = "libil2cpp.so";
        const size_t k = sizeof(kName) - 1;
        if (n >= k && strcmp(path + n - k, kName) == 0 && (n == k || path[n - k - 1] == '/') &&
            g_il2cpp_override != path)
        {
            log_format(LogLevel::INFO, TAG, "redirecting libunity dlopen({}) -> {}", path, g_il2cpp_override);
            path = g_il2cpp_override.c_str();
        }
    }
    return dlopen(path, flags);
}

namespace
{
struct PatchCtx
{
    const char *module_suffix;
    const char *symbol;
    void *replacement;
    int patched;
    bool found;
};

bool ends_with(const char *s, const char *suffix)
{
    size_t a = strlen(s), b = strlen(suffix);
    return a >= b && strcmp(s + a - b, suffix) == 0;
}

void patch_relocs(PatchCtx *c, ElfW(Addr) base, const ElfW(Rela) *rel, size_t size,
                  const ElfW(Sym) *symtab, const char *strtab)
{
    if (!rel || !size) return;
    const long page = sysconf(_SC_PAGESIZE);
    for (size_t i = 0; i < size / sizeof(ElfW(Rela)); i++)
    {
        uint32_t type = ELF64_R_TYPE(rel[i].r_info);
        if (type != R_AARCH64_JUMP_SLOT && type != R_AARCH64_GLOB_DAT && type != R_AARCH64_ABS64) continue;
        const ElfW(Sym) &sym = symtab[ELF64_R_SYM(rel[i].r_info)];
        if (strcmp(strtab + sym.st_name, c->symbol) != 0) continue;
        auto *slot = reinterpret_cast<void **>(base + rel[i].r_offset);
        auto page_start = reinterpret_cast<uintptr_t>(slot) & ~(static_cast<uintptr_t>(page) - 1);
        if (mprotect(reinterpret_cast<void *>(page_start), page, PROT_READ | PROT_WRITE) != 0)
        {
            log_format(LogLevel::ERROR, TAG, "mprotect failed for GOT slot of {}", c->symbol);
            continue;
        }
        *slot = c->replacement;
        c->patched++;
    }
}

int phdr_cb(dl_phdr_info *info, size_t, void *data)
{
    auto *c = static_cast<PatchCtx *>(data);
    if (!info->dlpi_name || !ends_with(info->dlpi_name, c->module_suffix)) return 0;
    c->found = true;
    const ElfW(Addr) base = info->dlpi_addr;
    const ElfW(Dyn) *dyn = nullptr;
    for (int i = 0; i < info->dlpi_phnum; i++)
        if (info->dlpi_phdr[i].p_type == PT_DYNAMIC)
            dyn = reinterpret_cast<const ElfW(Dyn) *>(base + info->dlpi_phdr[i].p_vaddr);
    if (!dyn) return 1;

    const ElfW(Sym) *symtab = nullptr;
    const char *strtab = nullptr;
    const ElfW(Rela) *jmprel = nullptr, *rela = nullptr;
    size_t pltrelsz = 0, relasz = 0;
    // bionic leaves d_ptr values unrelocated: they are link-time addresses.
    for (; dyn->d_tag != DT_NULL; dyn++)
    {
        switch (dyn->d_tag)
        {
            case DT_SYMTAB: symtab = reinterpret_cast<const ElfW(Sym) *>(base + dyn->d_un.d_ptr); break;
            case DT_STRTAB: strtab = reinterpret_cast<const char *>(base + dyn->d_un.d_ptr); break;
            case DT_JMPREL: jmprel = reinterpret_cast<const ElfW(Rela) *>(base + dyn->d_un.d_ptr); break;
            case DT_PLTRELSZ: pltrelsz = dyn->d_un.d_val; break;
            case DT_RELA: rela = reinterpret_cast<const ElfW(Rela) *>(base + dyn->d_un.d_ptr); break;
            case DT_RELASZ: relasz = dyn->d_un.d_val; break;
            default: break;
        }
    }
    if (!symtab || !strtab) return 1;
    patch_relocs(c, base, jmprel, pltrelsz, symtab, strtab);
    patch_relocs(c, base, rela, relasz, symtab, strtab);
    return 1;
}
} // namespace

bool h3_redirect_libunity_il2cpp(const std::string &il2cpp_override_path)
{
    g_il2cpp_override = il2cpp_override_path;
    PatchCtx ctx{"/libunity.so", "dlopen", reinterpret_cast<void *>(&h3_dlopen), 0, false};
    dl_iterate_phdr(phdr_cb, &ctx);
    if (!ctx.found)
    {
        log(LogLevel::ERROR, TAG, "libunity.so is not loaded; cannot redirect its libil2cpp dlopen");
        return false;
    }
    log_format(LogLevel::INFO, TAG, "patched {} dlopen import slot(s) in libunity", ctx.patched);
    return ctx.patched > 0;
}

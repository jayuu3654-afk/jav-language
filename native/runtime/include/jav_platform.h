#ifndef JAV_PLATFORM_H
#define JAV_PLATFORM_H

#include <stdint.h>

/*
 * JAV Platform Abstraction Layer (v1.1.0, ABI v6)
 *
 * Isolates architecture- and OS-specific APIs from core runtime logic so
 * future Windows (COFF64 / Win32) and macOS (Mach-O / Darwin) backends can
 * plug in cleanly without rewriting compiler stages or runtime object headers.
 *
 * Current validated platform: Linux x86-64 (System V AMD64, glibc).
 * Experimental/partial:       Linux ARM64 (AAPCS64, codegen only on x86-64 host).
 * Unsupported native targets: Windows, macOS.
 */

#if defined(__linux__)
#  define JAV_PLAT_OS_NAME "linux"
#elif defined(__APPLE__)
#  define JAV_PLAT_OS_NAME "darwin"
#elif defined(_WIN32)
#  define JAV_PLAT_OS_NAME "windows"
#else
#  define JAV_PLAT_OS_NAME "unknown"
#endif

#if defined(__x86_64__) || defined(_M_X64)
#  define JAV_PLAT_ARCH_NAME "x86_64"
#  define JAV_PLAT_ABI_NAME  "sysv"
#elif defined(__aarch64__) || defined(_M_ARM64)
#  define JAV_PLAT_ARCH_NAME "aarch64"
#  define JAV_PLAT_ABI_NAME  "aapcs64"
#else
#  define JAV_PLAT_ARCH_NAME "unknown"
#  define JAV_PLAT_ABI_NAME  "unknown"
#endif

/* Dynamic library abstraction */
void       *jav_plat_dl_open(const char *path, char *err_buf, int err_sz);
void       *jav_plat_dl_sym(void *handle, const char *symbol, char *err_buf, int err_sz);
int         jav_plat_dl_close(void *handle);

/* OS/process/env/system helpers */
int64_t     jav_plat_pid(void);
int64_t     jav_plat_cpu_count(void);
int64_t     jav_plat_page_size(void);

#endif

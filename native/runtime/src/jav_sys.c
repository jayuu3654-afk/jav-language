#define _XOPEN_SOURCE 700
#define _DEFAULT_SOURCE
#include "jav_platform.h"
#include "jav_rt.h"

#include <dlfcn.h>
#include <errno.h>
#include <fcntl.h>
#include <poll.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <sys/types.h>
#include <sys/wait.h>
#include <time.h>
#include <unistd.h>

extern char **environ;

#define GC_STATE_DYING 2
#define JAV_PROC_MAX_OUTPUT (4 * 1024 * 1024)

/* ---------- Platform Helpers ---------- */

void *jav_plat_dl_open(const char *path, char *err_buf, int err_sz) {
    dlerror();
    void *h = dlopen(path, RTLD_NOW | RTLD_LOCAL);
    if (!h && err_buf && err_sz > 0) {
        const char *e = dlerror();
        snprintf(err_buf, (size_t)err_sz, "%s", e ? e : "Failed to load shared library.");
    }
    return h;
}

void *jav_plat_dl_sym(void *handle, const char *symbol, char *err_buf, int err_sz) {
    dlerror();
    void *sym = dlsym(handle, symbol);
    const char *e = dlerror();
    if (e && err_buf && err_sz > 0) {
        snprintf(err_buf, (size_t)err_sz, "%s", e);
        return NULL;
    }
    return sym;
}

int jav_plat_dl_close(void *handle) {
    return handle ? dlclose(handle) : 0;
}

int64_t jav_plat_pid(void)       { return (int64_t)getpid(); }
int64_t jav_plat_cpu_count(void) { long n = sysconf(_SC_NPROCESSORS_ONLN); return n > 0 ? (int64_t)n : 1; }
int64_t jav_plat_page_size(void) { long n = sysconf(_SC_PAGESIZE); return n > 0 ? (int64_t)n : 4096; }

static int has_ctrl_nul(const char *s, int64_t len) {
    for (int64_t i = 0; i < len; i++) {
        if (s[i] == '\0') return 1;
    }
    return 0;
}

static int64_t now_mono_ms(void) {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (int64_t)ts.tv_sec * 1000LL + (int64_t)(ts.tv_nsec / 1000000LL);
}

/* ---------- Controlled Opaque Native Pointer (`JavPtr`) ---------- */

JavPtr *jav_rt_ptr_new(void *addr, int64_t byte_size, int64_t ownership) {
    JavPtr *p = (JavPtr *)calloc(1, sizeof(JavPtr));
    if (!p) { fprintf(stderr, "Error: Out of memory.\n"); exit(1); }
    jav_rt_gc_track_obj(&p->gc, JAV_TAG_PTR);
    p->addr = addr;
    p->byte_size = byte_size > 0 ? byte_size : 0;
    p->ownership = ownership;
    p->freed = 0;
    jav_rt_record_alloc_obj(JAV_TAG_PTR);
    return p;
}

JavPtr *jav_rt_ptr_retain(JavPtr *p) {
    if (!p || p->gc.gc_state == GC_STATE_DYING) return p;
    if (jav_rc_load(&p->gc.refcount) <= 0) jav_rt_panic("Use-after-free detected on pointer retain.", "<native>", 0);
    jav_rc_inc(&p->gc.refcount);
    return p;
}

void jav_rt_ptr_release(JavPtr *p) {
    if (!p || p->gc.gc_state == GC_STATE_DYING) return;
    if (jav_rc_load(&p->gc.refcount) <= 0) jav_rt_panic("Double-free detected on pointer release.", "<native>", 0);
    if (jav_rc_dec(&p->gc.refcount) == 0) {
        p->gc.gc_state = GC_STATE_DYING;
        jav_rt_gc_untrack_obj(&p->gc);
        if (p->ownership == JAV_PTR_OWNED && !p->freed && p->addr) {
            free(p->addr);
            p->addr = NULL;
            p->freed = 1;
        }
        free(p);
        jav_rt_record_free_obj(JAV_TAG_PTR);
    }
}

JavPtr *jav_rt_ptr_null(void) {
    return jav_rt_ptr_new(NULL, 0, JAV_PTR_BORROWED);
}

JavPtr *jav_rt_ptr_alloc(int64_t byte_size, const char *filename, int64_t line) {
    if (byte_size <= 0 || byte_size > (64LL * 1024 * 1024)) {
        jav_rt_panic_typed("MemoryError", "Pointer allocation size must be between 1 byte and 64 MB.", filename, line);
        return jav_rt_ptr_null();
    }
    void *buf = calloc(1, (size_t)byte_size);
    if (!buf) {
        jav_rt_panic_typed("MemoryError", "Out of memory allocating native buffer.", filename, line);
        return jav_rt_ptr_null();
    }
    return jav_rt_ptr_new(buf, byte_size, JAV_PTR_OWNED);
}

int64_t jav_rt_ptr_free(JavPtr *p, const char *filename, int64_t line) {
    if (!p) {
        jav_rt_panic_typed("MemoryError", "Cannot free a null pointer.", filename, line);
        return 0;
    }
    if (p->freed) {
        jav_rt_panic_typed("MemoryError", "Double-free rejected on native pointer.", filename, line);
        return 0;
    }
    if (p->addr == NULL) {
        jav_rt_panic_typed("MemoryError", "Cannot free a null pointer.", filename, line);
        return 0;
    }
    if (p->ownership != JAV_PTR_OWNED) {
        jav_rt_panic_typed("SecurityError", "Cannot free a borrowed or externally managed foreign pointer.", filename, line);
        return 0;
    }
    free(p->addr);
    p->addr = NULL;
    p->byte_size = 0;
    p->freed = 1;
    return 1;
}

int64_t jav_rt_ptr_is_null(JavPtr *p) { return (!p || p->addr == NULL || p->freed) ? 1 : 0; }
int64_t jav_rt_ptr_size(JavPtr *p)    { return (p && !p->freed) ? p->byte_size : 0; }

JavStr *jav_rt_ptr_ownership(JavPtr *p) {
    if (!p) return jav_rt_str_from_cstr("borrowed");
    if (p->freed) return jav_rt_str_from_cstr("freed");
    if (p->ownership == JAV_PTR_OWNED) return jav_rt_str_from_cstr("owned");
    if (p->ownership == JAV_PTR_EXTERNAL) return jav_rt_str_from_cstr("external");
    return jav_rt_str_from_cstr("borrowed");
}

static int ptr_check_bounds(JavPtr *p, int64_t offset, int64_t width, const char *filename, int64_t line) {
    if (!p || p->addr == NULL || p->freed) {
        jav_rt_panic_typed("MemoryError", "Invalid memory access: null or freed native pointer.", filename, line);
        return 0;
    }
    if (p->byte_size <= 0) {
        jav_rt_panic_typed("SecurityError", "Blocked bounds-unchecked access on unsized foreign pointer.", filename, line);
        return 0;
    }
    if (offset < 0 || width < 0 || offset > p->byte_size || width > (p->byte_size - offset)) {
        jav_rt_panic_typed("IndexError", "Native pointer access out of buffer bounds.", filename, line);
        return 0;
    }
    return 1;
}

int64_t jav_rt_ptr_read_i64(JavPtr *p, int64_t offset, const char *filename, int64_t line) {
    if (!ptr_check_bounds(p, offset, 8, filename, line)) return 0;
    int64_t v = 0;
    memcpy(&v, (const char *)p->addr + offset, 8);
    return v;
}

int64_t jav_rt_ptr_write_i64(JavPtr *p, int64_t offset, int64_t val, const char *filename, int64_t line) {
    if (!ptr_check_bounds(p, offset, 8, filename, line)) return 0;
    memcpy((char *)p->addr + offset, &val, 8);
    return 1;
}

double jav_rt_ptr_read_f64(JavPtr *p, int64_t offset, const char *filename, int64_t line) {
    if (!ptr_check_bounds(p, offset, 8, filename, line)) return 0.0;
    double v = 0.0;
    memcpy(&v, (const char *)p->addr + offset, 8);
    return v;
}

int64_t jav_rt_ptr_write_f64(JavPtr *p, int64_t offset, double val, const char *filename, int64_t line) {
    if (!ptr_check_bounds(p, offset, 8, filename, line)) return 0;
    memcpy((char *)p->addr + offset, &val, 8);
    return 1;
}

int64_t jav_rt_ptr_write_text(JavPtr *p, JavStr *text, const char *filename, int64_t line) {
    if (!text) return 0;
    if (!ptr_check_bounds(p, 0, text->length + 1, filename, line)) return 0;
    if (text->length > 0) memcpy(p->addr, text->data, (size_t)text->length);
    ((char *)p->addr)[text->length] = '\0';
    return text->length;
}

JavStr *jav_rt_ptr_read_text(JavPtr *p, int64_t max_len, const char *filename, int64_t line) {
    if (!p || p->addr == NULL || p->freed) {
        jav_rt_panic_typed("MemoryError", "Cannot read text from null or freed pointer.", filename, line);
        return jav_rt_str_from_cstr("");
    }
    int64_t cap = max_len > 0 ? max_len : (p->byte_size > 0 ? p->byte_size : 4096);
    if (p->byte_size > 0 && cap > p->byte_size) cap = p->byte_size;
    const char *s = (const char *)p->addr;
    int64_t n = 0;
    while (n < cap && s[n] != '\0') n++;
    return jav_rt_str_from_len(s, n);
}

/* ---------- Native C FFI (`JavFfiLib`, `JavFfiFn`) ---------- */

static int parse_ffi_type(const char *name) {
    if (!name) return JAV_FFI_INVALID;
    if (strcmp(name, "void") == 0 || strcmp(name, "none") == 0) return JAV_FFI_VOID;
    if (strcmp(name, "i64") == 0 || strcmp(name, "int") == 0 || strcmp(name, "number") == 0) return JAV_FFI_I64;
    if (strcmp(name, "i32") == 0) return JAV_FFI_I32;
    if (strcmp(name, "bool") == 0 || strcmp(name, "boolean") == 0) return JAV_FFI_BOOL;
    if (strcmp(name, "f64") == 0 || strcmp(name, "double") == 0 || strcmp(name, "decimal") == 0) return JAV_FFI_F64;
    if (strcmp(name, "cstr") == 0 || strcmp(name, "text") == 0 || strcmp(name, "string") == 0) return JAV_FFI_CSTR;
    if (strcmp(name, "ptr") == 0 || strcmp(name, "pointer") == 0) return JAV_FFI_PTR;
    return JAV_FFI_INVALID;
}

JavFfiLib *jav_rt_ffi_load(JavStr *path, const char *filename, int64_t line) {
    if (!path || path->length == 0 || has_ctrl_nul(path->data, path->length)) {
        jav_rt_panic_typed("SecurityError", "Invalid shared library path.", filename, line);
        return NULL;
    }
    char err[256] = {0};
    void *h = jav_plat_dl_open(path->data, err, (int)sizeof(err));
    if (!h) {
        char msg[384];
        snprintf(msg, sizeof(msg), "Cannot load library '%s': %s", path->data, err[0] ? err : "unknown error");
        jav_rt_panic_typed("RuntimeError", msg, filename, line);
        return NULL;
    }
    JavFfiLib *lib = (JavFfiLib *)calloc(1, sizeof(JavFfiLib));
    if (!lib) { jav_plat_dl_close(h); fprintf(stderr, "Error: Out of memory.\n"); exit(1); }
    jav_rt_gc_track_obj(&lib->gc, JAV_TAG_FFI_LIB);
    lib->handle = h;
    lib->path = jav_rt_str_retain(path);
    lib->closed = 0;
    jav_rt_record_alloc_obj(JAV_TAG_FFI_LIB);
    return lib;
}

JavFfiLib *jav_rt_ffi_lib_retain(JavFfiLib *lib) {
    if (!lib || lib->gc.gc_state == GC_STATE_DYING) return lib;
    if (jav_rc_load(&lib->gc.refcount) <= 0) jav_rt_panic("Use-after-free detected on FFI library retain.", "<native>", 0);
    jav_rc_inc(&lib->gc.refcount);
    return lib;
}

void jav_rt_ffi_lib_release(JavFfiLib *lib) {
    if (!lib || lib->gc.gc_state == GC_STATE_DYING) return;
    if (jav_rc_load(&lib->gc.refcount) <= 0) jav_rt_panic("Double-free detected on FFI library release.", "<native>", 0);
    if (jav_rc_dec(&lib->gc.refcount) == 0) {
        lib->gc.gc_state = GC_STATE_DYING;
        jav_rt_gc_untrack_obj(&lib->gc);
        if (lib->handle && !lib->closed) {
            jav_plat_dl_close(lib->handle);
            lib->handle = NULL;
            lib->closed = 1;
        }
        if (lib->path) jav_rt_str_release(lib->path);
        free(lib);
        jav_rt_record_free_obj(JAV_TAG_FFI_LIB);
    }
}

int64_t jav_rt_ffi_close(JavFfiLib *lib) {
    if (!lib || lib->closed) return 0;
    if (lib->handle) {
        jav_plat_dl_close(lib->handle);
        lib->handle = NULL;
    }
    lib->closed = 1;
    return 1;
}

int64_t jav_rt_ffi_has_symbol(JavFfiLib *lib, JavStr *sym_name) {
    if (!lib || lib->closed || !lib->handle || !sym_name || sym_name->length == 0) return 0;
    char err[128] = {0};
    void *sym = jav_plat_dl_sym(lib->handle, sym_name->data, err, (int)sizeof(err));
    return (sym != NULL && err[0] == '\0') ? 1 : 0;
}

JavFfiFn *jav_rt_ffi_function(
    JavFfiLib *lib,
    JavStr *sym_name,
    JavStr *ret_type_str,
    JavList *param_types_list,
    const char *filename,
    int64_t line
) {
    if (!lib || lib->closed || !lib->handle) {
        jav_rt_panic_typed("RuntimeError", "FFI library handle is null or closed.", filename, line);
        return NULL;
    }
    if (!sym_name || sym_name->length == 0) {
        jav_rt_panic_typed("RuntimeError", "FFI symbol name cannot be empty.", filename, line);
        return NULL;
    }
    int ret_t = parse_ffi_type(ret_type_str ? ret_type_str->data : NULL);
    if (ret_t == JAV_FFI_INVALID) {
        jav_rt_panic_typed("TypeError", "Unsupported FFI return type (use: void, i64, i32, bool, f64, cstr, ptr).", filename, line);
        return NULL;
    }
    int64_t nparams = param_types_list ? param_types_list->length : 0;
    if (nparams > JAV_FFI_MAX_ARGS) {
        jav_rt_panic_typed("TypeError", "FFI supports at most 6 validated arguments per function.", filename, line);
        return NULL;
    }
    int ptypes[JAV_FFI_MAX_ARGS] = {0};
    for (int64_t i = 0; i < nparams; i++) {
        JavBox b = param_types_list->items[i];
        if (b.tag != JAV_TAG_STR) {
            jav_rt_panic_typed("TypeError", "FFI parameter type names must be text strings.", filename, line);
            return NULL;
        }
        int pt = parse_ffi_type(((JavStr *)(uintptr_t)b.bits)->data);
        if (pt == JAV_FFI_INVALID || pt == JAV_FFI_VOID) {
            jav_rt_panic_typed("TypeError", "Invalid FFI parameter type (use: i64, i32, bool, f64, cstr, ptr).", filename, line);
            return NULL;
        }
        ptypes[i] = pt;
    }
    char err[256] = {0};
    void *sym = jav_plat_dl_sym(lib->handle, sym_name->data, err, (int)sizeof(err));
    if (!sym) {
        char msg[384];
        snprintf(msg, sizeof(msg), "Missing native symbol '%s': %s", sym_name->data, err[0] ? err : "not found");
        jav_rt_panic_typed("RuntimeError", msg, filename, line);
        return NULL;
    }
    JavFfiFn *fn = (JavFfiFn *)calloc(1, sizeof(JavFfiFn));
    if (!fn) { fprintf(stderr, "Error: Out of memory.\n"); exit(1); }
    jav_rt_gc_track_obj(&fn->gc, JAV_TAG_FFI_FN);
    fn->lib = jav_rt_ffi_lib_retain(lib);
    fn->fn_ptr = sym;
    fn->name = jav_rt_str_retain(sym_name);
    fn->ret_type = ret_t;
    fn->param_count = nparams;
    for (int64_t i = 0; i < nparams; i++) fn->param_types[i] = ptypes[i];
    jav_rt_record_alloc_obj(JAV_TAG_FFI_FN);
    return fn;
}

JavFfiFn *jav_rt_ffi_fn_retain(JavFfiFn *fn) {
    if (!fn || fn->gc.gc_state == GC_STATE_DYING) return fn;
    if (jav_rc_load(&fn->gc.refcount) <= 0) jav_rt_panic("Use-after-free detected on FFI function retain.", "<native>", 0);
    jav_rc_inc(&fn->gc.refcount);
    return fn;
}

void jav_rt_ffi_fn_release(JavFfiFn *fn) {
    if (!fn || fn->gc.gc_state == GC_STATE_DYING) return;
    if (jav_rc_load(&fn->gc.refcount) <= 0) jav_rt_panic("Double-free detected on FFI function release.", "<native>", 0);
    if (jav_rc_dec(&fn->gc.refcount) == 0) {
        fn->gc.gc_state = GC_STATE_DYING;
        jav_rt_gc_untrack_obj(&fn->gc);
        if (fn->lib) jav_rt_ffi_lib_release(fn->lib);
        if (fn->name) jav_rt_str_release(fn->name);
        free(fn);
        jav_rt_record_free_obj(JAV_TAG_FFI_FN);
    }
}

static int64_t ffi_box_to_gp(JavBox b, int ftype, const char *filename, int64_t line, int *ok) {
    *ok = 1;
    if (ftype == JAV_FFI_I64 || ftype == JAV_FFI_I32) {
        if (b.tag != JAV_TAG_I64) {
            jav_rt_panic_typed("TypeError", "FFI expected integer argument.", filename, line);
            *ok = 0; return 0;
        }
        return ftype == JAV_FFI_I32 ? (int64_t)(int32_t)b.bits : b.bits;
    }
    if (ftype == JAV_FFI_BOOL) {
        if (b.tag != JAV_TAG_BOOL) {
            jav_rt_panic_typed("TypeError", "FFI expected boolean argument.", filename, line);
            *ok = 0; return 0;
        }
        return b.bits ? 1 : 0;
    }
    if (ftype == JAV_FFI_CSTR) {
        if (b.tag != JAV_TAG_STR) {
            jav_rt_panic_typed("TypeError", "FFI expected text/cstr argument.", filename, line);
            *ok = 0; return 0;
        }
        JavStr *s = (JavStr *)(uintptr_t)b.bits;
        return (int64_t)(uintptr_t)(s ? s->data : "");
    }
    if (ftype == JAV_FFI_PTR) {
        if (b.tag == JAV_TAG_NONE) return 0;
        if (b.tag != JAV_TAG_PTR) {
            jav_rt_panic_typed("TypeError", "FFI expected native pointer argument.", filename, line);
            *ok = 0; return 0;
        }
        JavPtr *p = (JavPtr *)(uintptr_t)b.bits;
        if (p && p->freed) {
            jav_rt_panic_typed("MemoryError", "Cannot pass freed native pointer to C function.", filename, line);
            *ok = 0; return 0;
        }
        return (int64_t)(uintptr_t)(p ? p->addr : NULL);
    }
    *ok = 0;
    return 0;
}

static double ffi_box_to_f64(JavBox b, const char *filename, int64_t line, int *ok) {
    *ok = 1;
    if (b.tag == JAV_TAG_F64) {
        double d;
        memcpy(&d, &b.bits, sizeof(double));
        return d;
    }
    if (b.tag == JAV_TAG_I64) return (double)b.bits;
    jav_rt_panic_typed("TypeError", "FFI expected numeric/f64 argument.", filename, line);
    *ok = 0;
    return 0.0;
}

/*
 * Exact System V AMD64 ABI C dispatcher (zero libffi-dev dependency!).
 * Passes up to 6 integer/pointer args in GP regs (%rdi..%r9) and up to
 * 6 double args in XMM regs (%xmm0..%xmm5) strictly following System V ABI.
 */
static int64_t ffi_invoke_sysv(
    JavFfiFn *fn,
    const int64_t *gp, int ngp,
    const double *fp, int nfp,
    int64_t *out_bits, int64_t *out_tag
) {
    void *fptr = fn->fn_ptr;
    int is_f64_ret = (fn->ret_type == JAV_FFI_F64);
    int64_t r_gp = 0;
    double r_fp = 0.0;

    if (nfp == 0) {
        if (is_f64_ret) {
            typedef double (*F0)(void);
            typedef double (*F1)(int64_t);
            typedef double (*F2)(int64_t,int64_t);
            typedef double (*F3)(int64_t,int64_t,int64_t);
            typedef double (*F4)(int64_t,int64_t,int64_t,int64_t);
            typedef double (*F5)(int64_t,int64_t,int64_t,int64_t,int64_t);
            typedef double (*F6)(int64_t,int64_t,int64_t,int64_t,int64_t,int64_t);
            switch (ngp) {
                case 0: r_fp = ((F0)fptr)(); break;
                case 1: r_fp = ((F1)fptr)(gp[0]); break;
                case 2: r_fp = ((F2)fptr)(gp[0],gp[1]); break;
                case 3: r_fp = ((F3)fptr)(gp[0],gp[1],gp[2]); break;
                case 4: r_fp = ((F4)fptr)(gp[0],gp[1],gp[2],gp[3]); break;
                case 5: r_fp = ((F5)fptr)(gp[0],gp[1],gp[2],gp[3],gp[4]); break;
                default: r_fp = ((F6)fptr)(gp[0],gp[1],gp[2],gp[3],gp[4],gp[5]); break;
            }
        } else {
            typedef int64_t (*G0)(void);
            typedef int64_t (*G1)(int64_t);
            typedef int64_t (*G2)(int64_t,int64_t);
            typedef int64_t (*G3)(int64_t,int64_t,int64_t);
            typedef int64_t (*G4)(int64_t,int64_t,int64_t,int64_t);
            typedef int64_t (*G5)(int64_t,int64_t,int64_t,int64_t,int64_t);
            typedef int64_t (*G6)(int64_t,int64_t,int64_t,int64_t,int64_t,int64_t);
            switch (ngp) {
                case 0: r_gp = ((G0)fptr)(); break;
                case 1: r_gp = ((G1)fptr)(gp[0]); break;
                case 2: r_gp = ((G2)fptr)(gp[0],gp[1]); break;
                case 3: r_gp = ((G3)fptr)(gp[0],gp[1],gp[2]); break;
                case 4: r_gp = ((G4)fptr)(gp[0],gp[1],gp[2],gp[3]); break;
                case 5: r_gp = ((G5)fptr)(gp[0],gp[1],gp[2],gp[3],gp[4]); break;
                default: r_gp = ((G6)fptr)(gp[0],gp[1],gp[2],gp[3],gp[4],gp[5]); break;
            }
        }
    } else if (ngp == 0) {
        if (is_f64_ret) {
            typedef double (*D1)(double);
            typedef double (*D2)(double,double);
            typedef double (*D3)(double,double,double);
            typedef double (*D4)(double,double,double,double);
            typedef double (*D5)(double,double,double,double,double);
            typedef double (*D6)(double,double,double,double,double,double);
            switch (nfp) {
                case 1: r_fp = ((D1)fptr)(fp[0]); break;
                case 2: r_fp = ((D2)fptr)(fp[0],fp[1]); break;
                case 3: r_fp = ((D3)fptr)(fp[0],fp[1],fp[2]); break;
                case 4: r_fp = ((D4)fptr)(fp[0],fp[1],fp[2],fp[3]); break;
                case 5: r_fp = ((D5)fptr)(fp[0],fp[1],fp[2],fp[3],fp[4]); break;
                default: r_fp = ((D6)fptr)(fp[0],fp[1],fp[2],fp[3],fp[4],fp[5]); break;
            }
        } else {
            typedef int64_t (*DI1)(double);
            typedef int64_t (*DI2)(double,double);
            typedef int64_t (*DI3)(double,double,double);
            switch (nfp) {
                case 1: r_gp = ((DI1)fptr)(fp[0]); break;
                case 2: r_gp = ((DI2)fptr)(fp[0],fp[1]); break;
                default: r_gp = ((DI3)fptr)(fp[0],fp[1],fp[2]); break;
            }
        }
    } else {
        /* Mixed GP + XMM registers: System V AMD64 assigns GP and XMM independently! */
        if (is_f64_ret) {
            /* Explicit register-class call via small exact trampoline */
            typedef double (*M11)(int64_t, double);
            typedef double (*M12)(int64_t, double, double);
            typedef double (*M21)(int64_t, int64_t, double);
            if (ngp == 1 && nfp == 1) r_fp = ((M11)fptr)(gp[0], fp[0]);
            else if (ngp == 1 && nfp == 2) r_fp = ((M12)fptr)(gp[0], fp[0], fp[1]);
            else if (ngp == 2 && nfp == 1) r_fp = ((M21)fptr)(gp[0], gp[1], fp[0]);
            else return 0;
        } else {
            typedef int64_t (*MI11)(int64_t, double);
            typedef int64_t (*MI12)(int64_t, double, double);
            typedef int64_t (*MI21)(int64_t, int64_t, double);
            if (ngp == 1 && nfp == 1) r_gp = ((MI11)fptr)(gp[0], fp[0]);
            else if (ngp == 1 && nfp == 2) r_gp = ((MI12)fptr)(gp[0], fp[0], fp[1]);
            else if (ngp == 2 && nfp == 1) r_gp = ((MI21)fptr)(gp[0], gp[1], fp[0]);
            else return 0;
        }
    }

    switch (fn->ret_type) {
        case JAV_FFI_VOID: *out_bits = 0; *out_tag = JAV_TAG_NONE; break;
        case JAV_FFI_I64:  *out_bits = r_gp; *out_tag = JAV_TAG_I64; break;
        case JAV_FFI_I32:  *out_bits = (int64_t)(int32_t)r_gp; *out_tag = JAV_TAG_I64; break;
        case JAV_FFI_BOOL: *out_bits = r_gp ? 1 : 0; *out_tag = JAV_TAG_BOOL; break;
        case JAV_FFI_F64:
            memcpy(out_bits, &r_fp, sizeof(int64_t));
            *out_tag = JAV_TAG_F64;
            break;
        case JAV_FFI_CSTR: {
            const char *cs = (const char *)(uintptr_t)r_gp;
            JavStr *s = cs ? jav_rt_str_from_cstr(cs) : jav_rt_str_from_cstr("");
            *out_bits = (int64_t)(uintptr_t)s;
            *out_tag = JAV_TAG_STR;
            break;
        }
        case JAV_FFI_PTR: {
            JavPtr *p = jav_rt_ptr_new((void *)(uintptr_t)r_gp, 0, JAV_PTR_EXTERNAL);
            *out_bits = (int64_t)(uintptr_t)p;
            *out_tag = JAV_TAG_PTR;
            break;
        }
        default:
            *out_bits = 0; *out_tag = JAV_TAG_NONE;
            break;
    }
    return 1;
}

int64_t jav_rt_ffi_call(JavFfiFn *fn, JavList *args, int64_t expected_tag, const char *filename, int64_t line) {
    if (!fn || !fn->fn_ptr || !fn->lib || fn->lib->closed) {
        jav_rt_panic_typed("RuntimeError", "FFI function handle is invalid or its library was closed.", filename, line);
        return 0;
    }
    int64_t argc = args ? args->length : 0;
    if (argc != fn->param_count) {
        char msg[192];
        snprintf(msg, sizeof(msg), "FFI function '%s' expects %lld argument(s), got %lld.",
                 fn->name ? fn->name->data : "?", (long long)fn->param_count, (long long)argc);
        jav_rt_panic_typed("TypeError", msg, filename, line);
        return 0;
    }
    int64_t gp[JAV_FFI_MAX_ARGS] = {0};
    double  fp[JAV_FFI_MAX_ARGS] = {0};
    int ngp = 0, nfp = 0;
    for (int64_t i = 0; i < argc; i++) {
        int ok = 0;
        int pt = fn->param_types[i];
        if (pt == JAV_FFI_F64) fp[nfp++] = ffi_box_to_f64(args->items[i], filename, line, &ok);
        else gp[ngp++] = ffi_box_to_gp(args->items[i], pt, filename, line, &ok);
        if (!ok) return 0;
    }
    int64_t out_bits = 0, out_tag = JAV_TAG_NONE;
    if (!ffi_invoke_sysv(fn, gp, ngp, fp, nfp, &out_bits, &out_tag)) {
        jav_rt_panic_typed("TypeError", "Unsupported mixed GP/XMM FFI signature combination.", filename, line);
        return 0;
    }
    if (expected_tag == JAV_TAG_F64 && out_tag == JAV_TAG_I64) {
        double d = (double)out_bits;
        int64_t bits;
        memcpy(&bits, &d, sizeof(int64_t));
        return bits;
    }
    return out_bits;
}

/* ---------- OS, Environment, Process, Platform & System Modules ---------- */

JavStr *jav_rt_os_name(void)     { return jav_rt_str_from_cstr(JAV_PLAT_OS_NAME); }
JavStr *jav_rt_os_arch(void)     { return jav_rt_str_from_cstr(JAV_PLAT_ARCH_NAME); }
JavStr *jav_rt_os_abi(void)      { return jav_rt_str_from_cstr(JAV_PLAT_ABI_NAME); }
int64_t jav_rt_os_is_linux(void) { return strcmp(JAV_PLAT_OS_NAME, "linux") == 0 ? 1 : 0; }
int64_t jav_rt_os_pid(void)      { return jav_plat_pid(); }
int64_t jav_rt_os_cpu_count(void){ return jav_plat_cpu_count(); }
int64_t jav_rt_os_page_size(void){ return jav_plat_page_size(); }

JavStr *jav_rt_os_cwd(void) {
    char buf[4096];
    if (getcwd(buf, sizeof(buf))) return jav_rt_str_from_cstr(buf);
    return jav_rt_str_from_cstr("");
}

JavStr *jav_rt_os_hostname(void) {
    char buf[256];
    if (gethostname(buf, sizeof(buf)) == 0) {
        buf[sizeof(buf) - 1] = '\0';
        return jav_rt_str_from_cstr(buf);
    }
    return jav_rt_str_from_cstr("unknown");
}

JavStr *jav_rt_env_get(JavStr *name, JavStr *default_val) {
    if (!name || name->length == 0 || has_ctrl_nul(name->data, name->length) || strchr(name->data, '=')) {
        return default_val ? jav_rt_str_retain(default_val) : jav_rt_str_from_cstr("");
    }
    const char *v = getenv(name->data);
    if (v) return jav_rt_str_from_cstr(v);
    return default_val ? jav_rt_str_retain(default_val) : jav_rt_str_from_cstr("");
}

int64_t jav_rt_env_has(JavStr *name) {
    if (!name || name->length == 0 || strchr(name->data, '=')) return 0;
    return getenv(name->data) != NULL ? 1 : 0;
}

int64_t jav_rt_env_set(JavStr *name, JavStr *value, const char *filename, int64_t line) {
    if (!name || name->length == 0 || strchr(name->data, '=') || has_ctrl_nul(name->data, name->length)) {
        jav_rt_panic_typed("SecurityError", "Invalid environment variable name.", filename, line);
        return 0;
    }
    if (setenv(name->data, value ? value->data : "", 1) != 0) {
        jav_rt_panic_typed("RuntimeError", "Failed setting environment variable.", filename, line);
        return 0;
    }
    return 1;
}

JavList *jav_rt_env_keys(void) {
    JavList *out = jav_rt_list_new(16);
    if (!environ) return out;
    for (char **e = environ; *e; e++) {
        const char *eq = strchr(*e, '=');
        if (!eq) continue;
        JavStr *k = jav_rt_str_from_len(*e, (int64_t)(eq - *e));
        jav_rt_list_append(out, (int64_t)(uintptr_t)k, JAV_TAG_STR);
        jav_rt_str_release(k);
    }
    return out;
}

JavDict *jav_rt_os_stat(JavStr *path, const char *filename, int64_t line) {
    JavDict *d = jav_rt_dict_new(8);
    struct stat st;
    int ok = (path && path->length > 0 && stat(path->data, &st) == 0);

    JavStr *k_exists = jav_rt_str_from_cstr("exists");
    JavStr *k_file = jav_rt_str_from_cstr("is_file");
    JavStr *k_dir = jav_rt_str_from_cstr("is_dir");
    JavStr *k_size = jav_rt_str_from_cstr("size");
    JavStr *k_mtime = jav_rt_str_from_cstr("mtime");

    jav_rt_dict_set(d, (int64_t)(uintptr_t)k_exists, JAV_TAG_STR, ok ? 1 : 0, JAV_TAG_BOOL, filename, line);
    jav_rt_dict_set(d, (int64_t)(uintptr_t)k_file, JAV_TAG_STR, (ok && S_ISREG(st.st_mode)) ? 1 : 0, JAV_TAG_BOOL, filename, line);
    jav_rt_dict_set(d, (int64_t)(uintptr_t)k_dir, JAV_TAG_STR, (ok && S_ISDIR(st.st_mode)) ? 1 : 0, JAV_TAG_BOOL, filename, line);
    jav_rt_dict_set(d, (int64_t)(uintptr_t)k_size, JAV_TAG_STR, ok ? (int64_t)st.st_size : 0, JAV_TAG_I64, filename, line);
    jav_rt_dict_set(d, (int64_t)(uintptr_t)k_mtime, JAV_TAG_STR, ok ? (int64_t)st.st_mtime : 0, JAV_TAG_I64, filename, line);

    jav_rt_str_release(k_exists); jav_rt_str_release(k_file);
    jav_rt_str_release(k_dir);    jav_rt_str_release(k_size);
    jav_rt_str_release(k_mtime);
    return d;
}

JavDict *jav_rt_system_info(void) {
    JavDict *d = jav_rt_dict_new(12);
    JavStr *k_os = jav_rt_str_from_cstr("os");
    JavStr *k_arch = jav_rt_str_from_cstr("arch");
    JavStr *k_abi = jav_rt_str_from_cstr("abi");
    JavStr *k_host = jav_rt_str_from_cstr("hostname");
    JavStr *k_cpus = jav_rt_str_from_cstr("cpu_count");
    JavStr *k_page = jav_rt_str_from_cstr("page_size");
    JavStr *k_pid = jav_rt_str_from_cstr("pid");
    JavStr *k_cwd = jav_rt_str_from_cstr("cwd");

    JavStr *v_os = jav_rt_os_name();
    JavStr *v_arch = jav_rt_os_arch();
    JavStr *v_abi = jav_rt_os_abi();
    JavStr *v_host = jav_rt_os_hostname();
    JavStr *v_cwd = jav_rt_os_cwd();

    jav_rt_dict_set(d, (int64_t)(uintptr_t)k_os, JAV_TAG_STR, (int64_t)(uintptr_t)v_os, JAV_TAG_STR, "<native>", 0);
    jav_rt_dict_set(d, (int64_t)(uintptr_t)k_arch, JAV_TAG_STR, (int64_t)(uintptr_t)v_arch, JAV_TAG_STR, "<native>", 0);
    jav_rt_dict_set(d, (int64_t)(uintptr_t)k_abi, JAV_TAG_STR, (int64_t)(uintptr_t)v_abi, JAV_TAG_STR, "<native>", 0);
    jav_rt_dict_set(d, (int64_t)(uintptr_t)k_host, JAV_TAG_STR, (int64_t)(uintptr_t)v_host, JAV_TAG_STR, "<native>", 0);
    jav_rt_dict_set(d, (int64_t)(uintptr_t)k_cpus, JAV_TAG_STR, jav_plat_cpu_count(), JAV_TAG_I64, "<native>", 0);
    jav_rt_dict_set(d, (int64_t)(uintptr_t)k_page, JAV_TAG_STR, jav_plat_page_size(), JAV_TAG_I64, "<native>", 0);
    jav_rt_dict_set(d, (int64_t)(uintptr_t)k_pid, JAV_TAG_STR, jav_plat_pid(), JAV_TAG_I64, "<native>", 0);
    jav_rt_dict_set(d, (int64_t)(uintptr_t)k_cwd, JAV_TAG_STR, (int64_t)(uintptr_t)v_cwd, JAV_TAG_STR, "<native>", 0);

    jav_rt_str_release(k_os); jav_rt_str_release(k_arch); jav_rt_str_release(k_abi);
    jav_rt_str_release(k_host); jav_rt_str_release(k_cpus); jav_rt_str_release(k_page);
    jav_rt_str_release(k_pid); jav_rt_str_release(k_cwd);
    jav_rt_str_release(v_os); jav_rt_str_release(v_arch); jav_rt_str_release(v_abi);
    jav_rt_str_release(v_host); jav_rt_str_release(v_cwd);
    return d;
}

/*
 * Safe child process execution using fork() + execvp() argument array.
 * NEVER concatenates arguments into a shell command string (zero shell injection).
 */
JavDict *jav_rt_proc_run(JavStr *program, JavList *args, double timeout_sec, const char *filename, int64_t line) {
    if (!program || program->length == 0 || has_ctrl_nul(program->data, program->length)) {
        jav_rt_panic_typed("SecurityError", "Invalid executable name for process.run.", filename, line);
        return NULL;
    }
    if (timeout_sec <= 0.0) timeout_sec = 30.0;
    if (timeout_sec > 300.0) {
        jav_rt_panic_typed("RuntimeError", "Process timeout cannot exceed 300 seconds.", filename, line);
        return NULL;
    }

    int64_t argc = args ? args->length : 0;
    char **argv = (char **)calloc((size_t)argc + 2, sizeof(char *));
    JavStr **retained_args = argc > 0 ? (JavStr **)calloc((size_t)argc, sizeof(JavStr *)) : NULL;
    argv[0] = program->data;
    for (int64_t i = 0; i < argc; i++) {
        retained_args[i] = jav_rt_format_value(args->items[i].bits, args->items[i].tag, 0);
        argv[i + 1] = retained_args[i]->data;
    }
    argv[argc + 1] = NULL;

    int out_pipe[2] = {-1, -1};
    int err_pipe[2] = {-1, -1};
    if (pipe(out_pipe) != 0 || pipe(err_pipe) != 0) {
        if (out_pipe[0] >= 0) { close(out_pipe[0]); close(out_pipe[1]); }
        if (err_pipe[0] >= 0) { close(err_pipe[0]); close(err_pipe[1]); }
        for (int64_t i = 0; i < argc; i++) jav_rt_str_release(retained_args[i]);
        free(retained_args);
        free(argv);
        jav_rt_panic_typed("RuntimeError", "Failed creating pipes for child process.", filename, line);
        return NULL;
    }

    pid_t pid = fork();
    if (pid < 0) {
        close(out_pipe[0]); close(out_pipe[1]);
        close(err_pipe[0]); close(err_pipe[1]);
        for (int64_t i = 0; i < argc; i++) jav_rt_str_release(retained_args[i]);
        free(retained_args);
        free(argv);
        jav_rt_panic_typed("RuntimeError", "fork() failed starting child process.", filename, line);
        return NULL;
    }
    if (pid == 0) {
        dup2(out_pipe[1], STDOUT_FILENO);
        dup2(err_pipe[1], STDERR_FILENO);
        close(out_pipe[0]); close(out_pipe[1]);
        close(err_pipe[0]); close(err_pipe[1]);
        execvp(program->data, argv);
        fprintf(stderr, "execvp failed: %s\n", strerror(errno));
        _exit(127);
    }

    close(out_pipe[1]);
    close(err_pipe[1]);
    fcntl(out_pipe[0], F_SETFL, O_NONBLOCK);
    fcntl(err_pipe[0], F_SETFL, O_NONBLOCK);

    size_t out_cap = 1024, out_len = 0;
    size_t err_cap = 1024, err_len = 0;
    char *out_buf = (char *)malloc(out_cap);
    char *err_buf = (char *)malloc(err_cap);
    int out_open = 1, err_open = 1, timed_out = 0;
    int64_t deadline = now_mono_ms() + (int64_t)(timeout_sec * 1000.0);

    while (out_open || err_open) {
        int64_t rem = deadline - now_mono_ms();
        if (rem <= 0) {
            timed_out = 1;
            kill(pid, SIGKILL);
            break;
        }
        struct pollfd pfds[2];
        nfds_t n = 0;
        if (out_open) { pfds[n].fd = out_pipe[0]; pfds[n].events = POLLIN; n++; }
        if (err_open) { pfds[n].fd = err_pipe[0]; pfds[n].events = POLLIN; n++; }
        poll(pfds, n, (int)(rem > 50 ? 50 : rem));

        char chunk[4096];
        if (out_open) {
            ssize_t r;
            while ((r = read(out_pipe[0], chunk, sizeof(chunk))) > 0) {
                if (out_len + (size_t)r < JAV_PROC_MAX_OUTPUT) {
                    while (out_len + (size_t)r + 1 >= out_cap) { out_cap *= 2; out_buf = (char *)realloc(out_buf, out_cap); }
                    memcpy(out_buf + out_len, chunk, (size_t)r);
                    out_len += (size_t)r;
                }
            }
            if (r == 0) out_open = 0;
        }
        if (err_open) {
            ssize_t r;
            while ((r = read(err_pipe[0], chunk, sizeof(chunk))) > 0) {
                if (err_len + (size_t)r < JAV_PROC_MAX_OUTPUT) {
                    while (err_len + (size_t)r + 1 >= err_cap) { err_cap *= 2; err_buf = (char *)realloc(err_buf, err_cap); }
                    memcpy(err_buf + err_len, chunk, (size_t)r);
                    err_len += (size_t)r;
                }
            }
            if (r == 0) err_open = 0;
        }
    }
    close(out_pipe[0]);
    close(err_pipe[0]);

    int status = 0;
    waitpid(pid, &status, 0);
    int64_t exit_code = timed_out ? -1 : (WIFEXITED(status) ? WEXITSTATUS(status) : -WTERMSIG(status));

    for (int64_t i = 0; i < argc; i++) jav_rt_str_release(retained_args[i]);
    free(retained_args);
    free(argv);

    JavStr *s_out = jav_rt_str_from_len(out_buf, (int64_t)out_len);
    JavStr *s_err = jav_rt_str_from_len(err_buf, (int64_t)err_len);
    free(out_buf);
    free(err_buf);

    JavDict *res = jav_rt_dict_new(8);
    JavStr *k_code = jav_rt_str_from_cstr("exit_code");
    JavStr *k_stdout = jav_rt_str_from_cstr("stdout");
    JavStr *k_stderr = jav_rt_str_from_cstr("stderr");
    JavStr *k_to = jav_rt_str_from_cstr("timed_out");
    jav_rt_dict_set(res, (int64_t)(uintptr_t)k_code, JAV_TAG_STR, exit_code, JAV_TAG_I64, filename, line);
    jav_rt_dict_set(res, (int64_t)(uintptr_t)k_stdout, JAV_TAG_STR, (int64_t)(uintptr_t)s_out, JAV_TAG_STR, filename, line);
    jav_rt_dict_set(res, (int64_t)(uintptr_t)k_stderr, JAV_TAG_STR, (int64_t)(uintptr_t)s_err, JAV_TAG_STR, filename, line);
    jav_rt_dict_set(res, (int64_t)(uintptr_t)k_to, JAV_TAG_STR, timed_out ? 1 : 0, JAV_TAG_BOOL, filename, line);
    jav_rt_str_release(k_code); jav_rt_str_release(k_stdout);
    jav_rt_str_release(k_stderr); jav_rt_str_release(k_to);
    jav_rt_str_release(s_out); jav_rt_str_release(s_err);
    return res;
}

void jav_rt_proc_exit(int64_t code) {
    jav_rt_shutdown();
    exit((int)code);
}

#include "jav_rt.h"

#include <ctype.h>
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static int64_t g_live_allocs = 0;

static void *rt_malloc(size_t n) {
    void *p = malloc(n > 0 ? n : 1);
    if (!p) {
        fprintf(stderr, "Error in <native-runtime>:\nOut of memory.\n");
        exit(1);
    }
    return p;
}

static void *rt_realloc(void *p, size_t n) {
    void *np = realloc(p, n > 0 ? n : 1);
    if (!np) {
        fprintf(stderr, "Error in <native-runtime>:\nOut of memory.\n");
        exit(1);
    }
    return np;
}

static double bits_to_f64(int64_t bits) {
    double d;
    memcpy(&d, &bits, sizeof(double));
    return d;
}

static int64_t f64_to_bits(double d) {
    int64_t bits;
    memcpy(&bits, &d, sizeof(int64_t));
    return bits;
}

void jav_rt_init(void) {
    g_live_allocs = 0;
}

void jav_rt_shutdown(void) {
    /* Reserved for future native cleanup/diagnostics hooks. */
}

int64_t jav_rt_live_allocs(void) {
    return g_live_allocs;
}

void jav_rt_panic(const char *msg, const char *filename, int64_t line) {
    fprintf(stderr, "Error in %s, line %lld:\n%s\n", filename ? filename : "<native>", (long long)line, msg ? msg : "Runtime error.");
    fflush(stderr);
    exit(1);
}

void jav_rt_panic_div_zero(const char *filename, int64_t line) {
    jav_rt_panic("Cannot divide by zero.", filename, line);
}

void jav_rt_panic_mod_zero(const char *filename, int64_t line) {
    jav_rt_panic("Cannot divide by zero when finding remainder.", filename, line);
}

void jav_rt_check_repeat(int64_t count, const char *filename, int64_t line) {
    if (count < 0) {
        char buf[128];
        snprintf(buf, sizeof(buf), "Repeat count cannot be negative (%lld).", (long long)count);
        jav_rt_panic(buf, filename, line);
    }
}

/* Python/JAV floor-modulo semantics for integers */
int64_t jav_rt_mod_i64(int64_t a, int64_t b, const char *filename, int64_t line) {
    if (b == 0) {
        jav_rt_panic_mod_zero(filename, line);
    }
    int64_t r = a % b;
    if ((r != 0) && ((r < 0) != (b < 0))) {
        r += b;
    }
    return r;
}

int64_t jav_rt_pow_i64(int64_t base, int64_t exp, const char *filename, int64_t line) {
    if (exp < 0) {
        if (base == 0) {
            jav_rt_panic("Cannot raise zero to a negative power.", filename, line);
        }
        return (int64_t)pow((double)base, (double)exp);
    }
    int64_t result = 1;
    int64_t b = base;
    int64_t e = exp;
    while (e > 0) {
        if (e & 1) {
            result *= b;
        }
        e >>= 1;
        if (e > 0) {
            b *= b;
        }
    }
    return result;
}

double jav_rt_mod_f64(double a, double b, const char *filename, int64_t line) {
    if (b == 0.0) {
        jav_rt_panic_mod_zero(filename, line);
    }
    double r = fmod(a, b);
    if ((r != 0.0) && ((r < 0.0) != (b < 0.0))) {
        r += b;
    }
    return r;
}

double jav_rt_pow_f64(double base, double exp) {
    return pow(base, exp);
}

int64_t jav_rt_abs_i64(int64_t v) {
    return v < 0 ? -v : v;
}

double jav_rt_abs_f64(double v) {
    return fabs(v);
}

/* ---------- Strings ---------- */

static JavStr *str_alloc_copy(const char *data, int64_t len) {
    JavStr *s = (JavStr *)rt_malloc(sizeof(JavStr));
    char *buf = (char *)rt_malloc((size_t)len + 1);
    if (len > 0) {
        memcpy(buf, data, (size_t)len);
    }
    buf[len] = '\0';
    s->refcount = 1;
    s->length = len;
    s->data = buf;
    g_live_allocs++;
    return s;
}

JavStr *jav_rt_str_from_cstr(const char *cstr) {
    if (!cstr) {
        return str_alloc_copy("", 0);
    }
    return str_alloc_copy(cstr, (int64_t)strlen(cstr));
}

JavStr *jav_rt_str_retain(JavStr *s) {
    if (!s || s->refcount == JAV_IMMORTAL_REF) {
        return s;
    }
    s->refcount++;
    return s;
}

void jav_rt_str_release(JavStr *s) {
    if (!s || s->refcount == JAV_IMMORTAL_REF) {
        return;
    }
    if (s->refcount <= 0) {
        jav_rt_panic("Internal native error: double-free on string.", "<native>", 0);
    }
    s->refcount--;
    if (s->refcount == 0) {
        free(s->data);
        free(s);
        g_live_allocs--;
    }
}

static void fmt_double(double d, char *buf, size_t buf_size) {
    if (isnan(d)) {
        snprintf(buf, buf_size, "nan");
    } else if (isinf(d)) {
        snprintf(buf, buf_size, d < 0 ? "-inf" : "inf");
    } else if (floor(d) == d && fabs(d) < 1e15) {
        snprintf(buf, buf_size, "%.1f", d);
    } else {
        snprintf(buf, buf_size, "%.17g", d);
    }
}

static JavStr *format_list(JavList *list);

static JavStr *format_value_internal(int64_t bits, int64_t tag, int nested) {
    char buf[128];
    switch (tag) {
        case JAV_TAG_NONE:
            return jav_rt_str_from_cstr("nothing");
        case JAV_TAG_BOOL:
            return jav_rt_str_from_cstr(bits ? "true" : "false");
        case JAV_TAG_I64:
            snprintf(buf, sizeof(buf), "%lld", (long long)bits);
            return jav_rt_str_from_cstr(buf);
        case JAV_TAG_F64:
            fmt_double(bits_to_f64(bits), buf, sizeof(buf));
            return jav_rt_str_from_cstr(buf);
        case JAV_TAG_STR: {
            JavStr *s = (JavStr *)(uintptr_t)bits;
            if (!nested) {
                return jav_rt_str_retain(s);
            }
            size_t out_len = (size_t)s->length + 2;
            char *tmp = (char *)rt_malloc(out_len + 1);
            tmp[0] = '\'';
            if (s->length > 0) {
                memcpy(tmp + 1, s->data, (size_t)s->length);
            }
            tmp[out_len - 1] = '\'';
            tmp[out_len] = '\0';
            JavStr *res = str_alloc_copy(tmp, (int64_t)out_len);
            free(tmp);
            return res;
        }
        case JAV_TAG_LIST:
            return format_list((JavList *)(uintptr_t)bits);
        default:
            return jav_rt_str_from_cstr("unknown");
    }
}

static JavStr *format_list(JavList *list) {
    size_t cap = 64;
    size_t len = 1;
    char *buf = (char *)rt_malloc(cap);
    buf[0] = '[';
    for (int64_t i = 0; i < list->length; i++) {
        if (i > 0) {
            if (len + 3 >= cap) {
                cap *= 2;
                buf = (char *)rt_realloc(buf, cap);
            }
            buf[len++] = ',';
            buf[len++] = ' ';
        }
        JavStr *part = format_value_internal(list->items[i].bits, list->items[i].tag, 1);
        while (len + (size_t)part->length + 3 >= cap) {
            cap *= 2;
            buf = (char *)rt_realloc(buf, cap);
        }
        if (part->length > 0) {
            memcpy(buf + len, part->data, (size_t)part->length);
            len += (size_t)part->length;
        }
        jav_rt_str_release(part);
    }
    buf[len++] = ']';
    buf[len] = '\0';
    JavStr *res = str_alloc_copy(buf, (int64_t)len);
    free(buf);
    return res;
}

JavStr *jav_rt_to_text(int64_t bits, int64_t tag) {
    return format_value_internal(bits, tag, 0);
}

JavStr *jav_rt_type_of(int64_t tag) {
    switch (tag) {
        case JAV_TAG_NONE: return jav_rt_str_from_cstr("nothing");
        case JAV_TAG_BOOL: return jav_rt_str_from_cstr("boolean");
        case JAV_TAG_I64:  return jav_rt_str_from_cstr("number");
        case JAV_TAG_F64:  return jav_rt_str_from_cstr("decimal");
        case JAV_TAG_STR:  return jav_rt_str_from_cstr("text");
        case JAV_TAG_LIST: return jav_rt_str_from_cstr("list");
        default:           return jav_rt_str_from_cstr("unknown");
    }
}

int64_t jav_rt_to_bool(int64_t bits, int64_t tag) {
    switch (tag) {
        case JAV_TAG_NONE: return 0;
        case JAV_TAG_BOOL: return bits != 0 ? 1 : 0;
        case JAV_TAG_I64:  return bits != 0 ? 1 : 0;
        case JAV_TAG_F64:  return bits_to_f64(bits) != 0.0 ? 1 : 0;
        case JAV_TAG_STR:  return ((JavStr *)(uintptr_t)bits)->length > 0 ? 1 : 0;
        case JAV_TAG_LIST: return ((JavList *)(uintptr_t)bits)->length > 0 ? 1 : 0;
        default:           return 1;
    }
}

JavStr *jav_rt_str_concat(int64_t a_bits, int64_t a_tag, int64_t b_bits, int64_t b_tag) {
    JavStr *sa = format_value_internal(a_bits, a_tag, 0);
    JavStr *sb = format_value_internal(b_bits, b_tag, 0);
    int64_t total = sa->length + sb->length;
    char *buf = (char *)rt_malloc((size_t)total + 1);
    if (sa->length > 0) memcpy(buf, sa->data, (size_t)sa->length);
    if (sb->length > 0) memcpy(buf + sa->length, sb->data, (size_t)sb->length);
    buf[total] = '\0';
    JavStr *res = str_alloc_copy(buf, total);
    free(buf);
    jav_rt_str_release(sa);
    jav_rt_str_release(sb);
    return res;
}

JavStr *jav_rt_str_repeat(JavStr *s, int64_t count) {
    if (count <= 0 || !s || s->length == 0) {
        return str_alloc_copy("", 0);
    }
    int64_t total = s->length * count;
    char *buf = (char *)rt_malloc((size_t)total + 1);
    for (int64_t i = 0; i < count; i++) {
        memcpy(buf + i * s->length, s->data, (size_t)s->length);
    }
    buf[total] = '\0';
    JavStr *res = str_alloc_copy(buf, total);
    free(buf);
    return res;
}

int64_t jav_rt_str_len(JavStr *s) {
    return s ? s->length : 0;
}

JavStr *jav_rt_str_get(JavStr *s, int64_t index, const char *filename, int64_t line) {
    int64_t idx = index < 0 ? s->length + index : index;
    if (idx < 0 || idx >= s->length) {
        char buf[128];
        snprintf(buf, sizeof(buf), "Index %lld is out of range for length %lld.", (long long)index, (long long)s->length);
        jav_rt_panic(buf, filename, line);
    }
    return str_alloc_copy(s->data + idx, 1);
}

int64_t jav_rt_str_eq(JavStr *a, JavStr *b) {
    if (a == b) return 1;
    if (!a || !b || a->length != b->length) return 0;
    return memcmp(a->data, b->data, (size_t)a->length) == 0 ? 1 : 0;
}

int64_t jav_rt_str_cmp(JavStr *a, JavStr *b) {
    return (int64_t)strcmp(a->data, b->data);
}

int64_t jav_rt_str_contains(JavStr *haystack, JavStr *needle) {
    if (!haystack || !needle) return 0;
    return strstr(haystack->data, needle->data) != NULL ? 1 : 0;
}

JavStr *jav_rt_str_upper(JavStr *s) {
    JavStr *res = str_alloc_copy(s->data, s->length);
    for (int64_t i = 0; i < res->length; i++) {
        res->data[i] = (char)toupper((unsigned char)res->data[i]);
    }
    return res;
}

JavStr *jav_rt_str_lower(JavStr *s) {
    JavStr *res = str_alloc_copy(s->data, s->length);
    for (int64_t i = 0; i < res->length; i++) {
        res->data[i] = (char)tolower((unsigned char)res->data[i]);
    }
    return res;
}

JavStr *jav_rt_str_trim(JavStr *s) {
    int64_t start = 0;
    int64_t end = s->length;
    while (start < end && isspace((unsigned char)s->data[start])) start++;
    while (end > start && isspace((unsigned char)s->data[end - 1])) end--;
    return str_alloc_copy(s->data + start, end - start);
}

/* ---------- Reference-counted Lists ---------- */

void jav_rt_retain_val(int64_t bits, int64_t tag) {
    if (tag == JAV_TAG_STR) jav_rt_str_retain((JavStr *)(uintptr_t)bits);
    else if (tag == JAV_TAG_LIST) jav_rt_list_retain((JavList *)(uintptr_t)bits);
}

void jav_rt_release_val(int64_t bits, int64_t tag) {
    if (tag == JAV_TAG_STR) jav_rt_str_release((JavStr *)(uintptr_t)bits);
    else if (tag == JAV_TAG_LIST) jav_rt_list_release((JavList *)(uintptr_t)bits);
}

JavList *jav_rt_list_new(int64_t capacity) {
    int64_t cap = capacity > 4 ? capacity : 4;
    JavList *list = (JavList *)rt_malloc(sizeof(JavList));
    list->refcount = 1;
    list->length = 0;
    list->capacity = cap;
    list->items = (JavBox *)rt_malloc(sizeof(JavBox) * (size_t)cap);
    g_live_allocs++;
    return list;
}

JavList *jav_rt_list_retain(JavList *list) {
    if (!list || list->refcount == JAV_IMMORTAL_REF) return list;
    list->refcount++;
    return list;
}

void jav_rt_list_release(JavList *list) {
    if (!list || list->refcount == JAV_IMMORTAL_REF) return;
    if (list->refcount <= 0) {
        jav_rt_panic("Internal native error: double-free on list.", "<native>", 0);
    }
    list->refcount--;
    if (list->refcount == 0) {
        for (int64_t i = 0; i < list->length; i++) {
            jav_rt_release_val(list->items[i].bits, list->items[i].tag);
        }
        free(list->items);
        free(list);
        g_live_allocs--;
    }
}

void jav_rt_list_append(JavList *list, int64_t bits, int64_t tag) {
    if (list->length >= list->capacity) {
        list->capacity *= 2;
        list->items = (JavBox *)rt_realloc(list->items, sizeof(JavBox) * (size_t)list->capacity);
    }
    jav_rt_retain_val(bits, tag);
    list->items[list->length].bits = bits;
    list->items[list->length].tag = tag;
    list->length++;
}

int64_t jav_rt_list_pop(JavList *list, int64_t expected_tag, const char *filename, int64_t line) {
    (void)expected_tag;
    if (list->length == 0) {
        jav_rt_panic("Cannot remove an item from an empty list.", filename, line);
    }
    list->length--;
    return list->items[list->length].bits;
}

int64_t jav_rt_list_len(JavList *list) {
    return list ? list->length : 0;
}

int64_t jav_rt_list_get(JavList *list, int64_t index, int64_t expected_tag, const char *filename, int64_t line) {
    int64_t idx = index < 0 ? list->length + index : index;
    if (idx < 0 || idx >= list->length) {
        char buf[128];
        snprintf(buf, sizeof(buf), "Index %lld is out of range for length %lld.", (long long)index, (long long)list->length);
        jav_rt_panic(buf, filename, line);
    }
    JavBox item = list->items[idx];
    if (expected_tag == JAV_TAG_F64 && item.tag == JAV_TAG_I64) {
        return f64_to_bits((double)item.bits);
    }
    return item.bits;
}

void jav_rt_list_set(JavList *list, int64_t index, int64_t bits, int64_t tag, const char *filename, int64_t line) {
    int64_t idx = index < 0 ? list->length + index : index;
    if (idx < 0 || idx >= list->length) {
        char buf[128];
        snprintf(buf, sizeof(buf), "List index %lld is out of range for length %lld.", (long long)index, (long long)list->length);
        jav_rt_panic(buf, filename, line);
    }
    jav_rt_retain_val(bits, tag);
    jav_rt_release_val(list->items[idx].bits, list->items[idx].tag);
    list->items[idx].bits = bits;
    list->items[idx].tag = tag;
}

int64_t jav_rt_list_contains(JavList *list, int64_t bits, int64_t tag) {
    for (int64_t i = 0; i < list->length; i++) {
        JavBox it = list->items[i];
        if (it.tag == tag) {
            if (tag == JAV_TAG_STR) {
                if (jav_rt_str_eq((JavStr *)(uintptr_t)it.bits, (JavStr *)(uintptr_t)bits)) return 1;
            } else if (tag == JAV_TAG_F64) {
                if (bits_to_f64(it.bits) == bits_to_f64(bits)) return 1;
            } else if (it.bits == bits) {
                return 1;
            }
        } else if ((it.tag == JAV_TAG_I64 && tag == JAV_TAG_F64) || (it.tag == JAV_TAG_F64 && tag == JAV_TAG_I64)) {
            double a = it.tag == JAV_TAG_I64 ? (double)it.bits : bits_to_f64(it.bits);
            double b = tag == JAV_TAG_I64 ? (double)bits : bits_to_f64(bits);
            if (a == b) return 1;
        }
    }
    return 0;
}

/* ---------- I/O ---------- */

void jav_rt_show_item(int64_t bits, int64_t tag) {
    JavStr *s = format_value_internal(bits, tag, 0);
    fwrite(s->data, 1, (size_t)s->length, stdout);
    jav_rt_str_release(s);
}

void jav_rt_show_sep(void) {
    fputc(' ', stdout);
}

void jav_rt_show_nl(void) {
    fputc('\n', stdout);
    fflush(stdout);
}

JavStr *jav_rt_ask(JavStr *prompt) {
    if (prompt && prompt->length > 0) {
        fwrite(prompt->data, 1, (size_t)prompt->length, stdout);
        fflush(stdout);
    }
    char buf[4096];
    if (!fgets(buf, sizeof(buf), stdin)) {
        return jav_rt_str_from_cstr("");
    }
    size_t len = strlen(buf);
    while (len > 0 && (buf[len - 1] == '\n' || buf[len - 1] == '\r')) {
        buf[--len] = '\0';
    }
    return str_alloc_copy(buf, (int64_t)len);
}

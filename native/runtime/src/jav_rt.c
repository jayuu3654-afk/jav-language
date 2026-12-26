#include "jav_rt.h"

#include <ctype.h>
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

/* ---------- Runtime Allocation Tracking ---------- */

static int64_t g_live_allocs = 0;
static int64_t g_live_str = 0;
static int64_t g_live_list = 0;
static int64_t g_live_dict = 0;
static int64_t g_total_allocs = 0;
static int64_t g_total_frees = 0;
static int64_t g_peak_allocs = 0;

static void record_alloc(int64_t tag) {
    g_live_allocs++;
    g_total_allocs++;
    if (tag == JAV_TAG_STR) g_live_str++;
    else if (tag == JAV_TAG_LIST) g_live_list++;
    else if (tag == JAV_TAG_DICT) g_live_dict++;
    if (g_live_allocs > g_peak_allocs) g_peak_allocs = g_live_allocs;
}

static void record_free(int64_t tag) {
    g_live_allocs--;
    g_total_frees++;
    if (tag == JAV_TAG_STR) g_live_str--;
    else if (tag == JAV_TAG_LIST) g_live_list--;
    else if (tag == JAV_TAG_DICT) g_live_dict--;
}

static void *rt_malloc(size_t n) {
    void *p = malloc(n > 0 ? n : 1);
    if (!p) {
        fprintf(stderr, "Error in <native-runtime>:\nOut of memory.\n");
        exit(1);
    }
    return p;
}

static void *rt_calloc(size_t count, size_t size) {
    void *p = calloc(count > 0 ? count : 1, size > 0 ? size : 1);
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

int64_t jav_rt_abi_version(void) {
    return JAV_RT_ABI_VERSION;
}

void jav_rt_init(void) {
    g_live_allocs = 0;
    g_live_str = 0;
    g_live_list = 0;
    g_live_dict = 0;
    g_total_allocs = 0;
    g_total_frees = 0;
    g_peak_allocs = 0;
}

void jav_rt_print_stats(void) {
    fprintf(stderr,
        "JAV Native Runtime Stats (ABI v%d):\n"
        "  Total allocations: %lld\n"
        "  Total frees:       %lld\n"
        "  Peak live objects: %lld\n"
        "  Live objects:      %lld (str=%lld, list=%lld, dict=%lld)\n",
        JAV_RT_ABI_VERSION,
        (long long)g_total_allocs,
        (long long)g_total_frees,
        (long long)g_peak_allocs,
        (long long)g_live_allocs,
        (long long)g_live_str,
        (long long)g_live_list,
        (long long)g_live_dict);
}

void jav_rt_shutdown(void) {
    const char *stats_env = getenv("JAV_RT_REPORT_STATS");
    const char *leaks_env = getenv("JAV_RT_REPORT_LEAKS");
    if (stats_env && stats_env[0] == '1') {
        jav_rt_print_stats();
    } else if (leaks_env && leaks_env[0] == '1') {
        fprintf(stderr, "JAV Native Leak Check: live=%lld (str=%lld, list=%lld, dict=%lld)\n",
                (long long)g_live_allocs, (long long)g_live_str,
                (long long)g_live_list, (long long)g_live_dict);
    }
}

int64_t jav_rt_live_allocs(void) { return g_live_allocs; }
int64_t jav_rt_total_allocs(void) { return g_total_allocs; }
int64_t jav_rt_total_frees(void) { return g_total_frees; }
int64_t jav_rt_peak_allocs(void) { return g_peak_allocs; }

/* ---------- Errors ---------- */

void jav_rt_panic(const char *msg, const char *filename, int64_t line) {
    fprintf(stderr, "Error in %s, line %lld:\n%s\n",
            filename ? filename : "<native>",
            (long long)line,
            msg ? msg : "Runtime error.");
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

/* ---------- Math ---------- */

int64_t jav_rt_mod_i64(int64_t a, int64_t b, const char *filename, int64_t line) {
    if (b == 0) jav_rt_panic_mod_zero(filename, line);
    int64_t r = a % b;
    if ((r != 0) && ((r < 0) != (b < 0))) r += b;
    return r;
}

int64_t jav_rt_pow_i64(int64_t base, int64_t exp, const char *filename, int64_t line) {
    if (exp < 0) {
        if (base == 0) jav_rt_panic("Cannot raise zero to a negative power.", filename, line);
        return (int64_t)pow((double)base, (double)exp);
    }
    int64_t result = 1, b = base, e = exp;
    while (e > 0) {
        if (e & 1) result *= b;
        e >>= 1;
        if (e > 0) b *= b;
    }
    return result;
}

double jav_rt_mod_f64(double a, double b, const char *filename, int64_t line) {
    if (b == 0.0) jav_rt_panic_mod_zero(filename, line);
    double r = fmod(a, b);
    if ((r != 0.0) && ((r < 0.0) != (b < 0.0))) r += b;
    return r;
}

double jav_rt_pow_f64(double base, double exp) { return pow(base, exp); }
int64_t jav_rt_abs_i64(int64_t v) { return v < 0 ? -v : v; }
double jav_rt_abs_f64(double v) { return fabs(v); }

/* ---------- Reference Counting Dispatch ---------- */

void jav_rt_retain_val(int64_t bits, int64_t tag) {
    if (bits == 0) return;
    if (tag == JAV_TAG_STR) jav_rt_str_retain((JavStr *)(uintptr_t)bits);
    else if (tag == JAV_TAG_LIST) jav_rt_list_retain((JavList *)(uintptr_t)bits);
    else if (tag == JAV_TAG_DICT) jav_rt_dict_retain((JavDict *)(uintptr_t)bits);
}

void jav_rt_release_val(int64_t bits, int64_t tag) {
    if (bits == 0) return;
    if (tag == JAV_TAG_STR) jav_rt_str_release((JavStr *)(uintptr_t)bits);
    else if (tag == JAV_TAG_LIST) jav_rt_list_release((JavList *)(uintptr_t)bits);
    else if (tag == JAV_TAG_DICT) jav_rt_dict_release((JavDict *)(uintptr_t)bits);
}

/* ---------- Strings ---------- */

static JavStr *str_alloc_copy(const char *data, int64_t len) {
    JavStr *s = (JavStr *)rt_malloc(sizeof(JavStr));
    char *buf = (char *)rt_malloc((size_t)len + 1);
    if (len > 0) memcpy(buf, data, (size_t)len);
    buf[len] = '\0';
    s->refcount = 1;
    s->length = len;
    s->data = buf;
    record_alloc(JAV_TAG_STR);
    return s;
}

JavStr *jav_rt_str_from_cstr(const char *cstr) {
    if (!cstr) return str_alloc_copy("", 0);
    return str_alloc_copy(cstr, (int64_t)strlen(cstr));
}

JavStr *jav_rt_str_retain(JavStr *s) {
    if (!s || s->refcount == JAV_IMMORTAL_REF) return s;
    if (s->refcount <= 0) jav_rt_panic("Use-after-free detected on string retain.", "<native>", 0);
    s->refcount++;
    return s;
}

void jav_rt_str_release(JavStr *s) {
    if (!s || s->refcount == JAV_IMMORTAL_REF) return;
    if (s->refcount <= 0) jav_rt_panic("Double-free detected on string release.", "<native>", 0);
    s->refcount--;
    if (s->refcount == 0) {
        free(s->data);
        free(s);
        record_free(JAV_TAG_STR);
    }
}

static void fmt_double(double d, char *buf, size_t buf_size) {
    if (isnan(d)) snprintf(buf, buf_size, "nan");
    else if (isinf(d)) snprintf(buf, buf_size, d < 0 ? "-inf" : "inf");
    else if (floor(d) == d && fabs(d) < 1e15) snprintf(buf, buf_size, "%.1f", d);
    else snprintf(buf, buf_size, "%.17g", d);
}

static JavStr *format_list(JavList *list);
static JavStr *format_dict(JavDict *dict);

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
            if (!s) return jav_rt_str_from_cstr("");
            if (!nested) return jav_rt_str_retain(s);
            size_t out_len = (size_t)s->length + 2;
            char *tmp = (char *)rt_malloc(out_len + 1);
            tmp[0] = '\'';
            if (s->length > 0) memcpy(tmp + 1, s->data, (size_t)s->length);
            tmp[out_len - 1] = '\'';
            tmp[out_len] = '\0';
            JavStr *res = str_alloc_copy(tmp, (int64_t)out_len);
            free(tmp);
            return res;
        }
        case JAV_TAG_LIST:
            return format_list((JavList *)(uintptr_t)bits);
        case JAV_TAG_DICT:
            return format_dict((JavDict *)(uintptr_t)bits);
        default:
            return jav_rt_str_from_cstr("unknown");
    }
}

static void sb_append(char **buf, size_t *len, size_t *cap, const char *data, size_t n) {
    while (*len + n + 4 >= *cap) {
        *cap *= 2;
        *buf = (char *)rt_realloc(*buf, *cap);
    }
    if (n > 0) {
        memcpy(*buf + *len, data, n);
        *len += n;
    }
}

static JavStr *format_list(JavList *list) {
    size_t cap = 64, len = 0;
    char *buf = (char *)rt_malloc(cap);
    sb_append(&buf, &len, &cap, "[", 1);
    for (int64_t i = 0; i < list->length; i++) {
        if (i > 0) sb_append(&buf, &len, &cap, ", ", 2);
        JavStr *part = format_value_internal(list->items[i].bits, list->items[i].tag, 1);
        sb_append(&buf, &len, &cap, part->data, (size_t)part->length);
        jav_rt_str_release(part);
    }
    sb_append(&buf, &len, &cap, "]", 1);
    buf[len] = '\0';
    JavStr *res = str_alloc_copy(buf, (int64_t)len);
    free(buf);
    return res;
}

static JavStr *format_dict(JavDict *dict) {
    size_t cap = 64, len = 0;
    char *buf = (char *)rt_malloc(cap);
    sb_append(&buf, &len, &cap, "{", 1);
    int first = 1;
    for (int64_t idx = dict->head; idx >= 0; idx = dict->entries[idx].next) {
        if (dict->entries[idx].state != JAV_ENTRY_OCCUPIED) continue;
        if (!first) sb_append(&buf, &len, &cap, ", ", 2);
        first = 0;
        JavStr *k = format_value_internal(dict->entries[idx].key.bits, dict->entries[idx].key.tag, 1);
        JavStr *v = format_value_internal(dict->entries[idx].value.bits, dict->entries[idx].value.tag, 1);
        sb_append(&buf, &len, &cap, k->data, (size_t)k->length);
        sb_append(&buf, &len, &cap, ": ", 2);
        sb_append(&buf, &len, &cap, v->data, (size_t)v->length);
        jav_rt_str_release(k);
        jav_rt_str_release(v);
    }
    sb_append(&buf, &len, &cap, "}", 1);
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
        case JAV_TAG_DICT: return jav_rt_str_from_cstr("dictionary");
        default:           return jav_rt_str_from_cstr("unknown");
    }
}

int64_t jav_rt_to_bool(int64_t bits, int64_t tag) {
    switch (tag) {
        case JAV_TAG_NONE: return 0;
        case JAV_TAG_BOOL: return bits != 0 ? 1 : 0;
        case JAV_TAG_I64:  return bits != 0 ? 1 : 0;
        case JAV_TAG_F64:  return bits_to_f64(bits) != 0.0 ? 1 : 0;
        case JAV_TAG_STR:  return bits && ((JavStr *)(uintptr_t)bits)->length > 0 ? 1 : 0;
        case JAV_TAG_LIST: return bits && ((JavList *)(uintptr_t)bits)->length > 0 ? 1 : 0;
        case JAV_TAG_DICT: return bits && ((JavDict *)(uintptr_t)bits)->length > 0 ? 1 : 0;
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
    if (count <= 0 || !s || s->length == 0) return str_alloc_copy("", 0);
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

int64_t jav_rt_str_len(JavStr *s) { return s ? s->length : 0; }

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

int64_t jav_rt_str_cmp(JavStr *a, JavStr *b) { return (int64_t)strcmp(a->data, b->data); }
int64_t jav_rt_str_contains(JavStr *haystack, JavStr *needle) {
    if (!haystack || !needle) return 0;
    return strstr(haystack->data, needle->data) != NULL ? 1 : 0;
}

JavStr *jav_rt_str_upper(JavStr *s) {
    JavStr *res = str_alloc_copy(s->data, s->length);
    for (int64_t i = 0; i < res->length; i++) res->data[i] = (char)toupper((unsigned char)res->data[i]);
    return res;
}

JavStr *jav_rt_str_lower(JavStr *s) {
    JavStr *res = str_alloc_copy(s->data, s->length);
    for (int64_t i = 0; i < res->length; i++) res->data[i] = (char)tolower((unsigned char)res->data[i]);
    return res;
}

JavStr *jav_rt_str_trim(JavStr *s) {
    int64_t start = 0, end = s->length;
    while (start < end && isspace((unsigned char)s->data[start])) start++;
    while (end > start && isspace((unsigned char)s->data[end - 1])) end--;
    return str_alloc_copy(s->data + start, end - start);
}

/* ---------- Lists ---------- */

JavList *jav_rt_list_new(int64_t capacity) {
    int64_t cap = capacity > 4 ? capacity : 4;
    JavList *list = (JavList *)rt_malloc(sizeof(JavList));
    list->refcount = 1;
    list->length = 0;
    list->capacity = cap;
    list->items = (JavBox *)rt_malloc(sizeof(JavBox) * (size_t)cap);
    record_alloc(JAV_TAG_LIST);
    return list;
}

JavList *jav_rt_list_retain(JavList *list) {
    if (!list || list->refcount == JAV_IMMORTAL_REF) return list;
    if (list->refcount <= 0) jav_rt_panic("Use-after-free detected on list retain.", "<native>", 0);
    list->refcount++;
    return list;
}

void jav_rt_list_release(JavList *list) {
    if (!list || list->refcount == JAV_IMMORTAL_REF) return;
    if (list->refcount <= 0) jav_rt_panic("Double-free detected on list release.", "<native>", 0);
    list->refcount--;
    if (list->refcount == 0) {
        for (int64_t i = 0; i < list->length; i++) {
            jav_rt_release_val(list->items[i].bits, list->items[i].tag);
        }
        free(list->items);
        free(list);
        record_free(JAV_TAG_LIST);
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
    if (list->length == 0) jav_rt_panic("Cannot remove an item from an empty list.", filename, line);
    list->length--;
    /* Transfers ownership out of list to caller (refcount stays balanced). */
    return list->items[list->length].bits;
}

int64_t jav_rt_list_len(JavList *list) { return list ? list->length : 0; }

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
    /* Return +1 retained reference to satisfy ARC ownership rules. */
    jav_rt_retain_val(item.bits, item.tag);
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

static int box_equals(JavBox a, JavBox b) {
    if (a.tag == JAV_TAG_BOOL || b.tag == JAV_TAG_BOOL) {
        return a.tag == b.tag && a.bits == b.bits;
    }
    if (a.tag == b.tag) {
        if (a.tag == JAV_TAG_STR) return (int)jav_rt_str_eq((JavStr *)(uintptr_t)a.bits, (JavStr *)(uintptr_t)b.bits);
        if (a.tag == JAV_TAG_F64) return bits_to_f64(a.bits) == bits_to_f64(b.bits);
        return a.bits == b.bits;
    }
    if ((a.tag == JAV_TAG_I64 && b.tag == JAV_TAG_F64) || (a.tag == JAV_TAG_F64 && b.tag == JAV_TAG_I64)) {
        double da = a.tag == JAV_TAG_I64 ? (double)a.bits : bits_to_f64(a.bits);
        double db = b.tag == JAV_TAG_I64 ? (double)b.bits : bits_to_f64(b.bits);
        return da == db;
    }
    return 0;
}

int64_t jav_rt_list_contains(JavList *list, int64_t bits, int64_t tag) {
    JavBox needle = { tag, bits };
    for (int64_t i = 0; i < list->length; i++) {
        if (box_equals(list->items[i], needle)) return 1;
    }
    return 0;
}

/* ---------- Dictionaries (Open-Addressing FNV-1a Hash Table) ---------- */

static void validate_dict_key(int64_t tag, const char *filename, int64_t line) {
    if (tag == JAV_TAG_NONE || tag == JAV_TAG_BOOL || tag == JAV_TAG_I64 || tag == JAV_TAG_F64 || tag == JAV_TAG_STR) {
        return;
    }
    jav_rt_panic("Dictionary key must be text, number, decimal, bool, or nothing.", filename, line);
}

static JavHash fnv1a_bytes(const void *data, size_t len, uint64_t seed) {
    uint64_t h = 14695981039346656037ULL ^ seed;
    const uint8_t *p = (const uint8_t *)data;
    for (size_t i = 0; i < len; i++) {
        h ^= (uint64_t)p[i];
        h *= 1099511628211ULL;
    }
    return h;
}

static JavHash hash_key(JavBox key) {
    if (key.tag == JAV_TAG_STR) {
        JavStr *s = (JavStr *)(uintptr_t)key.bits;
        return fnv1a_bytes(s->data, (size_t)s->length, 0x517cc1b727220a95ULL);
    }
    if (key.tag == JAV_TAG_BOOL) {
        /* Distinct hash seed from i64 so `true` and `1` never collide as equal keys! */
        return fnv1a_bytes(&key.bits, sizeof(int64_t), 0x9e3779b97f4a7c15ULL);
    }
    if (key.tag == JAV_TAG_F64) {
        double d = bits_to_f64(key.bits);
        if (d == 0.0) d = 0.0; /* normalize -0.0 */
        int64_t norm = f64_to_bits(d);
        return fnv1a_bytes(&norm, sizeof(int64_t), 0x243f6a8885a308d3ULL);
    }
    return fnv1a_bytes(&key.bits, sizeof(int64_t), (uint64_t)key.tag * 0xbf58476d1ce4e5b9ULL);
}

static int64_t next_pow2(int64_t n) {
    int64_t cap = 8;
    while (cap < n) cap *= 2;
    return cap;
}

static int64_t dict_find_slot(JavDictEntry *entries, int64_t capacity, JavBox key, JavHash h) {
    int64_t mask = capacity - 1;
    int64_t idx = (int64_t)(h & (uint64_t)mask);
    int64_t first_tombstone = -1;

    while (1) {
        JavDictEntry *e = &entries[idx];
        if (e->state == JAV_ENTRY_EMPTY) {
            return first_tombstone >= 0 ? first_tombstone : idx;
        }
        if (e->state == JAV_ENTRY_TOMBSTONE) {
            if (first_tombstone < 0) first_tombstone = idx;
        } else if (e->hash == h && box_equals(e->key, key)) {
            return idx;
        }
        idx = (idx + 1) & mask;
    }
}

static void dict_resize(JavDict *dict, int64_t new_cap) {
    JavDictEntry *new_entries = (JavDictEntry *)rt_calloc((size_t)new_cap, sizeof(JavDictEntry));
    int64_t new_head = -1;
    int64_t new_tail = -1;
    for (int64_t old_idx = dict->head; old_idx >= 0; old_idx = dict->entries[old_idx].next) {
        if (dict->entries[old_idx].state != JAV_ENTRY_OCCUPIED) continue;
        JavDictEntry src = dict->entries[old_idx];
        int64_t slot = dict_find_slot(new_entries, new_cap, src.key, src.hash);
        new_entries[slot].state = JAV_ENTRY_OCCUPIED;
        new_entries[slot].hash = src.hash;
        new_entries[slot].key = src.key;
        new_entries[slot].value = src.value;
        new_entries[slot].prev = new_tail;
        new_entries[slot].next = -1;
        if (new_tail >= 0) {
            new_entries[new_tail].next = slot;
        } else {
            new_head = slot;
        }
        new_tail = slot;
    }
    free(dict->entries);
    dict->entries = new_entries;
    dict->capacity = new_cap;
    dict->head = new_head;
    dict->tail = new_tail;
    dict->tombstones = 0;
}

JavDict *jav_rt_dict_new(int64_t capacity) {
    int64_t cap = next_pow2(capacity > 8 ? capacity * 2 : 8);
    JavDict *dict = (JavDict *)rt_malloc(sizeof(JavDict));
    dict->refcount = 1;
    dict->length = 0;
    dict->tombstones = 0;
    dict->capacity = cap;
    dict->head = -1;
    dict->tail = -1;
    dict->entries = (JavDictEntry *)rt_calloc((size_t)cap, sizeof(JavDictEntry));
    record_alloc(JAV_TAG_DICT);
    return dict;
}

JavDict *jav_rt_dict_retain(JavDict *dict) {
    if (!dict || dict->refcount == JAV_IMMORTAL_REF) return dict;
    if (dict->refcount <= 0) jav_rt_panic("Use-after-free detected on dict retain.", "<native>", 0);
    dict->refcount++;
    return dict;
}

void jav_rt_dict_release(JavDict *dict) {
    if (!dict || dict->refcount == JAV_IMMORTAL_REF) return;
    if (dict->refcount <= 0) jav_rt_panic("Double-free detected on dict release.", "<native>", 0);
    dict->refcount--;
    if (dict->refcount == 0) {
        jav_rt_dict_clear(dict);
        free(dict->entries);
        free(dict);
        record_free(JAV_TAG_DICT);
    }
}

void jav_rt_dict_set(JavDict *dict, int64_t key_bits, int64_t key_tag, int64_t val_bits, int64_t val_tag, const char *filename, int64_t line) {
    validate_dict_key(key_tag, filename, line);
    if ((dict->length + dict->tombstones + 1) * 10 >= dict->capacity * 7) {
        int64_t new_cap = (dict->length * 2 >= dict->capacity) ? dict->capacity * 2 : dict->capacity;
        dict_resize(dict, new_cap);
    }
    JavBox key = { key_tag, key_bits };
    JavHash h = hash_key(key);
    int64_t slot = dict_find_slot(dict->entries, dict->capacity, key, h);
    JavDictEntry *e = &dict->entries[slot];

    if (e->state == JAV_ENTRY_OCCUPIED) {
        jav_rt_retain_val(val_bits, val_tag);
        jav_rt_release_val(e->value.bits, e->value.tag);
        e->value.bits = val_bits;
        e->value.tag = val_tag;
    } else {
        if (e->state == JAV_ENTRY_TOMBSTONE) dict->tombstones--;
        jav_rt_retain_val(key_bits, key_tag);
        jav_rt_retain_val(val_bits, val_tag);
        e->state = JAV_ENTRY_OCCUPIED;
        e->hash = h;
        e->key = key;
        e->value.bits = val_bits;
        e->value.tag = val_tag;
        e->prev = dict->tail;
        e->next = -1;
        if (dict->tail >= 0) {
            dict->entries[dict->tail].next = slot;
        } else {
            dict->head = slot;
        }
        dict->tail = slot;
        dict->length++;
    }
}

int64_t jav_rt_dict_get(JavDict *dict, int64_t key_bits, int64_t key_tag, int64_t expected_tag, const char *filename, int64_t line) {
    validate_dict_key(key_tag, filename, line);
    JavBox key = { key_tag, key_bits };
    JavHash h = hash_key(key);
    int64_t slot = dict_find_slot(dict->entries, dict->capacity, key, h);
    JavDictEntry *e = &dict->entries[slot];
    if (e->state != JAV_ENTRY_OCCUPIED) {
        JavStr *ks = format_value_internal(key_bits, key_tag, 0);
        char buf[256];
        snprintf(buf, sizeof(buf), "Key not found in dictionary: %s", ks->data);
        jav_rt_str_release(ks);
        jav_rt_panic(buf, filename, line);
    }
    if (expected_tag == JAV_TAG_F64 && e->value.tag == JAV_TAG_I64) {
        return f64_to_bits((double)e->value.bits);
    }
    jav_rt_retain_val(e->value.bits, e->value.tag);
    return e->value.bits;
}

int64_t jav_rt_dict_contains(JavDict *dict, int64_t key_bits, int64_t key_tag, const char *filename, int64_t line) {
    validate_dict_key(key_tag, filename, line);
    JavBox key = { key_tag, key_bits };
    JavHash h = hash_key(key);
    int64_t slot = dict_find_slot(dict->entries, dict->capacity, key, h);
    return dict->entries[slot].state == JAV_ENTRY_OCCUPIED ? 1 : 0;
}

int64_t jav_rt_dict_remove(JavDict *dict, int64_t key_bits, int64_t key_tag, const char *filename, int64_t line) {
    validate_dict_key(key_tag, filename, line);
    JavBox key = { key_tag, key_bits };
    JavHash h = hash_key(key);
    int64_t slot = dict_find_slot(dict->entries, dict->capacity, key, h);
    JavDictEntry *e = &dict->entries[slot];
    if (e->state != JAV_ENTRY_OCCUPIED) return 0;
    int64_t prev_idx = e->prev;
    int64_t next_idx = e->next;
    if (prev_idx >= 0) dict->entries[prev_idx].next = next_idx;
    else dict->head = next_idx;
    if (next_idx >= 0) dict->entries[next_idx].prev = prev_idx;
    else dict->tail = prev_idx;
    jav_rt_release_val(e->key.bits, e->key.tag);
    jav_rt_release_val(e->value.bits, e->value.tag);
    e->state = JAV_ENTRY_TOMBSTONE;
    e->key.bits = 0; e->key.tag = JAV_TAG_NONE;
    e->value.bits = 0; e->value.tag = JAV_TAG_NONE;
    e->prev = -1; e->next = -1;
    dict->length--;
    dict->tombstones++;
    return 1;
}

void jav_rt_dict_clear(JavDict *dict) {
    for (int64_t i = 0; i < dict->capacity; i++) {
        if (dict->entries[i].state == JAV_ENTRY_OCCUPIED) {
            jav_rt_release_val(dict->entries[i].key.bits, dict->entries[i].key.tag);
            jav_rt_release_val(dict->entries[i].value.bits, dict->entries[i].value.tag);
        }
        dict->entries[i].state = JAV_ENTRY_EMPTY;
        dict->entries[i].key.bits = 0; dict->entries[i].key.tag = JAV_TAG_NONE;
        dict->entries[i].value.bits = 0; dict->entries[i].value.tag = JAV_TAG_NONE;
        dict->entries[i].prev = -1; dict->entries[i].next = -1;
    }
    dict->length = 0;
    dict->tombstones = 0;
    dict->head = -1;
    dict->tail = -1;
}

int64_t jav_rt_dict_len(JavDict *dict) { return dict ? dict->length : 0; }

JavList *jav_rt_dict_keys(JavDict *dict) {
    JavList *out = jav_rt_list_new(dict->length);
    for (int64_t idx = dict->head; idx >= 0; idx = dict->entries[idx].next) {
        if (dict->entries[idx].state == JAV_ENTRY_OCCUPIED) {
            jav_rt_list_append(out, dict->entries[idx].key.bits, dict->entries[idx].key.tag);
        }
    }
    return out;
}

JavList *jav_rt_dict_values(JavDict *dict) {
    JavList *out = jav_rt_list_new(dict->length);
    for (int64_t idx = dict->head; idx >= 0; idx = dict->entries[idx].next) {
        if (dict->entries[idx].state == JAV_ENTRY_OCCUPIED) {
            jav_rt_list_append(out, dict->entries[idx].value.bits, dict->entries[idx].value.tag);
        }
    }
    return out;
}

/* ---------- I/O ---------- */

void jav_rt_show_item(int64_t bits, int64_t tag) {
    JavStr *s = format_value_internal(bits, tag, 0);
    fwrite(s->data, 1, (size_t)s->length, stdout);
    jav_rt_str_release(s);
}

void jav_rt_show_sep(void) { fputc(' ', stdout); }
void jav_rt_show_nl(void) { fputc('\n', stdout); fflush(stdout); }

JavStr *jav_rt_ask(JavStr *prompt) {
    if (prompt && prompt->length > 0) {
        fwrite(prompt->data, 1, (size_t)prompt->length, stdout);
        fflush(stdout);
    }
    char buf[4096];
    if (!fgets(buf, sizeof(buf), stdin)) return jav_rt_str_from_cstr("");
    size_t len = strlen(buf);
    while (len > 0 && (buf[len - 1] == '\n' || buf[len - 1] == '\r')) buf[--len] = '\0';
    return str_alloc_copy(buf, (int64_t)len);
}

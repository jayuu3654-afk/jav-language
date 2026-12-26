#define _XOPEN_SOURCE 700
#include "jav_rt.h"

#include <ctype.h>
#include <dirent.h>
#include <errno.h>
#include <limits.h>
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>

#define JAV_MAX_FILE_BYTES (16 * 1024 * 1024)

static double bits_to_f64_s(int64_t bits) {
    double d;
    memcpy(&d, &bits, sizeof(double));
    return d;
}

static int64_t f64_to_bits_s(double d) {
    int64_t bits;
    memcpy(&bits, &d, sizeof(int64_t));
    return bits;
}

/* ---------- Native Math (libm) ---------- */

double jav_rt_math_sqrt(double v, const char *filename, int64_t line) {
    if (v < 0.0) {
        jav_rt_panic_typed("RuntimeError", "Cannot take the square root of a negative number.", filename, line);
        return 0.0;
    }
    return sqrt(v);
}

double jav_rt_math_pow(double base, double exp, const char *filename, int64_t line) {
    if (base == 0.0 && exp < 0.0) {
        jav_rt_panic_typed("ZeroDivisionError", "Cannot raise zero to a negative power.", filename, line);
        return 0.0;
    }
    double r = pow(base, exp);
    if (isinf(r)) {
        jav_rt_panic_typed("RuntimeError", "Number is too large to calculate.", filename, line);
        return 0.0;
    }
    return r;
}

int64_t jav_rt_math_floor(double v) { return (int64_t)floor(v); }
int64_t jav_rt_math_ceil(double v)  { return (int64_t)ceil(v); }

double jav_rt_math_round(double v, int64_t digits) {
    if (digits <= 0) return round(v);
    char buf[128];
    int d = digits > 15 ? 15 : (int)digits;
    snprintf(buf, sizeof(buf), "%.*f", d, v);
    return strtod(buf, NULL);
}

double jav_rt_math_sin(double v) { return sin(v); }
double jav_rt_math_cos(double v) { return cos(v); }
double jav_rt_math_tan(double v) { return tan(v); }

double jav_rt_math_log(double v, const char *filename, int64_t line) {
    if (v <= 0.0) {
        jav_rt_panic_typed("RuntimeError", "math.log expects a positive number.", filename, line);
        return 0.0;
    }
    return log(v);
}

double jav_rt_math_exp(double v) { return exp(v); }
double jav_rt_math_min(double a, double b) { return a < b ? a : b; }
double jav_rt_math_max(double a, double b) { return a > b ? a : b; }

/* ---------- Native Sandboxed Files ---------- */

static int get_sandbox_root(char *out, size_t out_size) {
    const char *env = getenv("JAV_SANDBOX_ROOT");
    char raw[PATH_MAX];
    if (env && env[0] != '\0') {
        snprintf(raw, sizeof(raw), "%s", env);
    } else if (!getcwd(raw, sizeof(raw))) {
        return 0;
    }
    if (!realpath(raw, out)) {
        snprintf(out, out_size, "%s", raw);
    }
    return 1;
}

static int path_is_within(const char *root, const char *candidate) {
    size_t rlen = strlen(root);
    if (strcmp(root, "/") == 0) return candidate[0] == '/';
    return strncmp(candidate, root, rlen) == 0 && (candidate[rlen] == '/' || candidate[rlen] == '\0');
}

/* Lexically resolve a path relative to sandbox root and block `..` escapes even for non-existent files */
static int resolve_sandbox_path(JavStr *path_str, char *out, size_t out_size, const char *filename, int64_t line) {
    if (!path_str || path_str->length == 0) {
        jav_rt_panic_typed("FileError", "File path cannot be empty.", filename, line);
        return 0;
    }
    char root[PATH_MAX];
    if (!get_sandbox_root(root, sizeof(root))) {
        jav_rt_panic_typed("FileError", "Could not determine sandbox root directory.", filename, line);
        return 0;
    }
    char combined[PATH_MAX];
    if (path_str->data[0] == '/') {
        snprintf(combined, sizeof(combined), "%s", path_str->data);
    } else {
        snprintf(combined, sizeof(combined), "%s/%s", root, path_str->data);
    }

    /* Normalize `.` and `..` segments cleanly */
    char work[PATH_MAX];
    snprintf(work, sizeof(work), "%s", combined);
    const char *parts[256];
    int nparts = 0;
    char *save = NULL;
    for (char *tok = strtok_r(work, "/", &save); tok; tok = strtok_r(NULL, "/", &save)) {
        if (strcmp(tok, ".") == 0 || tok[0] == '\0') continue;
        if (strcmp(tok, "..") == 0) {
            if (nparts > 0) nparts--;
        } else if (nparts < 256) {
            parts[nparts++] = tok;
        }
    }

    char normalized[PATH_MAX];
    size_t pos = 0;
    if (nparts == 0) {
        normalized[0] = '/';
        normalized[1] = '\0';
    } else {
        for (int i = 0; i < nparts; i++) {
            size_t len = strlen(parts[i]);
            if (pos + len + 2 >= sizeof(normalized)) break;
            normalized[pos++] = '/';
            memcpy(normalized + pos, parts[i], len);
            pos += len;
        }
        normalized[pos] = '\0';
    }

    if (!path_is_within(root, normalized)) {
        jav_rt_panic_typed("SecurityError", "Path escapes the configured sandbox directory.", filename, line);
        return 0;
    }

    /* Also check symlink target if path already exists */
    char real_buf[PATH_MAX];
    if (realpath(normalized, real_buf) != NULL) {
        if (!path_is_within(root, real_buf)) {
            jav_rt_panic_typed("SecurityError", "Symlink escapes the configured sandbox directory.", filename, line);
            return 0;
        }
        snprintf(out, out_size, "%s", real_buf);
    } else {
        snprintf(out, out_size, "%s", normalized);
    }
    return 1;
}

static int ensure_parent_dirs(const char *path) {
    char tmp[PATH_MAX];
    snprintf(tmp, sizeof(tmp), "%s", path);
    char *slash = strrchr(tmp, '/');
    if (!slash || slash == tmp) return 1;
    *slash = '\0';
    for (char *p = tmp + 1; *p; p++) {
        if (*p == '/') {
            *p = '\0';
            if (mkdir(tmp, 0755) != 0 && errno != EEXIST) return 0;
            *p = '/';
        }
    }
    return mkdir(tmp, 0755) == 0 || errno == EEXIST;
}

int64_t jav_rt_files_exists(JavStr *path, const char *filename, int64_t line) {
    char resolved[PATH_MAX];
    if (!resolve_sandbox_path(path, resolved, sizeof(resolved), filename, line)) return 0;
    struct stat st;
    return stat(resolved, &st) == 0 ? 1 : 0;
}

int64_t jav_rt_files_is_file(JavStr *path, const char *filename, int64_t line) {
    char resolved[PATH_MAX];
    if (!resolve_sandbox_path(path, resolved, sizeof(resolved), filename, line)) return 0;
    struct stat st;
    return (stat(resolved, &st) == 0 && S_ISREG(st.st_mode)) ? 1 : 0;
}

int64_t jav_rt_files_is_dir(JavStr *path, const char *filename, int64_t line) {
    char resolved[PATH_MAX];
    if (!resolve_sandbox_path(path, resolved, sizeof(resolved), filename, line)) return 0;
    struct stat st;
    return (stat(resolved, &st) == 0 && S_ISDIR(st.st_mode)) ? 1 : 0;
}

int64_t jav_rt_files_size(JavStr *path, const char *filename, int64_t line) {
    char resolved[PATH_MAX];
    if (!resolve_sandbox_path(path, resolved, sizeof(resolved), filename, line)) return 0;
    struct stat st;
    if (stat(resolved, &st) != 0) {
        jav_rt_panic_typed("FileError", "File not found.", filename, line);
        return 0;
    }
    return (int64_t)st.st_size;
}

JavStr *jav_rt_files_read(JavStr *path, const char *filename, int64_t line) {
    char resolved[PATH_MAX];
    if (!resolve_sandbox_path(path, resolved, sizeof(resolved), filename, line)) return jav_rt_str_from_cstr("");
    struct stat st;
    if (stat(resolved, &st) != 0) {
        jav_rt_panic_typed("FileError", "File not found.", filename, line);
        return jav_rt_str_from_cstr("");
    }
    if (S_ISDIR(st.st_mode)) {
        jav_rt_panic_typed("FileError", "Cannot read path because it is a directory.", filename, line);
        return jav_rt_str_from_cstr("");
    }
    if (st.st_size > JAV_MAX_FILE_BYTES) {
        jav_rt_panic_typed("FileError", "File exceeds maximum readable size (16 MB).", filename, line);
        return jav_rt_str_from_cstr("");
    }
    FILE *fp = fopen(resolved, "rb");
    if (!fp) {
        jav_rt_panic_typed("FileError", strerror(errno), filename, line);
        return jav_rt_str_from_cstr("");
    }
    size_t sz = (size_t)st.st_size;
    char *buf = (char *)malloc(sz + 1);
    if (!buf) { fclose(fp); jav_rt_panic("Out of memory.", filename, line); return jav_rt_str_from_cstr(""); }
    size_t nread = sz > 0 ? fread(buf, 1, sz, fp) : 0;
    fclose(fp);
    buf[nread] = '\0';
    JavStr *res = jav_rt_str_from_len(buf, (int64_t)nread);
    free(buf);
    return res;
}

static int64_t files_write_mode(JavStr *path, JavStr *content, const char *mode, const char *filename, int64_t line) {
    char resolved[PATH_MAX];
    if (!resolve_sandbox_path(path, resolved, sizeof(resolved), filename, line)) return 0;
    struct stat st;
    if (stat(resolved, &st) == 0 && S_ISDIR(st.st_mode)) {
        jav_rt_panic_typed("FileError", "Cannot write to path because it is a directory.", filename, line);
        return 0;
    }
    if (!ensure_parent_dirs(resolved)) {
        jav_rt_panic_typed("FileError", "Could not create parent directory.", filename, line);
        return 0;
    }
    FILE *fp = fopen(resolved, mode);
    if (!fp) {
        jav_rt_panic_typed("FileError", strerror(errno), filename, line);
        return 0;
    }
    if (content && content->length > 0) {
        fwrite(content->data, 1, (size_t)content->length, fp);
    }
    fclose(fp);
    return 1;
}

int64_t jav_rt_files_write(JavStr *path, JavStr *content, const char *filename, int64_t line) {
    return files_write_mode(path, content, "wb", filename, line);
}

int64_t jav_rt_files_append(JavStr *path, JavStr *content, const char *filename, int64_t line) {
    return files_write_mode(path, content, "ab", filename, line);
}

int64_t jav_rt_files_delete(JavStr *path, const char *filename, int64_t line) {
    char resolved[PATH_MAX];
    if (!resolve_sandbox_path(path, resolved, sizeof(resolved), filename, line)) return 0;
    if (unlink(resolved) != 0) {
        jav_rt_panic_typed("FileError", strerror(errno), filename, line);
        return 0;
    }
    return 1;
}

int64_t jav_rt_files_make_dir(JavStr *path, const char *filename, int64_t line) {
    char resolved[PATH_MAX];
    if (!resolve_sandbox_path(path, resolved, sizeof(resolved), filename, line)) return 0;
    struct stat st;
    if (stat(resolved, &st) == 0 && !S_ISDIR(st.st_mode)) {
        jav_rt_panic_typed("FileError", "A file already exists at that directory path.", filename, line);
        return 0;
    }
    char tmp[PATH_MAX];
    snprintf(tmp, sizeof(tmp), "%s", resolved);
    for (char *p = tmp + 1; *p; p++) {
        if (*p == '/') {
            *p = '\0';
            if (mkdir(tmp, 0755) != 0 && errno != EEXIST) {
                jav_rt_panic_typed("FileError", strerror(errno), filename, line);
                return 0;
            }
            *p = '/';
        }
    }
    if (mkdir(tmp, 0755) != 0 && errno != EEXIST) {
        jav_rt_panic_typed("FileError", strerror(errno), filename, line);
        return 0;
    }
    return 1;
}

static int cmp_cstr_ptr(const void *a, const void *b) {
    const char *sa = *(const char *const *)a;
    const char *sb = *(const char *const *)b;
    return strcmp(sa, sb);
}

JavList *jav_rt_files_list_dir(JavStr *path, const char *filename, int64_t line) {
    JavList *out = jav_rt_list_new(8);
    char resolved[PATH_MAX];
    if (!resolve_sandbox_path(path, resolved, sizeof(resolved), filename, line)) return out;
    DIR *dir = opendir(resolved);
    if (!dir) {
        jav_rt_panic_typed("FileError", strerror(errno), filename, line);
        return out;
    }
    char **names = NULL;
    size_t count = 0, cap = 0;
    struct dirent *ent;
    while ((ent = readdir(dir)) != NULL) {
        if (strcmp(ent->d_name, ".") == 0 || strcmp(ent->d_name, "..") == 0) continue;
        if (count >= cap) {
            cap = cap ? cap * 2 : 16;
            names = (char **)realloc(names, sizeof(char *) * cap);
        }
        names[count++] = strdup(ent->d_name);
    }
    closedir(dir);
    if (count > 1) qsort(names, count, sizeof(char *), cmp_cstr_ptr);
    for (size_t i = 0; i < count; i++) {
        JavStr *s = jav_rt_str_from_cstr(names[i]);
        jav_rt_list_append(out, (int64_t)(uintptr_t)s, JAV_TAG_STR);
        jav_rt_str_release(s);
        free(names[i]);
    }
    free(names);
    return out;
}

/* ---------- Native Pure-C11 JSON Parser & Serializer ---------- */

typedef struct JsonBuf {
    char *data;
    size_t len;
    size_t cap;
} JsonBuf;

static void jb_append(JsonBuf *jb, const char *s, size_t n) {
    while (jb->len + n + 8 >= jb->cap) {
        jb->cap = jb->cap ? jb->cap * 2 : 64;
        jb->data = (char *)realloc(jb->data, jb->cap);
    }
    if (n > 0) { memcpy(jb->data + jb->len, s, n); jb->len += n; }
}

static void jb_char(JsonBuf *jb, char c) { jb_append(jb, &c, 1); }

static void jb_escaped_str(JsonBuf *jb, JavStr *s) {
    jb_char(jb, '"');
    if (s) {
        for (int64_t i = 0; i < s->length; i++) {
            unsigned char c = (unsigned char)s->data[i];
            switch (c) {
                case '"':  jb_append(jb, "\\\"", 2); break;
                case '\\': jb_append(jb, "\\\\", 2); break;
                case '\b': jb_append(jb, "\\b", 2); break;
                case '\f': jb_append(jb, "\\f", 2); break;
                case '\n': jb_append(jb, "\\n", 2); break;
                case '\r': jb_append(jb, "\\r", 2); break;
                case '\t': jb_append(jb, "\\t", 2); break;
                default:
                    if (c < 0x20) {
                        char esc[8];
                        snprintf(esc, sizeof(esc), "\\u%04x", c);
                        jb_append(jb, esc, 6);
                    } else {
                        jb_char(jb, (char)c);
                    }
            }
        }
    }
    jb_char(jb, '"');
}

static void jb_indent(JsonBuf *jb, int64_t indent, int depth) {
    if (indent <= 0) return;
    jb_char(jb, '\n');
    for (int64_t i = 0; i < indent * depth; i++) jb_char(jb, ' ');
}

static int json_write_val(JsonBuf *jb, int64_t bits, int64_t tag, int64_t indent, int depth,
                          const void **seen, int seen_len, const char *filename, int64_t line) {
    char num[128];
    switch (tag) {
        case JAV_TAG_NONE: jb_append(jb, "null", 4); return 1;
        case JAV_TAG_BOOL:
            if (bits) jb_append(jb, "true", 4);
            else jb_append(jb, "false", 5);
            return 1;
        case JAV_TAG_I64:
            snprintf(num, sizeof(num), "%lld", (long long)bits);
            jb_append(jb, num, strlen(num));
            return 1;
        case JAV_TAG_F64: {
            double d = bits_to_f64_s(bits);
            if (!isfinite(d)) {
                jav_rt_panic_typed("DataError", "Cannot convert infinite or NaN decimal to JSON.", filename, line);
                return 0;
            }
            if (floor(d) == d && fabs(d) < 1e15) snprintf(num, sizeof(num), "%.1f", d);
            else snprintf(num, sizeof(num), "%.17g", d);
            jb_append(jb, num, strlen(num));
            return 1;
        }
        case JAV_TAG_STR:
            jb_escaped_str(jb, (JavStr *)(uintptr_t)bits);
            return 1;
        case JAV_TAG_LIST: {
            JavList *list = (JavList *)(uintptr_t)bits;
            for (int i = 0; i < seen_len; i++) {
                if (seen[i] == list) {
                    jav_rt_panic_typed("DataError", "Cannot convert a circular list to JSON.", filename, line);
                    return 0;
                }
            }
            if (seen_len >= 64) {
                jav_rt_panic_typed("DataError", "JSON nesting too deep.", filename, line);
                return 0;
            }
            seen[seen_len] = list;
            jb_char(jb, '[');
            for (int64_t i = 0; i < list->length; i++) {
                if (i > 0) jb_char(jb, ',');
                if (indent > 0) jb_indent(jb, indent, depth + 1);
                else if (i > 0) jb_char(jb, ' ');
                if (!json_write_val(jb, list->items[i].bits, list->items[i].tag, indent, depth + 1, seen, seen_len + 1, filename, line)) return 0;
            }
            if (list->length > 0 && indent > 0) jb_indent(jb, indent, depth);
            jb_char(jb, ']');
            return 1;
        }
        case JAV_TAG_DICT: {
            JavDict *dict = (JavDict *)(uintptr_t)bits;
            for (int i = 0; i < seen_len; i++) {
                if (seen[i] == dict) {
                    jav_rt_panic_typed("DataError", "Cannot convert a circular dictionary to JSON.", filename, line);
                    return 0;
                }
            }
            if (seen_len >= 64) {
                jav_rt_panic_typed("DataError", "JSON nesting too deep.", filename, line);
                return 0;
            }
            seen[seen_len] = dict;
            jb_char(jb, '{');
            int first = 1;
            for (int64_t idx = dict->head; idx >= 0; idx = dict->entries[idx].next) {
                if (dict->entries[idx].state != JAV_ENTRY_OCCUPIED) continue;
                if (!first) jb_char(jb, ',');
                if (indent > 0) jb_indent(jb, indent, depth + 1);
                else if (!first) jb_char(jb, ' ');
                first = 0;
                JavStr *k = jav_rt_format_value(dict->entries[idx].key.bits, dict->entries[idx].key.tag, 0);
                jb_escaped_str(jb, k);
                jav_rt_str_release(k);
                jb_append(jb, ": ", 2);
                if (!json_write_val(jb, dict->entries[idx].value.bits, dict->entries[idx].value.tag, indent, depth + 1, seen, seen_len + 1, filename, line)) return 0;
            }
            if (!first && indent > 0) jb_indent(jb, indent, depth);
            jb_char(jb, '}');
            return 1;
        }
        default:
            jav_rt_panic_typed("TypeError", "Cannot convert value to JSON.", filename, line);
            return 0;
    }
}

JavStr *jav_rt_json_stringify(int64_t bits, int64_t tag, int64_t indent, const char *filename, int64_t line) {
    JsonBuf jb = { (char *)malloc(64), 0, 64 };
    const void *seen[64];
    if (!json_write_val(&jb, bits, tag, indent, 0, seen, 0, filename, line)) {
        free(jb.data);
        return jav_rt_str_from_cstr("");
    }
    jb.data[jb.len] = '\0';
    JavStr *res = jav_rt_str_from_len(jb.data, (int64_t)jb.len);
    free(jb.data);
    return res;
}

/* Recursive-descent JSON parser */
typedef struct JsonParser {
    const char *p;
    const char *end;
    int64_t json_line;
    int64_t json_col;
    const char *filename;
    int64_t src_line;
    int failed;
} JsonParser;

static void jp_err(JsonParser *jp, const char *msg) {
    if (jp->failed) return;
    jp->failed = 1;
    char buf[256];
    snprintf(buf, sizeof(buf), "Invalid JSON at line %lld, column %lld: %s",
             (long long)jp->json_line, (long long)jp->json_col, msg);
    jav_rt_panic_typed("DataError", buf, jp->filename, jp->src_line);
}

static char jp_adv(JsonParser *jp) {
    char c = *jp->p++;
    if (c == '\n') { jp->json_line++; jp->json_col = 1; }
    else jp->json_col++;
    return c;
}

static void jp_ws(JsonParser *jp) {
    while (jp->p < jp->end && (*jp->p == ' ' || *jp->p == '\t' || *jp->p == '\r' || *jp->p == '\n')) jp_adv(jp);
}

static int hex_val(char c) {
    if (c >= '0' && c <= '9') return c - '0';
    if (c >= 'a' && c <= 'f') return c - 'a' + 10;
    if (c >= 'A' && c <= 'F') return c - 'A' + 10;
    return -1;
}

static void append_utf8(JsonBuf *jb, uint32_t cp) {
    char u[4];
    if (cp <= 0x7F) { u[0] = (char)cp; jb_append(jb, u, 1); }
    else if (cp <= 0x7FF) {
        u[0] = (char)(0xC0 | (cp >> 6));
        u[1] = (char)(0x80 | (cp & 0x3F));
        jb_append(jb, u, 2);
    } else if (cp <= 0xFFFF) {
        u[0] = (char)(0xE0 | (cp >> 12));
        u[1] = (char)(0x80 | ((cp >> 6) & 0x3F));
        u[2] = (char)(0x80 | (cp & 0x3F));
        jb_append(jb, u, 3);
    } else {
        u[0] = (char)(0xF0 | (cp >> 18));
        u[1] = (char)(0x80 | ((cp >> 12) & 0x3F));
        u[2] = (char)(0x80 | ((cp >> 6) & 0x3F));
        u[3] = (char)(0x80 | (cp & 0x3F));
        jb_append(jb, u, 4);
    }
}

static JavStr *jp_parse_string(JsonParser *jp) {
    if (jp->p >= jp->end || *jp->p != '"') { jp_err(jp, "Expected '\"'."); return jav_rt_str_from_cstr(""); }
    jp_adv(jp);
    JsonBuf jb = { (char *)malloc(32), 0, 32 };
    while (jp->p < jp->end) {
        char c = jp_adv(jp);
        if (c == '"') {
            jb.data[jb.len] = '\0';
            JavStr *res = jav_rt_str_from_len(jb.data, (int64_t)jb.len);
            free(jb.data);
            return res;
        }
        if (c == '\\') {
            if (jp->p >= jp->end) { free(jb.data); jp_err(jp, "Unterminated escape sequence."); return jav_rt_str_from_cstr(""); }
            char e = jp_adv(jp);
            switch (e) {
                case '"':  jb_char(&jb, '"'); break;
                case '\\': jb_char(&jb, '\\'); break;
                case '/':  jb_char(&jb, '/'); break;
                case 'b':  jb_char(&jb, '\b'); break;
                case 'f':  jb_char(&jb, '\f'); break;
                case 'n':  jb_char(&jb, '\n'); break;
                case 'r':  jb_char(&jb, '\r'); break;
                case 't':  jb_char(&jb, '\t'); break;
                case 'u': {
                    if (jp->end - jp->p < 4) { free(jb.data); jp_err(jp, "Invalid \\u escape."); return jav_rt_str_from_cstr(""); }
                    uint32_t cp = 0;
                    for (int i = 0; i < 4; i++) {
                        int hv = hex_val(jp_adv(jp));
                        if (hv < 0) { free(jb.data); jp_err(jp, "Invalid hex digit in \\u escape."); return jav_rt_str_from_cstr(""); }
                        cp = (cp << 4) | (uint32_t)hv;
                    }
                    append_utf8(&jb, cp);
                    break;
                }
                default:
                    free(jb.data);
                    jp_err(jp, "Unknown escape character.");
                    return jav_rt_str_from_cstr("");
            }
        } else {
            jb_char(&jb, c);
        }
    }
    free(jb.data);
    jp_err(jp, "Unterminated string.");
    return jav_rt_str_from_cstr("");
}

static JavBox jp_parse_value(JsonParser *jp, int depth) {
    JavBox none = { JAV_TAG_NONE, 0 };
    if (jp->failed || depth > 128) {
        if (!jp->failed) jp_err(jp, "Maximum nesting depth exceeded.");
        return none;
    }
    jp_ws(jp);
    if (jp->p >= jp->end) { jp_err(jp, "Unexpected end of JSON."); return none; }
    char c = *jp->p;
    if (c == '"') {
        JavStr *s = jp_parse_string(jp);
        JavBox b = { JAV_TAG_STR, (int64_t)(uintptr_t)s };
        return b;
    }
    if (c == '[') {
        jp_adv(jp);
        JavList *list = jav_rt_list_new(4);
        jp_ws(jp);
        if (jp->p < jp->end && *jp->p == ']') {
            jp_adv(jp);
            JavBox b = { JAV_TAG_LIST, (int64_t)(uintptr_t)list };
            return b;
        }
        while (!jp->failed) {
            JavBox item = jp_parse_value(jp, depth + 1);
            if (jp->failed) { jav_rt_list_release(list); return none; }
            jav_rt_list_append(list, item.bits, item.tag);
            jav_rt_release_val(item.bits, item.tag);
            jp_ws(jp);
            if (jp->p < jp->end && *jp->p == ',') { jp_adv(jp); continue; }
            if (jp->p < jp->end && *jp->p == ']') {
                jp_adv(jp);
                JavBox b = { JAV_TAG_LIST, (int64_t)(uintptr_t)list };
                return b;
            }
            jav_rt_list_release(list);
            jp_err(jp, "Expected ',' or ']' in array.");
            return none;
        }
        jav_rt_list_release(list);
        return none;
    }
    if (c == '{') {
        jp_adv(jp);
        JavDict *dict = jav_rt_dict_new(4);
        jp_ws(jp);
        if (jp->p < jp->end && *jp->p == '}') {
            jp_adv(jp);
            JavBox b = { JAV_TAG_DICT, (int64_t)(uintptr_t)dict };
            return b;
        }
        while (!jp->failed) {
            jp_ws(jp);
            JavStr *key = jp_parse_string(jp);
            if (jp->failed) { jav_rt_str_release(key); jav_rt_dict_release(dict); return none; }
            jp_ws(jp);
            if (jp->p >= jp->end || *jp->p != ':') {
                jav_rt_str_release(key); jav_rt_dict_release(dict);
                jp_err(jp, "Expected ':' after dictionary key.");
                return none;
            }
            jp_adv(jp);
            JavBox val = jp_parse_value(jp, depth + 1);
            if (jp->failed) { jav_rt_str_release(key); jav_rt_dict_release(dict); return none; }
            jav_rt_dict_set(dict, (int64_t)(uintptr_t)key, JAV_TAG_STR, val.bits, val.tag, jp->filename, jp->src_line);
            jav_rt_str_release(key);
            jav_rt_release_val(val.bits, val.tag);
            jp_ws(jp);
            if (jp->p < jp->end && *jp->p == ',') { jp_adv(jp); continue; }
            if (jp->p < jp->end && *jp->p == '}') {
                jp_adv(jp);
                JavBox b = { JAV_TAG_DICT, (int64_t)(uintptr_t)dict };
                return b;
            }
            jav_rt_dict_release(dict);
            jp_err(jp, "Expected ',' or '}' in object.");
            return none;
        }
        jav_rt_dict_release(dict);
        return none;
    }
    if (jp->end - jp->p >= 4 && memcmp(jp->p, "true", 4) == 0) {
        for (int i = 0; i < 4; i++) jp_adv(jp);
        JavBox b = { JAV_TAG_BOOL, 1 };
        return b;
    }
    if (jp->end - jp->p >= 5 && memcmp(jp->p, "false", 5) == 0) {
        for (int i = 0; i < 5; i++) jp_adv(jp);
        JavBox b = { JAV_TAG_BOOL, 0 };
        return b;
    }
    if (jp->end - jp->p >= 4 && memcmp(jp->p, "null", 4) == 0) {
        for (int i = 0; i < 4; i++) jp_adv(jp);
        return none;
    }
    if (c == '-' || isdigit((unsigned char)c)) {
        const char *start = jp->p;
        int is_float = 0;
        if (*jp->p == '-') jp_adv(jp);
        while (jp->p < jp->end && isdigit((unsigned char)*jp->p)) jp_adv(jp);
        if (jp->p < jp->end && *jp->p == '.') {
            is_float = 1;
            jp_adv(jp);
            while (jp->p < jp->end && isdigit((unsigned char)*jp->p)) jp_adv(jp);
        }
        if (jp->p < jp->end && (*jp->p == 'e' || *jp->p == 'E')) {
            is_float = 1;
            jp_adv(jp);
            if (jp->p < jp->end && (*jp->p == '+' || *jp->p == '-')) jp_adv(jp);
            while (jp->p < jp->end && isdigit((unsigned char)*jp->p)) jp_adv(jp);
        }
        size_t nlen = (size_t)(jp->p - start);
        char nbuf[128];
        if (nlen == 0 || nlen >= sizeof(nbuf)) { jp_err(jp, "Invalid number."); return none; }
        memcpy(nbuf, start, nlen);
        nbuf[nlen] = '\0';
        if (is_float) {
            JavBox b = { JAV_TAG_F64, f64_to_bits_s(strtod(nbuf, NULL)) };
            return b;
        }
        JavBox b = { JAV_TAG_I64, (int64_t)strtoll(nbuf, NULL, 10) };
        return b;
    }
    jp_err(jp, "Unexpected token.");
    return none;
}

JavBox jav_rt_json_parse_box(JavStr *text, const char *filename, int64_t line) {
    JavBox none = { JAV_TAG_NONE, 0 };
    if (!text) { jav_rt_panic_typed("DataError", "Invalid JSON: empty text.", filename, line); return none; }
    JsonParser jp = { text->data, text->data + text->length, 1, 1, filename, line, 0 };
    JavBox val = jp_parse_value(&jp, 0);
    if (jp.failed) return none;
    jp_ws(&jp);
    if (jp.p < jp.end) {
        jav_rt_release_val(val.bits, val.tag);
        jp_err(&jp, "Unexpected trailing content.");
        return none;
    }
    return val;
}

int64_t jav_rt_json_parse_val(JavStr *text, int64_t expected_tag, const char *filename, int64_t line) {
    JavBox val = jav_rt_json_parse_box(text, filename, line);
    if (expected_tag == JAV_TAG_F64 && val.tag == JAV_TAG_I64) return f64_to_bits_s((double)val.bits);
    return val.bits;
}

int64_t jav_rt_json_read_file_val(JavStr *path, int64_t expected_tag, const char *filename, int64_t line) {
    JavStr *raw = jav_rt_files_read(path, filename, line);
    if (jav_rt_exc_has()) { jav_rt_str_release(raw); return 0; }
    int64_t val = jav_rt_json_parse_val(raw, expected_tag, filename, line);
    jav_rt_str_release(raw);
    return val;
}

int64_t jav_rt_json_write_file(JavStr *path, int64_t bits, int64_t tag, int64_t indent, const char *filename, int64_t line) {
    JavStr *encoded = jav_rt_json_stringify(bits, tag, indent, filename, line);
    if (jav_rt_exc_has()) { jav_rt_str_release(encoded); return 0; }
    int64_t ok = jav_rt_files_write(path, encoded, filename, line);
    jav_rt_str_release(encoded);
    return ok;
}

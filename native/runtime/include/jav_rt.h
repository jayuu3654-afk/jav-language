#ifndef JAV_RT_H
#define JAV_RT_H

#include <stdint.h>

/*
 * JAV Native Runtime ABI v2 (JAV v0.7.0)
 *
 * Stable C ABI called by machine code emitted from JAV's x86-64 backend.
 * Zero Python dependencies.
 *
 * Memory model:
 * - Unboxed scalars (i64, f64, bool, none) live in registers/stack frames.
 * - Static string literals in .rodata carry JAV_IMMORTAL_REF (never freed).
 * - Dynamic JavStr, JavList, and JavDict use reference counting (ARC) with
 *   explicit retain/release emitted by native/ownership/ and double-free traps.
 */

#define JAV_RT_ABI_VERSION 2

#define JAV_TAG_NONE 0
#define JAV_TAG_BOOL 1
#define JAV_TAG_I64  2
#define JAV_TAG_F64  3
#define JAV_TAG_STR  4
#define JAV_TAG_LIST 5
#define JAV_TAG_DICT 6

#define JAV_IMMORTAL_REF INT64_MAX

typedef uint64_t JavHash;

typedef struct JavStr {
    int64_t refcount;
    int64_t length;
    char *data;
} JavStr;

typedef struct JavBox {
    int64_t tag;
    int64_t bits;
} JavBox;

typedef struct JavList {
    int64_t refcount;
    int64_t length;
    int64_t capacity;
    JavBox *items;
} JavList;

#define JAV_ENTRY_EMPTY     0
#define JAV_ENTRY_OCCUPIED  1
#define JAV_ENTRY_TOMBSTONE 2

typedef struct JavDictEntry {
    int64_t state;
    JavHash hash;
    JavBox key;
    JavBox value;
    int64_t prev;
    int64_t next;
} JavDictEntry;

typedef struct JavDict {
    int64_t refcount;
    int64_t length;
    int64_t tombstones;
    int64_t capacity;
    int64_t head;
    int64_t tail;
    JavDictEntry *entries;
} JavDict;

/* Lifecycle & diagnostics */
int64_t jav_rt_abi_version(void);
void    jav_rt_init(void);
void    jav_rt_shutdown(void);
int64_t jav_rt_live_allocs(void);
int64_t jav_rt_total_allocs(void);
int64_t jav_rt_total_frees(void);
int64_t jav_rt_peak_allocs(void);
void    jav_rt_print_stats(void);

/* Errors (print exact JAV format to stderr and exit(1)) */
void jav_rt_panic(const char *msg, const char *filename, int64_t line);
void jav_rt_panic_div_zero(const char *filename, int64_t line);
void jav_rt_panic_mod_zero(const char *filename, int64_t line);
void jav_rt_check_repeat(int64_t count, const char *filename, int64_t line);

/* Math helpers */
int64_t jav_rt_mod_i64(int64_t a, int64_t b, const char *filename, int64_t line);
int64_t jav_rt_pow_i64(int64_t base, int64_t exp, const char *filename, int64_t line);
double  jav_rt_mod_f64(double a, double b, const char *filename, int64_t line);
double  jav_rt_pow_f64(double base, double exp);
int64_t jav_rt_abs_i64(int64_t v);
double  jav_rt_abs_f64(double v);

/* Strings (refcounted) */
JavStr *jav_rt_str_from_cstr(const char *cstr);
JavStr *jav_rt_str_retain(JavStr *s);
void    jav_rt_str_release(JavStr *s);
JavStr *jav_rt_str_concat(int64_t a_bits, int64_t a_tag, int64_t b_bits, int64_t b_tag);
JavStr *jav_rt_str_repeat(JavStr *s, int64_t count);
int64_t jav_rt_str_len(JavStr *s);
JavStr *jav_rt_str_get(JavStr *s, int64_t index, const char *filename, int64_t line);
int64_t jav_rt_str_eq(JavStr *a, JavStr *b);
int64_t jav_rt_str_cmp(JavStr *a, JavStr *b);
int64_t jav_rt_str_contains(JavStr *haystack, JavStr *needle);
JavStr *jav_rt_str_upper(JavStr *s);
JavStr *jav_rt_str_lower(JavStr *s);
JavStr *jav_rt_str_trim(JavStr *s);
JavStr *jav_rt_to_text(int64_t bits, int64_t tag);
JavStr *jav_rt_type_of(int64_t tag);
int64_t jav_rt_to_bool(int64_t bits, int64_t tag);

/* Lists (refcounted dynamic array of tagged JavBox values) */
JavList *jav_rt_list_new(int64_t capacity);
JavList *jav_rt_list_retain(JavList *list);
void     jav_rt_list_release(JavList *list);
void     jav_rt_list_append(JavList *list, int64_t bits, int64_t tag);
int64_t  jav_rt_list_pop(JavList *list, int64_t expected_tag, const char *filename, int64_t line);
int64_t  jav_rt_list_len(JavList *list);
int64_t  jav_rt_list_get(JavList *list, int64_t index, int64_t expected_tag, const char *filename, int64_t line);
void     jav_rt_list_set(JavList *list, int64_t index, int64_t bits, int64_t tag, const char *filename, int64_t line);
int64_t  jav_rt_list_contains(JavList *list, int64_t bits, int64_t tag);

/* Dictionaries (refcounted open-addressing hash table) */
JavDict *jav_rt_dict_new(int64_t capacity);
JavDict *jav_rt_dict_retain(JavDict *dict);
void     jav_rt_dict_release(JavDict *dict);
void     jav_rt_dict_set(JavDict *dict, int64_t key_bits, int64_t key_tag, int64_t val_bits, int64_t val_tag, const char *filename, int64_t line);
int64_t  jav_rt_dict_get(JavDict *dict, int64_t key_bits, int64_t key_tag, int64_t expected_tag, const char *filename, int64_t line);
int64_t  jav_rt_dict_contains(JavDict *dict, int64_t key_bits, int64_t key_tag, const char *filename, int64_t line);
int64_t  jav_rt_dict_remove(JavDict *dict, int64_t key_bits, int64_t key_tag, const char *filename, int64_t line);
void     jav_rt_dict_clear(JavDict *dict);
int64_t  jav_rt_dict_len(JavDict *dict);
JavList *jav_rt_dict_keys(JavDict *dict);
JavList *jav_rt_dict_values(JavDict *dict);

/* I/O */
void    jav_rt_show_item(int64_t bits, int64_t tag);
void    jav_rt_show_sep(void);
void    jav_rt_show_nl(void);
JavStr *jav_rt_ask(JavStr *prompt);

/* Reference-count helpers dispatched by tag (safe no-op on NULL / immortal) */
void jav_rt_retain_val(int64_t bits, int64_t tag);
void jav_rt_release_val(int64_t bits, int64_t tag);

#endif

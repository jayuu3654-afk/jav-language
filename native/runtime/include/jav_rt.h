#ifndef JAV_RT_H
#define JAV_RT_H

#include <stdint.h>

/*
 * JAV Native Runtime ABI v4 (JAV v0.9.0)
 *
 * Stable C ABI called by machine code emitted from JAV's x86-64 and ARM64 backends.
 * Zero Python dependencies.
 *
 * Changes from ABI v3 -> v4:
 * - Adds JAV_TAG_TASK = 9 (JavTask cooperative async scheduler + nonblocking HTTP tasks)
 * - Adds native random (deterministic PRNG + separate OS CSPRNG), time (UTC + monotonic),
 *   UTF-8-aware text module, native POSIX+OpenSSL HTTP/HTTPS (sync + async, SSRF defense),
 *   and native `expect` assertion helpers.
 */

#define JAV_RT_ABI_VERSION 4

#define JAV_TAG_NONE    0
#define JAV_TAG_BOOL    1
#define JAV_TAG_I64     2
#define JAV_TAG_F64     3
#define JAV_TAG_STR     4
#define JAV_TAG_LIST    5
#define JAV_TAG_DICT    6
#define JAV_TAG_CLOSURE 7
#define JAV_TAG_CELL    8
#define JAV_TAG_TASK    9

#define JAV_IMMORTAL_REF INT64_MAX

typedef uint64_t JavHash;

typedef struct JavBox {
    int64_t tag;
    int64_t bits;
} JavBox;

/* Intrusive GC tracking header for cyclic-capable objects */
typedef struct JavGCHeader {
    int64_t refcount;
    int64_t gc_refs;
    int64_t gc_kind;    /* LIST | DICT | CLOSURE | CELL | TASK */
    int64_t gc_state;   /* 0=normal, 1=live, 2=dying */
    struct JavGCHeader *gc_prev;
    struct JavGCHeader *gc_next;
} JavGCHeader;

typedef struct JavStr {
    int64_t refcount;
    int64_t length;
    char *data;
} JavStr;

typedef struct JavList {
    JavGCHeader gc;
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
    JavGCHeader gc;
    int64_t length;
    int64_t tombstones;
    int64_t capacity;
    int64_t head;
    int64_t tail;
    JavDictEntry *entries;
} JavDict;

typedef struct JavCell {
    JavGCHeader gc;
    JavBox value;
} JavCell;

typedef struct JavClosure {
    JavGCHeader gc;
    void *fn_ptr;
    int64_t env_len;
    JavBox *env;
} JavClosure;

/* Cooperative async task states */
#define JAV_TASK_PENDING   0
#define JAV_TASK_RUNNING   1
#define JAV_TASK_COMPLETED 2
#define JAV_TASK_FAILED    3
#define JAV_TASK_CANCELLED 4

typedef struct JavTask JavTask;
typedef int64_t (*JavTaskStepFn)(JavTask *task);

struct JavTask {
    JavGCHeader gc;
    int64_t state;
    int64_t cancelled;
    JavTaskStepFn step_fn;
    void *user_ctx;
    void (*cleanup_fn)(void *ctx);
    JavBox result;
    JavStr *exc_type;
    JavStr *exc_msg;
    int wait_fd;
    short wait_events;     /* POLLIN / POLLOUT */
    int64_t wake_at_ms;    /* monotonic deadline for timer/timeout (0 = none) */
};

typedef struct JavGCStats {
    int64_t enabled;
    int64_t cycles;
    int64_t candidates;
    int64_t collected;
    double  last_ms;
    double  total_ms;
} JavGCStats;

/* Lifecycle & diagnostics */
int64_t    jav_rt_abi_version(void);
void       jav_rt_init(void);
void       jav_rt_shutdown(void);
int64_t    jav_rt_live_allocs(void);
int64_t    jav_rt_live_str(void);
int64_t    jav_rt_live_list(void);
int64_t    jav_rt_live_dict(void);
int64_t    jav_rt_live_closure(void);
int64_t    jav_rt_live_cell(void);
int64_t    jav_rt_live_task(void);
int64_t    jav_rt_total_allocs(void);
int64_t    jav_rt_total_frees(void);
int64_t    jav_rt_peak_allocs(void);
void       jav_rt_print_stats(void);

/* Trial-deletion cycle GC */
int64_t    jav_rt_gc_collect(void);
JavGCStats jav_rt_gc_stats(void);
void       jav_rt_gc_enable(void);
void       jav_rt_gc_disable(void);
void       jav_rt_gc_print_stats(void);

/* Internal GC helpers shared with jav_async.c */
void jav_rt_gc_track_obj(JavGCHeader *hdr, int64_t kind);
void jav_rt_gc_untrack_obj(JavGCHeader *hdr);
void jav_rt_record_alloc_obj(int64_t tag);
void jav_rt_record_free_obj(int64_t tag);

/* Explicit exception handling (zero setjmp/longjmp; ARC-safe unwinding) */
void    jav_rt_try_push(void);
void    jav_rt_try_pop(void);
int64_t jav_rt_exc_has(void);
JavStr *jav_rt_exc_message(void);
JavStr *jav_rt_exc_type(void);
void    jav_rt_exc_clear(void);
void    jav_rt_exc_set(const char *exc_type, const char *msg, const char *filename, int64_t line);
void    jav_rt_exc_rethrow(void);

/* Errors */
void jav_rt_panic(const char *msg, const char *filename, int64_t line);
void jav_rt_panic_typed(const char *exc_type, const char *msg, const char *filename, int64_t line);
void jav_rt_panic_div_zero(const char *filename, int64_t line);
void jav_rt_panic_mod_zero(const char *filename, int64_t line);
void jav_rt_check_repeat(int64_t count, const char *filename, int64_t line);

/* Math helpers & native math module */
int64_t jav_rt_mod_i64(int64_t a, int64_t b, const char *filename, int64_t line);
int64_t jav_rt_pow_i64(int64_t base, int64_t exp, const char *filename, int64_t line);
double  jav_rt_mod_f64(double a, double b, const char *filename, int64_t line);
double  jav_rt_pow_f64(double base, double exp);
int64_t jav_rt_abs_i64(int64_t v);
double  jav_rt_abs_f64(double v);
double  jav_rt_math_sqrt(double v, const char *filename, int64_t line);
double  jav_rt_math_pow(double base, double exp, const char *filename, int64_t line);
int64_t jav_rt_math_floor(double v);
int64_t jav_rt_math_ceil(double v);
double  jav_rt_math_round(double v, int64_t digits);
double  jav_rt_math_sin(double v);
double  jav_rt_math_cos(double v);
double  jav_rt_math_tan(double v);
double  jav_rt_math_log(double v, const char *filename, int64_t line);
double  jav_rt_math_exp(double v);
double  jav_rt_math_min(double a, double b);
double  jav_rt_math_max(double a, double b);

/* Strings & UTF-8 text module */
JavStr  *jav_rt_str_from_cstr(const char *cstr);
JavStr  *jav_rt_str_from_len(const char *data, int64_t len);
JavStr  *jav_rt_str_retain(JavStr *s);
void     jav_rt_str_release(JavStr *s);
JavStr  *jav_rt_str_concat(int64_t a_bits, int64_t a_tag, int64_t b_bits, int64_t b_tag);
JavStr  *jav_rt_str_repeat(JavStr *s, int64_t count);
int64_t  jav_rt_str_len(JavStr *s);
JavStr  *jav_rt_str_get(JavStr *s, int64_t index, const char *filename, int64_t line);
int64_t  jav_rt_str_eq(JavStr *a, JavStr *b);
int64_t  jav_rt_str_cmp(JavStr *a, JavStr *b);
int64_t  jav_rt_str_contains(JavStr *haystack, JavStr *needle);
int64_t  jav_rt_str_starts_with(JavStr *s, JavStr *prefix);
int64_t  jav_rt_str_ends_with(JavStr *s, JavStr *suffix);
JavStr  *jav_rt_str_upper(JavStr *s);
JavStr  *jav_rt_str_lower(JavStr *s);
JavStr  *jav_rt_str_trim(JavStr *s);
JavStr  *jav_rt_str_replace(JavStr *s, JavStr *old_sub, JavStr *new_sub);
JavList *jav_rt_str_split(JavStr *s, JavStr *sep);
JavStr  *jav_rt_str_join(JavList *items, JavStr *sep);
int64_t  jav_rt_text_is_valid_utf8(JavStr *s);
int64_t  jav_rt_text_char_len(JavStr *s, const char *filename, int64_t line);
JavStr  *jav_rt_text_substring(JavStr *s, int64_t start, int64_t end, const char *filename, int64_t line);
int64_t  jav_rt_text_find(JavStr *s, JavStr *sub);
int64_t  jav_rt_text_count(JavStr *s, JavStr *sub);
JavStr  *jav_rt_to_text(int64_t bits, int64_t tag);
JavStr  *jav_rt_type_of(int64_t tag);
int64_t  jav_rt_to_bool(int64_t bits, int64_t tag);
int64_t  jav_rt_to_i64(int64_t bits, int64_t tag, const char *filename, int64_t line);
double   jav_rt_to_f64(int64_t bits, int64_t tag, const char *filename, int64_t line);

/* Lists */
JavList *jav_rt_list_new(int64_t capacity);
JavList *jav_rt_list_retain(JavList *list);
void     jav_rt_list_release(JavList *list);
void     jav_rt_list_append(JavList *list, int64_t bits, int64_t tag);
int64_t  jav_rt_list_pop(JavList *list, int64_t expected_tag, const char *filename, int64_t line);
int64_t  jav_rt_list_len(JavList *list);
int64_t  jav_rt_list_get(JavList *list, int64_t index, int64_t expected_tag, const char *filename, int64_t line);
void     jav_rt_list_set(JavList *list, int64_t index, int64_t bits, int64_t tag, const char *filename, int64_t line);
int64_t  jav_rt_list_contains(JavList *list, int64_t bits, int64_t tag);

/* Dictionaries */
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

/* Mutable capture cells & closures */
JavCell    *jav_rt_cell_new(int64_t bits, int64_t tag);
JavCell    *jav_rt_cell_retain(JavCell *cell);
void        jav_rt_cell_release(JavCell *cell);
void        jav_rt_cell_set(JavCell *cell, int64_t bits, int64_t tag);
int64_t     jav_rt_cell_get(JavCell *cell);
JavClosure *jav_rt_closure_new(void *fn_ptr, int64_t env_len);
JavClosure *jav_rt_closure_retain(JavClosure *cl);
void        jav_rt_closure_release(JavClosure *cl);
void        jav_rt_closure_set_env(JavClosure *cl, int64_t index, int64_t bits, int64_t tag);
int64_t     jav_rt_closure_get_env(JavClosure *cl, int64_t index);
void       *jav_rt_closure_fn_ptr(JavClosure *cl);

/* Cooperative Async Scheduler & Tasks (jav_async.c) */
JavTask *jav_rt_task_new(JavTaskStepFn step_fn, void *user_ctx, void (*cleanup_fn)(void *ctx));
JavTask *jav_rt_task_retain(JavTask *task);
void     jav_rt_task_release(JavTask *task);
void     jav_rt_task_complete(JavTask *task, int64_t bits, int64_t tag);
void     jav_rt_task_fail(JavTask *task, const char *exc_type, const char *msg);
void     jav_rt_task_cancel(JavTask *task);
int64_t  jav_rt_task_state(JavTask *task);
int64_t  jav_rt_task_is_done(JavTask *task);
JavTask *jav_rt_task_from_closure(JavClosure *cl);
JavTask *jav_rt_task_spawn(JavTask *task);
void     jav_rt_scheduler_step(void);
void     jav_rt_scheduler_drain(void);
int64_t  jav_rt_task_await(JavTask *task, int64_t expected_tag, const char *filename, int64_t line);
JavTask *jav_rt_sleep_async(double seconds);
void     jav_rt_scheduler_shutdown(void);

/* Native random module (PRNG + separate OS CSPRNG) */
void    jav_rt_random_seed(int64_t seed);
double  jav_rt_random_f64(void);
int64_t jav_rt_random_randint(int64_t low, int64_t high, const char *filename, int64_t line);
double  jav_rt_random_uniform(double low, double high, const char *filename, int64_t line);
int64_t jav_rt_random_choice(JavList *list, int64_t expected_tag, const char *filename, int64_t line);
JavList *jav_rt_random_shuffle(JavList *list);
int64_t jav_rt_random_secure_i64(int64_t low, int64_t high, const char *filename, int64_t line);

/* Native time module (UTC + monotonic) */
double  jav_rt_time_now(void);
double  jav_rt_time_monotonic_ms(void);
void    jav_rt_time_sleep(double seconds, const char *filename, int64_t line);
double  jav_rt_time_to_ms(double seconds);
double  jav_rt_time_to_sec(double ms);
int64_t jav_rt_time_year(void);
int64_t jav_rt_time_month(void);
int64_t jav_rt_time_day(void);
JavStr *jav_rt_time_formatted_utc(JavStr *fmt);
double  jav_rt_time_parse_utc(JavStr *text, JavStr *fmt, const char *filename, int64_t line);

/* Native sandboxed Files module */
int64_t  jav_rt_files_exists(JavStr *path, const char *filename, int64_t line);
int64_t  jav_rt_files_is_file(JavStr *path, const char *filename, int64_t line);
int64_t  jav_rt_files_is_dir(JavStr *path, const char *filename, int64_t line);
int64_t  jav_rt_files_size(JavStr *path, const char *filename, int64_t line);
JavStr  *jav_rt_files_read(JavStr *path, const char *filename, int64_t line);
int64_t  jav_rt_files_write(JavStr *path, JavStr *content, const char *filename, int64_t line);
int64_t  jav_rt_files_append(JavStr *path, JavStr *content, const char *filename, int64_t line);
int64_t  jav_rt_files_delete(JavStr *path, const char *filename, int64_t line);
int64_t  jav_rt_files_make_dir(JavStr *path, const char *filename, int64_t line);
JavList *jav_rt_files_list_dir(JavStr *path, const char *filename, int64_t line);

/* Native pure-C11 JSON module */
JavBox   jav_rt_json_parse_box(JavStr *text, const char *filename, int64_t line);
int64_t  jav_rt_json_parse_val(JavStr *text, int64_t expected_tag, const char *filename, int64_t line);
JavStr  *jav_rt_json_stringify(int64_t bits, int64_t tag, int64_t indent, const char *filename, int64_t line);
int64_t  jav_rt_json_read_file_val(JavStr *path, int64_t expected_tag, const char *filename, int64_t line);
int64_t  jav_rt_json_write_file(JavStr *path, int64_t bits, int64_t tag, int64_t indent, const char *filename, int64_t line);

/* Native POSIX + OpenSSL HTTP/HTTPS module (sync + nonblocking async tasks) */
JavDict *jav_rt_http_get(JavStr *url, JavDict *headers, double timeout_sec, const char *filename, int64_t line);
JavDict *jav_rt_http_post(JavStr *url, JavStr *body, JavDict *headers, double timeout_sec, const char *filename, int64_t line);
JavDict *jav_rt_http_post_json(JavStr *url, int64_t bits, int64_t tag, JavDict *headers, double timeout_sec, const char *filename, int64_t line);
JavTask *jav_rt_http_get_async(JavStr *url, JavDict *headers, double timeout_sec, const char *filename, int64_t line);
JavTask *jav_rt_http_post_async(JavStr *url, JavStr *body, JavDict *headers, double timeout_sec, const char *filename, int64_t line);

/* Native expect assertions */
void jav_rt_expect_eq(int64_t a_bits, int64_t a_tag, int64_t b_bits, int64_t b_tag, const char *filename, int64_t line);
void jav_rt_expect_neq(int64_t a_bits, int64_t a_tag, int64_t b_bits, int64_t b_tag, const char *filename, int64_t line);
void jav_rt_expect_bool(int64_t val, int64_t expected, const char *filename, int64_t line);
void jav_rt_expect_none(int64_t tag, const char *filename, int64_t line);

/* I/O */
void    jav_rt_show_item(int64_t bits, int64_t tag);
void    jav_rt_show_sep(void);
void    jav_rt_show_nl(void);
JavStr *jav_rt_ask(JavStr *prompt);

/* Reference-count helpers dispatched by tag */
void jav_rt_retain_val(int64_t bits, int64_t tag);
void jav_rt_release_val(int64_t bits, int64_t tag);
int64_t jav_rt_values_equal(int64_t a_bits, int64_t a_tag, int64_t b_bits, int64_t b_tag);

/* Shared internal helper */
JavStr *jav_rt_format_value(int64_t bits, int64_t tag, int nested);

#endif

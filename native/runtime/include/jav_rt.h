#ifndef JAV_RT_H
#define JAV_RT_H

#include <stdint.h>

/*
 * JAV Native Runtime ABI v9 (JAV v1.4.0)
 *
 * Stable C ABI called by machine code emitted from JAV's x86-64 and ARM64 backends.
 * Zero Python dependencies.
 *
 * Changes from ABI v8 -> v9:
 * - Adds backend-independent native GUI handles (Qt 6.8.2 backend loaded dynamically
 *   from libjav_gui_qt6.so; non-GUI executables link zero Qt libraries):
 *   JAV_TAG_GUI_WINDOW = 27 (JavGuiWindow*), JAV_TAG_GUI_WIDGET = 28 (JavGuiWidget*),
 *   JAV_TAG_GUI_LAYOUT = 29 (JavGuiLayout*), JAV_TAG_GUI_CANVAS = 30 (JavGuiCanvas*).
 * - All existing tags 0..26 and non-GUI link flags remain unchanged.
 */

#define JAV_RT_ABI_VERSION 9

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
#define JAV_TAG_CHANNEL 10
#define JAV_TAG_MUTEX   11
#define JAV_TAG_SEM     12
#define JAV_TAG_PTR     13
#define JAV_TAG_FFI_LIB 14
#define JAV_TAG_FFI_FN  15
#define JAV_TAG_THREAD     16
#define JAV_TAG_TMUTEX     17
#define JAV_TAG_TSEM       18
#define JAV_TAG_TCHAN      19
#define JAV_TAG_ATOMIC_I64 20
#define JAV_TAG_SOCKET     21
#define JAV_TAG_WS         22
#define JAV_TAG_DB         23
#define JAV_TAG_DB_STMT    24
#define JAV_TAG_IPC_PIPE   25
#define JAV_TAG_SHM        26
#define JAV_TAG_GUI_WINDOW 27
#define JAV_TAG_GUI_WIDGET 28
#define JAV_TAG_GUI_LAYOUT 29
#define JAV_TAG_GUI_CANVAS 30

#define JAV_PTR_BORROWED 0
#define JAV_PTR_OWNED    1
#define JAV_PTR_EXTERNAL 2

#define JAV_FFI_INVALID  -1
#define JAV_FFI_VOID      0
#define JAV_FFI_I64       1
#define JAV_FFI_I32       2
#define JAV_FFI_BOOL      3
#define JAV_FFI_F64       4
#define JAV_FFI_CSTR      5
#define JAV_FFI_PTR       6
#define JAV_FFI_MAX_ARGS  6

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
    int64_t step_state;    /* state-machine index for async function frames */
    JavClosure *frame;     /* GC-tracked captured params/locals for async fn */
    JavTask *wait_task;    /* child task currently awaited (cooperative suspension) */
};

typedef struct JavSendWaiter {
    JavBox value;
    JavTask *task;
} JavSendWaiter;

typedef struct JavChannel {
    JavGCHeader gc;
    int64_t capacity;      /* 0 = unbounded FIFO, > 0 = bounded */
    int64_t closed;
    JavBox *buf;
    int64_t buf_len;
    int64_t buf_cap;
    JavSendWaiter *send_waiters;
    int64_t send_len;
    int64_t send_cap;
    JavTask **recv_waiters;
    int64_t recv_len;
    int64_t recv_cap;
} JavChannel;

typedef struct JavMutex {
    JavGCHeader gc;
    int64_t locked;
    JavTask **waiters;
    int64_t wait_len;
    int64_t wait_cap;
} JavMutex;

typedef struct JavSemaphore {
    JavGCHeader gc;
    int64_t count;
    JavTask **waiters;
    int64_t wait_len;
    int64_t wait_cap;
} JavSemaphore;

typedef struct JavPtr {
    JavGCHeader gc;
    void *addr;
    int64_t byte_size;
    int64_t ownership;     /* JAV_PTR_BORROWED | OWNED | EXTERNAL */
    int64_t freed;
} JavPtr;

typedef struct JavFfiLib {
    JavGCHeader gc;
    void *handle;
    JavStr *path;
    int64_t closed;
} JavFfiLib;

typedef struct JavFfiFn {
    JavGCHeader gc;
    JavFfiLib *lib;
    void *fn_ptr;
    JavStr *name;
    int ret_type;
    int64_t param_count;
    int param_types[JAV_FFI_MAX_ARGS];
} JavFfiFn;

typedef struct JavThreadHandle JavThreadHandle;
typedef struct JavTMutex JavTMutex;
typedef struct JavTSem JavTSem;
typedef struct JavTChan JavTChan;
typedef struct JavAtomicI64 JavAtomicI64;
typedef struct JavSocket JavSocket;
typedef struct JavWebSocket JavWebSocket;
typedef struct JavDB JavDB;
typedef struct JavDBStmt JavDBStmt;
typedef struct JavIpcPipe JavIpcPipe;
typedef struct JavShm JavShm;
typedef struct JavGuiWindow JavGuiWindow;
typedef struct JavGuiWidget JavGuiWidget;
typedef struct JavGuiLayout JavGuiLayout;
typedef struct JavGuiCanvas JavGuiCanvas;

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
int64_t    jav_rt_live_channel(void);
int64_t    jav_rt_live_mutex(void);
int64_t    jav_rt_live_sem(void);
int64_t    jav_rt_live_ptr(void);
int64_t    jav_rt_live_ffi(void);
int64_t    jav_rt_live_thread(void);
int64_t    jav_rt_live_sync(void);
int64_t    jav_rt_live_atomic(void);
int64_t    jav_rt_live_socket(void);
int64_t    jav_rt_live_ws(void);
int64_t    jav_rt_live_db(void);
int64_t    jav_rt_live_ipc(void);
int64_t    jav_rt_live_gui(void);
int64_t    jav_rt_gc_deferred(void);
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
void jav_rt_worker_enter(void);
void jav_rt_worker_leave(void);
int64_t jav_rt_active_workers(void);
int64_t jav_rt_is_sendable_tag(int64_t tag);

/* Native atomic refcount helpers (TSan-clean) */
static inline int64_t jav_rc_load(int64_t *rc) { return __atomic_load_n(rc, __ATOMIC_ACQUIRE); }
static inline int64_t jav_rc_inc(int64_t *rc)  { return __atomic_add_fetch(rc, 1, __ATOMIC_RELAXED); }
static inline int64_t jav_rc_dec(int64_t *rc)  { return __atomic_sub_fetch(rc, 1, __ATOMIC_ACQ_REL); }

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
JavTask    *jav_rt_task_new(JavTaskStepFn step_fn, void *user_ctx, void (*cleanup_fn)(void *ctx));
JavTask    *jav_rt_task_retain(JavTask *task);
void        jav_rt_task_release(JavTask *task);
void        jav_rt_task_complete(JavTask *task, int64_t bits, int64_t tag);
void        jav_rt_task_fail(JavTask *task, const char *exc_type, const char *msg);
void        jav_rt_task_fail_from_exc(JavTask *task);
int64_t     jav_rt_task_cancel(JavTask *task);
int64_t     jav_rt_task_is_cancelled(JavTask *task);
int64_t     jav_rt_task_state(JavTask *task);
JavStr     *jav_rt_task_state_name(JavTask *task);
int64_t     jav_rt_task_is_done(JavTask *task);
JavTask    *jav_rt_task_from_closure(JavClosure *cl);
JavTask    *jav_rt_async_task_new(JavTaskStepFn step_fn, JavClosure *frame);
void        jav_rt_task_set_step_state(JavTask *task, int64_t state);
int64_t     jav_rt_task_get_step_state(JavTask *task);
JavClosure *jav_rt_task_get_frame(JavTask *task);
void        jav_rt_task_yield_on(JavTask *task, JavTask *sub_task, int64_t next_state);
int64_t     jav_rt_task_take_wait_result(JavTask *task, int64_t expected_tag, const char *filename, int64_t line);
JavTask    *jav_rt_task_spawn(JavTask *task);
void        jav_rt_scheduler_step(void);
void        jav_rt_scheduler_drain(void);
int64_t     jav_rt_task_await(JavTask *task, int64_t expected_tag, const char *filename, int64_t line);
JavTask    *jav_rt_sleep_async(double seconds);
void        jav_rt_scheduler_shutdown(void);

/* Cooperative Channels, Mutexes, Semaphores (single-threaded scheduler; NOT OS threads) */
JavChannel   *jav_rt_channel_new(int64_t capacity, const char *filename, int64_t line);
JavChannel   *jav_rt_channel_retain(JavChannel *ch);
void          jav_rt_channel_release(JavChannel *ch);
JavTask      *jav_rt_channel_send(JavChannel *ch, int64_t bits, int64_t tag, const char *filename, int64_t line);
int64_t       jav_rt_channel_try_send(JavChannel *ch, int64_t bits, int64_t tag, const char *filename, int64_t line);
JavTask      *jav_rt_channel_receive(JavChannel *ch, const char *filename, int64_t line);
int64_t       jav_rt_channel_close(JavChannel *ch);
int64_t       jav_rt_channel_is_closed(JavChannel *ch);
int64_t       jav_rt_channel_len(JavChannel *ch);

JavMutex     *jav_rt_mutex_new(void);
JavMutex     *jav_rt_mutex_retain(JavMutex *m);
void          jav_rt_mutex_release(JavMutex *m);
JavTask      *jav_rt_mutex_lock(JavMutex *m);
int64_t       jav_rt_mutex_unlock(JavMutex *m, const char *filename, int64_t line);
int64_t       jav_rt_mutex_is_locked(JavMutex *m);

JavSemaphore *jav_rt_sem_new(int64_t initial, const char *filename, int64_t line);
JavSemaphore *jav_rt_sem_retain(JavSemaphore *s);
void          jav_rt_sem_release(JavSemaphore *s);
JavTask      *jav_rt_sem_acquire(JavSemaphore *s);
int64_t       jav_rt_sem_release_permit(JavSemaphore *s);
int64_t       jav_rt_sem_available(JavSemaphore *s);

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

/* Controlled Native Pointers & C FFI (jav_sys.c) */
JavPtr    *jav_rt_ptr_new(void *addr, int64_t byte_size, int64_t ownership);
JavPtr    *jav_rt_ptr_retain(JavPtr *p);
void       jav_rt_ptr_release(JavPtr *p);
JavPtr    *jav_rt_ptr_null(void);
JavPtr    *jav_rt_ptr_alloc(int64_t byte_size, const char *filename, int64_t line);
int64_t    jav_rt_ptr_free(JavPtr *p, const char *filename, int64_t line);
int64_t    jav_rt_ptr_is_null(JavPtr *p);
int64_t    jav_rt_ptr_size(JavPtr *p);
JavStr    *jav_rt_ptr_ownership(JavPtr *p);
int64_t    jav_rt_ptr_read_i64(JavPtr *p, int64_t offset, const char *filename, int64_t line);
int64_t    jav_rt_ptr_write_i64(JavPtr *p, int64_t offset, int64_t val, const char *filename, int64_t line);
double     jav_rt_ptr_read_f64(JavPtr *p, int64_t offset, const char *filename, int64_t line);
int64_t    jav_rt_ptr_write_f64(JavPtr *p, int64_t offset, double val, const char *filename, int64_t line);
int64_t    jav_rt_ptr_write_text(JavPtr *p, JavStr *text, const char *filename, int64_t line);
JavStr    *jav_rt_ptr_read_text(JavPtr *p, int64_t max_len, const char *filename, int64_t line);

JavFfiLib *jav_rt_ffi_load(JavStr *path, const char *filename, int64_t line);
JavFfiLib *jav_rt_ffi_lib_retain(JavFfiLib *lib);
void       jav_rt_ffi_lib_release(JavFfiLib *lib);
int64_t    jav_rt_ffi_close(JavFfiLib *lib);
int64_t    jav_rt_ffi_has_symbol(JavFfiLib *lib, JavStr *sym_name);
JavFfiFn  *jav_rt_ffi_function(JavFfiLib *lib, JavStr *sym_name, JavStr *ret_type_str, JavList *param_types_list, const char *filename, int64_t line);
JavFfiFn  *jav_rt_ffi_fn_retain(JavFfiFn *fn);
void       jav_rt_ffi_fn_release(JavFfiFn *fn);
int64_t    jav_rt_ffi_call(JavFfiFn *fn, JavList *args, int64_t expected_tag, const char *filename, int64_t line);

/* OS, Environment, Process, Platform & System Modules (jav_sys.c) */
JavStr  *jav_rt_os_name(void);
JavStr  *jav_rt_os_arch(void);
JavStr  *jav_rt_os_abi(void);
int64_t  jav_rt_os_is_linux(void);
int64_t  jav_rt_os_pid(void);
int64_t  jav_rt_os_cpu_count(void);
int64_t  jav_rt_os_page_size(void);
JavStr  *jav_rt_os_cwd(void);
JavStr  *jav_rt_os_hostname(void);
JavStr  *jav_rt_env_get(JavStr *name, JavStr *default_val);
int64_t  jav_rt_env_has(JavStr *name);
int64_t  jav_rt_env_set(JavStr *name, JavStr *value, const char *filename, int64_t line);
JavList *jav_rt_env_keys(void);
JavDict *jav_rt_os_stat(JavStr *path, const char *filename, int64_t line);
JavDict *jav_rt_system_info(void);
JavDict *jav_rt_proc_run(JavStr *program, JavList *args, double timeout_sec, const char *filename, int64_t line);
void     jav_rt_proc_exit(int64_t code);

/* Native POSIX OS Threading, Sync Primitives & Cross-Thread Channels (jav_thread.c) */
JavThreadHandle *jav_rt_thread_spawn_fn(void *fn_ptr, int64_t ret_tag, const char *filename, int64_t line);
JavThreadHandle *jav_rt_thread_spawn_fn1(void *fn_ptr, int64_t arg_bits, int64_t arg_tag, int64_t ret_tag, const char *filename, int64_t line);
JavThreadHandle *jav_rt_thread_retain(JavThreadHandle *h);
void             jav_rt_thread_release(JavThreadHandle *h);
int64_t          jav_rt_thread_join(JavThreadHandle *h, int64_t expected_tag, const char *filename, int64_t line);
int64_t          jav_rt_thread_detach(JavThreadHandle *h, const char *filename, int64_t line);
int64_t          jav_rt_thread_is_alive(JavThreadHandle *h);
int64_t          jav_rt_thread_current_id(void);
void             jav_rt_thread_sleep_ms(int64_t ms, const char *filename, int64_t line);

JavTMutex       *jav_rt_tmutex_new(void);
JavTMutex       *jav_rt_tmutex_retain(JavTMutex *m);
void             jav_rt_tmutex_release(JavTMutex *m);
int64_t          jav_rt_tmutex_acquire(JavTMutex *m, const char *filename, int64_t line);
int64_t          jav_rt_tmutex_try_acquire(JavTMutex *m);
int64_t          jav_rt_tmutex_release_lock(JavTMutex *m, const char *filename, int64_t line);

JavTSem         *jav_rt_tsem_new(int64_t initial, const char *filename, int64_t line);
JavTSem         *jav_rt_tsem_retain(JavTSem *s);
void             jav_rt_tsem_release(JavTSem *s);
int64_t          jav_rt_tsem_acquire(JavTSem *s);
int64_t          jav_rt_tsem_post(JavTSem *s);
int64_t          jav_rt_tsem_available(JavTSem *s);

JavTChan        *jav_rt_tchan_new(void);
JavTChan        *jav_rt_tchan_retain(JavTChan *ch);
void             jav_rt_tchan_release(JavTChan *ch);
int64_t          jav_rt_tchan_send(JavTChan *ch, int64_t bits, int64_t tag, const char *filename, int64_t line);
int64_t          jav_rt_tchan_receive(JavTChan *ch, int64_t expected_tag, const char *filename, int64_t line);
JavDict         *jav_rt_tchan_try_receive(JavTChan *ch, const char *filename, int64_t line);
int64_t          jav_rt_tchan_close(JavTChan *ch);
int64_t          jav_rt_tchan_is_closed(JavTChan *ch);

/* Native Atomic 64-bit Integer (JAV v1.3.0, ABI v8 — seq_cst, Sendable) */
JavAtomicI64 *jav_rt_atomic_i64_new(int64_t initial);
JavAtomicI64 *jav_rt_atomic_i64_retain(JavAtomicI64 *a);
void          jav_rt_atomic_i64_release(JavAtomicI64 *a);
int64_t       jav_rt_atomic_i64_load(JavAtomicI64 *a);
int64_t       jav_rt_atomic_i64_store(JavAtomicI64 *a, int64_t val);
int64_t       jav_rt_atomic_i64_exchange(JavAtomicI64 *a, int64_t val);
int64_t       jav_rt_atomic_i64_cas(JavAtomicI64 *a, int64_t expected, int64_t desired);
int64_t       jav_rt_atomic_i64_add(JavAtomicI64 *a, int64_t delta);
int64_t       jav_rt_atomic_i64_sub(JavAtomicI64 *a, int64_t delta);

/* Native POSIX Networking, TLS & Linux epoll Async Networking (jav_net_v13.c) */
JavSocket *jav_rt_socket_retain(JavSocket *s);
void       jav_rt_socket_release(JavSocket *s);
JavSocket *jav_rt_net_tcp_server(JavStr *host, int64_t port, int64_t backlog, const char *filename, int64_t line);
JavSocket *jav_rt_net_tcp_connect(JavStr *host, int64_t port, double timeout_sec, const char *filename, int64_t line);
JavSocket *jav_rt_net_tls_connect(JavStr *host, int64_t port, double timeout_sec, JavStr *ca_file, const char *filename, int64_t line);
JavSocket *jav_rt_net_udp_socket(JavStr *host, int64_t port, const char *filename, int64_t line);
JavSocket *jav_rt_net_accept(JavSocket *srv, double timeout_sec, const char *filename, int64_t line);
int64_t    jav_rt_net_send(JavSocket *s, JavStr *data, const char *filename, int64_t line);
JavStr    *jav_rt_net_receive(JavSocket *s, int64_t max_bytes, const char *filename, int64_t line);
int64_t    jav_rt_net_send_to(JavSocket *s, JavStr *data, JavStr *host, int64_t port, const char *filename, int64_t line);
JavDict   *jav_rt_net_receive_from(JavSocket *s, int64_t max_bytes, const char *filename, int64_t line);
int64_t    jav_rt_net_set_timeout(JavSocket *s, double timeout_sec, const char *filename, int64_t line);
int64_t    jav_rt_net_set_nonblocking(JavSocket *s, int64_t enable, const char *filename, int64_t line);
int64_t    jav_rt_net_local_port(JavSocket *s);
int64_t    jav_rt_net_is_closed(JavSocket *s);
int64_t    jav_rt_net_close(JavSocket *s);
JavList   *jav_rt_net_resolve(JavStr *host, const char *filename, int64_t line);
int64_t    jav_rt_net_epoll_wait(JavSocket *s, int64_t events_mask, int64_t timeout_ms, const char *filename, int64_t line);
JavTask   *jav_rt_net_async_connect(JavStr *host, int64_t port, double timeout_sec, const char *filename, int64_t line);
JavTask   *jav_rt_net_async_accept(JavSocket *srv, double timeout_sec, const char *filename, int64_t line);
JavTask   *jav_rt_net_async_send(JavSocket *s, JavStr *data, const char *filename, int64_t line);
JavTask   *jav_rt_net_async_receive(JavSocket *s, int64_t max_bytes, const char *filename, int64_t line);

/* RFC 6455 WebSocket Client & Server Upgrade (jav_net_v13.c) */
JavWebSocket *jav_rt_ws_retain(JavWebSocket *ws);
void          jav_rt_ws_release(JavWebSocket *ws);
JavWebSocket *jav_rt_ws_connect(JavStr *url, JavStr *ca_file, double timeout_sec, const char *filename, int64_t line);
JavWebSocket *jav_rt_ws_accept(JavSocket *client, double timeout_sec, const char *filename, int64_t line);
int64_t       jav_rt_ws_send_text(JavWebSocket *ws, JavStr *msg, const char *filename, int64_t line);
int64_t       jav_rt_ws_send_binary(JavWebSocket *ws, JavStr *data, const char *filename, int64_t line);
int64_t       jav_rt_ws_ping(JavWebSocket *ws, JavStr *payload, const char *filename, int64_t line);
int64_t       jav_rt_ws_pong(JavWebSocket *ws, JavStr *payload, const char *filename, int64_t line);
JavDict      *jav_rt_ws_receive(JavWebSocket *ws, const char *filename, int64_t line);
int64_t       jav_rt_ws_set_max_size(JavWebSocket *ws, int64_t max_bytes);
int64_t       jav_rt_ws_close(JavWebSocket *ws, int64_t code);
int64_t       jav_rt_ws_is_closed(JavWebSocket *ws);

/* Database Abstraction, SQLite3 (dlopen libsqlite3.so.0) & PostgreSQL Stub (jav_db_ipc.c) */
JavDB     *jav_rt_db_retain(JavDB *db);
void       jav_rt_db_release(JavDB *db);
JavDBStmt *jav_rt_db_stmt_retain(JavDBStmt *st);
void       jav_rt_db_stmt_release(JavDBStmt *st);
JavDB     *jav_rt_sqlite_open(JavStr *path, const char *filename, int64_t line);
int64_t    jav_rt_db_execute(JavDB *db, JavStr *sql, const char *filename, int64_t line);
JavDBStmt *jav_rt_db_prepare(JavDB *db, JavStr *sql, const char *filename, int64_t line);
JavList   *jav_rt_db_query(JavDB *db, JavStr *sql, const char *filename, int64_t line);
int64_t    jav_rt_db_begin(JavDB *db, const char *filename, int64_t line);
int64_t    jav_rt_db_commit(JavDB *db, const char *filename, int64_t line);
int64_t    jav_rt_db_rollback(JavDB *db, const char *filename, int64_t line);
int64_t    jav_rt_db_busy_timeout(JavDB *db, int64_t ms, const char *filename, int64_t line);
int64_t    jav_rt_db_close(JavDB *db);
int64_t    jav_rt_db_is_closed(JavDB *db);
int64_t    jav_rt_stmt_bind_i64(JavDBStmt *st, int64_t idx, int64_t val, const char *filename, int64_t line);
int64_t    jav_rt_stmt_bind_f64(JavDBStmt *st, int64_t idx, double val, const char *filename, int64_t line);
int64_t    jav_rt_stmt_bind_text(JavDBStmt *st, int64_t idx, JavStr *val, const char *filename, int64_t line);
int64_t    jav_rt_stmt_bind_blob(JavDBStmt *st, int64_t idx, JavStr *val, const char *filename, int64_t line);
int64_t    jav_rt_stmt_bind_null(JavDBStmt *st, int64_t idx, const char *filename, int64_t line);
int64_t    jav_rt_stmt_execute(JavDBStmt *st, const char *filename, int64_t line);
JavList   *jav_rt_stmt_query(JavDBStmt *st, const char *filename, int64_t line);
int64_t    jav_rt_stmt_reset(JavDBStmt *st, const char *filename, int64_t line);
int64_t    jav_rt_stmt_finalize(JavDBStmt *st);
int64_t    jav_rt_pg_available(void);
JavDB     *jav_rt_pg_connect(JavStr *dsn, const char *filename, int64_t line);

/* IPC: Unix Domain Sockets, POSIX Pipes & Bounded POSIX Shared Memory (jav_db_ipc.c) */
JavSocket  *jav_rt_ipc_unix_server(JavStr *path, const char *filename, int64_t line);
JavSocket  *jav_rt_ipc_unix_connect(JavStr *path, double timeout_sec, const char *filename, int64_t line);
JavIpcPipe *jav_rt_pipe_new(const char *filename, int64_t line);
JavIpcPipe *jav_rt_pipe_retain(JavIpcPipe *p);
void        jav_rt_pipe_release(JavIpcPipe *p);
int64_t     jav_rt_pipe_write(JavIpcPipe *p, JavStr *data, const char *filename, int64_t line);
JavStr     *jav_rt_pipe_read(JavIpcPipe *p, int64_t max_bytes, const char *filename, int64_t line);
int64_t     jav_rt_pipe_close_read(JavIpcPipe *p);
int64_t     jav_rt_pipe_close_write(JavIpcPipe *p);
int64_t     jav_rt_pipe_close(JavIpcPipe *p);
JavShm     *jav_rt_shm_create(JavStr *name, int64_t size, const char *filename, int64_t line);
JavShm     *jav_rt_shm_open(JavStr *name, int64_t size, const char *filename, int64_t line);
JavShm     *jav_rt_shm_retain(JavShm *s);
void        jav_rt_shm_release(JavShm *s);
int64_t     jav_rt_shm_size(JavShm *s);
int64_t     jav_rt_shm_write_i64(JavShm *s, int64_t offset, int64_t val, const char *filename, int64_t line);
int64_t     jav_rt_shm_read_i64(JavShm *s, int64_t offset, const char *filename, int64_t line);
int64_t     jav_rt_shm_write_text(JavShm *s, int64_t offset, JavStr *text, const char *filename, int64_t line);
JavStr     *jav_rt_shm_read_text(JavShm *s, int64_t offset, int64_t max_len, const char *filename, int64_t line);
int64_t     jav_rt_shm_close(JavShm *s);
int64_t     jav_rt_shm_unlink(JavStr *name, const char *filename, int64_t line);

/* Native Backend-Independent GUI Framework (jav_gui.c + libjav_gui_qt6.so, ABI v9) */
void          jav_rt_gui_shutdown(void);
JavGuiWindow *jav_rt_gui_window_retain(JavGuiWindow *w);
void          jav_rt_gui_window_release(JavGuiWindow *w);
JavGuiWidget *jav_rt_gui_widget_retain(JavGuiWidget *w);
void          jav_rt_gui_widget_release(JavGuiWidget *w);
JavGuiLayout *jav_rt_gui_layout_retain(JavGuiLayout *l);
void          jav_rt_gui_layout_release(JavGuiLayout *l);
JavGuiCanvas *jav_rt_gui_canvas_retain(JavGuiCanvas *c);
void          jav_rt_gui_canvas_release(JavGuiCanvas *c);

int64_t       jav_rt_gui_init(const char *filename, int64_t line);
int64_t       jav_rt_gui_run(const char *filename, int64_t line);
int64_t       jav_rt_gui_poll(int64_t max_ms, const char *filename, int64_t line);
int64_t       jav_rt_gui_quit(void);
JavStr       *jav_rt_gui_backend_name(const char *filename, int64_t line);
JavStr       *jav_rt_gui_backend_version(const char *filename, int64_t line);
JavStr       *jav_rt_gui_platform(const char *filename, int64_t line);
int64_t       jav_rt_gui_set_theme(JavStr *theme, const char *filename, int64_t line);
int64_t       jav_rt_gui_dispatch(JavClosure *fn, const char *filename, int64_t line);
int64_t       jav_rt_gui_dispatch_after(int64_t delay_ms, JavClosure *fn, const char *filename, int64_t line);
int64_t       jav_rt_gui_pending_dispatches(void);
int64_t       jav_rt_gui_is_ui_thread(void);

JavGuiWindow *jav_rt_gui_create_window(JavStr *title, int64_t width, int64_t height, int64_t resizable, const char *filename, int64_t line);
int64_t       jav_rt_gui_win_show(JavGuiWindow *w, const char *filename, int64_t line);
int64_t       jav_rt_gui_win_hide(JavGuiWindow *w, const char *filename, int64_t line);
int64_t       jav_rt_gui_win_close(JavGuiWindow *w, const char *filename, int64_t line);
int64_t       jav_rt_gui_win_destroy(JavGuiWindow *w, const char *filename, int64_t line);
int64_t       jav_rt_gui_win_set_title(JavGuiWindow *w, JavStr *title, const char *filename, int64_t line);
JavStr       *jav_rt_gui_win_get_title(JavGuiWindow *w, const char *filename, int64_t line);
int64_t       jav_rt_gui_win_resize(JavGuiWindow *w, int64_t width, int64_t height, const char *filename, int64_t line);
JavDict      *jav_rt_gui_win_size(JavGuiWindow *w, const char *filename, int64_t line);
int64_t       jav_rt_gui_win_set_min_size(JavGuiWindow *w, int64_t width, int64_t height, const char *filename, int64_t line);
int64_t       jav_rt_gui_win_set_max_size(JavGuiWindow *w, int64_t width, int64_t height, const char *filename, int64_t line);
int64_t       jav_rt_gui_win_minimize(JavGuiWindow *w, const char *filename, int64_t line);
int64_t       jav_rt_gui_win_maximize(JavGuiWindow *w, const char *filename, int64_t line);
int64_t       jav_rt_gui_win_restore(JavGuiWindow *w, const char *filename, int64_t line);
int64_t       jav_rt_gui_win_fullscreen(JavGuiWindow *w, int64_t enable, const char *filename, int64_t line);
int64_t       jav_rt_gui_win_is_visible(JavGuiWindow *w);
double        jav_rt_gui_win_dpi_scale(JavGuiWindow *w, const char *filename, int64_t line);
int64_t       jav_rt_gui_win_set_icon(JavGuiWindow *w, JavStr *path, const char *filename, int64_t line);
int64_t       jav_rt_gui_win_set_content(JavGuiWindow *w, int64_t child_bits, int64_t child_tag, const char *filename, int64_t line);
int64_t       jav_rt_gui_win_on_close(JavGuiWindow *w, JavClosure *cb, const char *filename, int64_t line);
int64_t       jav_rt_gui_win_on_resize(JavGuiWindow *w, JavClosure *cb, const char *filename, int64_t line);
int64_t       jav_rt_gui_win_shortcut(JavGuiWindow *w, JavStr *key_seq, JavClosure *cb, const char *filename, int64_t line);
int64_t       jav_rt_gui_win_add_menu(JavGuiWindow *w, JavGuiWidget *menu, const char *filename, int64_t line);
int64_t       jav_rt_gui_win_add_toolbar(JavGuiWindow *w, JavGuiWidget *tb, const char *filename, int64_t line);

JavGuiWidget *jav_rt_gui_label(JavStr *text, const char *filename, int64_t line);
JavGuiWidget *jav_rt_gui_button(JavStr *text, const char *filename, int64_t line);
JavGuiWidget *jav_rt_gui_input(JavStr *placeholder, const char *filename, int64_t line);
JavGuiWidget *jav_rt_gui_textarea(JavStr *text, const char *filename, int64_t line);
JavGuiWidget *jav_rt_gui_checkbox(JavStr *text, const char *filename, int64_t line);
JavGuiWidget *jav_rt_gui_radio(JavStr *text, const char *filename, int64_t line);
JavGuiWidget *jav_rt_gui_dropdown(const char *filename, int64_t line);
JavGuiWidget *jav_rt_gui_slider(int64_t min_v, int64_t max_v, const char *filename, int64_t line);
JavGuiWidget *jav_rt_gui_progress(int64_t min_v, int64_t max_v, const char *filename, int64_t line);
JavGuiWidget *jav_rt_gui_image(JavStr *path, const char *filename, int64_t line);
JavGuiWidget *jav_rt_gui_scroll(const char *filename, int64_t line);
JavGuiWidget *jav_rt_gui_list(const char *filename, int64_t line);
JavGuiWidget *jav_rt_gui_table(int64_t rows, int64_t cols, const char *filename, int64_t line);
JavGuiWidget *jav_rt_gui_separator(JavStr *orient, const char *filename, int64_t line);
JavGuiWidget *jav_rt_gui_tabs(const char *filename, int64_t line);
JavGuiWidget *jav_rt_gui_menu(JavStr *title, const char *filename, int64_t line);
JavGuiWidget *jav_rt_gui_toolbar(JavStr *title, const char *filename, int64_t line);

int64_t       jav_rt_gui_w_destroy(JavGuiWidget *w, const char *filename, int64_t line);
int64_t       jav_rt_gui_w_set_text(JavGuiWidget *w, JavStr *text, const char *filename, int64_t line);
JavStr       *jav_rt_gui_w_get_text(JavGuiWidget *w, const char *filename, int64_t line);
int64_t       jav_rt_gui_w_set_enabled(JavGuiWidget *w, int64_t en, const char *filename, int64_t line);
int64_t       jav_rt_gui_w_is_enabled(JavGuiWidget *w, const char *filename, int64_t line);
int64_t       jav_rt_gui_w_set_visible(JavGuiWidget *w, int64_t vis, const char *filename, int64_t line);
int64_t       jav_rt_gui_w_set_checked(JavGuiWidget *w, int64_t chk, const char *filename, int64_t line);
int64_t       jav_rt_gui_w_is_checked(JavGuiWidget *w, const char *filename, int64_t line);
int64_t       jav_rt_gui_w_set_value(JavGuiWidget *w, int64_t val, const char *filename, int64_t line);
int64_t       jav_rt_gui_w_get_value(JavGuiWidget *w, const char *filename, int64_t line);
int64_t       jav_rt_gui_w_set_range(JavGuiWidget *w, int64_t min_v, int64_t max_v, const char *filename, int64_t line);
int64_t       jav_rt_gui_w_set_min_size(JavGuiWidget *w, int64_t mw, int64_t mh, const char *filename, int64_t line);
int64_t       jav_rt_gui_w_set_max_size(JavGuiWidget *w, int64_t mw, int64_t mh, const char *filename, int64_t line);
int64_t       jav_rt_gui_w_set_tooltip(JavGuiWidget *w, JavStr *tip, const char *filename, int64_t line);
int64_t       jav_rt_gui_w_focus(JavGuiWidget *w, const char *filename, int64_t line);
int64_t       jav_rt_gui_w_set_style(JavGuiWidget *w, JavStr *css, const char *filename, int64_t line);
int64_t       jav_rt_gui_w_set_accessible(JavGuiWidget *w, JavStr *name, JavStr *desc, JavStr *role, const char *filename, int64_t line);
int64_t       jav_rt_gui_w_on_click(JavGuiWidget *w, JavClosure *cb, const char *filename, int64_t line);
int64_t       jav_rt_gui_w_on_change(JavGuiWidget *w, JavClosure *cb, const char *filename, int64_t line);
int64_t       jav_rt_gui_w_on_key_press(JavGuiWidget *w, JavClosure *cb, const char *filename, int64_t line);
int64_t       jav_rt_gui_w_on_key_release(JavGuiWidget *w, JavClosure *cb, const char *filename, int64_t line);
int64_t       jav_rt_gui_w_on_mouse_press(JavGuiWidget *w, JavClosure *cb, const char *filename, int64_t line);
int64_t       jav_rt_gui_w_on_mouse_release(JavGuiWidget *w, JavClosure *cb, const char *filename, int64_t line);
int64_t       jav_rt_gui_w_on_focus(JavGuiWidget *w, JavClosure *cb, const char *filename, int64_t line);
int64_t       jav_rt_gui_w_on_blur(JavGuiWidget *w, JavClosure *cb, const char *filename, int64_t line);
int64_t       jav_rt_gui_w_emit_click(JavGuiWidget *w, const char *filename, int64_t line);
int64_t       jav_rt_gui_w_add_item(JavGuiWidget *w, JavStr *item, const char *filename, int64_t line);
int64_t       jav_rt_gui_w_clear_items(JavGuiWidget *w, const char *filename, int64_t line);
int64_t       jav_rt_gui_w_item_count(JavGuiWidget *w, const char *filename, int64_t line);
int64_t       jav_rt_gui_w_set_selected(JavGuiWidget *w, int64_t idx, const char *filename, int64_t line);
int64_t       jav_rt_gui_w_get_selected(JavGuiWidget *w, const char *filename, int64_t line);
int64_t       jav_rt_gui_table_set_header(JavGuiWidget *w, int64_t col, JavStr *text, const char *filename, int64_t line);
int64_t       jav_rt_gui_table_set_cell(JavGuiWidget *w, int64_t row, int64_t col, JavStr *text, const char *filename, int64_t line);
JavStr       *jav_rt_gui_table_get_cell(JavGuiWidget *w, int64_t row, int64_t col, const char *filename, int64_t line);
int64_t       jav_rt_gui_scroll_set_child(JavGuiWidget *sw, int64_t child_bits, int64_t child_tag, const char *filename, int64_t line);
int64_t       jav_rt_gui_tabs_add_tab(JavGuiWidget *tw, JavStr *title, int64_t child_bits, int64_t child_tag, const char *filename, int64_t line);
int64_t       jav_rt_gui_menu_add_action(JavGuiWidget *mw, JavStr *title, JavStr *shortcut, JavClosure *cb, const char *filename, int64_t line);
int64_t       jav_rt_gui_toolbar_add_action(JavGuiWidget *tb, JavStr *title, JavClosure *cb, const char *filename, int64_t line);
int64_t       jav_rt_gui_set_tab_order(JavGuiWidget *a, JavGuiWidget *b, const char *filename, int64_t line);

JavGuiLayout *jav_rt_gui_vertical(int64_t spacing, int64_t padding, const char *filename, int64_t line);
JavGuiLayout *jav_rt_gui_horizontal(int64_t spacing, int64_t padding, const char *filename, int64_t line);
JavGuiLayout *jav_rt_gui_grid(int64_t spacing, int64_t padding, const char *filename, int64_t line);
JavGuiLayout *jav_rt_gui_fixed(const char *filename, int64_t line);
int64_t       jav_rt_gui_layout_add(JavGuiLayout *l, int64_t child_bits, int64_t child_tag, int64_t stretch, const char *filename, int64_t line);
int64_t       jav_rt_gui_layout_add_grid(JavGuiLayout *l, int64_t child_bits, int64_t child_tag, int64_t row, int64_t col, const char *filename, int64_t line);
int64_t       jav_rt_gui_layout_place(JavGuiLayout *l, JavGuiWidget *w, int64_t x, int64_t y, int64_t width, int64_t height, const char *filename, int64_t line);
int64_t       jav_rt_gui_layout_set_margins(JavGuiLayout *l, int64_t left, int64_t top, int64_t right, int64_t bottom, const char *filename, int64_t line);
int64_t       jav_rt_gui_layout_set_spacing(JavGuiLayout *l, int64_t spacing, const char *filename, int64_t line);

JavGuiCanvas *jav_rt_gui_canvas(int64_t width, int64_t height, const char *filename, int64_t line);
int64_t       jav_rt_gui_canvas_clear(JavGuiCanvas *c, JavStr *color, const char *filename, int64_t line);
int64_t       jav_rt_gui_canvas_line(JavGuiCanvas *c, double x1, double y1, double x2, double y2, JavStr *color, double width, const char *filename, int64_t line);
int64_t       jav_rt_gui_canvas_rect(JavGuiCanvas *c, double x, double y, double w, double h, JavStr *color, const char *filename, int64_t line);
int64_t       jav_rt_gui_canvas_rounded_rect(JavGuiCanvas *c, double x, double y, double w, double h, double r, JavStr *color, const char *filename, int64_t line);
int64_t       jav_rt_gui_canvas_circle(JavGuiCanvas *c, double cx, double cy, double r, JavStr *color, const char *filename, int64_t line);
int64_t       jav_rt_gui_canvas_text(JavGuiCanvas *c, JavStr *text, double x, double y, JavStr *color, double size, const char *filename, int64_t line);
int64_t       jav_rt_gui_canvas_image(JavGuiCanvas *c, JavStr *path, double x, double y, double w, double h, const char *filename, int64_t line);
int64_t       jav_rt_gui_canvas_save(JavGuiCanvas *c, const char *filename, int64_t line);
int64_t       jav_rt_gui_canvas_restore(JavGuiCanvas *c, const char *filename, int64_t line);
int64_t       jav_rt_gui_canvas_translate(JavGuiCanvas *c, double dx, double dy, const char *filename, int64_t line);
int64_t       jav_rt_gui_canvas_rotate(JavGuiCanvas *c, double deg, const char *filename, int64_t line);
int64_t       jav_rt_gui_canvas_scale(JavGuiCanvas *c, double sx, double sy, const char *filename, int64_t line);
int64_t       jav_rt_gui_canvas_clip(JavGuiCanvas *c, double x, double y, double w, double h, const char *filename, int64_t line);
int64_t       jav_rt_gui_canvas_render_png(JavGuiCanvas *c, JavStr *path, const char *filename, int64_t line);

JavStr       *jav_rt_gui_open_file(JavGuiWindow *parent, JavStr *title, JavStr *filter, const char *filename, int64_t line);
JavStr       *jav_rt_gui_save_file(JavGuiWindow *parent, JavStr *title, JavStr *filter, const char *filename, int64_t line);
JavStr       *jav_rt_gui_pick_dir(JavGuiWindow *parent, JavStr *title, const char *filename, int64_t line);
int64_t       jav_rt_gui_message(JavGuiWindow *parent, JavStr *title, JavStr *text, const char *filename, int64_t line);
int64_t       jav_rt_gui_confirm(JavGuiWindow *parent, JavStr *title, JavStr *text, const char *filename, int64_t line);
int64_t       jav_rt_gui_clipboard_set(JavStr *text, const char *filename, int64_t line);
JavStr       *jav_rt_gui_clipboard_get(const char *filename, int64_t line);
int64_t       jav_rt_gui_notify(JavStr *title, JavStr *body, const char *filename, int64_t line);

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

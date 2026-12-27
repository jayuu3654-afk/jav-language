#ifndef JAV_RT_H
#define JAV_RT_H

#include <stdint.h>

/*
 * JAV Native Runtime ABI v8 (JAV v1.3.0)
 *
 * Stable C ABI called by machine code emitted from JAV's x86-64 and ARM64 backends.
 * Zero Python dependencies.
 *
 * Changes from ABI v7 -> v8:
 * - Adds GC deferral pressure counter (`jav_rt_gc_deferred()`).
 * - Adds seq_cst atomic 64-bit integer handle (`JAV_TAG_ATOMIC_I64 = 20`, sendable).
 * - Adds native POSIX networking + OpenSSL 3 TLS + Linux epoll async networking:
 *   JAV_TAG_SOCKET = 21 (JavSocket*).
 * - Adds RFC 6455 WebSocket client/server-upgrade (`JAV_TAG_WS = 22`, JavWebSocket*).
 * - Adds Database abstraction + native SQLite3 driver (via dlopen libsqlite3.so.0)
 *   + PostgreSQL interface stub: JAV_TAG_DB = 23 (JavDB*), JAV_TAG_DB_STMT = 24 (JavDBStmt*).
 * - Adds IPC (Unix domain sockets, POSIX pipes, bounded POSIX shared memory):
 *   JAV_TAG_IPC_PIPE = 25 (JavIpcPipe*), JAV_TAG_SHM = 26 (JavShm*).
 * - Links `-lrt` in addition to `-pthread -lm -lssl -lcrypto -ldl`.
 */

#define JAV_RT_ABI_VERSION 8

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

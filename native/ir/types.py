"""Static types used inside JAV Intermediate Representation (JAV IR)."""

from __future__ import annotations

from enum import Enum


class IRType(str, Enum):
    """Explicit low-level types in JAV IR (decoupled from Python objects)."""

    I64 = "i64"       # Unboxed signed 64-bit integer
    F64 = "f64"       # Unboxed IEEE-754 double (stored as 64-bit pattern in slots)
    BOOL = "bool"     # Unboxed boolean (0 or 1 in 64-bit slot)
    STR = "str"       # Pointer to native JavStr object
    LIST = "list"       # Pointer to native JavList object (ARC + GC-tracked)
    DICT = "dict"       # Pointer to native JavDict object (ARC + GC-tracked)
    CLOSURE = "closure" # Pointer to native JavClosure object (ARC + GC-tracked)
    CELL = "cell"       # Pointer to mutable JavCell capture box (ARC + GC-tracked)
    TASK = "task"       # Pointer to cooperative JavTask object (ARC + GC-tracked)
    CHANNEL = "channel" # Pointer to cooperative JavChannel object (ARC + GC-tracked)
    MUTEX = "mutex"     # Pointer to cooperative JavMutex object (ARC + GC-tracked)
    SEM = "semaphore"   # Pointer to cooperative JavSemaphore object (ARC + GC-tracked)
    PTR = "pointer"     # Controlled opaque native pointer (JavPtr*, ARC + GC-tracked)
    FFI_LIB = "ffi_lib" # Native shared library handle (JavFfiLib*, ARC + GC-tracked)
    FFI_FN = "ffi_fn"   # Validated C FFI function handle (JavFfiFn*, ARC + GC-tracked)
    THREAD = "thread"   # Native OS pthread handle (JavThreadHandle*, atomic ARC)
    TMUTEX = "tmutex"   # Native OS pthread mutex (JavTMutex*, atomic ARC)
    TSEM = "tsem"       # Native OS counting semaphore (JavTSem*, atomic ARC)
    TCHAN = "tchan"     # Native OS cross-thread FIFO channel (JavTChan*, atomic ARC)
    ATOMIC_I64 = "atomic_i64"  # Native seq_cst atomic 64-bit integer (JavAtomicI64*, Sendable)
    SOCKET = "socket"   # Native POSIX TCP/UDP/TLS/Unix socket (JavSocket*)
    WS = "websocket"    # Native RFC 6455 WebSocket (JavWebSocket*)
    DB = "database"     # Native database connection (JavDB*, owner-thread confined)
    DB_STMT = "db_stmt" # Native prepared SQL statement (JavDBStmt*)
    IPC_PIPE = "pipe"   # Native POSIX pipe (JavIpcPipe*)
    SHM = "shm"         # Native bounded POSIX shared memory (JavShm*)
    GUI_WINDOW = "gui_window"  # Backend-independent native window (JavGuiWindow*)
    GUI_WIDGET = "gui_widget"  # Backend-independent native widget (JavGuiWidget*)
    GUI_LAYOUT = "gui_layout"  # Backend-independent native layout (JavGuiLayout*)
    GUI_CANVAS = "gui_canvas"  # Backend-independent native 2D canvas (JavGuiCanvas*)
    NONE = "none"       # Constant 0 representing JAV `nothing`
    VOID = "void"       # Statement / no-return function result

    @property
    def is_numeric(self) -> bool:
        return self in (IRType.I64, IRType.F64)

    @property
    def is_refcounted(self) -> bool:
        return self in (
            IRType.STR,
            IRType.LIST,
            IRType.DICT,
            IRType.CLOSURE,
            IRType.CELL,
            IRType.TASK,
            IRType.CHANNEL,
            IRType.MUTEX,
            IRType.SEM,
            IRType.PTR,
            IRType.FFI_LIB,
            IRType.FFI_FN,
            IRType.THREAD,
            IRType.TMUTEX,
            IRType.TSEM,
            IRType.TCHAN,
            IRType.ATOMIC_I64,
            IRType.SOCKET,
            IRType.WS,
            IRType.DB,
            IRType.DB_STMT,
            IRType.IPC_PIPE,
            IRType.SHM,
            IRType.GUI_WINDOW,
            IRType.GUI_WIDGET,
            IRType.GUI_LAYOUT,
            IRType.GUI_CANVAS,
        )

    def runtime_tag(self) -> int:
        """Numeric tag matching `JAV_TAG_*` in `native/runtime/include/jav_rt.h`."""
        return _TAG_MAP[self]


_TAG_MAP: dict[IRType, int] = {
    IRType.NONE: 0,
    IRType.BOOL: 1,
    IRType.I64: 2,
    IRType.F64: 3,
    IRType.STR: 4,
    IRType.LIST: 5,
    IRType.DICT: 6,
    IRType.CLOSURE: 7,
    IRType.CELL: 8,
    IRType.TASK: 9,
    IRType.CHANNEL: 10,
    IRType.MUTEX: 11,
    IRType.SEM: 12,
    IRType.PTR: 13,
    IRType.FFI_LIB: 14,
    IRType.FFI_FN: 15,
    IRType.THREAD: 16,
    IRType.TMUTEX: 17,
    IRType.TSEM: 18,
    IRType.TCHAN: 19,
    IRType.ATOMIC_I64: 20,
    IRType.SOCKET: 21,
    IRType.WS: 22,
    IRType.DB: 23,
    IRType.DB_STMT: 24,
    IRType.IPC_PIPE: 25,
    IRType.SHM: 26,
    IRType.GUI_WINDOW: 27,
    IRType.GUI_WIDGET: 28,
    IRType.GUI_LAYOUT: 29,
    IRType.GUI_CANVAS: 30,
    IRType.VOID: 0,
}


def map_annotation_to_ir(annotation: str | None) -> IRType | None:
    """Map a JAV surface type annotation to an IRType (None if unsupported natively)."""
    if annotation is None:
        return None
    low = annotation.lower()
    if low in ("number", "int"):
        return IRType.I64
    if low in ("decimal", "float"):
        return IRType.F64
    if low in ("bool", "boolean"):
        return IRType.BOOL
    if low in ("text", "string"):
        return IRType.STR
    if low == "list":
        return IRType.LIST
    if low in ("dict", "dictionary"):
        return IRType.DICT
    if low == "task":
        return IRType.TASK
    if low == "channel":
        return IRType.CHANNEL
    if low == "mutex":
        return IRType.MUTEX
    if low in ("semaphore", "sem"):
        return IRType.SEM
    if low in ("ptr", "pointer"):
        return IRType.PTR
    if low == "ffi_lib":
        return IRType.FFI_LIB
    if low == "ffi_fn":
        return IRType.FFI_FN
    if low == "thread":
        return IRType.THREAD
    if low in ("tmutex", "thread_mutex"):
        return IRType.TMUTEX
    if low in ("tsem", "thread_semaphore"):
        return IRType.TSEM
    if low in ("tchan", "thread_channel"):
        return IRType.TCHAN
    if low in ("atomic_i64", "atomic"):
        return IRType.ATOMIC_I64
    if low == "socket":
        return IRType.SOCKET
    if low == "websocket":
        return IRType.WS
    if low == "database":
        return IRType.DB
    if low in ("db_statement", "db_stmt", "statement"):
        return IRType.DB_STMT
    if low == "pipe":
        return IRType.IPC_PIPE
    if low in ("shm", "shared_memory"):
        return IRType.SHM
    if low in ("gui_window", "window"):
        return IRType.GUI_WINDOW
    if low in ("gui_widget", "widget"):
        return IRType.GUI_WIDGET
    if low in ("gui_layout", "layout"):
        return IRType.GUI_LAYOUT
    if low in ("gui_canvas", "canvas"):
        return IRType.GUI_CANVAS
    if low in ("none", "nothing"):
        return IRType.NONE
    return None

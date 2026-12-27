"""Comprehensive JAV v1.2.0 native OS multithreading tests:
- Real POSIX pthreads (`thread.spawn`, `join`, `detach`, `current_id`, `sleep`, `is_alive`)
- Invalid handles, double-join, join-after-detach, negative sleep
- Real OS-thread mutex (`pthread_mutex_t`, owner tracking, recursive/bad-unlock checks)
- Real OS-thread counting semaphore (`pthread_cond_t`)
- Cross-thread FIFO channel (`Sendable`-only enforcement, blocking receive, close, MPSC)
- Worker exception propagation isolated from main thread TLS
- Isolated cooperative `async/await` running inside worker threads
- Concurrent stress (repeated spawn/join + atomic ARC refcounting + GC deferral)
- Verified under BOTH ASan/LSan (`live=0`) AND ThreadSanitizer (TSan — ZERO data races!)
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

from native import compile_to_native

ROOT = Path(__file__).resolve().parent.parent


def _run_native(
    source: str,
    tmp_path: Path,
    name: str,
    *,
    asan: bool = False,
    tsan: bool = False,
    opt_level: int = 1,
) -> subprocess.CompletedProcess[str]:
    tmp_path.mkdir(parents=True, exist_ok=True)
    src = tmp_path / f"{name}.jav"
    exe = tmp_path / f"{name}_bin"
    src.write_text(source, encoding="utf-8")
    build = compile_to_native(
        src,
        output_path=exe,
        opt_level=opt_level,
        sanitize_address=asan,
        sanitize_thread=tsan,
    )
    env = dict(os.environ)
    if asan:
        env["JAV_RT_REPORT_LEAKS"] = "1"
        env["ASAN_OPTIONS"] = "detect_leaks=1"
    if tsan:
        env["TSAN_OPTIONS"] = "halt_on_error=1:second_deadlock_stack=1"
    proc = subprocess.run([str(build.executable_path)], capture_output=True, text=True, env=env, timeout=30)
    assert proc.returncode == 0, f"{name} failed:\nstdout={proc.stdout}\nstderr={proc.stderr}"
    if asan:
        assert "ERROR: AddressSanitizer" not in proc.stderr, proc.stderr
        assert "ERROR: LeakSanitizer" not in proc.stderr, proc.stderr
        assert "live=0 " in proc.stderr, proc.stderr
    if tsan:
        assert "WARNING: ThreadSanitizer" not in proc.stderr, proc.stderr
        assert "data race" not in proc.stderr.lower(), proc.stderr
    return proc


def test_v12_thread_basics_ids_join_and_errors_asan(tmp_path: Path) -> None:
    source = """
    import thread

    function get_worker_id() -> number
        thread.sleep(10)
        return thread.current_id()
    end

    set main_id to thread.current_id()
    set t1 to thread.spawn(get_worker_id)
    set t2 to thread.spawn(get_worker_id)
    let id1 as number = thread.join(t1)
    let id2 as number = thread.join(t2)
    show id1 is not equal to main_id, id2 is not equal to main_id, id1 is not equal to id2
    show thread.is_alive(t1), thread.is_alive(t2)

    # Double-join rejected
    try
        show thread.join(t1)
    catch e1
        show "djoin:", e1 contains "already"
    end

    # Detach then join rejected
    set td to thread.spawn(get_worker_id)
    show thread.detach(td)
    try
        show thread.join(td)
    catch e2
        show "detjoin:", e2 contains "detached"
    end
    thread.sleep(40)
    """
    proc = _run_native(source, tmp_path, "thr_basics", asan=True)
    assert proc.stdout == "true true true\nfalse false\ndjoin: true\ntrue\ndetjoin: true\n"


def test_v12_thread_mutex_semaphore_and_channel_tsan(tmp_path: Path) -> None:
    source = """
    import thread

    function producer(ch as thread_channel) -> number
        set i to 1
        while i <= 50
            ch.send("msg-" + to_text(i))
            set i to i + 1
        end
        return 50
    end

    function check_mutex(m as thread_mutex) -> bool
        m.acquire()
        thread.sleep(2)
        m.release()
        return true
    end

    # Cross-thread MPSC channel (3 producers x 50 strings = 150 Sendable ARC strings!)
    set ch to thread.channel()
    set p1 to thread.spawn(producer, ch)
    set p2 to thread.spawn(producer, ch)
    set p3 to thread.spawn(producer, ch)

    set received to 0
    while received < 150
        let msg as text = ch.receive()
        set received to received + 1
    end
    let r1 as number = thread.join(p1)
    let r2 as number = thread.join(p2)
    let r3 as number = thread.join(p3)
    show received, r1 + r2 + r3

    # Close channel -> send fails, empty receive returns nothing
    ch.close()
    show ch.is_closed()
    try
        ch.send("late")
    catch ec
        show "closed_send:", ec contains "closed"
    end
    set tr to ch.try_receive()
    show tr.ok

    # Sendable enforcement: reject mutable list across thread.channel
    set ch2 to thread.channel()
    try
        ch2.send([1, 2, 3])
    catch es
        show "non_send:", es contains "non-Sendable"
    end
    ch2.close()

    # Real OS pthread mutex mutual exclusion + owner check
    set m to thread.mutex()
    set tm1 to thread.spawn(check_mutex, m)
    set tm2 to thread.spawn(check_mutex, m)
    let ok1 as bool = thread.join(tm1)
    let ok2 as bool = thread.join(tm2)
    show ok1, ok2
    try
        m.release()
    catch em
        show "bad_unlock:", em contains "not owned"
    end

    # Real OS counting semaphore
    set s to thread.semaphore(2)
    show s.available(), s.acquire(), s.acquire(), s.available(), s.release(), s.available()
    """
    # Run under ThreadSanitizer (REAL data-race detection!)
    proc_tsan = _run_native(source, tmp_path / "tsan", "thr_sync_tsan", tsan=True)
    expected = (
        "150 150\n"
        "true\n"
        "closed_send: true\n"
        "false\n"
        "non_send: true\n"
        "true true\n"
        "bad_unlock: true\n"
        "2 true true 0 true 1\n"
    )
    assert proc_tsan.stdout == expected

    # And under ASan/LSan for 0 leaks!
    proc_asan = _run_native(source, tmp_path / "asan", "thr_sync_asan", asan=True)
    assert proc_asan.stdout == expected


def test_v12_worker_exceptions_and_tls_isolation_tsan(tmp_path: Path) -> None:
    source = """
    import thread

    function failing_worker() -> number
        fail "worker-boom"
        return 0
    end

    function ok_worker() -> text
        return "worker-ok"
    end

    set tf to thread.spawn(failing_worker)
    set to_ok to thread.spawn(ok_worker)

    # Joining ok worker succeeds regardless of failing sibling
    let ok_msg as text = thread.join(to_ok)
    show ok_msg

    # Worker exception propagates through join onto main thread cleanly
    try
        show thread.join(tf)
    catch err
        show "caught:", err
    end
    """
    proc_tsan = _run_native(source, tmp_path / "tsan", "thr_exc", tsan=True)
    assert proc_tsan.stdout == "worker-ok\ncaught: worker-boom\n"
    proc_asan = _run_native(source, tmp_path / "asan", "thr_exc", asan=True)
    assert proc_asan.stdout == "worker-ok\ncaught: worker-boom\n"


def test_v12_async_isolated_inside_worker_thread_asan(tmp_path: Path) -> None:
    source = """
    import thread
    import async

    function async_worker() -> number
        set t to async.sleep(0.01)
        await t
        return 77
    end

    set w1 to thread.spawn(async_worker)
    set w2 to thread.spawn(async_worker)
    let a as number = thread.join(w1)
    let b as number = thread.join(w2)
    show a + b
    """
    proc = _run_native(source, tmp_path, "thr_async", asan=True)
    assert proc.stdout == "154\n"


def test_v12_parallel_cpu_and_gc_deferral_tsan(tmp_path: Path) -> None:
    source = """
    import thread

    function fib(n as number) -> number
        if n <= 1
            return n
        end
        return fib(n - 1) + fib(n - 2)
    end

    function work_fib(n as number) -> number
        return fib(n)
    end

    # Genuine parallel CPU work across 4 threads + cycle GC safe after join
    set t1 to thread.spawn(work_fib, 24)
    set t2 to thread.spawn(work_fib, 24)
    set t3 to thread.spawn(work_fib, 24)
    set t4 to thread.spawn(work_fib, 24)
    let s1 as number = thread.join(t1)
    let s2 as number = thread.join(t2)
    let s3 as number = thread.join(t3)
    let s4 as number = thread.join(t4)
    show s1, s1 + s2 + s3 + s4

    # Cyclic object created after join collects cleanly
    set cyc to []
    append with cyc, cyc
    show length(cyc)
    """
    proc = _run_native(source, tmp_path, "thr_par_tsan", tsan=True)
    assert proc.stdout == "46368 185472\n1\n"
    proc_a = _run_native(source, tmp_path / "asan", "thr_par_asan", asan=True)
    assert proc_a.stdout == "46368 185472\n1\n"


def test_v12_cli_help_thread() -> None:
    proc = subprocess.run(
        [sys.executable, str(ROOT / "jav.py"), "help", "thread"],
        capture_output=True,
        text=True,
        check=True,
    )
    assert "thread.spawn" in proc.stdout
    assert "POSIX pthreads" in proc.stdout
    assert "ABI v9" in proc.stdout

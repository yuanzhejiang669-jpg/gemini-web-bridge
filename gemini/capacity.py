"""Admission control for the shared per-account worker. No site quota guesses."""
import os
import time
import sys
import re
import subprocess


_mac_reading = (0, None)


def mac_available():
    global _mac_reading
    stamp, size = _mac_reading
    if time.monotonic() < stamp:
        return size
    try:
        stats = subprocess.check_output(["/usr/bin/vm_stat"], timeout=2, stderr=subprocess.DEVNULL,
                                        env={"LC_ALL":"C"}).decode("ascii",errors="ignore")
        width = re.search(r"page size of ([0-9]+) bytes", stats)
        pages = re.findall(r"^Pages (?:free|inactive):\s*([0-9]+)", stats, re.M)
        size = int(width[1]) * sum(map(int,pages)) if width and pages else None
    except (OSError, ValueError, subprocess.SubprocessError):
        size = None
    _mac_reading = time.monotonic()+3, size
    return size


def available_bytes():
    try:
        if sys.platform == "darwin":
            return mac_available()
        if os.name == "nt":
            import ctypes
            class Memory(ctypes.Structure):
                _fields_ = [("length",ctypes.c_uint32),("load",ctypes.c_uint32),
                            ("total",ctypes.c_uint64),("available",ctypes.c_uint64),
                            ("extra",ctypes.c_uint64*5)]
            state=Memory()
            state.length=ctypes.sizeof(state)
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(state)):
                return state.available
        else:
            return os.sysconf("SC_AVPHYS_PAGES") * os.sysconf("SC_PAGE_SIZE")
    except (OSError,ValueError,AttributeError):
        pass
    return None


def capacity():
    """Estimate headroom, leaving 1 GiB for the system and ~512 MiB per new tab."""
    cpu = getattr(os,"process_cpu_count",os.cpu_count)() or 1
    ceiling = max(1,cpu * 2)
    source = "cpu"
    free = available_bytes()
    if free is not None:
        memory = max(1,(free - 1024**3) // (512 * 1024**2))
        if memory < ceiling:
            ceiling, source = memory, "memory"
    local = os.environ.get("GEMINI_WEB_MAX_PARALLEL","")
    if local.isascii() and local.isdigit() and 0 < int(local) <= ceiling:
        ceiling, source = int(local), "user"
    return {"max_parallel":ceiling,"capacity_source":source}


def feedback(db, error):
    # Leave pending work queued. An ambiguous send is never put back on the queue.
    pause={"quota":300, "verification":300, "remote_error":30,
           "extension_offline":15, "bridge_offline":15, "account":60, "login":60}
    if error not in pause:
        return
    until=int(time.time())+pause[error]
    db.execute("""INSERT INTO backoff(id,reason,until) VALUES(1,?,?)
        ON CONFLICT(id) DO UPDATE SET reason=excluded.reason,until=excluded.until
        WHERE excluded.until>backoff.until""",(error,until))


def status(db):
    result=capacity()
    if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='backoff'").fetchone():
        return result
    row=db.execute("SELECT reason,until FROM backoff WHERE id=1").fetchone()
    if row and row[1]>time.time():
        result.update(pause_reason=row[0],resume_after=row[1])
    return result

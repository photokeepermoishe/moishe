"""Keep an older computer usable while photos are scanned: fewer threads, lower priority, short rests."""
import os
import sys

CPUS = os.cpu_count() or 2
# workers = photos handled at once, threads = what the face model may use, rest = pause after each photo as a share of its work time
SPEEDS = {
    "gentle": dict(workers=1, threads=max(1, CPUS // 4), rest=0.5, live_every=45.0),
    "normal": dict(workers=2, threads=max(1, CPUS // 2), rest=0.1, live_every=20.0),
    "fast": dict(workers=4, threads=CPUS, rest=0.0, live_every=15.0),
}
DEFAULT = "gentle"


def profile(db_or_name=None):
    name = db_or_name if isinstance(db_or_name, str) else (db_or_name.get("scan_speed", DEFAULT) if db_or_name is not None else DEFAULT)
    return SPEEDS.get(name, SPEEDS[DEFAULT])


def limit_threads(n):
    """Cap the threads the face model (onnxruntime) and OpenCV use. Must run before the models are loaded."""
    try:
        import cv2
        cv2.setNumThreads(int(n))
    except Exception:
        pass
    try:
        import onnxruntime as ort
        if getattr(ort.InferenceSession, "_pk_limited", None) == n:
            return
        base = getattr(ort.InferenceSession, "_pk_base", ort.InferenceSession)

        class Limited(base):
            _pk_base = base
            _pk_limited = n

            def __init__(self, path_or_bytes, sess_options=None, providers=None, provider_options=None, **kw):
                so = sess_options or ort.SessionOptions()
                so.intra_op_num_threads = int(n)
                so.inter_op_num_threads = 1
                super().__init__(path_or_bytes, sess_options=so, providers=providers, provider_options=provider_options, **kw)
        ort.InferenceSession = Limited
    except Exception:
        pass


def lower_priority(on=True):
    """Windows: run the scan below normal priority, and keep the window itself a little above, so the app and other programs stay smooth."""
    if sys.platform != "win32":
        return
    try:
        import ctypes
        k = ctypes.windll.kernel32
        k.SetPriorityClass(k.GetCurrentProcess(), 0x4000 if on else 0x20)  # BELOW_NORMAL / NORMAL
        k.SetThreadPriority(k.GetCurrentThread(), 1 if on else 0)  # window thread: ABOVE_NORMAL / NORMAL
    except Exception:
        pass

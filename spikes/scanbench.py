"""Quick benchmark: how fast can Python walk a tree and total allocated sizes?"""

import os
import sys
import threading
import time
from collections import deque


def scan(roots, nthreads):
    queue = deque(roots)
    cv = threading.Condition()
    pending = [len(roots)]
    totals = {"files": 0, "dirs": 0, "bytes": 0, "denied": 0}
    lock = threading.Lock()
    seen_inodes = set()

    def worker():
        files = dirs = nbytes = denied = 0
        while True:
            with cv:
                while not queue and pending[0]:
                    cv.wait()
                if not queue:
                    break
                path = queue.popleft()
            subdirs = []
            try:
                with os.scandir(path) as it:
                    for e in it:
                        try:
                            st = e.stat(follow_symlinks=False)
                        except OSError:
                            denied += 1
                            continue
                        if e.is_dir(follow_symlinks=False):
                            subdirs.append(e.path)
                            dirs += 1
                        else:
                            files += 1
                            if st.st_nlink > 1:
                                key = (st.st_dev, st.st_ino)
                                with lock:
                                    if key in seen_inodes:
                                        continue
                                    seen_inodes.add(key)
                            nbytes += st.st_blocks * 512
            except OSError:
                denied += 1
            with cv:
                queue.extend(subdirs)
                pending[0] += len(subdirs) - 1
                cv.notify_all()
        with lock:
            totals["files"] += files
            totals["dirs"] += dirs
            totals["bytes"] += nbytes
            totals["denied"] += denied

    threads = [threading.Thread(target=worker) for _ in range(nthreads)]
    t0 = time.perf_counter()
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    return time.perf_counter() - t0, totals


if __name__ == "__main__":
    roots = sys.argv[1:]
    print(sys.version.split()[0], "GIL" if sys._is_gil_enabled() else "free-threaded")
    for n in (1, 4, 8, 16):
        dt, t = scan(roots, n)
        print(
            f"threads={n:2d}  {dt:6.2f}s  files={t['files']:,}  dirs={t['dirs']:,}  "
            f"{t['bytes'] / 1e9:.1f} GB  denied={t['denied']}  "
            f"{(t['files'] + t['dirs']) / dt:,.0f} entries/s"
        )

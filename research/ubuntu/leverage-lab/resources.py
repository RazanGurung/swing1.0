"""Resource-pressure detection, single-instance locking and run-time budget (same conventions as the sibling engines). The systemd unit enforces the hard limits;
these checks make the engine yield before it would be throttled or killed. Heavy work additionally goes through the shared ~/jev-capacity/guard."""
import os
import shutil
import time
from pathlib import Path

RESOURCES = dict(max_loadavg_per_cpu=0.75, min_free_disk_mb=1024, min_free_mem_mb=400)


def sample(path):
    out = dict(loadavg=None, cpus=os.cpu_count() or 1, free_disk_mb=None, free_mem_mb=None)
    try:
        out["loadavg"] = os.getloadavg()[0]
    except (AttributeError, OSError):
        pass
    try:
        out["free_disk_mb"] = shutil.disk_usage(path).free / 1e6
    except OSError:
        pass
    try:
        for line in Path("/proc/meminfo").read_text().splitlines():
            if line.startswith("MemAvailable:"):
                out["free_mem_mb"] = int(line.split()[1]) / 1024
                break
    except OSError:
        pass
    return out


def decide(r, limits=RESOURCES, heavy=True):
    if r["free_disk_mb"] is not None and r["free_disk_mb"] < limits["min_free_disk_mb"]:
        return False, f"free disk {r['free_disk_mb']:.0f} MB below {limits['min_free_disk_mb']} MB"
    if not heavy:
        return True, "ok"
    if r["loadavg"] is not None and r["loadavg"] > limits["max_loadavg_per_cpu"] * r["cpus"]:
        return False, f"load average {r['loadavg']:.2f} above {limits['max_loadavg_per_cpu'] * r['cpus']:.2f}"
    if r["free_mem_mb"] is not None and r["free_mem_mb"] < limits["min_free_mem_mb"]:
        return False, f"available memory {r['free_mem_mb']:.0f} MB below {limits['min_free_mem_mb']} MB"
    return True, "ok"


class Lock:
    def __init__(self, path):
        self.path, self.fh = Path(path), None

    def acquire(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.fh = open(self.path, "a+b")
        try:
            try:
                import fcntl
                fcntl.flock(self.fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except ImportError:
                import msvcrt
                self.fh.seek(0)
                msvcrt.locking(self.fh.fileno(), msvcrt.LK_NBLCK, 1)
            return True
        except OSError:
            self.fh.close()
            self.fh = None
            return False

    def release(self):
        if self.fh:
            try:
                try:
                    import fcntl
                    fcntl.flock(self.fh, fcntl.LOCK_UN)
                except ImportError:
                    import msvcrt
                    self.fh.seek(0)
                    msvcrt.locking(self.fh.fileno(), msvcrt.LK_UNLCK, 1)
            finally:
                self.fh.close()
                self.fh = None

    def __enter__(self):
        return self if self.acquire() else None

    def __exit__(self, *a):
        self.release()


class Budget:
    def __init__(self, seconds, clock=time.monotonic):
        self.clock, self.end = clock, clock() + seconds

    def left(self):
        return self.end - self.clock()

    def exhausted(self, reserve=0.0):
        return self.left() <= reserve

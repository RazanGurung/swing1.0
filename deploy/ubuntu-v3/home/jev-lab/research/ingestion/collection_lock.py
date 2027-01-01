import fcntl
from pathlib import Path


def acquire():
    handle = (Path(__file__).resolve().parents[1] / 'storage/collectors.lock').open('a')
    fcntl.flock(handle, fcntl.LOCK_EX)
    return handle

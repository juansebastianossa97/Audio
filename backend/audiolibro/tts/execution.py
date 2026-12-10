"""Cross-process GPU serialization, including lab and book workers."""
from contextlib import contextmanager
from pathlib import Path
import fcntl

@contextmanager
def exclusive_model():
    path = Path(__file__).resolve().parents[2] / 'models' / '.synthesis.lock'
    path.parent.mkdir(exist_ok=True)
    with path.open('a') as lock:
        fcntl.flock(lock.fileno(), fcntl.LOCK_EX)
        yield

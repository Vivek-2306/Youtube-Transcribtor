import os
import tempfile

# Must run before the app is imported, so tests never touch real data or keys.
_dir = tempfile.mkdtemp().replace("\\", "/")
os.environ.update(
    DATABASE_URL=f"sqlite:///{_dir}/test.db",
    LLM_PROVIDER="demo",
    QUEUE_BACKEND="inline",
    RATE_LIMIT_PER_HOUR="0",
)

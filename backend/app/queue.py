"""Job dispatch: a local thread pool, or Dramatiq + Redis."""

from concurrent.futures import ThreadPoolExecutor

from .config import get_settings
from .jobs import run_job

_pool = ThreadPoolExecutor(max_workers=2, thread_name_prefix="job")


def enqueue(job_id: str) -> None:
    if get_settings().queue_backend == "dramatiq":
        from .worker import process_job

        process_job.send(job_id)
    else:
        _pool.submit(run_job, job_id)

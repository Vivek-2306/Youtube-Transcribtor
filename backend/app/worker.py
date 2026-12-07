"""Dramatiq worker entry point: dramatiq app.worker"""

import logging

import dramatiq
from dramatiq.brokers.redis import RedisBroker

from .config import get_settings
from .jobs import run_job

logging.basicConfig(level=logging.INFO)
dramatiq.set_broker(RedisBroker(url=get_settings().redis_url))


@dramatiq.actor(max_retries=0, time_limit=30 * 60 * 1000)
def process_job(job_id: str) -> None:
    run_job(job_id)

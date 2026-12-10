"""Celery 应用配置（broker/backend 均用 Redis，三档优先级队列）。"""

from __future__ import annotations

from celery import Celery
from celery.schedules import crontab
from kombu import Queue

from app.core.config import settings

celery_app = Celery(
    "docbrain",
    broker=settings.celery_broker_url,
    backend=settings.celery_result_backend,
)

celery_app.conf.update(
    task_serializer="json",
    result_serializer="json",
    accept_content=["json"],
    timezone="Asia/Shanghai",
    enable_utc=True,
    result_expires=3600,
    task_track_started=True,
    task_acks_late=True,
    worker_prefetch_multiplier=1,
    worker_max_tasks_per_child=50,
    task_soft_time_limit=settings.task_soft_time_limit,
    task_time_limit=settings.task_time_limit,
    task_queues=(
        Queue("high", routing_key="high"),
        Queue("default", routing_key="default"),
        Queue("low", routing_key="low"),
    ),
    task_default_queue="default",
    task_default_routing_key="default",
    task_routes={
        "docbrain.process_task": {"queue": "default"},
        "docbrain.execute_run": {"queue": "default"},
        "docbrain.poll_schedules": {"queue": "low"},
        "docbrain.purge_documents": {"queue": "low"},
    },
    imports=("app.workers.tasks",),
    beat_schedule={
        "poll-scheduled-jobs": {"task": "docbrain.poll_schedules", "schedule": 60.0},
        "purge-soft-deleted-documents": {
            "task": "docbrain.purge_documents",
            "schedule": crontab(hour=3, minute=10),
        },
    },
)

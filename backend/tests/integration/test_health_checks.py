"""Health page checks and the job-table upkeep they rely on, on a disposable database.

* A failed job degrades the system while it is kept; the periodic clean-up removes ended jobs
  after ``JOB_RETENTION_HOURS``, so an old failure no longer counts once it is gone.
* A job left ``doing`` by a dead worker is re-queued by the periodic stalled-job retry.
* A broken AI provider (state ``error``) degrades the system; a disabled one does not.
"""

from __future__ import annotations

import asyncio
from collections.abc import Iterator
from typing import Any
from unittest.mock import MagicMock

import pytest
import sqlalchemy as sa
from procrastinate import App, PsycopgConnector
from reconbench_app import job_maintenance
from reconbench_app.health_service import HealthService
from reconbench_app.jobs import (
    GENERAL_WORKER_QUEUES,
    MAX_INFRASTRUCTURE_ATTEMPTS,
    register_ingestion_tasks,
)
from reconbench_app.settings import Settings
from sqlalchemy.engine import Engine
from tests.integration.test_phase4_task_411_413 import _seed_workspace, scratch_engine

__all__ = ["scratch_engine"]

_RETENTION = job_maintenance.JOB_RETENTION_HOURS


class _FakeObjectStore:
    def list_buckets(self) -> dict[str, list[object]]:
        return {"Buckets": []}


def _service(engine: Engine, providers: list[dict[str, Any]] | None = None) -> HealthService:
    settings = MagicMock(s3_bucket="synthetic", s3_endpoint_url=None, s3_region="us-east-1")
    ai_settings = MagicMock()
    ai_settings.view.return_value = {"providers": providers or []}
    ai_settings.usage.return_value = {}
    configuration = MagicMock()
    configuration.get.side_effect = LookupError("no configuration needed here")
    return HealthService(
        engine=engine,
        s3_client=_FakeObjectStore(),
        settings=settings,
        job_queue=None,
        configuration_service=configuration,
        ai_settings_service=ai_settings,
        ai_provider_connection_service=MagicMock(),
    )


def _job(
    engine: Engine,
    *,
    status: str,
    hours_ago: int = 0,
    queue: str = "mapping",
    worker_id: int | None = None,
    attempts: int = 0,
) -> int:
    """Insert a job through Procrastinate's own status changes, so its events exist as in a
    real run (todo -> doing -> final), then date those events ``hours_ago`` back."""

    path = {"todo": [], "doing": ["doing"]}.get(status, ["doing", status])
    with engine.begin() as connection:
        job_id = int(
            connection.scalar(
                sa.text(
                    "INSERT INTO procrastinate_jobs (queue_name, task_name, args, attempts) "
                    "VALUES (:queue, 'reconbench.synthetic', '{}'::jsonb, :attempts) "
                    "RETURNING id"
                ),
                {"queue": queue, "attempts": attempts},
            )
        )
        for step in path:
            connection.execute(
                sa.text(
                    "UPDATE procrastinate_jobs "
                    "SET status = CAST(:status AS procrastinate_job_status) WHERE id = :job_id"
                ),
                {"status": step, "job_id": job_id},
            )
        connection.execute(
            sa.text("UPDATE procrastinate_jobs SET worker_id = :worker_id WHERE id = :job_id"),
            {"worker_id": worker_id, "job_id": job_id},
        )
        connection.execute(
            sa.text(
                "UPDATE procrastinate_events SET at = now() - make_interval(hours => :hours) "
                "WHERE job_id = :job_id"
            ),
            {"job_id": job_id, "hours": hours_ago},
        )
    return job_id


def _worker(engine: Engine, *, seconds_ago: int) -> int:
    with engine.begin() as connection:
        return int(
            connection.scalar(
                sa.text(
                    "INSERT INTO procrastinate_workers (last_heartbeat) "
                    "VALUES (now() - make_interval(secs => :seconds)) RETURNING id"
                ),
                {"seconds": seconds_ago},
            )
        )


def _status(engine: Engine, job_id: int) -> tuple[str, int] | None:
    with engine.connect() as connection:
        row = connection.execute(
            sa.text("SELECT status::text, attempts FROM procrastinate_jobs WHERE id = :id"),
            {"id": job_id},
        ).one_or_none()
    return (str(row[0]), int(row[1])) if row is not None else None


def _with_job_manager(engine: Engine, action: Any) -> Any:
    conninfo = engine.url.set(drivername="postgresql").render_as_string(hide_password=False)

    async def _run() -> Any:
        app = App(connector=PsycopgConnector(conninfo=conninfo))
        async with app.open_async():
            return await action(app.job_manager)

    # Async psycopg cannot use the Windows proactor loop (worker_main sets a selector too).
    return asyncio.run(_run(), loop_factory=asyncio.SelectorEventLoop)


@pytest.fixture
def clean_queue(scratch_engine: Engine) -> Iterator[None]:
    def _clear() -> None:
        with scratch_engine.begin() as connection:
            connection.execute(sa.text("DELETE FROM procrastinate_jobs"))
            connection.execute(sa.text("DELETE FROM procrastinate_workers"))

    _clear()
    _worker(scratch_engine, seconds_ago=0)  # the general worker is alive
    yield
    _clear()


def _failed_jobs_warnings(dashboard: Any) -> list[Any]:
    return [
        issue
        for issue in dashboard.issues
        if issue.component == "workers" and issue.title == "Failed background jobs detected"
    ]


def test_a_kept_failed_job_degrades_the_system(scratch_engine: Engine, clean_queue: None) -> None:
    workspace_id, actor = _seed_workspace(scratch_engine, "health-failed-job")
    _job(scratch_engine, status="failed", hours_ago=1)

    dashboard = _service(scratch_engine).get_dashboard(workspace_id, actor)

    warnings = _failed_jobs_warnings(dashboard)
    assert [issue.description for issue in warnings] == [
        f"1 background job(s) failed in the last {_RETENTION // 24} days."
    ]
    assert dashboard.infrastructure["workers"].details["job_retention_hours"] == _RETENTION
    assert dashboard.status == "degraded"


def test_the_clean_up_removes_old_ended_jobs_and_the_system_is_healthy_again(
    scratch_engine: Engine, clean_queue: None
) -> None:
    workspace_id, actor = _seed_workspace(scratch_engine, "health-clean-up")
    old_failed = _job(scratch_engine, status="failed", hours_ago=_RETENTION + 1)
    old_succeeded = _job(scratch_engine, status="succeeded", hours_ago=_RETENTION + 1)
    recent_succeeded = _job(scratch_engine, status="succeeded", hours_ago=1)
    old_waiting = _job(scratch_engine, status="todo", hours_ago=_RETENTION + 1)
    assert _service(scratch_engine).get_dashboard(workspace_id, actor).status == "degraded"

    _with_job_manager(scratch_engine, job_maintenance.remove_old_jobs)

    assert _status(scratch_engine, old_failed) is None
    assert _status(scratch_engine, old_succeeded) is None
    assert _status(scratch_engine, recent_succeeded) == ("succeeded", 0)
    assert _status(scratch_engine, old_waiting) == ("todo", 0)
    dashboard = _service(scratch_engine).get_dashboard(workspace_id, actor)
    assert _failed_jobs_warnings(dashboard) == []
    assert dashboard.status == "healthy", [issue.title for issue in dashboard.issues]


def test_a_job_left_doing_by_a_dead_worker_is_requeued(
    scratch_engine: Engine, clean_queue: None
) -> None:
    live = _worker(scratch_engine, seconds_ago=0)
    dead = _worker(scratch_engine, seconds_ago=job_maintenance.STALLED_WORKER_SECONDS + 60)
    orphan = _job(scratch_engine, status="doing", worker_id=None)
    on_dead = _job(scratch_engine, status="doing", worker_id=dead, queue="parse")
    on_live = _job(scratch_engine, status="doing", worker_id=live)
    worn_out = _job(
        scratch_engine, status="doing", worker_id=None, attempts=MAX_INFRASTRUCTURE_ATTEMPTS - 1
    )
    ai_call = _job(scratch_engine, status="doing", worker_id=None, queue="ai")
    queues = [q for q in GENERAL_WORKER_QUEUES if q != job_maintenance.MAINTENANCE_QUEUE]

    async def _retry(job_manager: Any) -> job_maintenance.StalledJobOutcome:
        return await job_maintenance.retry_stalled_jobs(
            job_manager, queues=queues, max_attempts=MAX_INFRASTRUCTURE_ATTEMPTS
        )

    outcome = _with_job_manager(scratch_engine, _retry)

    assert sorted(outcome.retried) == sorted([orphan, on_dead])
    assert outcome.failed == (worn_out,)
    assert _status(scratch_engine, orphan) == ("todo", 1)
    assert _status(scratch_engine, on_dead) == ("todo", 1)
    assert _status(scratch_engine, on_live) == ("doing", 0)
    # Marking it failed counts as its last attempt, as a failed run does.
    assert _status(scratch_engine, worn_out) == ("failed", MAX_INFRASTRUCTURE_ATTEMPTS)
    assert _status(scratch_engine, ai_call) == ("doing", 0)


def _card(provider: str, *, enabled: bool, state: str) -> dict[str, Any]:
    return {
        "provider": provider,
        "enabled": enabled,
        "model": "synthetic-model",
        "connection": {"state": state, "reason_code": "synthetic_reason"},
        "key": {"set": True},
    }


def _provider_warnings(dashboard: Any) -> list[Any]:
    return [issue for issue in dashboard.issues if issue.component == "ai"]


def test_an_enabled_provider_in_error_makes_the_system_degraded(
    scratch_engine: Engine, clean_queue: None
) -> None:
    workspace_id, actor = _seed_workspace(scratch_engine, "health-provider-error")
    providers = [
        _card("vllm", enabled=True, state="error"),
        _card("gemini", enabled=True, state="connected"),
    ]

    dashboard = _service(scratch_engine, providers).get_dashboard(workspace_id, actor)

    warnings = _provider_warnings(dashboard)
    assert [issue.title for issue in warnings] == ["AI Provider 'vllm' connection failed"]
    assert "synthetic_reason" in warnings[0].description
    assert dashboard.status == "degraded"


def test_a_disabled_provider_in_error_does_not_degrade_the_system(
    scratch_engine: Engine, clean_queue: None
) -> None:
    workspace_id, actor = _seed_workspace(scratch_engine, "health-provider-off")
    providers = [
        _card("gemini", enabled=False, state="error"),
        _card("vllm", enabled=True, state="connected"),
    ]

    dashboard = _service(scratch_engine, providers).get_dashboard(workspace_id, actor)

    assert _provider_warnings(dashboard) == []
    assert dashboard.status == "healthy", [issue.title for issue in dashboard.issues]


def test_the_general_worker_schedules_both_upkeep_tasks(scratch_engine: Engine) -> None:
    settings = Settings(
        database_url=scratch_engine.url.render_as_string(hide_password=False),
        s3_bucket="unused",
        s3_endpoint_url="http://127.0.0.1:9000",
        s3_region="us-east-1",
        s3_api_access_key="fake-key",  # type: ignore[call-arg]
        s3_api_secret_key="fake-secret",  # type: ignore[call-arg]
        public_base_url="http://localhost:5173",
    )
    app, _queue = register_ingestion_tasks(settings, scratch_engine, s3_client=None)

    scheduled = {
        periodic.task.name: (periodic.cron, periodic.task.queue)
        for periodic in app.periodic_registry.periodic_tasks.values()
    }
    assert scheduled == {
        "reconbench.remove_old_jobs": (
            job_maintenance.JOB_CLEANUP_CRON,
            job_maintenance.MAINTENANCE_QUEUE,
        ),
        "reconbench.retry_stalled_jobs": (
            job_maintenance.STALLED_JOB_CRON,
            job_maintenance.MAINTENANCE_QUEUE,
        ),
    }

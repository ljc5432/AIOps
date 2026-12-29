"""Cross-process task metrics from the durable DB, without user/task-ID labels."""
import argparse
from datetime import timezone
import signal
from threading import Event

from prometheus_client import CollectorRegistry, start_http_server
from prometheus_client.core import GaugeMetricFamily
from sqlalchemy import func, select

from ..core.time import utcnow
from ..db.models import AdmissionCounter, TaskEvent, TaskOutbox, TaskRun
from ..db.session import get_session_factory


def age_seconds(value):
    if value is None:
        return 0
    return max(0, (utcnow() - value.replace(tzinfo=timezone.utc)).total_seconds())


class TaskCollector:
    def collect(self):
        try:
            with get_session_factory()() as db:
                states = db.execute(select(TaskRun.task_type, TaskRun.status, func.count())
                                    .group_by(TaskRun.task_type, TaskRun.status)).all()
                counters = db.execute(select(AdmissionCounter.scope, AdmissionCounter.active)
                                      .where(~AdmissionCounter.scope.like("owner:%"))).all()
                queue_oldest = db.scalar(select(func.min(TaskRun.queued_at)).where(TaskRun.status == "QUEUED"))
                pending_filter = [TaskRun.status == "QUEUED", TaskOutbox.published_at.is_(None)]
                pending = db.scalar(select(func.count()).select_from(TaskOutbox).join(TaskRun).where(*pending_filter))
                pending_oldest = db.scalar(select(func.min(TaskRun.created_at)).join(TaskOutbox).where(*pending_filter))
                publish_errors = db.scalar(select(func.count()).select_from(TaskOutbox).join(TaskRun)
                                           .where(TaskRun.status == "QUEUED", TaskOutbox.last_error.is_not(None)))
                expired = db.scalar(select(func.count()).select_from(TaskRun).where(
                    TaskRun.status == "RUNNING", TaskRun.lease_expires_at <= utcnow()))
                recovered = db.scalar(select(func.count()).select_from(TaskEvent)
                                      .where(TaskEvent.reason == "执行租约过期，等待重新投递"))
            up = GaugeMetricFamily("task_db_exporter_up", "Durable task metrics query succeeded")
            up.add_metric([], 1)
            yield up
            counts = GaugeMetricFamily("task_db_records", "Durable task records, including independent worker updates",
                                       labels=["task_type", "status"])
            for kind, status, count in states:
                counts.add_metric([kind, status], count)
            yield counts
            active = GaugeMetricFamily("task_admission_active", "Reserved unfinished work (no owner labels)", labels=["scope"])
            for scope, count in counters:
                active.add_metric([scope], count)
            yield active
            for name, description, value in (
                ("task_queue_oldest_seconds", "Age since initial queue entry of the oldest queued task", age_seconds(queue_oldest)),
                ("task_outbox_pending", "Queued tasks not yet confirmed published", pending or 0),
                ("task_outbox_oldest_pending_seconds", "Age of oldest never-published queued task", age_seconds(pending_oldest)),
                ("task_outbox_publish_errors", "Queued outbox rows with a current publication error", publish_errors or 0),
                ("task_expired_leases", "Running tasks requiring lease recovery", expired or 0),
                ("task_recovery_events", "Durable recovery events; changes if history is deleted", recovered or 0),
            ):
                metric = GaugeMetricFamily(name, description)
                metric.add_metric([], value)
                yield metric
        except Exception:
            metric = GaugeMetricFamily("task_db_exporter_up", "Durable task metrics query succeeded")
            metric.add_metric([], 0)
            yield metric


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=9101)
    args = parser.parse_args()
    registry = CollectorRegistry()
    registry.register(TaskCollector())
    start_http_server(args.port, addr=args.host, registry=registry)
    stop = Event()
    for sig in (signal.SIGINT, signal.SIGTERM):
        signal.signal(sig, lambda *_: stop.set())
    stop.wait()


if __name__ == "__main__":
    main()

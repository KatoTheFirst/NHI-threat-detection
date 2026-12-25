"""Xử lý nền: `python -m app.worker processor` hoặc `python -m app.worker collector`.

- processor: nhập tệp trong inbox và chạy phát hiện cho dataset có đầu vào mới. Không có
  credential AWS.
- collector: đọc AWS theo lịch, chỉ dùng ở Live Mode. Không phân tích gì.

Mỗi vai trò chỉ có một tiến trình hoạt động nhờ advisory lock. Lịch nằm trong database nên khởi
động lại không gọi AWS sớm hơn dự kiến.
"""

import argparse
import logging
import signal
import sys
import threading
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta

from sqlalchemy import Engine, func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, sessionmaker

from app import collection
from app.cloudtrail.inbox import import_inbox
from app.core.config import Settings
from app.core.errors import AppError
from app.core.logging import configure_logging
from app.core.validation import settings_or_exit
from app.db.models import CollectionJob, Dataset, DetectionRun, JobStatus, WorkerStatus
from app.db.session import build_engine, build_session_factory
from app.detection.runs import is_pending, run_detection
from app.modes import IMPORT_STATUS
from app.runtime_settings import aws_allowed

logger = logging.getLogger(__name__)

ALIVE_WITHIN = timedelta(minutes=10)
INTERRUPTED_AFTER = timedelta(hours=1)
MAX_BACKOFF = timedelta(hours=1)
RETRY_BASE = timedelta(minutes=1)


def beat(session: Session, name: str, state: str, detail: str | None = None) -> None:
    values = {"beat_at": datetime.now(UTC), "state": state, "detail": detail}
    session.execute(
        insert(WorkerStatus)
        .values(name=name, **values)
        .on_conflict_do_update(index_elements=["name"], set_=values)
    )
    session.commit()


def backoff(failures: int) -> timedelta:
    """1, 2, 4... phút, tối đa một giờ."""
    return min(RETRY_BASE * 2 ** min(failures - 1, 10), MAX_BACKOFF)


@contextmanager
def exclusive(engine: Engine, name: str) -> Iterator[bool]:
    """Khóa theo kết nối: tiến trình chết thì PostgreSQL tự nhả."""
    with engine.connect() as connection:
        key = func.hashtextextended(f"worker:{name}", 0)
        locked = connection.scalar(select(func.pg_try_advisory_lock(key)))
        connection.commit()
        try:
            yield bool(locked)
        finally:
            if locked:
                connection.scalar(select(func.pg_advisory_unlock(key)))
                connection.commit()


def mark_interrupted(session: Session) -> int:
    """Job còn ở trạng thái running quá lâu là do tiến trình bị dừng giữa chừng."""
    limit, total = datetime.now(UTC) - INTERRUPTED_AFTER, 0
    for model in (CollectionJob, DetectionRun):
        result = session.execute(
            update(model)
            .where(model.status == JobStatus.RUNNING, model.started_at < limit)
            .values(
                status=JobStatus.FAILED, error_code="interrupted", finished_at=datetime.now(UTC)
            )
        )
        total += result.rowcount
    session.commit()
    return total


class Processor:
    name = "processor"

    def __init__(self, settings: Settings, factory: sessionmaker[Session]) -> None:
        self.settings, self.factory = settings, factory
        self.interval = timedelta(seconds=settings.worker_interval_seconds)
        self.failures: dict[str, tuple[int, datetime]] = {}  # dataset -> số lần lỗi, thử lại từ

    def step(self) -> tuple[str, str | None]:
        with self.factory() as session:
            mark_interrupted(session)
            if self.settings.inbox_dir:
                status = IMPORT_STATUS[self.settings.app_mode]
                import_inbox(session, self.settings.inbox_dir, status)
        with self.factory() as session:
            datasets = session.scalars(select(Dataset).order_by(Dataset.created_at)).all()
        for dataset in datasets:
            self._detect(dataset)
        failing = ", ".join(sorted(self.failures))[:128]
        return ("error", failing) if failing else ("idle", None)

    def _detect(self, dataset: Dataset) -> None:
        count, retry_at = self.failures.get(dataset.name, (0, datetime.min.replace(tzinfo=UTC)))
        if datetime.now(UTC) < retry_at:
            return
        with self.factory() as session:
            if not is_pending(session, dataset.id):
                return
            beat(session, self.name, "running")
            try:
                run_detection(session, session.get_one(Dataset, dataset.id), "worker")
            except Exception:
                # Một dataset hỏng không được chặn các dataset khác.
                logger.exception("detection failed", extra={"dataset_id": dataset.id})
                self.failures[dataset.name] = (count + 1, datetime.now(UTC) + backoff(count + 1))
            else:
                self.failures.pop(dataset.name, None)


class Collector:
    name = "collector"

    def __init__(self, settings: Settings, factory: sessionmaker[Session]) -> None:
        self.settings, self.factory = settings, factory
        self.interval = timedelta(seconds=30)

    def _tasks(self) -> list[tuple[str, int, Callable[[Session], CollectionJob]]]:
        settings, name = self.settings, self.settings.aws_dataset
        tasks = [
            (
                collection.INVENTORY_SOURCE,
                settings.inventory_interval_seconds,
                lambda session: collection.inventory(session, settings, name),
            )
        ]
        if settings.cloudtrail_bucket:
            tasks.append(
                (
                    collection.S3_SOURCE,
                    settings.collect_interval_seconds,
                    lambda session: collection.cloudtrail(
                        session, settings, name, settings.cloudtrail_since
                    ),
                )
            )
        return tasks

    def step(self) -> tuple[str, str | None]:
        with self.factory() as session:
            if not aws_allowed(session, self.settings):
                return "paused", "aws_collection_off"
        for source, seconds, task in self._tasks():
            with self.factory() as session:
                if self._due(session, source, timedelta(seconds=seconds)):
                    beat(session, self.name, "running")
                    self._run(session, source, task)
        return "idle", None

    def _due(self, session: Session, source: str, every: timedelta) -> bool:
        """Lỗi liên tiếp thì giãn dần, nhưng không bao giờ thưa hơn lịch bình thường."""
        rows = session.execute(
            select(CollectionJob.status, CollectionJob.started_at)
            .join(Dataset, Dataset.id == CollectionJob.dataset_id)
            .where(Dataset.name == self.settings.aws_dataset, CollectionJob.source == source)
            .order_by(CollectionJob.started_at.desc())
            .limit(12)
        ).all()
        if not rows:
            return True
        failures = 0
        while failures < len(rows) and rows[failures][0] is JobStatus.FAILED:
            failures += 1
        wait = min(backoff(failures), every) if failures else every
        return datetime.now(UTC) >= rows[0][1] + wait

    def _run(self, session: Session, source: str, task) -> None:
        try:
            job = task(session)
        except AppError as error:
            job = collection.record_unavailable(session, self.settings.aws_dataset, source, error)
            logger.error("aws is unavailable", extra={"source": source, "reason": job.error_code})
        else:
            logger.info("scheduled collection", extra={"source": source, "status": job.status})


ROLES = {role.name: role for role in (Processor, Collector)}


def run(role: Processor | Collector, engine: Engine, stop: threading.Event) -> None:
    """Lỗi trong một lượt không dừng worker. Mất database thì chờ rồi thử lại."""
    failures = 0
    while not stop.is_set():
        try:
            with exclusive(engine, role.name) as active:
                if active:
                    state, detail = role.step()
                    with role.factory() as session:
                        beat(session, role.name, state, detail)
            failures = 0
            wait = role.interval
        except Exception as error:
            failures += 1
            wait = min(backoff(failures), timedelta(minutes=5))
            logger.exception("worker step failed", extra={"retry_in": wait.total_seconds()})
            _beat_error(role, error)
        stop.wait(wait.total_seconds())


def _beat_error(role: Processor | Collector, error: Exception) -> None:
    try:
        with role.factory() as session:
            beat(session, role.name, "error", type(error).__name__)
    except SQLAlchemyError:
        pass  # database đang mất, health check sẽ thấy nhịp cũ


def is_alive(session: Session, name: str) -> bool:
    row = session.get(WorkerStatus, name)
    return row is not None and datetime.now(UTC) - row.beat_at < ALIVE_WITHIN


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m app.worker")
    parser.add_argument("role", choices=sorted(ROLES))
    parser.add_argument("--health", action="store_true", help="Chỉ kiểm tra nhịp của worker")
    args = parser.parse_args(argv)
    settings = settings_or_exit()
    engine = build_engine(settings.database_url)
    factory = build_session_factory(engine)
    try:
        if args.health:
            with factory() as session:
                return 0 if is_alive(session, args.role) else 1
        configure_logging(settings.log_level)
        stop = threading.Event()
        for name in (signal.SIGTERM, signal.SIGINT):
            signal.signal(name, lambda *_: stop.set())
        logger.info("worker started", extra={"role": args.role, "mode": settings.app_mode})
        run(ROLES[args.role](settings, factory), engine, stop)
        logger.info("worker stopped", extra={"role": args.role})
        return 0
    finally:
        engine.dispose()


if __name__ == "__main__":
    sys.exit(main())

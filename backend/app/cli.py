"""Lệnh thu thập và phân tích: `python -m app.cli --help`. In báo cáo JSON ra stdout."""

import argparse
import json
import sys
import time
from collections.abc import Callable
from datetime import date
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app import collection
from app.analysis.profiles import import_profile, parse_profile
from app.analysis.service import ALL_CATEGORIES, analyze_dataset
from app.analysis.signal_store import list_signals
from app.cloudtrail.collector import import_files
from app.cloudtrail.normalizer import NORMALIZER_VERSION
from app.core.config import Settings
from app.core.errors import AppError, InvalidInputError, NotFoundError
from app.core.logging import configure_logging
from app.core.validation import config_problems, settings_or_exit
from app.db.models import Alert, CollectionCheckpoint, CollectionJob, Dataset, DataStatus, JobStatus
from app.db.session import build_engine, build_session_factory
from app.demo import load_demo
from app.detection.runs import run_detection
from app.modes import IMPORT_STATUS
from app.repository import DatasetRepository

IMPORTABLE = (DataStatus.UNKNOWN, DataStatus.SYNTHETIC, DataStatus.SIMULATED)


def job_report(job: CollectionJob) -> dict:
    return {
        "job_id": job.id,
        "source": job.source,
        "status": job.status,
        "coverage": job.coverage,
        "error_code": job.error_code,
        "started_at": job.started_at,
        "finished_at": job.finished_at,
        "events": {
            "received": job.received_count,
            "inserted": job.inserted_count,
            "duplicate": job.duplicate_count,
            "conflict": job.conflict_count,
            "rejected": job.rejected_count,
        },
        "details": job.details,
    }


def run_inventory(session: Session, settings: Settings, args: argparse.Namespace) -> CollectionJob:
    return collection.inventory(session, settings, args.dataset)


def run_s3(session: Session, settings: Settings, args: argparse.Namespace) -> CollectionJob:
    return collection.cloudtrail(session, settings, args.dataset, args.since, args.lookback_days)


def run_import(session: Session, settings: Settings, args: argparse.Namespace) -> CollectionJob:
    chosen = DataStatus(args.data_status) if args.data_status else IMPORT_STATUS[settings.app_mode]
    dataset = collection.open_dataset(session, args.dataset, chosen)
    return import_files(session, dataset, args.paths)


def _existing_dataset(session: Session, name: str) -> Dataset:
    dataset = session.scalar(select(Dataset).where(Dataset.name == name))
    if dataset is None:
        raise NotFoundError("Dataset not found")
    return dataset


def import_profile_file(session: Session, args: argparse.Namespace) -> dict:
    """Luôn tạo bản nháp. Việc duyệt thực hiện qua API có xác thực."""
    dataset = _existing_dataset(session, args.dataset)
    file_format = "json" if args.path.suffix.lower() == ".json" else "yaml"
    try:
        data = args.path.read_bytes()
    except OSError as error:
        raise InvalidInputError(f"Cannot read file: {type(error).__name__}") from None
    profile = import_profile(
        DatasetRepository(session, dataset.id), parse_profile(data, file_format)
    )
    session.commit()
    return {"profile_id": profile.id, "version": profile.version, "status": profile.status}


def analyze(session: Session, args: argparse.Namespace) -> dict:
    dataset = _existing_dataset(session, args.dataset)
    return analyze_dataset(session, dataset, NORMALIZER_VERSION)


def detect(session: Session, args: argparse.Namespace) -> dict:
    return run_detection(session, _existing_dataset(session, args.dataset), "manual")


def show_alerts(session: Session, args: argparse.Namespace) -> dict:
    dataset = _existing_dataset(session, args.dataset)
    alerts = session.scalars(
        select(Alert)
        .where(Alert.dataset_id == dataset.id, Alert.is_current)
        .order_by(Alert.last_event_at.desc(), Alert.id)
        .limit(args.limit)
    )
    return {
        "dataset": dataset.name,
        "data_status": dataset.data_status,
        "alerts": [
            {
                "id": alert.id,
                "title": alert.title,
                "classification": alert.classification,
                "priority": alert.priority,
                "confidence": alert.confidence,
                "status": alert.status,
                "events": alert.event_count,
                "last_event_at": alert.last_event_at,
                "reason": alert.evidence["classification_reason"]["detail"],
            }
            for alert in alerts
        ],
    }


def demo(session: Session, args: argparse.Namespace) -> dict:
    return load_demo(session, args.dataset)


def show_signals(session: Session, args: argparse.Namespace) -> dict:
    dataset = _existing_dataset(session, args.dataset)
    return {
        "dataset": dataset.name,
        "data_status": dataset.data_status,
        "signals": [
            {
                "id": s.id,
                "type": s.rule_id,
                "category": s.category,
                "result": s.result,
                "confidence": s.confidence,
                "revision": s.input_revision,
                "reasons": s.reasons,
                "limitations": s.limitations,
                "evidence": s.evidence,
            }
            for s in list_signals(session, dataset, args.type, args.limit)
        ],
    }


def show_status(session: Session, args: argparse.Namespace) -> dict:
    dataset = _existing_dataset(session, args.dataset)
    jobs = session.scalars(
        select(CollectionJob)
        .where(CollectionJob.dataset_id == dataset.id)
        .order_by(CollectionJob.started_at.desc())
        .limit(args.limit)
    )
    checkpoints = session.scalars(
        select(CollectionCheckpoint).where(CollectionCheckpoint.dataset_id == dataset.id)
    )
    return {
        "dataset": dataset.name,
        "data_status": dataset.data_status,
        "checkpoints": [
            {"prefix": c.prefix, "resume_date": c.resume_date, "updated_at": c.updated_at}
            for c in checkpoints
        ],
        "jobs": [job_report(job) for job in jobs],
    }


def _interval(value: str) -> int:
    seconds = int(value)
    if seconds < 60:
        raise argparse.ArgumentTypeError("must be at least 60 seconds")
    return seconds


def _lookback(value: str) -> int:
    days = int(value)
    if not 1 <= days <= 90:
        raise argparse.ArgumentTypeError("must be between 1 and 90")
    return days


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m app.cli", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)

    def command(name: str, help_text: str, run: Callable | None = None) -> argparse.ArgumentParser:
        sub = commands.add_parser(name, help=help_text)
        sub.add_argument("--dataset", required=True)
        sub.set_defaults(run=run)
        return sub

    inventory = command("inventory", "Chụp IAM role, policy, instance profile, EC2", run_inventory)
    s3 = command("cloudtrail-s3", "Đọc log CloudTrail từ S3 bucket của trail", run_s3)
    s3.add_argument("--since", type=date.fromisoformat, help="YYYY-MM-DD, bắt buộc lần đầu")
    s3.add_argument("--lookback-days", type=_lookback, default=2)
    for sub in (inventory, s3):
        sub.add_argument("--every", type=_interval, metavar="SECONDS", help="Lặp lại định kỳ")
    files = command("cloudtrail-file", "Import tệp CloudTrail JSON hoặc JSON.GZ", run_import)
    files.add_argument("paths", nargs="+", type=Path)
    files.add_argument(
        "--data-status",
        choices=[item.value for item in IMPORTABLE],
        help="Mặc định: unknown ở Live Mode, synthetic ở Demo Mode",
    )
    commands.add_parser("check-config", help="Kiểm tra cấu hình, không gọi AWS")
    status = command("status", "Xem checkpoint và các lần thu thập gần nhất")
    status.set_defaults(show=show_status)
    profile = command("profile-import", "Nhập hồ sơ nghiệp vụ YAML hoặc JSON thành bản nháp")
    profile.add_argument("path", type=Path)
    profile.set_defaults(show=import_profile_file)
    command("analyze", "Đánh giá quyền, ngữ cảnh, hành vi và sinh tín hiệu").set_defaults(
        show=analyze
    )
    command("detect", "Chạy toàn bộ luồng phát hiện và cập nhật cảnh báo").set_defaults(show=detect)
    command("demo", "Tạo dataset Synthetic để trình diễn").set_defaults(show=demo)
    alerts = command("alerts", "Xem các cảnh báo hiện hành")
    alerts.add_argument("--limit", type=int, default=50)
    alerts.set_defaults(show=show_alerts)
    signals = command("signals", "Xem các tín hiệu hiện hành")
    signals.add_argument("--type", choices=sorted(ALL_CATEGORIES))
    signals.add_argument("--limit", type=int, default=100)
    signals.set_defaults(show=show_signals)
    status.add_argument("--limit", type=int, default=10)
    return parser


def _print(data: dict) -> None:
    print(json.dumps(data, ensure_ascii=False, default=str, indent=2), flush=True)


def _run_once(factory: sessionmaker[Session], settings: Settings, args) -> int:
    try:
        with factory() as session:
            if args.run is None:
                _print(args.show(session, args))
                return 0
            job = args.run(session, settings, args)
            _print(job_report(job))
            return 0 if job.status is JobStatus.SUCCEEDED else 1
    except AppError as error:
        print(f"{error.code}: {error.message}", file=sys.stderr)
        return 2


def main(argv: list[str] | None = None, settings: Settings | None = None) -> int:
    """Mã thoát: 0 đạt, 1 có phần lỗi (xem báo cáo), 2 không chạy được."""
    args = build_parser().parse_args(argv)
    settings = settings or settings_or_exit()
    if args.command == "check-config":
        problems = config_problems(settings)
        print("\n".join(map(str, problems)) or "ok")
        return 1 if any(problem.level == "error" for problem in problems) else 0
    configure_logging(settings.log_level, sys.stderr)  # stdout chỉ chứa báo cáo
    engine = build_engine(settings.database_url)
    factory = build_session_factory(engine)
    every = getattr(args, "every", None)
    try:
        code = _run_once(factory, settings, args)
        while every:
            time.sleep(every)
            code = _run_once(factory, settings, args)
        return code
    except KeyboardInterrupt:
        return 130
    finally:
        engine.dispose()


if __name__ == "__main__":
    sys.exit(main())

"""Nhập các tệp log được thả vào thư mục inbox: `inbox/<tên dataset>/<tệp>`.

Tệp không bị di chuyển hay xóa. Tệp đã xử lý được nhận ra qua đường dẫn, kích thước và thời điểm
sửa, ghi trong collected_objects như các tệp trên S3.
"""

import re
import time
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.cloudtrail.collector import INBOX_BUCKET, import_files
from app.collection import open_dataset
from app.db.models import CollectedObject, CollectionJob, DataStatus

SETTLE_SECONDS = 5  # bỏ qua tệp có thể còn đang được chép
MAX_FILES = 200
_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}")


def import_inbox(session: Session, root: Path, status: DataStatus) -> list[CollectionJob]:
    if not root.is_dir():
        return []
    jobs = []
    for folder in sorted(root.iterdir()):
        if not folder.is_dir() or not _NAME.fullmatch(folder.name):
            continue
        found = _candidates(folder)
        if not found:
            continue
        dataset = open_dataset(session, folder.name, status)
        rows = session.execute(
            select(CollectedObject.object_key, CollectedObject.etag).where(
                CollectedObject.dataset_id == dataset.id, CollectedObject.bucket == INBOX_BUCKET
            )
        )
        done = {(key, etag) for key, etag in rows}
        todo = {path: mark for path, mark in found.items() if mark not in done}
        if todo:
            batch = dict(list(todo.items())[:MAX_FILES])
            jobs.append(import_files(session, dataset, batch, tracked=batch))
    return jobs


def _candidates(folder: Path) -> dict[Path, tuple[str, str]]:
    now, found = time.time(), {}
    for path in sorted(folder.iterdir()):
        if path.is_symlink() or not path.is_file():
            continue
        if not path.name.lower().endswith((".json", ".json.gz")) or len(path.name) > 255:
            continue
        info = path.stat()
        if now - info.st_mtime >= SETTLE_SECONDS:
            found[path] = (path.name, f"{info.st_size}-{info.st_mtime_ns}")
    return found

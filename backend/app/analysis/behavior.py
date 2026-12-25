"""Đặc trưng hành vi, tính mới và tần suất bất thường. Hàm thuần, không truy cập database.

Thuật toán và pseudocode nằm trong docs/BEHAVIOR.md.
"""

import ipaddress
import math
import re
from collections import Counter, defaultdict
from collections.abc import Collection, Iterable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from statistics import median
from typing import Any

from app.db.models import EventOutcome

MODEL_VERSION = "behavior-1"
WINDOW = timedelta(hours=1)

PARAMS: dict[str, Any] = {
    "window_minutes": 60,
    "min_events": 30,  # số sự kiện có giá trị cần có cho mỗi đặc trưng
    "min_active_days": 5,
    "min_slot_samples": 5,
    "z_threshold": 3.5,
    "min_excess": 5,  # số yêu cầu tối thiểu vượt trung vị
    "max_values": 5000,
    "stale_after_days": 90,
}

Interval = tuple[datetime, datetime]


@dataclass(frozen=True)
class Observation:
    """Một sự kiện đã rút về các giá trị dùng để so sánh. None nghĩa là chưa biết."""

    occurred_at: datetime
    api: str | None
    outcome: EventOutcome
    resource: str | None = None
    source: str | None = None
    client: str | None = None

    @property
    def window(self) -> datetime:
        return hour_of(self.occurred_at)


# Tên đặc trưng -> thuộc tính của Observation
FEATURES = {"apis": "api", "resources": "resource", "sources": "source", "clients": "client"}


def hour_of(moment: datetime) -> datetime:
    return moment.astimezone(UTC).replace(minute=0, second=0, microsecond=0)


# Rút gọn giá trị


_ID_LIKE = re.compile(
    r"[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}|(?=[0-9a-f]*[0-9])[0-9a-f]{16,}", re.IGNORECASE
)


def resource_group(bucket: str | None, key: str | None, fallback: str | None = None) -> str | None:
    """Gộp object về thư mục, thay phần số và mã định danh.

    Nếu so từng key, một công việc ghi reports/2026-01-15/a.csv mỗi ngày sẽ luôn là tài nguyên mới.
    """
    if not bucket:
        return fallback
    if key is None:
        return bucket
    folder, slash, _ = key.rpartition("/")
    parts = [re.sub(r"\d+", "{n}", _ID_LIKE.sub("{id}", part)) for part in folder.split("/")]
    return f"{bucket}/{'/'.join(parts)}{slash}"


def source_group(ip: str | None, vpc_endpoint: str | None) -> str | None:
    """VPC endpoint nếu có, sau đó tới mạng /24 (IPv4) hoặc /48 (IPv6), sau cùng là tên dịch vụ."""
    if vpc_endpoint:
        return f"vpce:{vpc_endpoint}"
    if not ip:
        return None
    try:
        address = ipaddress.ip_address(ip)
    except ValueError:
        return f"service:{ip}"
    prefix = 24 if address.version == 4 else 48
    return f"net:{ipaddress.ip_network(f'{address}/{prefix}', strict=False)}"


def client_group(user_agent: str | None) -> str | None:
    """Tên công cụ và phiên bản chính, ví dụ aws-cli/2."""
    words = (user_agent or "").strip("[] ").split()
    if not words:
        return None
    name, _, version = words[0].partition("/")
    major = re.match(r"\d+", version)
    return f"{name.lower()[:100]}/{major.group()[:10]}" if major else name.lower()[:100]


# Xây baseline


def slot_names(window: datetime) -> tuple[str, str]:
    """Nhóm so sánh ưu tiên (ngày thường hoặc cuối tuần) và nhóm dự phòng, theo giờ UTC."""
    kind = "weekend" if window.weekday() >= 5 else "weekday"
    return f"{kind}:{window.hour}", f"any:{window.hour}"


def _summary(values: list[int]) -> dict[str, Any]:
    center = median(values)
    return {
        "n": len(values),
        "median": center,
        "mad": median(abs(value - center) for value in values),
        "max": max(values),
    }


def _windows(start: datetime, end: datetime, gaps: Collection[Interval]) -> list[datetime]:
    """Các giờ trọn vẹn trong khoảng học, bỏ giờ chạm vào khoảng mất log."""
    current = hour_of(start)
    if current < start:
        current += WINDOW
    result = []
    while current + WINDOW <= end:
        if not any(current < stop and begin < current + WINDOW for begin, stop in gaps):
            result.append(current)
        current += WINDOW
    return result


def build_features(
    observations: Iterable[Observation],
    start: datetime,
    end: datetime,
    *,
    coverage_confirmed: bool,
    gaps: Collection[Interval] = (),
    blocked: Collection[tuple[str, datetime]] = (),
    params: Mapping[str, Any] = PARAMS,
) -> tuple[dict[str, Any], int]:
    """Trả (đặc trưng, số sự kiện đã dùng).

    coverage_confirmed: người vận hành xác nhận log đầy đủ. Chỉ khi đó giờ không có sự kiện mới
    được tính là 0 yêu cầu. Nếu không, giờ trống là chưa biết và bị bỏ qua.
    blocked: các cặp (api, giờ) có sự kiện bị loại. Số đếm giờ đó không còn đúng nên không dùng.
    """
    values: dict[str, Counter[str]] = {name: Counter() for name in FEATURES}
    days: dict[str, set] = {name: set() for name in FEATURES}
    counts: dict[str, Counter[datetime]] = defaultdict(Counter)
    denied_apis: set[str] = set()
    outcomes: Counter[str] = Counter()
    hours = [0] * 24
    total = 0
    for item in observations:
        total += 1
        outcomes[item.outcome.value] += 1
        hours[item.window.hour] += 1
        if item.api:
            counts[item.api][item.window] += 1
        if item.outcome is EventOutcome.DENIED:
            # Yêu cầu bị từ chối không chứng minh đây là hoạt động bình thường.
            if item.api:
                denied_apis.add(item.api)
            continue
        for name, attribute in FEATURES.items():
            if (value := getattr(item, attribute)) is not None:
                values[name][value] += 1
                days[name].add(item.occurred_at.astimezone(UTC).date())

    windows = _windows(start, end, gaps)
    skipped = set(blocked)
    frequency = {}
    for api, by_window in counts.items():
        slots: dict[str, list[int]] = defaultdict(list)
        for window in windows:
            if (api, window) in skipped or (window not in by_window and not coverage_confirmed):
                continue
            for slot in slot_names(window):
                slots[slot].append(by_window[window])
        frequency[api] = {slot: _summary(samples) for slot, samples in sorted(slots.items())}

    known = outcomes["succeeded"] + outcomes["failed"] + outcomes["denied"]
    features = {
        "values": {name: dict(sorted(found.items())) for name, found in values.items()},
        "denied_apis": sorted(denied_apis),
        "frequency": dict(sorted(frequency.items())),
        "hours_utc": hours,
        "outcomes": dict(sorted(outcomes.items())),
        "success_rate": outcomes["succeeded"] / known if known else None,
        "failure_rate": (known - outcomes["succeeded"]) / known if known else None,
        "sufficiency": {
            name: _sufficiency(values[name], len(days[name]), params) for name in FEATURES
        },
    }
    return features, total


def _sufficiency(
    values: Counter[str], active_days: int, params: Mapping[str, Any]
) -> dict[str, Any]:
    events = values.total()
    reason = None
    if events < params["min_events"]:
        reason = "too_few_events"
    elif active_days < params["min_active_days"]:
        reason = "too_few_days"
    elif len(values) > params["max_values"]:
        reason = "too_many_values"
    return {"reason": reason, "events": events, "active_days": active_days}


# So sánh


@dataclass(frozen=True)
class Novelty:
    feature: str
    value: str
    seen_denied: bool = False


def find_novelty(item: Observation, features: dict[str, Any]) -> list[Novelty]:
    """Giá trị chưa có trong baseline. Bỏ qua giá trị chưa biết và đặc trưng chưa đủ dữ liệu."""
    found = []
    for name, attribute in FEATURES.items():
        value = getattr(item, attribute)
        if value is None or features["sufficiency"][name]["reason"]:
            continue
        if value not in features["values"][name]:
            denied = name == "apis" and value in features["denied_apis"]
            found.append(Novelty(name, value, denied))
    return found


@dataclass(frozen=True)
class FrequencyResult:
    unusual: bool | None  # None: không đủ mẫu
    slot: str | None = None
    history: dict[str, Any] | None = None
    scale: float | None = None
    score: float | None = None
    floor_used: bool = False
    fallback: bool = False


def check_frequency(
    observed: int,
    window: datetime,
    slots: dict[str, dict[str, Any]],
    params: Mapping[str, Any] = PARAMS,
) -> FrequencyResult:
    """Modified z-score dựa trên trung vị và MAD của cùng khung giờ. Chỉ xét phía tăng.

    z = (x - median) / max(1.4826 * MAD, sqrt(median), 1)
    Khi MAD đủ lớn, công thức trùng với 0.6745 * (x - median) / MAD. Sàn sqrt(median) là độ lệch
    chuẩn của một quá trình đếm Poisson, giúp MAD bằng 0 không biến mọi khác biệt nhỏ thành bất
    thường.
    """
    for index, slot in enumerate(slot_names(window)):
        history = slots.get(slot)
        if history is None or history["n"] < params["min_slot_samples"]:
            continue
        center = history["median"]
        spread = 1.4826 * history["mad"]
        floor = max(math.sqrt(center), 1.0)
        scale = max(spread, floor)
        score = (observed - center) / scale
        unusual = score > params["z_threshold"] and observed - center >= params["min_excess"]
        return FrequencyResult(
            unusual, slot, history, round(scale, 3), round(score, 2), spread < floor, index > 0
        )
    return FrequencyResult(None)

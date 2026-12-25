"""So sánh với phạm vi nghiệp vụ đã duyệt. Hàm thuần."""

from dataclasses import dataclass
from datetime import datetime

from app.analysis.policy import BUCKET_ACTIONS, Grant, covers


@dataclass(frozen=True)
class Scope:
    action: str
    bucket: str
    prefix: str = ""
    workload_arn: str | None = None
    utc_hour_start: int | None = None
    utc_hour_end: int | None = None

    def pattern(self, partition: str) -> str:
        base = f"arn:{partition}:s3:::{self.bucket}"
        return base if self.action in BUCKET_ACTIONS else f"{base}/{self.prefix}*"

    def contains(self, resource_arn: str) -> bool:
        """So tiền tố theo từng ký tự, phân biệt hoa thường.

        prefix được so trực tiếp, không diễn giải * hay ? vì object key có thể chứa chúng.
        """
        path = resource_arn.split(":::", 1)[-1]
        if self.action in BUCKET_ACTIONS:
            return path == self.bucket
        return path.startswith(f"{self.bucket}/{self.prefix}")

    def contains_hour(self, moment: datetime) -> bool:
        """Khoảng [start, end) theo giờ UTC. start lớn hơn end nghĩa là qua nửa đêm."""
        start, end = self.utc_hour_start, self.utc_hour_end
        if start is None or end is None:
            return True
        if start < end:
            return start <= moment.hour < end
        return moment.hour >= start or moment.hour < end


def excess_grants(grants: list[Grant], scopes: list[Scope], partition: str) -> list[Grant]:
    """Các vùng khai báo không nằm trọn trong một phạm vi đã duyệt cho cùng action."""
    return [
        grant
        for grant in grants
        if not any(
            scope.action == grant.action and _within(scope, grant.resource, partition)
            for scope in scopes
        )
    ]


def _within(scope: Scope, resource: str, partition: str) -> bool:
    if "*" in scope.prefix or "?" in scope.prefix:
        return False  # không so vùng được khi prefix chứa ký tự đại diện theo nghĩa đen
    # Partition viết dạng * trong policy vẫn chỉ trỏ tới partition của account.
    parts = resource.split(":", 2)
    if len(parts) == 3 and parts[1] == "*":
        resource = f"arn:{partition}:{parts[2]}"
    return covers(scope.pattern(partition), resource)

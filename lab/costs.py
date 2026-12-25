"""Ước tính chi phí lab. Giá lấy từ AWS Price List công khai, xem docs/LAB.md."""

from dataclasses import dataclass

PRICE_DATE = "2026-12-01"
REGION = "ap-southeast-1"
INSTANCE_HOUR = 0.0106  # t4g.micro Linux On-Demand
PUBLIC_IPV4_HOUR = 0.005
GP3_GB_MONTH = 0.096
DISK_GB = 8
DATA_EVENT = 0.000001
MANAGEMENT_EVENT = 0.00002  # chỉ tính khi account đã có trail khác ghi management events
S3_WRITE = 0.000005
S3_READ = 0.0000004


@dataclass(frozen=True)
class Line:
    name: str
    basis: str
    usd: float


def estimate(days: int, secondary_hours: int = 12, other_trail: bool = True) -> list[Line]:
    """Ước tính cao: không trừ free tier, và giả định phải trả tiền cho management events."""
    hours = days * 24
    objects = hours * 12 + 1000  # sao lưu mỗi giờ cộng các ca kiểm thử
    running = INSTANCE_HOUR + PUBLIC_IPV4_HOUR
    disk = 2 * DISK_GB * GP3_GB_MONTH / 30 * days
    # CloudTrail và bộ thu thập: mỗi Region một tệp mỗi 5 phút, đọc danh sách mỗi 5 phút.
    writes = objects / 2 + 2 * hours * 12
    reads = objects + 2 * hours * 12
    lists = 2 * 3 * hours * 12
    management = 500 * days if other_trail else 0
    return [
        Line("EC2 chính", f"{hours} giờ t4g.micro và IPv4 công khai", hours * running),
        Line("EC2 phụ", f"{secondary_hours} giờ, tắt khi không dùng", secondary_hours * running),
        Line("EBS gp3", f"2 ổ {DISK_GB} GB trong {days} ngày", disk),
        Line("CloudTrail data events", f"khoảng {objects} sự kiện", objects * DATA_EVENT),
        Line(
            "CloudTrail management events",
            "miễn phí nếu là trail đầu tiên của account" if other_trail else "bản đầu miễn phí",
            management * MANAGEMENT_EVENT,
        ),
        Line("S3", "yêu cầu và dưới 0,1 GB lưu trữ", (writes + lists) * S3_WRITE + reads * S3_READ),
        Line("VPC, S3 gateway endpoint, IAM, SSM Run Command, CloudFormation", "không tính phí", 0),
    ]


def total(lines: list[Line]) -> float:
    return sum(line.usd for line in lines)

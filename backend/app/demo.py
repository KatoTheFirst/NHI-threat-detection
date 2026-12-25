"""Tạo một dataset Synthetic để trình diễn, chạy qua đúng pipeline của dữ liệu thật.

Không có cảnh báo nào được viết sẵn: module này chỉ sinh cấu hình và log giả, phần còn lại do
collector, bộ chuẩn hóa và Detection Engine tạo ra. Dataset luôn có trạng thái synthetic.
"""

import json
import tempfile
import uuid
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.analysis import baselines, profiles
from app.analysis.profiles import ProfileInput
from app.analysis.service import analyze_dataset
from app.cloudtrail.collector import import_files
from app.cloudtrail.normalizer import NORMALIZER_VERSION
from app.core.errors import ConflictError
from app.db.models import (
    Dataset,
    DataStatus,
    IamPolicySnapshot,
    Identity,
    InstanceProfileSnapshot,
    WorkloadSnapshot,
)
from app.detection.engine import DetectionEngine
from app.inventory import collect_inventory
from app.repository import DatasetRepository, create_dataset

ACCOUNT, REGION = "111122223333", "us-east-1"
BUCKET = "synthetic-example-bucket"
ACTOR = "synthetic-demo"
LEARNING_DAYS, RECENT_DAYS = 21, 3
INSTANCES = {
    "report-reader": ["i-0000000000000a001", "i-0000000000000a002"],
    "backup-writer": ["i-0000000000000b001"],
    "legacy-sync": ["i-0000000000000c001"],
}
USUAL_IP, OTHER_IP = "192.0.2.10", "198.51.100.77"
CLI = "[aws-cli/2.15.3 md/synthetic]"


def _role_id(name: str) -> str:
    return "AROASYNTHETIC" + name.replace("-", "").upper()


def _role_arn(name: str) -> str:
    return f"arn:aws:iam::{ACCOUNT}:role/demo/{name}"


def _instance_arn(instance_id: str) -> str:
    return f"arn:aws:ec2:{REGION}:{ACCOUNT}:instance/{instance_id}"


def _allow(actions: list[str], *paths: str) -> dict[str, Any]:
    resources = ["*" if path == "*" else f"arn:aws:s3:::{BUCKET}/{path}" for path in paths]
    return {"Effect": "Allow", "Action": actions, "Resource": resources}


POLICIES = {
    # Cố ý rộng hơn nghiệp vụ để có quyền khai báo dư thừa.
    "report-reader": _allow(["s3:GetObject", "s3:PutObject", "s3:DeleteObject"], "*"),
    "backup-writer": _allow(["s3:PutObject"], "backups/*"),
    "legacy-sync": _allow(["s3:GetObject", "s3:PutObject"], "sync/*"),
}


class _Pages:
    def __init__(self, *pages: dict) -> None:
        self.pages = pages

    def paginate(self, **_: Any) -> Iterator[dict]:
        return iter(self.pages)


class _SyntheticClient:
    """Trả phản hồi cùng cấu trúc với IAM và EC2, không có mạng."""

    def __init__(self, service: str) -> None:
        self.service = service

    def get_paginator(self, _: str) -> _Pages:
        return _Pages(self._iam() if self.service == "iam" else self._ec2())

    @staticmethod
    def _iam() -> dict:
        def role(name: str) -> dict:
            reference = {"Arn": _role_arn(name), "RoleId": _role_id(name), "RoleName": name}
            return {
                **reference,
                "AssumeRolePolicyDocument": {
                    "Version": "2012-10-17",
                    "Statement": [
                        {
                            "Effect": "Allow",
                            "Principal": {"Service": "ec2.amazonaws.com"},
                            "Action": "sts:AssumeRole",
                        }
                    ],
                },
                "RolePolicyList": [
                    {
                        "PolicyName": f"{name}-s3",
                        "PolicyDocument": {"Version": "2012-10-17", "Statement": [POLICIES[name]]},
                    }
                ],
                "InstanceProfileList": [
                    {
                        "Arn": f"arn:aws:iam::{ACCOUNT}:instance-profile/demo/{name}",
                        "InstanceProfileId": f"AIPA{name}",
                        "InstanceProfileName": name,
                        "Roles": [reference],
                    }
                ],
            }

        return {"RoleDetailList": [role(name) for name in INSTANCES]}

    @staticmethod
    def _ec2() -> dict:
        instances = [
            {
                "InstanceId": instance_id,
                "State": {"Name": "running"},
                "VpcId": "vpc-synthetic",
                "SubnetId": "subnet-synthetic",
                "PublicIpAddress": USUAL_IP,
                "IamInstanceProfile": {
                    "Arn": f"arn:aws:iam::{ACCOUNT}:instance-profile/demo/{name}",
                    "Id": f"AIPA{name}",
                },
                "Tags": [{"Key": "Name", "Value": f"synthetic-{name}"}],
            }
            for name, ids in INSTANCES.items()
            for instance_id in ids
        ]
        return {"Reservations": [{"OwnerId": ACCOUNT, "Instances": instances}]}


def _event(role: str, at: datetime, api: str, key: str, **options: Any) -> dict[str, Any]:
    instance_id = options.get("instance", INSTANCES[role][0])
    # Phiên mới mỗi ngày, giống credential tạm thời được cấp lại.
    started = at.replace(hour=0, minute=0, second=0, microsecond=0)
    name = instance_id
    record = {
        "eventVersion": "1.11",
        "eventID": str(uuid.uuid4()),
        "eventTime": at.isoformat(),
        "eventSource": "s3.amazonaws.com",
        "eventName": api,
        "eventCategory": "Data",
        "awsRegion": REGION,
        "recipientAccountId": ACCOUNT,
        "sourceIPAddress": options.get("ip", USUAL_IP),
        "userAgent": options.get("agent", CLI),
        "requestParameters": {"bucketName": BUCKET, "key": key},
        "userIdentity": {
            "type": "AssumedRole",
            "principalId": f"{_role_id(role)}:{name}",
            "arn": f"arn:aws:sts::{ACCOUNT}:assumed-role/{role}/{name}",
            "accountId": ACCOUNT,
            "accessKeyId": f"synthetic-{role}-{name}-{started:%Y%m%d}",
            "sessionContext": {
                "sessionIssuer": {
                    "type": "Role",
                    "principalId": _role_id(role),
                    "arn": _role_arn(role),
                    "accountId": ACCOUNT,
                    "userName": role,
                },
                "attributes": {"creationDate": started.isoformat()},
            },
        },
    }
    if role != "legacy-sync":  # để có cả trường hợp chưa rõ workload
        record["userIdentity"]["inScopeOf"] = {
            "issuerType": "AWS::EC2::Instance",
            "credentialsIssuedTo": _instance_arn(instance_id),
        }
    if error := options.get("error"):
        record["errorCode"] = error
    return record


def _records(start: datetime, today: datetime) -> list[dict[str, Any]]:
    records = []
    days = LEARNING_DAYS + RECENT_DAYS
    for number in range(days):
        day = start + timedelta(days=number)
        folder = f"{day:%Y-%m-%d}"
        for i in range(18 + number % 5):  # công việc đọc báo cáo lúc 01:00 UTC
            at = day + timedelta(hours=1, seconds=20 * i)
            records.append(_event("report-reader", at, "GetObject", f"reports/{folder}/{i}.csv"))
        at = day + timedelta(hours=1, minutes=20)
        records.append(_event("report-reader", at, "PutObject", f"summary/{folder}/all.csv"))
        for hour in range(0, 24, 4):  # sao lưu bốn giờ một lần
            at = day + timedelta(hours=hour, minutes=5)
            records.append(_event("backup-writer", at, "PutObject", f"backups/{folder}/{hour}.bak"))
        for i in range(3):
            at = day + timedelta(hours=9 + i, minutes=30)
            records.append(_event("legacy-sync", at, "GetObject", f"sync/{folder}/{i}.json"))

    yesterday = today - timedelta(days=1)
    folder = f"{yesterday:%Y-%m-%d}"
    odd = {"ip": OTHER_IP, "agent": "curl/8.5.0"}
    late = yesterday + timedelta(hours=14)
    # Đọc dồn dập rồi xóa, từ nguồn và công cụ lạ.
    records += [
        _event("report-reader", late + timedelta(seconds=5 * i), "GetObject",
               f"reports/{folder}/{i}.csv", **odd)
        for i in range(45)
    ]  # fmt: skip
    records += [
        _event("report-reader", late + timedelta(minutes=10 + i), "DeleteObject",
               f"reports/{folder}/{i}.csv", **odd)
        for i in range(4)
    ]  # fmt: skip
    # Yêu cầu ngoài phạm vi nhưng bị từ chối.
    records += [
        _event("backup-writer", yesterday + timedelta(hours=8, minutes=i), "GetObject",
               f"payroll/{i}.csv", error="AccessDenied")
        for i in range(3)
    ]  # fmt: skip
    # Đúng nghiệp vụ nhưng là thư mục mới.
    at = today - timedelta(days=2) + timedelta(hours=1, minutes=25)
    records.append(_event("report-reader", at, "GetObject", "reports/archive/index.csv"))
    return records


def _profile(actions: dict[str, str], role: str, start: datetime, purpose: str) -> ProfileInput:
    return ProfileInput(
        purpose=purpose,
        scopes=[
            {"action": action, "bucket": BUCKET, "prefix": prefix}
            for action, prefix in actions.items()
        ],
        expected_workloads=[_instance_arn(item) for item in INSTANCES[role]],
        approved_cidrs=["192.0.2.0/24"],
        valid_from=start,
    )


def load_demo(session: Session, name: str) -> dict[str, Any]:
    if session.scalar(select(Dataset.id).where(Dataset.name == name)):
        raise ConflictError("Dataset already exists. Choose another name")
    dataset = create_dataset(session, name, DataStatus.SYNTHETIC)
    session.commit()
    repository = DatasetRepository(session, dataset.id)
    today = datetime.now(UTC).replace(hour=0, minute=0, second=0, microsecond=0)
    start = today - timedelta(days=LEARNING_DAYS + RECENT_DAYS)

    collect_inventory(
        session, dataset, lambda service, region=None: _SyntheticClient(service), "aws", [REGION],
        source="synthetic_inventory",
    )  # fmt: skip
    # Kịch bản giả định cấu hình đã được chụp từ trước giai đoạn học.
    for model in (IamPolicySnapshot, InstanceProfileSnapshot, WorkloadSnapshot):
        session.execute(
            update(model).where(model.dataset_id == dataset.id).values(observed_at=start)
        )
    identities = {
        row.name: row
        for row in session.scalars(select(Identity).where(Identity.dataset_id == dataset.id))
    }
    inputs = {
        "report-reader": _profile(
            {"s3:GetObject": "reports/", "s3:PutObject": "summary/"},
            "report-reader", start, "Tổng hợp báo cáo hằng ngày (Synthetic)",
        ),
        "backup-writer": _profile(
            {"s3:PutObject": "backups/"}, "backup-writer", start, "Sao lưu định kỳ (Synthetic)"
        ),
    }  # fmt: skip
    for role, data in inputs.items():
        profile = profiles.create_draft(repository, identities[role], data)
        profiles.approve(session, profile, 1, ACTOR)
        profile.approved_at = start  # hồ sơ đã được duyệt trước khi có hoạt động
    session.commit()

    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "synthetic-demo.json"
        path.write_text(json.dumps({"Records": _records(start, today)}), encoding="utf-8")
        import_files(session, dataset, [path])

    analyze_dataset(session, dataset, NORMALIZER_VERSION)
    data = baselines.LearningInput(
        window_start=start,
        window_end=start + timedelta(days=LEARNING_DAYS),
        coverage_confirmed=True,
    )
    for baseline in baselines.build(
        repository, identities["report-reader"], data, NORMALIZER_VERSION
    ):
        baselines.approve(repository, baseline, ACTOR, NORMALIZER_VERSION)
    profiles.suggest(repository, identities["legacy-sync"], NORMALIZER_VERSION)
    session.commit()
    summary = DetectionEngine(session, dataset).run()
    return {"dataset": name, "data_status": dataset.data_status, **summary}

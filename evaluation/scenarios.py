"""Sinh log cho từng kịch bản. Không import Detection Engine và không biết ngưỡng của nó.

Mỗi thực thể là một role riêng với tham số ngẫu nhiên theo seed, nên các kịch bản không ảnh hưởng
nhau. Giai đoạn học và ngày kiểm thử dùng hai bộ sinh số riêng.
"""

import random  # noqa: S311 (tái lập kịch bản, không phải bảo mật)
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

ACCOUNT, REGION, BUCKET = "111122223333", "us-east-1", "synthetic-eval-bucket"
LEARNING_DAYS = 14
FIRST_DAY = datetime(2026, 3, 2, tzinfo=UTC)
NO_LEARNING = {"I01", "I02", "I04"}
NO_PROFILE = {"I01"}


@dataclass
class Instance:
    scenario: str
    seed: int
    role: str
    hour: int  # giờ chạy hằng ngày
    volume: int  # số lượt đọc trung bình
    ip: str
    start: datetime
    training: list[dict[str, Any]] = field(default_factory=list)
    test: list[dict[str, Any]] = field(default_factory=list)

    @property
    def test_day(self) -> datetime:
        return self.start + timedelta(days=LEARNING_DAYS + 1)

    @property
    def arn(self) -> str:
        return f"arn:aws:iam::{ACCOUNT}:role/eval/{self.role}"

    @property
    def role_id(self) -> str:
        return "AROA" + self.role.replace("-", "").upper()

    @property
    def workload(self) -> str:
        return self._instance("a")

    def _instance(self, kind: str) -> str:
        number = f"{self.seed:04x}{int(self.scenario[1:]):02x}"
        return f"arn:aws:ec2:{REGION}:{ACCOUNT}:instance/i-0000{kind}{number}"

    def other_ip(self) -> str:
        return f"198.51.100.{10 + self.seed}"

    def event(self, at: datetime, api: str, key: str, **options: Any) -> dict[str, Any]:
        name = "job-session"
        issued_to = options.get("workload", self.workload)
        record = {
            "eventVersion": "1.11",
            "eventID": str(uuid.UUID(int=options["rng"].getrandbits(128), version=4)),
            "eventTime": at.isoformat(),
            "eventSource": "s3.amazonaws.com",
            "eventName": api,
            "eventCategory": "Data",
            "awsRegion": REGION,
            "recipientAccountId": ACCOUNT,
            "sourceIPAddress": options.get("ip", self.ip),
            "userAgent": options.get("agent", "[aws-cli/2.15.3 md/eval]"),
            "requestParameters": {"bucketName": BUCKET, "key": key},
            "userIdentity": {
                "type": "AssumedRole",
                "principalId": f"{self.role_id}:{name}",
                "arn": f"arn:aws:sts::{ACCOUNT}:assumed-role/{self.role}/{name}",
                "accessKeyId": f"synthetic-{self.role}-{at:%Y%m%d}",
                "inScopeOf": {
                    "issuerType": "AWS::EC2::Instance",
                    "credentialsIssuedTo": issued_to,
                },
                "sessionContext": {
                    "sessionIssuer": {
                        "type": "Role",
                        "principalId": self.role_id,
                        "arn": self.arn,
                        "accountId": ACCOUNT,
                        "userName": options.get("issuer_name", self.role),
                    },
                    "attributes": {"creationDate": f"{at:%Y-%m-%d}T00:00:00Z"},
                },
            },
        }
        if error := options.get("error"):
            record["errorCode"] = error
        return record

    def job(self, day: datetime, rng: random.Random, **options: Any) -> list[dict[str, Any]]:
        """Một lượt chạy: đọc các tệp trong ngày rồi ghi một bản tổng hợp."""
        factor = options.pop("factor", 1.0)
        hour = options.pop("hour", self.hour)
        count = max(round(self.volume * factor * rng.uniform(0.85, 1.15)), 1)
        begin = day + timedelta(hours=hour, minutes=rng.randint(0, 5))
        folder = f"{day:%Y-%m-%d}"
        reads = [
            self.event(
                begin + timedelta(seconds=9 * i), "GetObject", f"src/{folder}/{i}.csv",
                rng=rng, **options,
            )
            for i in range(count)
        ]  # fmt: skip
        at = begin + timedelta(minutes=45)
        write = self.event(at, "PutObject", f"out/{folder}/all.csv", rng=rng, **options)
        return [*reads, write]


def policy_change(instance: Instance, at: datetime, rng: random.Random) -> dict[str, Any]:
    """Management event do một người vận hành thực hiện trên role đang xét."""
    operator = Instance("N01", 0, "operator", 0, 0, "192.0.2.250", instance.start)
    record = operator.event(at, "PutRolePolicy", "", rng=rng)
    record |= {
        "eventSource": "iam.amazonaws.com",
        "eventCategory": "Management",
        "requestParameters": {"roleName": instance.role, "policyName": "deploy"},
    }
    return record


def build(scenario: str, seed: int) -> Instance:
    shape = random.Random(f"shape-{scenario}-{seed}")
    train, rng = (random.Random(f"{part}-{scenario}-{seed}") for part in ("train", "test"))
    one = Instance(
        scenario,
        seed,
        f"eval-{scenario.lower()}-{seed}",
        hour=shape.randint(1, 19),
        volume=shape.randint(8, 24),
        ip=f"192.0.2.{shape.randint(10, 120)}",
        start=FIRST_DAY + timedelta(days=shape.randint(0, 6)),
    )
    if scenario not in NO_LEARNING and not scenario.startswith("C"):
        for day in range(LEARNING_DAYS):
            one.training += one.job(one.start + timedelta(days=day), train)
    if not scenario.startswith("C"):
        one.test = _test_day(one, rng)
    return one


def _test_day(one: Instance, rng: random.Random) -> list[dict[str, Any]]:
    day, scenario = one.test_day, one.scenario
    quiet = day + timedelta(hours=one.hour + 3, minutes=10)  # khung giờ mà role luôn im lặng
    during = day + timedelta(hours=one.hour, minutes=50)
    usual = one.job(day, rng)

    def many(count: int, at: datetime, api: str, key: str, every: int = 9, **options: Any):
        step = timedelta(seconds=every)
        return [
            one.event(at + step * i, api, key.format(i=i), rng=rng, **options) for i in range(count)
        ]

    folder = f"src/{day:%Y-%m-%d}"
    match scenario:
        case "N01":
            return usual
        case "N02":
            return one.job(day, rng, factor=1.3)
        case "N03":
            return one.job(day, rng, agent="[aws-cli/2.17.40 md/eval]")
        case "N04":
            return one.job(day, rng, ip=f"192.0.2.{200 + one.seed}")
        case "N05":
            return one.job(day, rng, hour=one.hour + 1)
        case "N06":
            return one.job(day, rng, agent="[aws-cli/3.0.1 md/eval]")
        case "N07":
            return one.job(day, rng, ip=f"203.0.113.{10 + one.seed}")
        case "N08":
            return one.job(day, rng, factor=4)
        case "N09" | "N10":
            return usual + many(3, during, "GetObject", "reference/{i}.csv")
        case "N11":
            return usual + many(3, quiet, "GetObject", folder + "/{i}.csv")
        case "N12":
            return usual + many(5, during, "GetObject", "config/{i}.json", error="AccessDenied")
        case "N13":
            return [policy_change(one, day + timedelta(minutes=5), rng), *usual]
        case "V01":
            return usual + many(1, during, "GetObject", "hr/salaries.csv")
        case "V02":
            return usual + many(3, during, "DeleteObject", folder + "/{i}.csv")
        case "V03":
            return usual + many(2, during, "PutObject", "public/{i}.csv")
        case "V04":
            return usual + many(4, day + timedelta(hours=1), "GetObject", "hr/{i}.csv", every=3600)
        case "V05":
            return usual + many(
                5, quiet, "GetObject", "hr/{i}.csv", ip=one.other_ip(), agent="curl/8.5.0"
            )
        case "V06":
            changed = policy_change(one, day + timedelta(hours=one.hour, minutes=20), rng)
            return [*usual, changed, *many(2, during, "GetObject", "hr/{i}.csv")]
        case "B01":
            return usual + many(one.volume * 5, during, "GetObject", folder + "/{i}.csv", every=1)
        case "B02":
            return usual + many(one.volume * 2, quiet, "GetObject", folder + "/{i}.csv")
        case "B03":
            return usual + many(4, during, "GetObject", "src/archive/{i}/index.csv")
        case "B04":
            slow = day + timedelta(minutes=7)
            return usual + many(40, slow, "GetObject", folder + "/{i}.csv", every=1800)
        case "X01":
            return usual + one.job(day, rng, ip=one.other_ip(), agent="python-requests/2.31")
        case "X02":
            return usual + one.job(day, rng, ip=one.other_ip())
        case "X03":
            return usual + one.job(day, rng, workload=one._instance("b"))
        case "X04":
            return one.job(day, rng)
        case "I01" | "I02":
            return usual + many(3, during, "DeleteObject", folder + "/{i}.csv")
        case "I03":
            return usual + many(
                3, during, "DeleteObject", folder + "/{i}.csv", issuer_name="another-role"
            )
        case "I04":
            return usual + many(one.volume * 5, during, "GetObject", folder + "/{i}.csv", every=1)
    raise ValueError(scenario)


def profile(one: Instance) -> dict[str, Any] | None:
    """Hồ sơ nghiệp vụ mà người có thẩm quyền đã xác nhận cho role."""
    if one.scenario in NO_PROFILE:
        return None
    scopes = [("s3:GetObject", "src/"), ("s3:PutObject", "out/")]
    if one.scenario == "N09":
        scopes.append(("s3:GetObject", "reference/"))
    return {
        "purpose": "Evaluation job",
        "scopes": [{"action": a, "bucket": BUCKET, "prefix": p} for a, p in scopes],
        "expected_workloads": [one.workload],
        "approved_cidrs": ["192.0.2.0/24"],
        "valid_from": one.start,
    }


def policies(one: Instance) -> list[tuple[str, dict[str, Any]]]:
    """Policy cho các kịch bản cấu hình: (loại, nội dung)."""

    def allow(action: Any, *paths: str) -> dict[str, Any]:
        found = ["*" if p == "*" else f"arn:aws:s3:::{BUCKET}/{p}" for p in paths]
        return {"Effect": "Allow", "Action": action, "Resource": found}

    exact = [allow("s3:GetObject", "src/*"), allow("s3:PutObject", "out/*")]
    outside = {
        "Effect": "Deny",
        "Action": "s3:*",
        "NotResource": [f"arn:aws:s3:::{BUCKET}/src/*", f"arn:aws:s3:::{BUCKET}/out/*"],
    }
    wide = allow(["s3:GetObject", "s3:PutObject"], "*")
    match one.scenario:
        case "C01":
            found = [("inline", [allow("s3:*", "*")])]
        case "C02":
            found = [("inline", [*exact, allow("s3:GetObject", "hr/*")])]
        case "C03":
            found = [("inline", exact)]
        case "C04":
            # GetObject chỉ còn trong src và out, PutObject cũng vậy, nên cần thêm Deny theo action.
            only = [
                {"Effect": "Deny", "Action": action, "Resource": f"arn:aws:s3:::{BUCKET}/{path}"}
                for action, path in (("s3:GetObject", "out/*"), ("s3:PutObject", "src/*"))
            ]
            found = [("inline", [wide, outside, *only])]
        case "C05":
            found = [("inline", [wide]), ("permissions_boundary", exact)]
        case _:
            return []
    return [(kind, {"Version": "2012-10-17", "Statement": body}) for kind, body in found]

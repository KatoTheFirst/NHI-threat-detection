"""Kiểm thử tích hợp trên stack Compose thật, chỉ dùng thư viện chuẩn của Python.

    python scripts/integration_test.py [--browser]

Dùng tên dự án, cổng, volume, inbox và thư mục AWS riêng nên không đụng dữ liệu đang có, và
không đọc credential AWS. Log do script tự sinh, là dữ liệu tự tạo chứ không phải log AWS.
"""

import argparse
import json
import os
import re
import secrets
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
import uuid
from datetime import UTC, datetime, timedelta
from http.cookiejar import CookieJar
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ACCOUNT, BUCKET, DATASET = "111122223333", "synthetic-example-bucket", "integration"
ROLE, ROLE_ID = "integration-reader", "AROASYNTHETICINTEGR"
DAY = datetime.now(UTC).replace(hour=0, minute=0, second=0, microsecond=0)
START = DAY - timedelta(days=12)
LEARNED = START + timedelta(days=10)
TOKEN = secrets.token_urlsafe(36)


class Stack:
    def __init__(self, folder: Path) -> None:
        self.inbox = folder / "inbox"
        self.inbox.mkdir()
        (folder / "aws").mkdir()  # trống: AWS chắc chắn không dùng được
        self.url = "http://127.0.0.1:18088"
        self.env = {
            **{key: value for key, value in os.environ.items() if not key.startswith("AWS_")},
            "COMPOSE_PROJECT_NAME": "nhi-integration",
            "POSTGRES_PASSWORD": secrets.token_urlsafe(18),
            "POSTGRES_PORT": "15432",
            "BACKEND_PORT": "18000",
            "FRONTEND_PORT": "18088",
            "API_ADMIN_TOKEN": TOKEN,
            "APP_MODE": "live",
            "INBOX_PATH": self.inbox.as_posix(),
            "WORKER_INTERVAL_SECONDS": "2",
            "AWS_CONFIG_DIR": (folder / "aws").as_posix(),
            "AWS_PROFILE": "default",
            "AWS_COLLECTION_ENABLED": "true",
            "AWS_EXPECTED_ACCOUNT_ID": ACCOUNT,
            "AWS_REGIONS": "us-east-1",
            "AWS_DATASET": "aws-unavailable",
            "CLOUDTRAIL_BUCKET": "",
        }
        self.opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(CookieJar()))

    def compose(self, *args: str, check: bool = True) -> str:
        done = subprocess.run(
            ["docker", "compose", *args],
            cwd=ROOT, env=self.env, capture_output=True, text=True, encoding="utf-8",
        )  # fmt: skip
        if check and done.returncode:
            sys.exit(f"docker compose {' '.join(args)} failed:\n{done.stdout}{done.stderr}"[-4000:])
        return done.stdout + done.stderr

    def up(self, *args: str) -> None:
        self.compose(*args, "up", "-d", "--wait")
        self.call("POST", "/auth/login", {"token": TOKEN})

    def call(self, method: str, path: str, body: object = None) -> object:
        request = urllib.request.Request(
            f"{self.url}/api/v1{path}",
            method=method,
            data=None if body is None else json.dumps(body).encode(),
            headers={"Content-Type": "application/json", "X-NHI-Request": "1"},
        )
        try:
            with self.opener.open(request, timeout=120) as response:
                return json.load(response)
        except urllib.error.HTTPError as error:
            raise AssertionError(f"{method} {path}: {error.code} {error.read()[:500]}") from None

    def drop(self, name: str, records: list[dict]) -> None:
        """Chép xong mới đổi tên, giống cách người dùng nên thả tệp."""
        folder = self.inbox / DATASET
        folder.mkdir(exist_ok=True)
        data = json.dumps({"Records": records})
        (folder / f"{name}.tmp").write_text(data, encoding="utf-8")
        (folder / f"{name}.tmp").rename(folder / f"{name}.json")

    def overview(self) -> dict:
        return self.call("GET", f"/overview?dataset={DATASET}")

    def settled(self, events: int, seconds: int = 60) -> dict:
        """Chờ dịch vụ nền nhập đủ sự kiện và phát hiện xong, không gọi lệnh nào."""
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            names = {item["name"] for item in self.call("GET", "/datasets")}
            if DATASET in names:
                found = self.overview()
                processing = found["collection"]["processing"]
                run = processing["last_run"]
                done = run and run["status"] == "succeeded" and not processing["pending"]
                if found["events"] == events and done:
                    return found
            time.sleep(1)
        raise AssertionError(f"not processed after {seconds}s:\n{self.compose('logs', 'worker')[-3000:]}")


def event(at: datetime, api: str, key: str, ip: str = "192.0.2.10", agent: str = "aws-cli/2") -> dict:
    session = "integration-session"
    return {
        "eventVersion": "1.11",
        "eventID": str(uuid.uuid4()),
        "eventTime": at.isoformat(),
        "eventSource": "s3.amazonaws.com",
        "eventName": api,
        "eventCategory": "Data",
        "awsRegion": "us-east-1",
        "recipientAccountId": ACCOUNT,
        "sourceIPAddress": ip,
        "userAgent": agent,
        "requestParameters": {"bucketName": BUCKET, "key": key},
        "userIdentity": {
            "type": "AssumedRole",
            "principalId": f"{ROLE_ID}:{session}",
            "arn": f"arn:aws:sts::{ACCOUNT}:assumed-role/{ROLE}/{session}",
            "accessKeyId": f"synthetic-{at:%Y%m%d}",
            "sessionContext": {
                "sessionIssuer": {
                    "type": "Role",
                    "principalId": ROLE_ID,
                    "arn": f"arn:aws:iam::{ACCOUNT}:role/{ROLE}",
                    "accountId": ACCOUNT,
                    "userName": ROLE,
                },
                "attributes": {"creationDate": f"{at:%Y-%m-%d}T00:00:00Z"},
            },
        },
    }


def normal_days(count: int) -> list[dict]:
    return [
        event(START + timedelta(days=day, hours=1, seconds=i), "GetObject", f"reports/{day}/{i}.csv")
        for day in range(count)
        for i in range(10)
    ]


def state(stack: Stack) -> dict:
    """Mọi con số phải giữ nguyên khi chạy lại hoặc khởi động lại."""
    found = stack.overview()
    alerts = stack.call("GET", f"/alerts?dataset={DATASET}&limit=100")["items"]
    return {
        "events": found["events"],
        "identities": found["identities"],
        "alerts": sorted((a["id"], a["revision"], a["classification"], a["status"]) for a in alerts),
    }


def step(text: str) -> None:
    print(f"[{time.strftime('%H:%M:%S')}] {text}", flush=True)


def check(condition: object, message: str) -> None:
    if not condition:
        raise AssertionError(message)


def scenario(stack: Stack, browser: bool) -> None:
    step("Khởi động từ môi trường sạch (Live Mode)")
    stack.up()
    check(stack.call("GET", "/datasets") == [], "a new system must be empty")

    step("Thả tệp CloudTrail vào inbox, dịch vụ nền tự nhập và phân tích")
    learning = normal_days(10)
    stack.drop("learning", learning)
    found = stack.settled(len(learning))
    check(found["dataset"]["mode"] == "imported", "imported files must not be labelled AWS")

    step("Tạo và duyệt Business Profile")
    [identity] = stack.call("GET", f"/identities?dataset={DATASET}")["items"]
    check(identity["name"] == ROLE, "identity mapping")
    path = f"/identities/{identity['id']}"
    profile = stack.call("POST", f"{path}/profiles", {
        "purpose": "Integration test",
        "scopes": [{"action": "s3:GetObject", "bucket": BUCKET, "prefix": "reports/"}],
        "approved_cidrs": ["192.0.2.0/24"],
        "valid_from": START.isoformat(),
    })  # fmt: skip
    stack.call("POST", f"/profiles/{profile['id']}/approve", {"revision": 1})

    step("Dựng và duyệt baseline")
    [baseline] = stack.call("POST", f"{path}/baselines", {
        "window_start": START.isoformat(),
        "window_end": LEARNED.isoformat(),
        "coverage_confirmed": True,
    })  # fmt: skip
    check(baseline["sample_count"] == len(learning), "baseline must use every normal event")
    stack.call("POST", f"/baselines/{baseline['id']}/approve", {})

    step("Xử lý sự kiện mới và phát sinh cảnh báo")
    at = LEARNED + timedelta(days=1, hours=14)
    incident = [
        event(at + timedelta(seconds=i), "DeleteObject", f"reports/1/{i}.csv", "198.51.100.7", "curl/8")
        for i in range(3)
    ]
    stack.drop("incident", incident)
    stack.settled(len(learning) + len(incident))

    step("Truy ngược: cảnh báo → tín hiệu → sự kiện → bản ghi gốc → lần thu thập")
    query = f"/alerts?dataset={DATASET}&classification=suspected_nhi_abuse"
    [alert] = stack.call("GET", query)["items"]
    check((alert["priority"], alert["event_count"]) == ("critical", 3), f"unexpected alert {alert}")
    detail = stack.call("GET", f"/alerts/{alert['id']}")
    types = {signal["type"] for signal in detail["signals"]}
    check({"ActionOutsideBusinessScope", "NewAPI", "NewSource"} <= types, f"signals {types}")
    [first, *_] = stack.call("GET", f"/alerts/{alert['id']}/events")["items"]
    raw = stack.call("GET", f"/events/{first['event_id']}?dataset={DATASET}")
    check(raw["event_id"] in {item["eventID"] for item in incident}, "event id")
    check(raw["payload"]["eventName"] == "DeleteObject", "raw payload")
    check(re.fullmatch(r"file:incident\.json@sha256:[0-9a-f]{16}#\d", raw["source_ref"]), "source_ref")
    check(raw["collection_job"]["source"] == "cloudtrail_file", "collection job")
    check(detail["evidence"]["expected"]["business_profiles"][0]["version"] == 1, "profile version")

    if browser:
        step("Hiển thị cảnh báo trên dashboard bằng trình duyệt thật")
        npx = shutil.which("npx") or sys.exit("npx is required for --browser")
        env = {**stack.env, "E2E_URL": stack.url, "E2E_LIVE_DATASET": DATASET}
        done = subprocess.run(
            [npx, "playwright", "test", "e2e/integration.spec.ts"],
            cwd=ROOT / "frontend", env=env, capture_output=True, text=True, encoding="utf-8",
        )  # fmt: skip
        check(done.returncode == 0, done.stdout[-3000:])

    step("Thả lại cùng nội dung: không có sự kiện hay cảnh báo trùng")
    before = state(stack)
    stack.drop("incident-again", incident)
    deadline = time.monotonic() + 40
    while time.monotonic() < deadline:
        jobs = stack.call("GET", f"/collection?dataset={DATASET}")["jobs"]
        if jobs[0]["duplicate_count"] == len(incident):
            break
        time.sleep(1)
    else:
        raise AssertionError("the repeated file was not processed")
    stack.settled(before["events"])
    check(state(stack) == before, "replay changed the results")

    step("Tắt toàn bộ, khởi động lại: dữ liệu còn nguyên")
    stack.compose("down")
    stack.up()
    stack.settled(before["events"])
    check(state(stack) == before, "restart changed the results")

    step("Chỉ khởi động lại backend và worker, dashboard vẫn dùng được")
    stack.compose("stop", "worker", "backend")
    stack.compose("run", "--rm", "collector", "check-config", check=False)  # chiếm địa chỉ cũ
    stack.compose("up", "-d", "--wait")
    time.sleep(6)
    stack.call("POST", "/auth/login", {"token": TOKEN})
    check(state(stack) == before, "a backend restart changed the results")

    step("AWS không khả dụng: lỗi hiện rõ, phần còn lại vẫn chạy")
    stack.up("--profile", "aws")
    deadline = time.monotonic() + 60
    while "aws-unavailable" not in {d["name"] for d in stack.call("GET", "/datasets")}:
        check(time.monotonic() < deadline, stack.compose("logs", "aws-worker")[-2000:])
        time.sleep(1)
    time.sleep(3)
    failed = stack.call("GET", "/collection?dataset=aws-unavailable")
    [job] = failed["jobs"]
    check(job["status"] == "failed" and job["error_code"], f"job {job}")
    check(failed["aws_connected_at"] is None, "must not claim a connection")
    print(f"           error_code: {job['error_code']}")
    check(all(worker["alive"] for worker in failed["processing"]["workers"]), "workers must stay up")
    check(state(stack) == before, "an AWS failure must not change other data")
    logs = stack.compose("logs", "aws-worker", "worker", "backend")
    check(TOKEN not in logs and stack.env["POSTGRES_PASSWORD"] not in logs, "secret in logs")

    step("Demo Mode: database riêng, chỉ có dữ liệu Synthetic")
    stack.compose("--profile", "aws", "down")
    stack.env["APP_MODE"] = "demo"
    stack.up()
    datasets = stack.call("GET", "/datasets")
    check({item["mode"] for item in datasets} == {"synthetic"}, f"datasets {datasets}")
    demo = stack.call("GET", "/overview?dataset=demo-synthetic")
    check(demo["open_alerts_by_class"]["suspected_nhi_abuse"] >= 1, "demo alerts")
    refused = stack.compose(
        "run", "--rm", "collector", "cloudtrail-file", "/import/x.json",
        "--dataset", "x", "--data-status", "unknown", check=False,
    )  # fmt: skip
    check("not allowed in demo mode" in refused, refused[-500:])

    step("Trở lại Live Mode: không lẫn dữ liệu demo")
    stack.compose("down")
    stack.env["APP_MODE"] = "live"
    stack.up()
    names = {item["name"] for item in stack.call("GET", "/datasets")}
    check(names == {DATASET, "aws-unavailable"}, f"datasets {names}")
    check(state(stack) == before, "switching modes changed live data")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--browser", action="store_true", help="Kiểm tra thêm bằng Playwright")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        stack = Stack(Path(folder))
        profiles = ("--profile", "aws", "--profile", "tools")
        stack.compose(*profiles, "down", "-v")
        step("Build image")
        stack.compose(*profiles, "build")
        try:
            scenario(stack, args.browser)
        except AssertionError as error:
            print(f"FAILED: {error}", file=sys.stderr)
            return 1
        finally:
            stack.compose(*profiles, "down", "-v", "--rmi", "local")
    print("PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())

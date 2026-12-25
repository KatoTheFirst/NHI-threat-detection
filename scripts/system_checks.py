"""Kiểm tra bảo mật lúc chạy và đo độ trễ trên stack Compose thật.

    python scripts/system_checks.py [--rounds 8]

Dùng lại stack riêng của integration_test.py. Ghi evaluation/results/system.json. Độ trễ đo từ lúc
tệp log xuất hiện tới lúc cảnh báo đọc được qua API. CloudTrail không tham gia nên độ trễ giao log
của AWS không nằm trong số này.
"""

import argparse
import json
import re
import statistics
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from datetime import UTC, datetime, timedelta
from pathlib import Path

from integration_test import BUCKET, DATASET, ROOT, START, Stack, event, normal_days, step

OUTPUT = ROOT / "evaluation" / "results" / "system.json"
SERVICES = ("backend", "worker", "aws-worker", "frontend", "db")


def docker(*args: str) -> str:
    return subprocess.run(
        ["docker", *args], capture_output=True, text=True, encoding="utf-8", check=True
    ).stdout


def fetch(url: str, method: str = "GET", headers: dict | None = None, body: bytes | None = None):
    request = urllib.request.Request(url, method=method, headers=headers or {}, data=body)
    try:
        with urllib.request.urlopen(request, timeout=20) as response:
            return response.status, dict(response.headers), response.read()
    except urllib.error.HTTPError as error:
        return error.code, dict(error.headers), error.read()


def security(stack: Stack) -> list[dict]:
    results = []

    def record(name: str, passed: bool, observed: object) -> None:
        results.append({"check": name, "passed": bool(passed), "observed": observed})

    details = {}
    for service in SERVICES:
        container = stack.compose("ps", "-q", service).strip().splitlines()[-1]
        [details[service]] = json.loads(docker("inspect", container))

    ports = {
        binding["HostIp"]
        for info in details.values()
        for bindings in (info["HostConfig"]["PortBindings"] or {}).values()
        for binding in bindings
    }
    record("Mọi cổng chỉ mở trên 127.0.0.1", ports == {"127.0.0.1"}, sorted(ports))

    users = {}
    for service in ("backend", "worker", "aws-worker", "frontend"):
        users[service] = docker("exec", details[service]["Id"], "id", "-u").strip()
    record("Container ứng dụng không chạy bằng root", "0" not in users.values(), users)

    mounts = {
        service: [m["Destination"] for m in info["Mounts"] if m["Destination"].endswith(".aws")]
        for service, info in details.items()
    }
    with_aws = [service for service, found in mounts.items() if found]
    record("Chỉ aws-worker thấy thư mục AWS", with_aws == ["aws-worker"], with_aws)
    writable = [
        m["Destination"]
        for service in ("worker", "aws-worker")
        for m in details[service]["Mounts"]
        if m["RW"]
    ]
    record("Mount của worker là chỉ đọc", not writable, writable)
    privileged = [s for s, info in details.items() if info["HostConfig"]["Privileged"]]
    record("Không container nào chạy đặc quyền", not privileged, privileged)

    status, headers, _ = fetch(stack.url)
    lower = {key.lower(): value for key, value in headers.items()}
    policy = lower.get("content-security-policy", "")
    safe = "default-src 'self'" in policy and "unsafe" not in policy
    record("Dashboard có Content-Security-Policy chặt", safe, policy)
    record("Có X-Content-Type-Options", lower.get("x-content-type-options") == "nosniff",
           lower.get("x-content-type-options"))  # fmt: skip
    record("Không lộ phiên bản nginx", not re.search(r"\d", lower.get("server", "")),
           lower.get("server"))  # fmt: skip
    status, _, _ = fetch(stack.url, headers={"Host": "evil.example"})
    record("Từ chối tên miền lạ (DNS rebinding)", status == 421, status)
    status, headers, _ = fetch(
        f"{stack.url}/api/v1/datasets", "OPTIONS",
        {"Origin": "https://evil.example", "Access-Control-Request-Method": "GET"},
    )  # fmt: skip
    allowed = [k for k in headers if k.lower() == "access-control-allow-origin"]
    record("Không cho phép CORS", not allowed, status)
    status, _, _ = fetch(
        f"{stack.url}/api/v1/auth/login", "POST", {"Content-Type": "application/json"},
        b'{"token":"' + b"x" * 3_000_000 + b'"}',
    )  # fmt: skip
    record("Yêu cầu quá lớn bị nginx chặn", status == 413, status)
    status, _, _ = fetch(f"{stack.url}/api/v1/datasets")
    record("API từ chối khi chưa đăng nhập", status == 401, status)
    status, _, body = fetch(f"{stack.url}/../../etc/passwd")
    record("Không đọc được tệp ngoài thư mục web", b"root:" not in body, status)

    logs = stack.compose("--profile", "aws", "logs")
    secrets = [stack.env["API_ADMIN_TOKEN"], stack.env["POSTGRES_PASSWORD"]]
    record("Log không chứa bí mật", not any(item in logs for item in secrets), "đã quét mọi dịch vụ")
    return results


def latency(stack: Stack, rounds: int) -> dict:
    """Mỗi vòng thả một vi phạm vào một ngày riêng, chờ cảnh báo mới xuất hiện."""
    learning = normal_days(3)
    stack.drop("learning", learning)
    stack.settled(len(learning), seconds=120)
    [identity] = stack.call("GET", f"/identities?dataset={DATASET}")["items"]
    path = f"/identities/{identity['id']}"
    draft = stack.call("POST", f"{path}/profiles", {
        "purpose": "Latency test",
        "scopes": [{"action": "s3:GetObject", "bucket": BUCKET, "prefix": "reports/"}],
        "valid_from": START.isoformat(),
    })  # fmt: skip
    stack.call("POST", f"/profiles/{draft['id']}/approve", {"revision": 1})
    stack.settled(len(learning), seconds=120)

    def alerts() -> int:
        query = f"/alerts?dataset={DATASET}&classification=business_scope_violation&limit=100"
        return len(stack.call("GET", query)["items"])

    total, processing = [], []
    for number in range(rounds):
        time.sleep(number * 2 % 15)  # lệch pha với chu kỳ của worker
        at = START + timedelta(days=4, hours=number)
        # Mỗi vòng một tài nguyên khác nhóm nên luôn là cảnh báo mới.
        key = f"outside{chr(97 + number)}/file.csv"
        before = alerts()
        began = time.monotonic()
        stack.drop(f"round-{number}", [event(at, "GetObject", key)])
        while alerts() == before:
            if time.monotonic() - began > 120:
                raise AssertionError("no alert after 120 seconds")
            time.sleep(0.25)
        total.append(round(time.monotonic() - began, 2))
        items = stack.call("GET", f"/events?dataset={DATASET}&limit=100")["items"]
        [mine] = [item for item in items if item["resource_name"].endswith(key)]
        finished = stack.overview()["collection"]["processing"]["last_run"]["finished_at"]
        spent = datetime.fromisoformat(finished) - datetime.fromisoformat(mine["received_at"])
        processing.append(round(spent.total_seconds(), 2))
    return {
        "rounds": rounds,
        "worker_interval_seconds": 15,
        "events_in_dataset": len(learning) + rounds,
        "file_to_alert_seconds": total,
        "file_to_alert_median": statistics.median(total),
        "file_to_alert_max": max(total),
        "ingest_to_detection_seconds": processing,
        "ingest_to_detection_median": statistics.median(processing),
        "cloudtrail_delivery_seconds": None,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rounds", type=int, default=8)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        stack = Stack(Path(folder))
        stack.env["WORKER_INTERVAL_SECONDS"] = "15"  # giá trị mặc định của sản phẩm
        profiles = ("--profile", "aws", "--profile", "tools")
        stack.compose(*profiles, "down", "-v")
        stack.compose(*profiles, "build")
        try:
            step("Khởi động")
            stack.up("--profile", "aws")
            step("Đo độ trễ")
            measured = latency(stack, args.rounds)
            step("Kiểm tra bảo mật lúc chạy")
            checks = security(stack)
        finally:
            stack.compose(*profiles, "down", "-v", "--rmi", "local")
    data = {
        "generated_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "data_status": "synthetic",
        "security": checks,
        "latency": measured,
    }
    OUTPUT.write_text(json.dumps(data, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    for item in checks:
        print("PASS" if item["passed"] else "FAIL", item["check"], "|", item["observed"])
    print(json.dumps(measured))
    return 0 if all(item["passed"] for item in checks) else 1


if __name__ == "__main__":
    sys.exit(main())

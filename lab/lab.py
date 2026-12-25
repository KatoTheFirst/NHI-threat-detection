"""Lab thực nghiệm AWS. Xem docs/LAB.md trước khi dùng.

plan, preflight            không tạo gì
create --approve-cost      tạo tài nguyên CÓ PHÍ
profile, baseline          chuẩn bị hồ sơ và baseline trong sản phẩm
run, evaluate, evidence    chạy ca, chấm kết quả, lưu bằng chứng
destroy --confirm <id>     xóa toàn bộ lab
"""

import argparse
import json
import os
import secrets
import string
import sys
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from botocore.exceptions import BotoCoreError, ClientError, WaiterError

import aws
import costs
from cases import CASES, Case, Verdict, judge, shell
from product import Product, ProductError
from redact import redact

HOME = Path(os.environ.get("LAB_HOME", "/lab-private"))
REGION = costs.REGION
RESOURCES = [
    ("CloudFormation stack", "Gói mọi tài nguyên bên dưới để tạo và xóa cùng nhau"),
    ("S3 bucket data", "Dữ liệu nghiệp vụ giả lập và bản sao lưu"),
    ("S3 bucket restricted", "Dữ liệu ngoài nhiệm vụ của workload"),
    ("S3 bucket trail", "Log CloudTrail, tự hết hạn sau 30 ngày"),
    (
        "CloudTrail trail nhiều Region",
        "Ghi management write events và S3 data events của hai bucket",
    ),
    ("VPC, 2 subnet, internet gateway, security group không có cổng vào", "Mạng riêng của lab"),
    ("S3 gateway endpoint", "Cho workload chính một ngữ cảnh mạng khác workload phụ"),
    ("IAM role backup và instance profile", "Danh tính của workload, có quyền dư thừa cố ý"),
    ("IAM role monitor", "Quyền chỉ đọc cho sản phẩm"),
    ("EC2 t4g.micro chính", "Sao lưu mỗi giờ, tạo dữ liệu baseline"),
    ("EC2 t4g.micro phụ", "Cùng role nhưng khác máy và khác mạng, chỉ bật cho TC04 và TC06"),
]


def now() -> datetime:
    return datetime.now(UTC)


class State:
    path = HOME / "state.json"

    @classmethod
    def load(cls) -> dict[str, Any]:
        if not cls.path.exists():
            raise aws.LabError("Chưa có lab nào. Chạy plan, preflight rồi create")
        return json.loads(cls.path.read_text(encoding="utf-8"))

    @classmethod
    def save(cls, state: dict[str, Any]) -> None:
        cls.path.parent.mkdir(parents=True, exist_ok=True)
        cls.path.write_text(json.dumps(state, indent=2, ensure_ascii=False), encoding="utf-8")


def operator() -> aws.Operator:
    return aws.open_operator(
        os.environ.get("LAB_AWS_PROFILE", ""), REGION, os.environ.get("AWS_EXPECTED_ACCOUNT_ID", "")
    )


def product(state: dict[str, Any]) -> Product:
    token = os.environ.get("API_ADMIN_TOKEN", "")
    return Product(os.environ.get("PRODUCT_URL", "http://backend:8000"), token, state["dataset"])


def plan(args: argparse.Namespace) -> None:
    print(
        f"Region: {REGION}. Giá AWS Price List hiệu lực {costs.PRICE_DATE}, USD, chưa gồm thuế.\n"
    )
    print("Tài nguyên sẽ tạo:")
    for name, purpose in RESOURCES:
        print(f"  - {name}: {purpose}")
    lines = costs.estimate(args.days)
    print(f"\nƯớc tính cho {args.days} ngày, không trừ free tier:")
    for line in lines:
        print(f"  {line.usd:7.3f}  {line.name} ({line.basis})")
    print(f"  {costs.total(lines):7.2f}  Tổng")
    print("\nChốt phí: instance đang chạy tự terminate khi quá hạn.")
    print("Instance phụ đang tắt vẫn tốn phí ổ đĩa, nên luôn chạy destroy.")
    print("Dọn dẹp: destroy --confirm <LAB_ID>")


def preflight(_: argparse.Namespace) -> None:
    who = operator()
    print("Account đúng với AWS_EXPECTED_ACCOUNT_ID, không phải root.")
    count = aws.other_trails(who, None)
    print(f"Trail hiện có: {count}. " + ("Management events của lab sẽ tính phí." if count else ""))
    stacks = aws.lab_stacks(who)
    print(f"Lab đang tồn tại: {', '.join(stacks) or 'không có'}")


def create(args: argparse.Namespace) -> None:
    if not args.approve_cost:
        raise aws.LabError("Lệnh này tạo tài nguyên có phí. Thêm --approve-cost khi đã duyệt plan")
    if State.path.exists():
        raise aws.LabError("Đang có một lab. Dọn nó trước khi tạo lab mới")
    who = operator()
    lab_id = secrets.choice(string.ascii_lowercase) + "".join(
        secrets.choice(string.ascii_lowercase + string.digits) for _ in range(7)
    )
    deadline = now() + timedelta(days=args.days)
    state = {
        "lab_id": lab_id, "region": REGION, "dataset": f"lab-{lab_id}",
        "created_at": now().isoformat(), "deadline": deadline.isoformat(),
        "outputs": {}, "runs": {}, "results": {},
    }  # fmt: skip
    State.save(state)  # lưu trước, để destroy được cả khi bước sau hỏng
    print(f"Lab {lab_id}: đang tạo stack, mất vài phút...", flush=True)
    state["outputs"] = aws.create_stack(who, lab_id, int(deadline.timestamp()))
    State.save(state)
    print(f"Đã tạo {aws.seed_objects(who, state['outputs'])} object giả lập")
    aws.set_secondary(who, state["outputs"]["SecondaryInstance"], running=False)
    _write_product_env(state)
    print(f"Hạn tự terminate: {deadline:%Y-%m-%d %H:%M} UTC")
    print("Bước tiếp theo: thêm AWS profile và khởi động sản phẩm, xem docs/LAB.md")


def _write_product_env(state: dict[str, Any]) -> None:
    created = datetime.fromisoformat(state["created_at"])
    values = {
        "APP_MODE": "live",
        "AWS_COLLECTION_ENABLED": "true",
        "AWS_PROFILE": "nhi-lab-monitor",
        "AWS_REGIONS": f"{REGION},us-east-1",
        "AWS_DATASET": state["dataset"],
        "CLOUDTRAIL_BUCKET": state["outputs"]["TrailBucket"],
        "CLOUDTRAIL_BUCKET_REGION": REGION,
        "CLOUDTRAIL_PREFIX": "",
        "CLOUDTRAIL_ORGANIZATION_ID": "",
        "CLOUDTRAIL_SINCE": f"{created:%Y-%m-%d}",
        "COLLECT_INTERVAL_SECONDS": "300",
        "INVENTORY_INTERVAL_SECONDS": "3600",
    }
    text = "".join(f"{key}={value}\n" for key, value in values.items())
    (HOME / "product.env").write_text(text, encoding="utf-8")
    profile = (
        f"[profile nhi-lab-monitor]\nrole_arn = {state['outputs']['MonitorRoleArn']}\n"
        f"source_profile = {os.environ.get('LAB_AWS_PROFILE', '')}\nregion = {REGION}\n"
    )
    (HOME / "aws-profile.txt").write_text(profile, encoding="utf-8")


def status(_: argparse.Namespace) -> None:
    state = State.load()
    age = now() - datetime.fromisoformat(state["created_at"])
    hours = age.total_seconds() / 3600
    print(f"Lab {state['lab_id']}, dataset {state['dataset']}, tuổi {hours:.1f} giờ")
    print(f"Hạn tự terminate: {state['deadline']}")
    for case_id in sorted(CASES):
        run = state["runs"].get(case_id)
        result = state["results"].get(case_id, {})
        print(
            f"  {case_id} {CASES[case_id].title}: "
            f"{result.get('verdict', Verdict.NOT_RUN)}"
            f"{' (đã chạy lúc ' + run['started_at'][:16] + ')' if run else ''}"
        )


def _scopes(state: dict[str, Any], with_reports: bool) -> list[dict[str, str]]:
    bucket = state["outputs"]["DataBucket"]
    scopes = [
        {"action": "s3:GetObject", "bucket": bucket, "prefix": "business/"},
        {"action": "s3:PutObject", "bucket": bucket, "prefix": "backups/"},
    ]
    if with_reports:
        scopes.append({"action": "s3:GetObject", "bucket": bucket, "prefix": "reports/"})
    return scopes


def profile(args: argparse.Namespace) -> None:
    """Hồ sơ nghiệp vụ của workload. Việc xác nhận là của con người."""
    state = State.load()
    api, names = product(state), state["outputs"]
    identity = api.identity(names["WorkloadRoleArn"])["id"]
    instance = (
        f"arn:aws:ec2:{REGION}:{names['WorkloadRoleArn'].split(':')[4]}:"
        f"instance/{names['PrimaryInstance']}"
    )
    draft = api.call("POST", f"/identities/{identity}/profiles", {
        "purpose": "Lab: sao lưu dữ liệu nghiệp vụ giả lập mỗi giờ"
        + (", đọc thêm báo cáo tháng (thay đổi đã duyệt)" if args.with_reports else ""),
        "scopes": _scopes(state, args.with_reports),
        "expected_workloads": [instance],
        "approved_vpc_endpoints": [names["S3Endpoint"]],
        "valid_from": None if args.with_reports else state["created_at"],
    })  # fmt: skip
    print(f"Đã tạo bản nháp phiên bản {draft['version']}")
    if args.approve:
        body = {"revision": draft["revision"], "replace_current": args.with_reports}
        api.call("POST", f"/profiles/{draft['id']}/approve", body)
        print("Đã duyệt theo yêu cầu của người chạy lệnh")
    else:
        print("Xem và duyệt trên dashboard, trang Hồ sơ nghiệp vụ")


def baseline(args: argparse.Namespace) -> None:
    state = State.load()
    api = product(state)
    identity = api.identity(state["outputs"]["WorkloadRoleArn"])["id"]
    drafts = api.call("POST", f"/identities/{identity}/baselines", {
        "window_start": f"{args.start}T00:00:00Z",
        "window_end": f"{args.end}T00:00:00Z",
        "coverage_confirmed": args.coverage_confirmed,
    })  # fmt: skip
    for draft in drafts:
        reasons = {k: v["reason"] for k, v in draft["features"]["sufficiency"].items()}
        print(f"Nháp v{draft['version']} ({draft['segment']}): {draft['sample_count']} sự kiện")
        print(f"  Loại: {draft['excluded'] or 'không'}. Thiếu dữ liệu: {reasons}")
        if args.approve:
            api.call("POST", f"/baselines/{draft['id']}/approve", {})
            print("  Đã duyệt theo yêu cầu của người chạy lệnh")


def _check_ready(case: Case, state: dict[str, Any], api: Product) -> None:
    age = now() - datetime.fromisoformat(state["created_at"])
    if age < timedelta(hours=case.hours_after_policy_change):
        wait = timedelta(hours=case.hours_after_policy_change) - age
        raise aws.LabError(
            f"{case.id} cần chờ thêm {wait.total_seconds() / 3600:.1f} giờ: role vừa được tạo nên "
            "engine sẽ coi đó là thay đổi quyền gần đây"
        )
    identity = api.identity(state["outputs"]["WorkloadRoleArn"])
    if case.needs_profile and not identity["has_profile"]:
        raise aws.LabError(f"{case.id} cần hồ sơ nghiệp vụ đã duyệt")
    if not case.needs_profile and identity["has_profile"]:
        raise aws.LabError(f"{case.id} phải chấm trước khi duyệt hồ sơ nghiệp vụ")
    if case.needs_baseline and not identity["has_baseline"]:
        raise aws.LabError(f"{case.id} cần baseline đã duyệt")
    if case.needs_baseline:
        used = {
            datetime.fromisoformat(item["started_at"]).hour
            for item in state["runs"].values()
            if item["target"] == "primary"
        }
        if now().hour in used:
            # Giờ có sự kiện bị loại khỏi baseline sẽ thiếu mẫu để so tần suất.
            raise aws.LabError(f"{case.id} phải chạy ở giờ UTC khác các ca trước: {sorted(used)}")


def run(args: argparse.Namespace) -> None:
    state, case = State.load(), CASES[args.case]
    if case.id in state["runs"] and not args.again:
        raise aws.LabError(f"{case.id} đã chạy. Thêm --again nếu cố ý chạy lại")
    _check_ready(case, state, product(state))
    if case.target is None:
        print(f"{case.id} không phát sinh hoạt động, dùng evaluate để chấm")
        return
    who, names = operator(), state["outputs"]
    aws.own_stack(who, state["lab_id"])
    secondary = case.target == "secondary"
    instance = names["SecondaryInstance" if secondary else "PrimaryInstance"]
    lines = shell(case, names["DataBucket"], names["RestrictedBucket"], REGION)
    if secondary:
        print("Đang bật instance phụ...", flush=True)
        aws.set_secondary(who, instance, running=True)
    started = now()
    try:
        outcome = aws.run_commands(who, instance, lines, f"nhi-lab {case.id}")
    finally:
        if secondary:
            aws.set_secondary(who, instance, running=False)
    state["runs"][case.id] = {
        "started_at": started.isoformat(), "finished_at": now().isoformat(),
        "target": case.target, "commands": lines, "expected": case.expected, **outcome,
    }  # fmt: skip
    state["results"].pop(case.id, None)
    State.save(state)
    print(f"{case.id}: lệnh trên instance {outcome['status']}. Đây chưa phải kết quả của ca.")
    if outcome["stderr"]:
        print(outcome["stderr"], file=sys.stderr)


def evaluate(args: argparse.Namespace) -> None:
    """Chờ CloudTrail giao đủ sự kiện và sản phẩm xử lý xong rồi mới chấm."""
    state, case = State.load(), CASES[args.case]
    if case.target and case.id not in state["runs"]:
        raise aws.LabError(f"{case.id} chưa chạy, không có gì để chấm")
    api, names = product(state), state["outputs"]
    if api.mode() != "aws_live":
        # Không bao giờ chấm một ca bằng dữ liệu tự tạo hoặc tệp import.
        raise aws.LabError("Dataset của lab không đến từ AWS, không chấm")
    if case.target is None:
        _check_ready(case, state, api)
    deadline = time.monotonic() + args.wait * 60
    while True:
        seen = api.observe(case.id, names["WorkloadRoleArn"], names["RestrictedBucket"])
        processing = api.call("GET", "/collection", dataset=state["dataset"])["processing"]
        settled = processing["last_run"] and not processing["pending"]
        if settled and len(seen.events) >= case.minimum_events:
            break
        if time.monotonic() >= deadline:
            print("Hết thời gian chờ, chấm với dữ liệu hiện có")
            break
        print(f"  đã nhận {len(seen.events)}/{case.minimum_events} sự kiện, chờ...", flush=True)
        time.sleep(60)
    verdict, reason = judge(case, seen)
    state["results"][case.id] = {
        "verdict": verdict, "reason": reason, "expected": case.expected,
        "evaluated_at": now().isoformat(), "events": len(seen.events),
        "classifications": sorted(seen.classes),
        "identity_classifications": sorted({a["classification"] for a in seen.identity_alerts}),
    }  # fmt: skip
    State.save(state)
    _save_case(state, case, seen, api)
    print(f"{case.id}: {verdict}. {reason}")


def _write(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2, ensure_ascii=False), encoding="utf-8")


def _save_case(state: dict[str, Any], case: Case, seen, api: Product) -> None:
    """Bằng chứng gốc của một ca. Nằm trong private, không đưa lên Git."""
    folder = HOME / "evidence" / state["lab_id"] / case.id
    raw = [
        api.call("GET", f"/events/{event['event_id']}", dataset=state["dataset"])
        for event in seen.events[:200]
    ]
    _write(folder / "run.json", state["runs"].get(case.id))
    _write(folder / "result.json", state["results"][case.id])
    _write(folder / "cloudtrail_events.json", raw)
    _write(folder / "alerts.json", seen.alerts or seen.identity_alerts)


def evidence(_: argparse.Namespace) -> None:
    """Lưu cấu hình chung và một bản tóm tắt đã che định danh."""
    state = State.load()
    who, api, names = operator(), product(state), state["outputs"]
    folder = HOME / "evidence" / state["lab_id"]
    stack = aws.own_stack(who, state["lab_id"])
    identity = api.identity(names["WorkloadRoleArn"])["id"]
    selectors = who.client("cloudtrail").get_event_selectors(
        TrailName=aws.stack_name(state["lab_id"])
    )
    selectors.pop("ResponseMetadata", None)
    _write(folder / "stack.json", {"status": stack["StackStatus"], "outputs": names})
    _write(folder / "trail_selectors.json", selectors)
    _write(folder / "iam_policies.json", api.call("GET", f"/identities/{identity}/policies"))
    _write(folder / "business_profiles.json", api.call("GET", f"/identities/{identity}/profiles"))
    _write(folder / "baselines.json", api.call("GET", f"/identities/{identity}/baselines"))
    _write(folder / "behavior.json", api.call("GET", f"/identities/{identity}/behavior"))
    _write(folder / "settings.json", api.call("GET", "/settings"))
    _write(folder / "state.json", state)
    text = summary(state)
    (HOME / "summary.md").write_text(text, encoding="utf-8")
    print(f"Đã lưu vào evidence/{state['lab_id']}. Bản tóm tắt đã che định danh: summary.md")


def summary(state: dict[str, Any]) -> str:
    """Ca chưa chấm luôn là NOT_RUN. Không có đường nào ghi PASSED mà chưa qua evaluate."""
    rows = []
    for case_id in sorted(CASES):
        case, result = CASES[case_id], state["results"].get(case_id)
        observed = result["reason"] if result else "Chưa chạy"
        verdict = result["verdict"] if result else Verdict.NOT_RUN
        rows.append(f"| {case_id} | {case.title} | {case.expected} | {observed} | {verdict} |")
    head = [
        "| Ca | Tên | Kỳ vọng | Quan sát | Kết quả |",
        "| --- | --- | --- | --- | --- |",
    ]
    return redact("\n".join([*head, *rows])) + "\n"


def destroy(args: argparse.Namespace) -> None:
    state = State.load()
    if args.confirm != state["lab_id"]:
        raise aws.LabError("Giá trị --confirm phải trùng với LAB_ID đang mở")
    exported = HOME / "evidence" / state["lab_id"] / "stack.json"
    if not exported.exists() and not args.without_evidence:
        raise aws.LabError("Chưa lưu bằng chứng. Chạy evidence, hoặc thêm --without-evidence")
    for message in aws.destroy(operator(), state["lab_id"]):
        print(message, flush=True)
    State.path.rename(HOME / f"state-{state['lab_id']}-destroyed.json")
    print("Xóa thêm profile nhi-lab-monitor khỏi ~/.aws/config nếu đã thêm")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="lab", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    commands = parser.add_subparsers(required=True)

    def command(name: str, function) -> argparse.ArgumentParser:
        sub = commands.add_parser(name)
        sub.set_defaults(function=function)
        return sub

    days = {"type": int, "choices": range(1, 11), "default": 7, "metavar": "1-10"}
    command("plan", plan).add_argument("--days", **days)
    command("preflight", preflight)
    creating = command("create", create)
    creating.add_argument("--days", **days)
    creating.add_argument("--approve-cost", action="store_true")
    command("status", status)
    profiling = command("profile", profile)
    profiling.add_argument("--with-reports", action="store_true", help="Phiên bản 2, dùng cho TC07")
    profiling.add_argument("--approve", action="store_true")
    learning = command("baseline", baseline)
    learning.add_argument("start", help="YYYY-MM-DD")
    learning.add_argument("end", help="YYYY-MM-DD, không gồm ngày này")
    learning.add_argument("--coverage-confirmed", action="store_true")
    learning.add_argument("--approve", action="store_true")
    running = command("run", run)
    running.add_argument("case", choices=sorted(CASES))
    running.add_argument("--again", action="store_true")
    judging = command("evaluate", evaluate)
    judging.add_argument("case", choices=sorted(CASES))
    judging.add_argument("--wait", type=int, default=40, help="Số phút chờ tối đa")
    command("evidence", evidence)
    removing = command("destroy", destroy)
    removing.add_argument("--confirm", required=True, metavar="LAB_ID")
    removing.add_argument("--without-evidence", action="store_true")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        args.function(args)
    except (aws.LabError, ProductError) as error:
        print(f"Dừng: {error}", file=sys.stderr)
        return 2
    except ClientError as error:
        code = error.response.get("Error", {}).get("Code")
        print(f"AWS từ chối {error.operation_name}: {code}", file=sys.stderr)
        return 1
    except (BotoCoreError, WaiterError) as error:
        print(f"Lỗi AWS: {type(error).__name__}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())

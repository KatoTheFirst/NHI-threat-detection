import json
import os
import re
import subprocess
from datetime import UTC, datetime, timedelta

import boto3
import pytest
from botocore.stub import Stubber

import aws
import costs
import lab
import template
from cases import CASES, Observation, Verdict, belongs, judge, shell
from redact import redact

ACCOUNT = "111122223333"
LAB = "a1b2c3d4"
USER = f"arn:aws:iam::{ACCOUNT}:user/operator"


class FakeSession:
    """Mỗi dịch vụ một client có Stubber. Gọi thao tác chưa khai báo sẽ báo lỗi."""

    def __init__(self):
        self.clients, self.stubs = {}, {}

    def client(self, service, region_name=None, config=None):
        if service not in self.clients:
            client = boto3.client(
                service,
                region_name="ap-southeast-1",
                aws_access_key_id="synthetic",
                aws_secret_access_key="synthetic",  # noqa: S106
            )
            self.clients[service], self.stubs[service] = client, Stubber(client)
            self.stubs[service].activate()
        return self.clients[service]

    def stub(self, service):
        self.client(service)
        return self.stubs[service]


@pytest.fixture
def session():
    return FakeSession()


@pytest.fixture
def operator(session):
    return aws.Operator(session, "ap-southeast-1", ACCOUNT, USER)


def caller(session, account=ACCOUNT, arn=USER):
    answer = {"Account": account, "Arn": arn, "UserId": "x"}
    session.stub("sts").add_response("get_caller_identity", answer)


# Chốt an toàn


def test_operator_must_be_the_expected_sandbox(session):
    caller(session)
    assert aws.open_operator("p", "ap-southeast-1", ACCOUNT, session).arn == USER
    for account, arn, expected in (
        ("444455556666", USER, ACCOUNT),
        (ACCOUNT, f"arn:aws:iam::{ACCOUNT}:root", ACCOUNT),
    ):
        caller(session, account, arn)
        with pytest.raises(aws.LabError):
            aws.open_operator("p", "ap-southeast-1", expected, session)
    with pytest.raises(aws.LabError):
        aws.open_operator("p", "ap-southeast-1", "", session)


def test_assumed_role_is_converted_for_the_trust_policy():
    arn = f"arn:aws:sts::{ACCOUNT}:assumed-role/ops/session"
    assert aws._principal(arn) == f"arn:aws:iam::{ACCOUNT}:role/ops"


def stack(tags, outputs=()):
    return {
        "Stacks": [
            {
                "StackName": f"nhi-lab-{LAB}",
                "CreationTime": datetime(2026, 1, 1, tzinfo=UTC),
                "StackStatus": "CREATE_COMPLETE",
                "Tags": tags,
                "Outputs": [{"OutputKey": k, "OutputValue": v} for k, v in outputs],
            }
        ]
    }


def test_stack_with_the_same_name_but_no_tag_is_not_touched(session, operator):
    session.stub("cloudformation").add_response("describe_stacks", stack([]))
    with pytest.raises(aws.LabError, match="nhãn"):
        list(aws.destroy(operator, LAB))
    assert set(session.clients) == {"cloudformation"}  # chưa gọi gì khác


def test_only_tagged_buckets_of_this_lab_are_emptied(session, operator):
    with pytest.raises(aws.LabError, match="Tên bucket"):
        aws.empty_bucket(operator, LAB, "company-data")
    bucket = f"nhi-lab-{LAB}-data"
    s3 = session.stub("s3")
    other = [{"Key": "nhi-lab", "Value": "zzzzzzzz"}]
    s3.add_response("get_bucket_tagging", {"TagSet": other}, {"Bucket": bucket})
    with pytest.raises(aws.LabError, match="nhãn"):
        aws.empty_bucket(operator, LAB, bucket)

    own = [{"Key": "nhi-lab", "Value": LAB}]
    s3.add_response("get_bucket_tagging", {"TagSet": own}, {"Bucket": bucket})
    s3.add_response("list_objects_v2", {"Contents": [{"Key": "a"}]}, {"Bucket": bucket})
    s3.add_response(
        "delete_objects",
        {},
        {"Bucket": bucket, "Delete": {"Objects": [{"Key": "a"}], "Quiet": True}},
    )
    assert aws.empty_bucket(operator, LAB, bucket) == 1


def test_leftovers_are_reported_except_terminated_instances(session, operator):
    prefix = f"arn:aws:ec2:ap-southeast-1:{ACCOUNT}"
    arns = [f"{prefix}:instance/i-00000001", f"{prefix}:vpc/vpc-00000001"]
    session.stub("resourcegroupstaggingapi").add_response(
        "get_resources", {"ResourceTagMappingList": [{"ResourceARN": arn} for arn in arns]}
    )
    gone = {"InstanceId": "i-00000001", "State": {"Name": "terminated"}}
    session.stub("ec2").add_response(
        "describe_instances", {"Reservations": [{"Instances": [gone]}]}
    )
    assert aws.remaining(operator, LAB) == [arns[1]]


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setattr(lab, "HOME", tmp_path)
    monkeypatch.setattr(lab.State, "path", tmp_path / "state.json")
    monkeypatch.setattr(lab, "operator", lambda: pytest.fail("must not reach AWS"))
    return tmp_path


def opened(home, age_hours=48, **changes):
    state = {
        "lab_id": LAB,
        "dataset": f"lab-{LAB}",
        "created_at": (datetime.now(UTC) - timedelta(hours=age_hours)).isoformat(),
        "deadline": datetime.now(UTC).isoformat(),
        "outputs": {"WorkloadRoleArn": "r", "DataBucket": "d", "RestrictedBucket": "x"},
        "runs": {},
        "results": {},
        **changes,
    }
    lab.State.save(state)
    return state


def test_plan_needs_no_aws(home, capsys):
    assert lab.main(["plan"]) == 0
    assert "Tổng" in capsys.readouterr().out


@pytest.mark.parametrize(
    "argv",
    [
        ["create"],  # thiếu --approve-cost
        ["destroy", "--confirm", "wrong"],
        ["destroy", "--confirm", LAB],  # chưa lưu bằng chứng
        ["evaluate", "TC03"],  # chưa chạy
    ],
)
def test_risky_commands_stop_before_aws(home, argv, capsys):
    opened(home)
    assert lab.main(argv) == 2
    assert "Dừng" in capsys.readouterr().err


def test_create_refuses_a_second_lab(home, capsys):
    opened(home)
    assert lab.main(["create", "--approve-cost"]) == 2


class FakeProduct:
    def __init__(self, **identity):
        self.found = {"id": "1", "has_profile": True, "has_baseline": False, **identity}

    def identity(self, _):
        return self.found


@pytest.mark.parametrize(
    ("case", "age", "identity", "message"),
    [
        ("TC03", 2, {}, "chờ thêm"),
        ("TC03", 48, {"has_profile": False}, "hồ sơ nghiệp vụ"),
        ("TC05", 48, {}, "baseline"),
        ("TC08", 48, {}, "trước khi duyệt"),
    ],
)
def test_preconditions(home, monkeypatch, capsys, case, age, identity, message):
    opened(home, age_hours=age)
    monkeypatch.setattr(lab, "product", lambda _: FakeProduct(**identity))
    assert lab.main(["run", case]) == 2
    assert message in capsys.readouterr().err


@pytest.mark.parametrize("mode", ["synthetic", "imported", None])
def test_cases_are_judged_only_on_data_from_aws(home, monkeypatch, capsys, mode):
    opened(home, runs={"TC03": {}})
    product = FakeProduct()
    product.mode = lambda: mode
    monkeypatch.setattr(lab, "product", lambda _: product)
    assert lab.main(["evaluate", "TC03"]) == 2
    assert "không đến từ AWS" in capsys.readouterr().err
    assert lab.State.load()["results"] == {}


# Chi phí


def test_estimate_uses_listed_prices_and_grows_with_time():
    lines = {line.name: line.usd for line in costs.estimate(7)}
    assert lines["EC2 chính"] == pytest.approx(168 * 0.0156)
    assert 2.5 < costs.total(costs.estimate(7)) < 4.5
    assert costs.total(costs.estimate(4)) < costs.total(costs.estimate(7))


# Kết luận của từng ca


def event(outcome="succeeded", resource="d/business/1", case="TC01"):
    agent = f"[aws-cli/2.0 app/nhi-lab-{case}]"
    return {"outcome": outcome, "resource_name": resource, "user_agent": agent}


def alert(kind, signals=(), missing=()):
    evidence = {"signals": [{"type": name} for name in signals], "missing": list(missing)}
    return {"classification": kind, "evidence": evidence}


INSUFFICIENT = alert("insufficient_evidence", missing=["no_approved_baseline"])
BURST = alert("behavioral_anomaly", ["UnusualRequestFrequency"])


@pytest.mark.parametrize(
    ("case", "alerts", "identity_alerts", "expected"),
    [
        ("TC01", [], [], Verdict.PASSED),
        ("TC01", [alert("behavioral_anomaly")], [], Verdict.PASSED),
        ("TC01", [alert("business_scope_violation")], [], Verdict.FAILED),
        ("TC02", [], [alert("configuration_exposure"), INSUFFICIENT], Verdict.PASSED),
        ("TC02", [], [INSUFFICIENT], Verdict.FAILED),
        ("TC03", [alert("business_scope_violation")], [], Verdict.PASSED),
        ("TC03", [alert("suspected_nhi_abuse")], [], Verdict.FAILED),
        ("TC03", [], [], Verdict.FAILED),
        ("TC04", [alert("context_mismatch")], [], Verdict.PASSED),
        ("TC04", [], [INSUFFICIENT], Verdict.UNKNOWN_RECORDED),
        ("TC04", [alert("suspected_nhi_abuse")], [INSUFFICIENT], Verdict.FAILED),
        ("TC04", [], [], Verdict.FAILED),
        ("TC05", [BURST], [], Verdict.PASSED),
        ("TC05", [], [INSUFFICIENT], Verdict.INCONCLUSIVE),
        ("TC05", [alert("behavioral_anomaly", ["NewAPI"])], [], Verdict.FAILED),
        ("TC06", [alert("suspected_nhi_abuse")], [], Verdict.PASSED),
        ("TC06", [alert("business_scope_violation")], [], Verdict.FAILED),
        ("TC07", [alert("behavioral_anomaly")], [], Verdict.PASSED),
        ("TC07", [alert("context_mismatch")], [], Verdict.FAILED),
        ("TC08", [], [INSUFFICIENT], Verdict.PASSED),
        ("TC08", [], [INSUFFICIENT, alert("configuration_exposure")], Verdict.FAILED),
    ],
)
def test_verdicts(case, alerts, identity_alerts, expected):
    events = [event()] * max(CASES[case].minimum_events, 1)
    seen = Observation(events, alerts, identity_alerts, events, "x")
    assert judge(CASES[case], seen)[0] is expected


@pytest.mark.parametrize("case", [c for c in CASES.values() if c.minimum_events])
def test_missing_events_are_never_a_pass(case):
    seen = Observation([event()] * (case.minimum_events - 1), [], [], [], "x")
    assert judge(case, seen)[0] is Verdict.INCONCLUSIVE


def test_failed_requests_do_not_count_as_a_violation():
    seen = Observation([event("denied")], [alert("attempted_scope_violation")])
    assert judge(CASES["TC03"], seen)[0] is Verdict.INCONCLUSIVE


def test_unused_excess_must_be_judged_before_it_is_used():
    used = [event(resource="x/hr/sample-1.csv")]
    seen = Observation([], [], [alert("configuration_exposure")], used, "x")
    assert judge(CASES["TC02"], seen)[0] is Verdict.INCONCLUSIVE


def test_all_requested_cases_exist_and_are_labelled():
    assert sorted(CASES) == [f"TC0{n}" for n in range(1, 9)]
    lines = shell(CASES["TC03"], "data", "secret", "ap-southeast-1")
    assert "AWS_SDK_UA_APP_ID=nhi-lab-TC03" in lines[1]
    assert "--bucket secret --key hr/sample-1.csv" in lines[3]
    assert belongs(event(case="TC03"), "TC03") and not belongs(event(case="TC03"), "TC01")


def test_commands_never_touch_credentials():
    text = json.dumps([shell(case, "d", "r", "x") for case in CASES.values()])
    text += template.body()
    for word in ("169.254", "security-credentials", "export-credentials", "get-session-token"):
        assert word not in text


# Kết quả công bố


def test_summary_marks_unevaluated_cases_as_not_run(home):
    state = opened(home, runs={"TC03": {}})  # đã chạy lệnh nhưng chưa chấm
    text = lab.summary(state)
    assert text.count("NOT_RUN") == 8 and "PASSED" not in text


def test_redaction():
    text = redact(
        {
            "a": f"arn:aws:iam::{ACCOUNT}:role/nhi-lab-{LAB}-backup",
            "b": ["i-0123456789abcdef0", "vpce-0123456789abcdef0", "192.0.2.10", "10.77.0.5"],
            "c": "AROAEXAMPLE12345:session",
            "d": "2026-12-25T10:00:00Z, 120 sự kiện",
        }
    )
    joined = str(text)
    for secret in (ACCOUNT, LAB, "0123456789abcdef0", "192.0.2.10", "10.77.0.5", "EXAMPLE12345"):
        assert secret not in joined
    assert "2026-12-25T10:00:00Z, 120 sự kiện" in joined


# Template và script cài trên instance


def user_data(name):
    text, values = template.load()["Resources"][name]["Properties"]["UserData"]["Fn::Base64"][
        "Fn::Sub"
    ]
    values = {**values, "AWS::Region": "r", "DataBucket": "data", "Deadline": "9999999999"}
    text = re.sub(r"\$\{([A-Za-z:]+)\}", lambda m: values[m.group(1)], text)
    return text.replace("${!", "${")


def test_template_has_no_public_entry_and_tags_every_bucket():
    resources = template.load()["Resources"]
    assert "SecurityGroupIngress" not in resources["SecurityGroup"]["Properties"]
    buckets = [r for r in resources.values() if r["Type"] == "AWS::S3::Bucket"]
    assert len(buckets) == 3
    for bucket in buckets:
        assert all(bucket["Properties"]["PublicAccessBlockConfiguration"].values())
        assert bucket["Properties"]["Tags"] == [{"Key": "nhi-lab", "Value": {"Ref": "LabId"}}]
    for name in ("PrimaryInstance", "SecondaryInstance"):
        properties = resources[name]["Properties"]
        assert properties["InstanceInitiatedShutdownBehavior"] == "terminate"
        assert properties["MetadataOptions"]["HttpTokens"] == "required"
    assert "KeyName" not in template.body()


def test_monitor_role_can_only_read():
    role = template.load()["Resources"]["MonitorRole"]["Properties"]
    [policy] = role["Policies"]
    actions = set()
    for item in policy["PolicyDocument"]["Statement"]:
        actions |= {item["Action"]} if isinstance(item["Action"], str) else set(item["Action"])
    assert all(re.match(r"\w+:(Get|List|Describe)", action) for action in actions)


def test_instance_scripts_do_what_the_cases_expect(tmp_path):
    """Chạy phần cài đặt với systemctl và aws giả, rồi chạy script sao lưu."""
    calls, tools = tmp_path / "calls", tmp_path / "bin"
    tools.mkdir()
    fake = f'#!/bin/bash\necho "$0 $AWS_SDK_UA_APP_ID $*" >> {calls}\n'
    for name in ("systemctl", "aws", "shutdown"):
        (tools / name).write_text(fake)
        (tools / name).chmod(0o755)
    env = {**os.environ, "PATH": f"{tools}:{os.environ['PATH']}"}

    def bash(*command):
        subprocess.run(["bash", *command], check=True, env=env)  # noqa: S603, S607

    for name, scheduled in (("PrimaryInstance", True), ("SecondaryInstance", False)):
        calls.write_text("")
        script = user_data(name).replace("/opt/", f"{tmp_path}/opt/")
        script = script.replace("/etc/systemd/system", str(tmp_path))
        (tmp_path / "setup.sh").write_text(script)
        bash(str(tmp_path / "setup.sh"))
        assert ("nhi-lab-backup.timer" in calls.read_text()) is scheduled

    calls.write_text("")
    bash(f"{tmp_path}/opt/nhi-lab/backup.sh", "TC01")
    lines = calls.read_text().splitlines()
    assert len(lines) == CASES["TC01"].minimum_events
    assert all(" nhi-lab-TC01 " in line for line in lines)
    bash(f"{tmp_path}/opt/nhi-lab/backup.sh")
    assert " nhi-lab-baseline " in calls.read_text()

    calls.write_text("")
    deadline = tmp_path / "opt/nhi-lab/deadline.sh"
    bash(str(deadline))
    assert calls.read_text() == ""
    deadline.write_text(deadline.read_text().replace("9999999999", "1"))
    bash(str(deadline))
    assert "shutdown" in calls.read_text()


@pytest.mark.parametrize("case", [c for c in CASES.values() if c.target])
def test_case_commands_produce_the_expected_number_of_calls(case, tmp_path):
    calls = tmp_path / "calls"
    (tmp_path / "aws").write_text(f'#!/bin/bash\necho "$AWS_SDK_UA_APP_ID" >> {calls}\n')
    (tmp_path / "aws").chmod(0o755)
    lines = shell(case, "data", "restricted", "r")
    if any("/opt/nhi-lab" in line for line in lines):
        pytest.skip("dùng backup.sh, đã kiểm tra ở trên")
    env = {**os.environ, "PATH": f"{tmp_path}:{os.environ['PATH']}"}
    subprocess.run(["bash", "-c", "\n".join(lines)], check=True, env=env)  # noqa: S603, S607
    assert calls.read_text().split() == [f"nhi-lab-{case.id}"] * case.minimum_events

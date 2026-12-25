"""Mọi thao tác AWS của lab, dùng quyền của người vận hành.

Chốt an toàn: đúng account đã khai báo, không dùng root, và chỉ chạm vào tài nguyên thuộc stack
mang nhãn nhi-lab của đúng lab đang mở.
"""

import time
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any

import boto3
from botocore.config import Config
from botocore.exceptions import ClientError

import template

TAG = "nhi-lab"


class LabError(Exception):
    pass


def stack_name(lab_id: str) -> str:
    return f"nhi-lab-{lab_id}"


@dataclass
class Operator:
    session: Any
    region: str
    account: str
    arn: str

    def client(self, service: str):
        return self.session.client(
            service, region_name=self.region, config=Config(retries={"mode": "standard"})
        )


def open_operator(profile: str, region: str, expected_account: str, session=None) -> Operator:
    if not expected_account:
        raise LabError("AWS_EXPECTED_ACCOUNT_ID chưa được đặt trong .env")
    session = session or boto3.Session(profile_name=profile, region_name=region)
    caller = session.client("sts", region_name=region).get_caller_identity()
    if caller["Account"] != expected_account:
        raise LabError("Credential không thuộc account sandbox đã khai báo")
    if caller["Arn"].endswith(":root"):
        raise LabError("Không dùng root")
    return Operator(session, region, caller["Account"], _principal(caller["Arn"]))


def _principal(arn: str) -> str:
    """Trust policy cần ARN của role, không phải của phiên assumed-role."""
    if ":assumed-role/" not in arn:
        return arn
    prefix, name = arn.split(":assumed-role/")
    return f"{prefix.replace(':sts:', ':iam:')}:role/{name.split('/')[0]}"


def other_trails(operator: Operator, lab_id: str | None) -> int:
    """Số trail khác đang có. Trail đầu tiên ghi management events thì không mất phí."""
    trails = operator.client("cloudtrail").describe_trails()["trailList"]
    own = stack_name(lab_id) if lab_id else None
    return sum(trail["Name"] != own for trail in trails)


def lab_stacks(operator: Operator) -> list[str]:
    found = []
    for page in operator.client("cloudformation").get_paginator("describe_stacks").paginate():
        for stack in page["Stacks"]:
            if any(tag["Key"] == TAG for tag in stack.get("Tags", [])):
                found.append(stack["StackName"])
    return found


def own_stack(operator: Operator, lab_id: str) -> dict[str, Any]:
    """Stack của lab này. Từ chối nếu tên trùng nhưng nhãn không đúng."""
    name = stack_name(lab_id)
    try:
        [stack] = operator.client("cloudformation").describe_stacks(StackName=name)["Stacks"]
    except ClientError as error:
        raise LabError(f"Không tìm thấy stack của lab: {error.response['Error']['Code']}") from None
    if {"Key": TAG, "Value": lab_id} not in stack.get("Tags", []):
        raise LabError("Stack trùng tên nhưng không mang nhãn của lab này, dừng lại")
    return stack


def outputs(stack: dict[str, Any]) -> dict[str, str]:
    return {item["OutputKey"]: item["OutputValue"] for item in stack.get("Outputs", [])}


def create_stack(operator: Operator, lab_id: str, deadline: int) -> dict[str, str]:
    client = operator.client("cloudformation")
    parameters = {"LabId": lab_id, "OperatorArn": operator.arn, "Deadline": str(deadline)}
    # create_stack tự báo lỗi nếu tên đã tồn tại, nên không bao giờ ghi đè.
    client.create_stack(
        StackName=stack_name(lab_id),
        TemplateBody=template.body(),
        Parameters=[{"ParameterKey": k, "ParameterValue": v} for k, v in parameters.items()],
        Capabilities=["CAPABILITY_NAMED_IAM"],
        Tags=[{"Key": TAG, "Value": lab_id}],
        OnFailure="DELETE",
    )
    client.get_waiter("stack_create_complete").wait(
        StackName=stack_name(lab_id), WaiterConfig={"Delay": 15, "MaxAttempts": 60}
    )
    return outputs(own_stack(operator, lab_id))


def seed_objects(operator: Operator, names: dict[str, str]) -> int:
    """Dữ liệu nghiệp vụ giả lập, sinh từ số thứ tự."""
    header = "SYNTHETIC DATA FOR NHI LAB\nid,amount\n"
    objects = {
        names["DataBucket"]: [
            *(f"business/file-{i}.csv" for i in range(1, 7)),
            *(f"reports/monthly-{i}.csv" for i in range(1, 3)),
            "backups/tc06/dummy.csv",
        ],
        names["RestrictedBucket"]: [f"hr/sample-{i}.csv" for i in range(1, 4)],
    }
    client = operator.client("s3")
    for bucket, keys in objects.items():
        for key in keys:
            rows = "".join(f"{n},{n * 10}\n" for n in range(1, 21))
            client.put_object(Bucket=bucket, Key=key, Body=(header + rows).encode())
    return sum(map(len, objects.values()))


def set_secondary(operator: Operator, instance_id: str, running: bool) -> None:
    client = operator.client("ec2")
    if running:
        client.start_instances(InstanceIds=[instance_id])
        client.get_waiter("instance_status_ok").wait(InstanceIds=[instance_id])
    else:
        client.stop_instances(InstanceIds=[instance_id])


def run_commands(operator: Operator, instance_id: str, lines: list[str], comment: str) -> dict:
    """Chạy lệnh cố định qua Systems Manager. Không lấy credential ra khỏi instance."""
    client = operator.client("ssm")
    deadline = time.monotonic() + 300
    while True:
        info = client.describe_instance_information(
            Filters=[{"Key": "InstanceIds", "Values": [instance_id]}]
        )["InstanceInformationList"]
        if info and info[0]["PingStatus"] == "Online":
            break
        if time.monotonic() > deadline:
            raise LabError("Instance chưa sẵn sàng nhận lệnh qua Systems Manager")
        time.sleep(10)
    command = client.send_command(
        InstanceIds=[instance_id],
        DocumentName="AWS-RunShellScript",
        Comment=comment,
        Parameters={"commands": lines, "executionTimeout": ["900"]},
    )["Command"]["CommandId"]
    while True:
        time.sleep(3)
        try:
            result = client.get_command_invocation(CommandId=command, InstanceId=instance_id)
        except client.exceptions.InvocationDoesNotExist:
            continue
        if result["Status"] not in ("Pending", "InProgress", "Delayed"):
            return {
                "command_id": command,
                "status": result["Status"],
                "stderr": result["StandardErrorContent"][:2000],
            }


def empty_bucket(operator: Operator, lab_id: str, bucket: str) -> int:
    """Chỉ xóa object trong bucket có đúng tên và đúng nhãn của lab."""
    client = operator.client("s3")
    if not bucket.startswith(f"{stack_name(lab_id)}-"):
        raise LabError("Tên bucket không thuộc lab, dừng lại")
    tags = client.get_bucket_tagging(Bucket=bucket)["TagSet"]
    if {"Key": TAG, "Value": lab_id} not in tags:
        raise LabError("Bucket không mang nhãn của lab, dừng lại")
    deleted = 0
    for page in client.get_paginator("list_objects_v2").paginate(Bucket=bucket):
        keys = [{"Key": item["Key"]} for item in page.get("Contents", [])]
        if keys:
            answer = client.delete_objects(Bucket=bucket, Delete={"Objects": keys, "Quiet": True})
            if answer.get("Errors"):
                raise LabError(f"Không xóa được {len(answer['Errors'])} object")
            deleted += len(keys)
    return deleted


def destroy(operator: Operator, lab_id: str) -> Iterable[str]:
    names = outputs(own_stack(operator, lab_id))
    # Dừng ghi log trước, nếu không CloudTrail có thể ghi thêm vào bucket đang được dọn.
    operator.client("cloudtrail").stop_logging(Name=stack_name(lab_id))
    yield "Đã dừng CloudTrail trail của lab"
    for key in ("DataBucket", "RestrictedBucket", "TrailBucket"):
        yield f"Đã xóa {empty_bucket(operator, lab_id, names[key])} object trong {names[key]}"
    client = operator.client("cloudformation")
    client.delete_stack(StackName=stack_name(lab_id))
    client.get_waiter("stack_delete_complete").wait(
        StackName=stack_name(lab_id), WaiterConfig={"Delay": 15, "MaxAttempts": 80}
    )
    yield "Đã xóa stack"
    left = remaining(operator, lab_id)
    if left:
        raise LabError(f"Còn {len(left)} tài nguyên mang nhãn của lab: {', '.join(left)}")
    yield "Không còn tài nguyên nào mang nhãn của lab trong Region"


def remaining(operator: Operator, lab_id: str) -> list[str]:
    """Tài nguyên còn sót theo nhãn. Instance đã terminate vẫn hiện một thời gian nên bỏ qua."""
    client = operator.client("resourcegroupstaggingapi")
    found = []
    pages = client.get_paginator("get_resources").paginate(
        TagFilters=[{"Key": TAG, "Values": [lab_id]}]
    )
    for page in pages:
        found += [item["ResourceARN"] for item in page["ResourceTagMappingList"]]
    instances = [arn.rsplit("/", 1)[1] for arn in found if ":instance/" in arn]
    ended = set()
    if instances:
        answer = operator.client("ec2").describe_instances(
            Filters=[{"Name": "instance-id", "Values": instances}]
        )
        states = {
            item["InstanceId"]: item["State"]["Name"]
            for group in answer["Reservations"]
            for item in group["Instances"]
        }
        ended = {i for i in instances if states.get(i, "terminated") == "terminated"}
    return [arn for arn in found if arn.rsplit("/", 1)[-1] not in ended]

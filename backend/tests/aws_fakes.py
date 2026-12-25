"""Client Boto3 với phản hồi Synthetic. Stubber đối chiếu tham số và kiểu với model API của AWS."""

import gzip
import io
import json
from urllib.parse import quote

import boto3
from botocore.response import StreamingBody
from botocore.stub import Stubber

from app.aws.access import read_only_client

ACCOUNT = "111122223333"
REGION = "us-east-1"
ROLE_ARN = f"arn:aws:iam::{ACCOUNT}:role/lab/reader"
ROLE_ID = "AROASYNTHETICEXAMPLE1"
PROFILE_ARN = f"arn:aws:iam::{ACCOUNT}:instance-profile/lab/reader-profile"
PROFILE_ID = "AIPASYNTHETICEXAMPLE1"
BOUNDARY_ARN = f"arn:aws:iam::{ACCOUNT}:policy/boundary"
AWS_MANAGED_ARN = "arn:aws:iam::aws:policy/shared-name"
LOCAL_MANAGED_ARN = f"arn:aws:iam::{ACCOUNT}:policy/shared-name"
CREATED = "2026-01-01T00:00:00Z"


def make_client(service, **kwargs):
    session = boto3.Session(
        aws_access_key_id="synthetic", aws_secret_access_key="synthetic", region_name=REGION
    )
    return read_only_client(session, service, REGION, **kwargs)


def stubbed(service):
    client = make_client(service)
    stubber = Stubber(client)
    stubber.activate()
    return client, stubber


def document(sid):
    return {
        "Version": "2012-10-17",
        "Statement": [{"Sid": sid, "Effect": "Allow", "Action": "s3:GetObject", "Resource": "*"}],
    }


def encoded(sid):
    return quote(json.dumps(document(sid)))


def role_ref(arn=ROLE_ARN, role_id=ROLE_ID):
    return {
        "Path": "/lab/",
        "RoleName": arn.rsplit("/", 1)[1],
        "RoleId": role_id,
        "Arn": arn,
        "CreateDate": CREATED,
    }


def profile(arn=PROFILE_ARN, profile_id=PROFILE_ID, roles=None):
    return {
        "Path": "/lab/",
        "InstanceProfileName": arn.rsplit("/", 1)[1],
        "InstanceProfileId": profile_id,
        "Arn": arn,
        "CreateDate": CREATED,
        "Roles": [role_ref()] if roles is None else roles,
    }


def role_detail(**extra):
    return {
        **role_ref(),
        "AssumeRolePolicyDocument": encoded("trust"),
        "InstanceProfileList": [profile()],
        "RolePolicyList": [],
        "AttachedManagedPolicies": [],
        **extra,
    }


def managed_policy(arn, default="v2"):
    return {
        "PolicyName": arn.rsplit("/", 1)[1],
        "Arn": arn,
        "DefaultVersionId": default,
        "PolicyVersionList": [
            {"VersionId": "v1", "IsDefaultVersion": default == "v1", "Document": encoded("v1")},
            {"VersionId": "v2", "IsDefaultVersion": default == "v2", "Document": encoded("v2")},
        ],
    }


def add_iam_pages(stubber, *pages):
    """Mỗi phần tử là dict của một trang. Trang sau nhận Marker của trang trước."""
    for index, page in enumerate(pages):
        params = {"Filter": ["Role", "LocalManagedPolicy", "AWSManagedPolicy"]}
        if index:
            params["Marker"] = f"page-{index}"
        response = {**page, "IsTruncated": index < len(pages) - 1}
        if response["IsTruncated"]:
            response["Marker"] = f"page-{index + 1}"
        stubber.add_response("get_account_authorization_details", response, params)


def instance(number, profile_arn=PROFILE_ARN, profile_id=PROFILE_ID, **extra):
    data = {
        "InstanceId": f"i-{number:017x}",
        "State": {"Code": 16, "Name": "running"},
        "VpcId": "vpc-synthetic",
        "SubnetId": "subnet-synthetic",
        **extra,
    }
    if profile_arn:
        data["IamInstanceProfile"] = {"Arn": profile_arn, "Id": profile_id}
    return data


def add_ec2_pages(stubber, *pages):
    for index, instances in enumerate(pages):
        response = {
            "Reservations": [{"OwnerId": ACCOUNT, "Instances": [item]} for item in instances]
        }
        if index < len(pages) - 1:
            response["NextToken"] = f"token-{index + 1}"
        stubber.add_response(
            "describe_instances", response, {"NextToken": f"token-{index}"} if index else {}
        )


def log_file(*records, compress=True):
    data = json.dumps({"Records": list(records)}).encode()
    return gzip.compress(data) if compress else data


def body(data):
    return StreamingBody(io.BytesIO(data), len(data))

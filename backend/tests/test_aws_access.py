import logging
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import boto3
import pytest
from botocore.stub import Stubber

from app.aws.access import (
    AwsError,
    OperationNotAllowedError,
    aws_errors,
    open_access,
    verify_caller,
)
from app.core.config import Settings
from app.core.errors import ConfigurationError
from app.core.logging import configure_logging
from tests.aws_fakes import ACCOUNT, make_client, stubbed


@pytest.mark.parametrize(
    ("service", "operation", "params"),
    [
        ("s3", "put_object", {"Bucket": "b", "Key": "k"}),
        ("s3", "delete_object", {"Bucket": "b", "Key": "k"}),
        ("iam", "delete_role", {"RoleName": "r"}),
        ("ec2", "terminate_instances", {"InstanceIds": ["i-1"]}),
        ("sts", "assume_role", {"RoleArn": "a" * 20, "RoleSessionName": "s1"}),
    ],
)
def test_client_refuses_anything_but_listed_reads(service, operation, params):
    client, stubber = stubbed(service)
    with pytest.raises(OperationNotAllowedError):
        getattr(client, operation)(**params)


def caller(arn, account=ACCOUNT):
    client, stubber = stubbed("sts")
    stubber.add_response("get_caller_identity", {"Account": account, "Arn": arn, "UserId": "x"})
    return client


def test_caller_must_be_expected_account_and_not_root():
    role = f"arn:aws-cn:sts::{ACCOUNT}:assumed-role/collector/session"
    assert verify_caller(caller(role), ACCOUNT) == (ACCOUNT, "aws-cn")
    with pytest.raises(ConfigurationError, match="Root"):
        verify_caller(caller(f"arn:aws:iam::{ACCOUNT}:root"), ACCOUNT)
    with pytest.raises(ConfigurationError, match="AWS_EXPECTED_ACCOUNT_ID"):
        verify_caller(caller(role, account="444455556666"), ACCOUNT)


@pytest.mark.parametrize(
    "values",
    [
        {},
        {"aws_collection_enabled": True},
        {"aws_collection_enabled": True, "aws_expected_account_id": ACCOUNT},
    ],
)
def test_collection_is_off_until_fully_configured(values, monkeypatch):
    monkeypatch.setattr(boto3, "Session", lambda **_: pytest.fail("must not reach AWS"))
    settings = Settings(_env_file=None, postgres_password="x").model_copy(
        update={"aws_collection_enabled": False, "aws_expected_account_id": None, "aws_regions": ""}
        | values
    )
    with pytest.raises(ConfigurationError):
        open_access(settings)


def test_aws_error_keeps_code_but_not_message():
    client, stubber = stubbed("iam")
    stubber.add_client_error("get_instance_profile", "AccessDenied", "SENSITIVE")
    with pytest.raises(AwsError) as caught, aws_errors("iam:GetInstanceProfile"):
        client.get_instance_profile(InstanceProfileName="x")
    assert caught.value.reason == "AccessDenied"
    assert "SENSITIVE" not in str(caught.value)
    assert caught.value.__cause__ is None


def test_sdk_debug_logging_stays_off():
    root = logging.getLogger()
    handlers, level = root.handlers[:], root.level
    try:
        configure_logging("DEBUG")
        assert not logging.getLogger("botocore.endpoint").isEnabledFor(logging.INFO)
    finally:
        root.handlers, root.level = handlers, level


def test_throttled_request_is_retried():
    """HTTP thật tới server cục bộ: hai lần 503 rồi thành công."""
    calls = []

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            calls.append(self.path)
            throttled = len(calls) < 3
            text = (
                b"<Error><Code>SlowDown</Code></Error>"
                if throttled
                else b"<ListBucketResult><KeyCount>0</KeyCount></ListBucketResult>"
            )
            self.send_response(503 if throttled else 200)
            self.send_header("Content-Length", str(len(text)))
            self.end_headers()
            self.wfile.write(text)

        def log_message(self, *_):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        client = make_client("s3", endpoint_url=f"http://127.0.0.1:{server.server_port}")
        assert client.list_objects_v2(Bucket="synthetic-bucket")["KeyCount"] == 0
    finally:
        server.shutdown()
        server.server_close()
    assert len(calls) == 3


def test_stubber_validates_against_the_aws_model():
    """Bảo đảm các ca khác sẽ hỏng nếu gọi sai tên tham số."""
    client = make_client("ec2")
    with Stubber(client) as stubber, pytest.raises(Exception, match="Unknown parameter"):
        stubber.add_response("describe_instances", {})
        client.describe_instances(Wrong="x")

import pytest
from pydantic import ValidationError

from app.core.config import Settings
from app.schemas import IdentityInput, sha256_json

ACCOUNT = "111122223333"


def test_role_arn_with_path_is_accepted():
    identity = IdentityInput(account_id=ACCOUNT, arn=f"arn:aws:iam::{ACCOUNT}:role/a/b/name")
    assert identity.name == "name"


@pytest.mark.parametrize(
    "arn",
    [
        "role-name-only",
        "arn:aws:iam::444455556666:role/x",  # khác account
        f"arn:aws:sts::{ACCOUNT}:assumed-role/x/session",  # phiên, không phải role
        f"arn:aws:iam::{ACCOUNT}:user/x",
        f"arn:aws:iam::{ACCOUNT}:role/",
        f"arn:aws:iam::{ACCOUNT}:role/x\n",
    ],
)
def test_unstable_or_foreign_identifier_is_rejected(arn):
    with pytest.raises(ValidationError):
        IdentityInput(account_id=ACCOUNT, arn=arn)


def test_digest_ignores_key_order():
    assert sha256_json({"a": 1, "b": 2}) == sha256_json({"b": 2, "a": 1})


def test_password_is_required_and_hidden(monkeypatch):
    monkeypatch.delenv("POSTGRES_PASSWORD", raising=False)
    with pytest.raises(ValidationError):
        Settings(_env_file=None)

    settings = Settings(_env_file=None, postgres_password="p@ss/w:rd#1")
    assert "p@ss" not in repr(settings)
    assert "p@ss" not in str(settings.database_url)
    assert settings.database_url.password == "p@ss/w:rd#1"


def test_invalid_configuration_is_rejected(monkeypatch):
    monkeypatch.setenv("POSTGRES_PORT", "0")
    with pytest.raises(ValidationError):
        Settings(_env_file=None, postgres_password="x")

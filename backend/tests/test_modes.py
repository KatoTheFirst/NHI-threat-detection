import pytest
from sqlalchemy import select

from app import bootstrap
from app.cli import main as cli
from app.core.config import Settings
from app.core.errors import ConfigurationError
from app.core.validation import config_problems
from app.db.models import CollectionJob, Dataset, DataStatus, DetectionRun
from app.db.session import build_engine, build_session_factory
from app.modes import claim_database
from app.repository import create_dataset

TOKEN = "synthetic-admin-token-0123456789abcdef"


def make(**values):
    return Settings(_env_file=None, postgres_password="x", **values)


def test_each_mode_has_its_own_database():
    live, demo = make(app_mode="live"), make(app_mode="demo")
    assert (live.database_name, demo.database_name) == ("nhi", "nhi_demo")
    assert live.database_url != demo.database_url


@pytest.mark.parametrize(
    ("mode", "allowed", "refused"),
    [
        ("demo", DataStatus.SYNTHETIC, DataStatus.UNKNOWN),
        ("live", DataStatus.UNKNOWN, DataStatus.SYNTHETIC),
    ],
)
def test_database_accepts_only_data_of_its_mode(session, mode, allowed, refused):
    session.execute(select(Dataset))
    claim_database_ignoring_others(session, mode)
    create_dataset(session, f"{mode}-ok", allowed)
    with pytest.raises(ConfigurationError, match=f"not allowed in {mode} mode"):
        create_dataset(session, f"{mode}-bad", refused)
    other = "live" if mode == "demo" else "demo"
    with pytest.raises(ConfigurationError, match=f"belongs to {mode}"):
        claim_database(session, other)


def claim_database_ignoring_others(session, mode):
    """Database kiểm thử dùng chung có sẵn dataset của ca khác, nên gán trực tiếp."""
    from app.db.models import SystemSettings

    session.get_one(SystemSettings, SystemSettings.SINGLETON).app_mode = mode
    session.flush()


def test_database_holding_other_data_is_not_claimed(session):
    create_dataset(session, "claimed-synthetic", DataStatus.SYNTHETIC)
    with pytest.raises(ConfigurationError, match="do not belong to live"):
        claim_database(session, "live")


@pytest.mark.parametrize(
    ("values", "expected"),
    [
        ({"api_admin_token": TOKEN}, set()),
        ({}, {("error", "API_ADMIN_TOKEN")}),
        (
            {"api_admin_token": TOKEN, "app_mode": "demo", "aws_collection_enabled": True},
            {("warning", "AWS_COLLECTION_ENABLED")},
        ),
        (
            {"api_admin_token": TOKEN, "aws_collection_enabled": True},
            {
                ("error", "AWS_EXPECTED_ACCOUNT_ID"),
                ("error", "AWS_REGIONS"),
                ("warning", "CLOUDTRAIL_BUCKET"),
            },
        ),
        (
            {
                "api_admin_token": TOKEN,
                "aws_collection_enabled": True,
                "aws_expected_account_id": "111122223333",
                "aws_regions": "eu-west-1",
                "cloudtrail_bucket": "b",
            },
            {("error", "CLOUDTRAIL_SINCE"), ("warning", "AWS_REGIONS")},
        ),
    ],
)
def test_configuration_problems(values, expected, monkeypatch):
    for name in ("API_ADMIN_TOKEN", "APP_MODE", "AWS_COLLECTION_ENABLED"):
        monkeypatch.delenv(name, raising=False)
    found = config_problems(make(**values))
    assert {(item.level, item.variable) for item in found} == expected


def test_check_config_command(capsys):
    assert cli(["check-config"], make(api_admin_token=TOKEN)) == 0
    assert capsys.readouterr().out.strip() == "ok"
    broken = make(api_admin_token=TOKEN, aws_collection_enabled=True)
    assert cli(["check-config"], broken) == 1


def test_invalid_environment_names_variables_not_values(monkeypatch, capsys):
    from app.core import validation
    from app.core.config import get_settings

    monkeypatch.setenv("APP_MODE", "SENSITIVE")
    monkeypatch.setenv("API_ADMIN_TOKEN", "short")
    get_settings.cache_clear()
    try:
        with pytest.raises(SystemExit) as stopped:
            validation.settings_or_exit()
    finally:
        get_settings.cache_clear()
    message = capsys.readouterr().err
    assert stopped.value.code == 2
    assert "API_ADMIN_TOKEN, APP_MODE" in message
    assert "SENSITIVE" not in message and "short" not in message


@pytest.fixture
def fresh(make_database):
    """Tên database chưa tồn tại, để bootstrap tự tạo."""
    with make_database() as base:
        demo = base.model_copy(update={"app_mode": "demo"})
        yield demo
        admin = build_engine(base.maintenance_url).execution_options(isolation_level="AUTOCOMMIT")
        with admin.connect() as connection:
            connection.exec_driver_sql(
                f'DROP DATABASE IF EXISTS "{demo.database_name}" WITH (FORCE)'
            )
        admin.dispose()


def test_demo_bootstrap_from_nothing_and_again(fresh):
    def snapshot():
        engine = build_engine(fresh.database_url)
        try:
            with build_session_factory(engine)() as session:
                [dataset] = session.scalars(select(Dataset))
                runs = session.scalars(select(DetectionRun.status)).all()
                jobs = len(session.scalars(select(CollectionJob.id)).all())
                return dataset.name, dataset.data_status.value, [run.value for run in runs], jobs
        finally:
            engine.dispose()

    bootstrap.prepare(fresh)
    first = snapshot()
    assert first[:3] == ("demo-synthetic", "synthetic", ["succeeded"])
    bootstrap.prepare(fresh)
    assert snapshot() == first

    # Trỏ Live Mode vào database demo phải bị chặn.
    wrong = fresh.model_copy(update={"app_mode": "live", "postgres_db": fresh.database_name})
    with pytest.raises(ConfigurationError, match="belongs to demo"):
        bootstrap.prepare(wrong)

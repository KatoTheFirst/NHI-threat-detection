import uuid

import pytest
from alembic import command
from sqlalchemy import CheckConstraint, inspect, text

from app.db.base import Base
from app.db.session import build_engine
from tests.conftest import alembic_config


def test_connection_uses_utc(session):
    assert session.scalar(text("SELECT 1")) == 1
    assert session.scalar(text("SHOW timezone")).lower() == "utc"


def test_migration_up_down_up_from_empty_database(make_database):
    with make_database() as settings:
        config = alembic_config(settings.database_url)
        engine = build_engine(settings.database_url)
        try:
            assert inspect(engine).get_table_names() == []

            command.upgrade(config, "head")
            assert set(inspect(engine).get_table_names()) == {
                *Base.metadata.tables,
                "alembic_version",
            }
            command.check(config)  # model và migration không lệch nhau

            command.downgrade(config, "base")
            assert inspect(engine).get_table_names() == ["alembic_version"]
            command.upgrade(config, "head")
        finally:
            engine.dispose()


@pytest.mark.parametrize("table", sorted(Base.metadata.tables))
def test_check_constraints_exist_in_database(engine, table):
    """Alembic check không so CHECK, nên so tên trực tiếp."""
    expected = {
        str(constraint.name).removeprefix(f"ck_{table}_")
        for constraint in Base.metadata.tables[table].constraints
        if isinstance(constraint, CheckConstraint)
    }
    found = {
        constraint["name"].removeprefix(f"ck_{table}_")
        for constraint in inspect(engine).get_check_constraints(table)
    }
    assert found == expected


def test_upgrade_keeps_signals_written_before_subject_keys(make_database):
    """Dữ liệu của Phase 3 phải còn nguyên sau khi lên 0004."""
    ids = {name: str(uuid.uuid4()) for name in ("dataset", "identity", "signal")}
    with make_database() as settings:
        config, engine = alembic_config(settings.database_url), build_engine(settings.database_url)
        try:
            command.upgrade(config, "0003")
            with engine.begin() as connection:
                for statement in (
                    "INSERT INTO datasets (id, name) VALUES (:dataset, 'x')",
                    "INSERT INTO identities (id, dataset_id, account_id, arn, name) VALUES "
                    "(:identity, :dataset, '111122223333', "
                    "'arn:aws:iam::111122223333:role/x', 'x')",
                    "INSERT INTO detection_signals (id, dataset_id, identity_id, category, "
                    "rule_id, rule_version, input_revision, content_digest, result) VALUES "
                    "(:signal, :dataset, :identity, 'context', 'x', '1', 1, 'x', 'no_match')",
                ):
                    connection.execute(text(statement), ids)
            command.upgrade(config, "head")
            with engine.connect() as connection:
                key = connection.scalar(text("SELECT subject_key FROM detection_signals"))
            assert key == f"identity:{ids['identity']}"
            command.downgrade(config, "0003")
        finally:
            engine.dispose()

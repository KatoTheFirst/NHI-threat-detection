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

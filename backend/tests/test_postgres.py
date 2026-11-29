"""PostgreSQL parity (hosted deployments keep their data in Postgres).

Runs only when TEST_DATABASE_URL points at a PostgreSQL database, e.g.
    TEST_DATABASE_URL=postgresql://user:pw@127.0.0.1:5432/tokansh_test pytest
The rest of the suite then also runs against that database (see conftest.py).
"""
import pytest
import sqlalchemy as sa
from alembic import command

from app.db import Base
from app.db.session import make_engine, normalize_url
from tests.conftest import TEST_DATABASE_URL, fresh_database_url
from tests.test_schema import _alembic, _shape

pytestmark = pytest.mark.skipif(not TEST_DATABASE_URL.startswith(("postgres://", "postgresql")),
                                reason="set TEST_DATABASE_URL to a PostgreSQL database")


def test_host_urls_are_normalised_to_psycopg():
    assert normalize_url("postgres://u:p@h/db") == "postgresql+psycopg://u:p@h/db"
    assert normalize_url("postgresql://u:p@h/db") == "postgresql+psycopg://u:p@h/db"
    assert normalize_url("sqlite:///x.db") == "sqlite:///x.db"


def test_migrations_build_the_model_schema_on_postgres(tmp_path):
    url = fresh_database_url(tmp_path, "unused")
    command.upgrade(_alembic(normalize_url(url)), "head")
    migrated = _shape(make_engine(url))
    url = fresh_database_url(tmp_path, "unused")
    direct_engine = make_engine(url)
    Base.metadata.create_all(direct_engine)
    direct = _shape(direct_engine)
    assert migrated.keys() == direct.keys()
    for table in direct:
        assert migrated[table]["columns"] == direct[table]["columns"], table
        assert migrated[table]["checks"] == direct[table]["checks"], table
        assert migrated[table]["fks"] == direct[table]["fks"], table


def test_migrations_downgrade_and_reapply_on_postgres(tmp_path):
    url = normalize_url(fresh_database_url(tmp_path, "unused"))
    command.upgrade(_alembic(url), "head")
    command.downgrade(_alembic(url), "base")
    assert sa.inspect(make_engine(url)).get_table_names() == ["alembic_version"]
    command.upgrade(_alembic(url), "head")


def test_boolean_simulation_checks_are_enforced_on_postgres(tmp_path):
    url = fresh_database_url(tmp_path, "unused")
    eng = make_engine(url)
    Base.metadata.create_all(eng)
    with eng.begin() as c:
        c.execute(sa.text("INSERT INTO users (id, full_name, email, role) VALUES ('u','A','a@x.example','INVESTOR')"))
        c.execute(sa.text("INSERT INTO demo_cash_accounts (id, user_id) VALUES ('a','u')"))
    with pytest.raises(sa.exc.IntegrityError), eng.begin() as c:  # cash can never be flagged as real
        c.execute(sa.text("UPDATE demo_cash_accounts SET simulation_flag = false"))

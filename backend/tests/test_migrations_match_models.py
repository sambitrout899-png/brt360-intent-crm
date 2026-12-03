"""The database the migrations build has every table and column the models expect.

The tests build their schema from the models (Base.metadata.create_all), so a migration that forgets a column - the
BRT_ID and system fields every table carries, say - passes every test and fails only on the server. This builds a
database from the migrations alone and compares."""

import os
import subprocess
import sys
import tempfile

import sqlalchemy as sa

from app.db import Base
import app.models  # noqa: F401 - every table

BACKEND = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def test_migrations_build_every_column_the_models_have():
    with tempfile.TemporaryDirectory() as folder:
        url = f"sqlite:///{os.path.join(folder, 'migrated.db')}"
        env = {**os.environ, "DATABASE_URL": url}
        done = subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"], cwd=BACKEND, env=env, capture_output=True, text=True, timeout=600)
        assert done.returncode == 0, done.stderr[-3000:]
        engine = sa.create_engine(url)
        try:
            inspector = sa.inspect(engine)
            tables = set(inspector.get_table_names())
            missing_tables = sorted(t for t in Base.metadata.tables if t not in tables)
            missing_columns = sorted(f"{name}.{col.name}" for name, table in Base.metadata.tables.items() if name in tables
                                     for col in table.columns if col.name not in {c["name"] for c in inspector.get_columns(name)})
        finally:
            engine.dispose()
    assert not missing_tables, f"Tables no migration creates: {missing_tables}"
    assert not missing_columns, f"Columns no migration creates: {missing_columns}"

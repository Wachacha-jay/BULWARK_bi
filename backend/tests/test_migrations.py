import os
import subprocess
import sys
import tempfile

from sqlalchemy import create_engine, inspect


def test_alembic_upgrade_creates_every_model_table():
    tmp = tempfile.mkdtemp()
    url = f"sqlite:///{tmp}/mig.db"
    env = {**os.environ, "DATABASE_URL": url}
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    r = subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"], cwd=root, env=env, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    from app.db import Base
    import app.models  # noqa: F401
    have = set(inspect(create_engine(url)).get_table_names())
    assert set(Base.metadata.tables) <= have
    r = subprocess.run([sys.executable, "-m", "alembic", "downgrade", "base"], cwd=root, env=env, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    assert set(Base.metadata.tables).isdisjoint(set(inspect(create_engine(url)).get_table_names()))

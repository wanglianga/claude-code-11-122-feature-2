import os
import sys

import psycopg
import pytest

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE_DIR)

TEST_DB = "ccdev_test"
os.environ["DATABASE_URL"] = f"postgresql+psycopg://ccdev:ccdev@127.0.0.1:5432/{TEST_DB}"

# 确保测试库存在
_conn = psycopg.connect("postgresql://ccdev:ccdev@127.0.0.1:5432/ccdev", autocommit=True)
with _conn.cursor() as cur:
    cur.execute("SELECT 1 FROM pg_database WHERE datname=%s", (TEST_DB,))
    if not cur.fetchone():
        cur.execute(f'CREATE DATABASE "{TEST_DB}"')
_conn.close()

from fastapi.testclient import TestClient  # noqa: E402

from app.db import Base, SessionLocal, engine  # noqa: E402
from app.main import app  # noqa: E402
from app.seed import seed  # noqa: E402


@pytest.fixture(scope="session")
def client():
    with TestClient(app) as c:
        yield c


@pytest.fixture(autouse=True)
def reset_db():
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    db = SessionLocal()
    try:
        seed(db)
    finally:
        db.close()
    yield

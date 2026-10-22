import os
import tempfile

_tmp = tempfile.mkdtemp(prefix="bulwark_test_")
os.environ.update({"DATABASE_URL": f"sqlite:///{_tmp}/test.db", "UPLOAD_DIR": f"{_tmp}/uploads", "REPORT_DIR": f"{_tmp}/reports",
                   "PROCESS_INLINE": "true", "BOOTSTRAP_ADMIN_PASSWORD": "AdminPass12345", "BOOTSTRAP_ADMIN_EMAIL": "admin@example.com",
                   "SECRET_KEY": "test-secret-key-test-secret-key-1234", "APP_ENV": "test", "LOG_LEVEL": "WARNING"})

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app import security  # noqa: E402
from app.db import Base, SessionLocal, engine  # noqa: E402
from app.main import app  # noqa: E402
from app.models import User  # noqa: E402
from app.seed import seed  # noqa: E402


@pytest.fixture()
def db():
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    security._fails.clear()
    with SessionLocal() as s:
        seed(s)
        yield s


@pytest.fixture()
def client(db):
    return TestClient(app)


def _login(client, email, password):
    r = client.post("/api/auth/login", json={"email": email, "password": password})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


@pytest.fixture()
def admin(client):
    return _login(client, "admin@example.com", "AdminPass12345")


@pytest.fixture()
def make_user(db, client):
    def _make(email, role, scope=None, password="UserPass123456"):
        db.add(User(email=email, full_name=email, role=role, password_hash=security.hash_password(password), salesperson_scope=scope))
        db.commit()
        return _login(client, email, password)
    return _make

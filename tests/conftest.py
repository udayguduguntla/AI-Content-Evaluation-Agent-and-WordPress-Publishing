import os

from cryptography.fernet import Fernet

os.environ["DATABASE_URL"] = "postgresql://postgres:postgres@localhost:5433/content_eval"
os.environ["SESSION_SECRET"] = "test-secret"
# A new key for every test run, so no key is stored in the repo.
os.environ["ENCRYPTION_KEY"] = Fernet.generate_key().decode()
os.environ["ADMIN_EMAIL"] = "admin@example.com"
os.environ["ADMIN_PASSWORD"] = "admin123"
os.environ["ADMIN_NAME"] = "Admin"
os.environ["OPENAI_API_KEY"] = "dummy"
os.environ["SMTP_HOST"] = ""
# The test client uses plain http, so the session cookie must not be https-only.
os.environ["COOKIE_SECURE"] = "false"

import pytest
from fastapi.testclient import TestClient

from backend.auth import ensure_admin
from backend.database import execute
from backend.main import app


@pytest.fixture
def client():
    with TestClient(app) as test_client:
        execute(
            """
            TRUNCATE email_logs, publishing_logs, evaluation_results,
            article_assets, article_revisions, articles, wordpress_sites, users CASCADE
            """
        )
        ensure_admin()
        yield test_client


def login(client, email="admin@example.com", password="admin123"):
    response = client.post("/auth/login", json={"email": email, "password": password})
    assert response.status_code == 200
    return response.json()

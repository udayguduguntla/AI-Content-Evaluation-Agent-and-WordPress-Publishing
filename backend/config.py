import os
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")


def read_setting(name, default=""):
    value = os.getenv(name)
    if value is None or value.strip() == "":
        return default
    return value.strip()


class Settings:
    def __init__(self):
        self.database_url = read_setting(
            "DATABASE_URL",
            "postgresql://postgres:postgres@localhost:5433/content_eval",
        )
        self.session_secret = read_setting("SESSION_SECRET", "dev-session-secret")
        self.encryption_key = read_setting("ENCRYPTION_KEY")
        self.admin_name = read_setting("ADMIN_NAME", "Admin")
        self.admin_email = read_setting("ADMIN_EMAIL", "admin@example.com").lower()
        self.admin_password = read_setting("ADMIN_PASSWORD", "admin123")
        self.openai_api_key = read_setting("OPENAI_API_KEY", "dummy")
        self.openai_model = read_setting("OPENAI_MODEL", "gpt-4o-mini")
        self.google_service_account_file = read_setting("GOOGLE_SERVICE_ACCOUNT_FILE")
        self.google_service_account_email = read_setting("GOOGLE_SERVICE_ACCOUNT_EMAIL")
        self.google_drive_folder_id = read_setting("GOOGLE_DRIVE_FOLDER_ID")
        self.smtp_host = read_setting("SMTP_HOST")
        self.smtp_port = int(read_setting("SMTP_PORT", "587"))
        self.smtp_username = read_setting("SMTP_USERNAME")
        self.smtp_password = read_setting("SMTP_PASSWORD")
        self.smtp_from = read_setting("SMTP_FROM", "noreply@example.com")
        self.max_upload_mb = int(read_setting("MAX_UPLOAD_MB", "8"))
        self.app_base_url = read_setting("APP_BASE_URL", "http://127.0.0.1:8000")
        self.cookie_secure = read_setting("COOKIE_SECURE", "false").lower() == "true"


settings = Settings()

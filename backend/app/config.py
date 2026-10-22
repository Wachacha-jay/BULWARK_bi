from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    app_env: str = "development"
    database_url: str = "sqlite:///./data/bulwark.db"
    secret_key: str = "dev-only-change-me"
    access_token_minutes: int = 480
    max_upload_mb: int = 15
    upload_dir: str = "./data/uploads"
    report_dir: str = "./data/reports"
    process_inline: bool = False  # True runs ingestion synchronously (tests / small installs)
    log_level: str = "INFO"
    cors_origins: str = "http://localhost:5173"
    bootstrap_admin_email: str = "admin@example.com"
    bootstrap_admin_password: str = ""
    login_max_failures: int = 5
    login_window_seconds: int = 300
    auto_report: bool = True

    def validate_for_runtime(self) -> None:
        if self.app_env == "production":
            if self.secret_key.startswith("dev-only") or len(self.secret_key) < 32:
                raise RuntimeError("SECRET_KEY must be a random value of 32+ characters in production")


@lru_cache
def get_settings() -> Settings:
    return Settings()

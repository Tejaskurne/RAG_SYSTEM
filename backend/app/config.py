from pathlib import Path

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env", env_file_encoding="utf-8", extra="ignore"
    )

    database_url: str
    jwt_secret: str
    openrouter_api_key: str = ""
    llm_model: str = "nvidia/nemotron-3-ultra-550b-a55b:free"
    storage_dir: Path = Path("/data")
    upload_max_bytes: int = 500 * 1024 * 1024
    user_storage_bytes: int = 5 * 1024**3
    max_doc_pages: int = 2000
    max_doc_chars: int = 5_000_000
    docx_expanded_bytes: int = 50 * 1024 * 1024
    cookie_secure: bool = False
    chat_daily_limit: int = 200
    global_daily_limit: int = 1000
    signup_ip_limit: int = 5
    max_users: int = 20
    allow_signup: bool = True
    trusted_proxies: str = ""

    @field_validator("jwt_secret")
    @classmethod
    def _secret_must_be_long(cls, value: str) -> str:
        if len(value) < 32:
            raise ValueError(
                "JWT_SECRET must be at least 32 random characters "
                "(see the README)"
            )
        return value


settings = Settings()

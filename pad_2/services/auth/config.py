import os
from dataclasses import dataclass

from shared.config import positive_int, required


@dataclass(frozen=True)
class Settings:
    db_path: str
    jwt_secret: str
    admin_email: str
    admin_password: str
    token_ttl_seconds: int


def get_settings() -> Settings:
    return Settings(
        db_path=required("DB_PATH"),
        jwt_secret=required("JWT_SECRET", min_length=16),
        admin_email=os.getenv("ADMIN_EMAIL", "admin@learn-platform.com").lower(),
        admin_password=os.getenv("ADMIN_PASSWORD", "ChangeMe123!"),
        token_ttl_seconds=positive_int("TOKEN_TTL_SECONDS", 3600),
    )

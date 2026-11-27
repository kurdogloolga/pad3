from dataclasses import dataclass

from shared.config import required


@dataclass(frozen=True)
class Settings:
    db_path: str
    jwt_secret: str


def get_settings() -> Settings:
    return Settings(
        db_path=required("DB_PATH"),
        jwt_secret=required("JWT_SECRET", min_length=16),
    )

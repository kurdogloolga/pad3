import os
from dataclasses import dataclass

from shared.config import positive_int, positive_number, required


@dataclass(frozen=True)
class Settings:
    db_path: str
    jwt_secret: str
    rabbitmq_host: str
    consumer_retry_seconds: float
    notifications_limit: int


def get_settings() -> Settings:
    return Settings(
        db_path=required("DB_PATH"),
        jwt_secret=required("JWT_SECRET", min_length=16),
        rabbitmq_host=os.getenv("RABBITMQ_HOST", ""),
        consumer_retry_seconds=positive_number("CONSUMER_RETRY_SECONDS", 3),
        notifications_limit=positive_int("NOTIFICATIONS_LIMIT", 100),
    )

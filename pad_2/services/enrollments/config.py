import os
from dataclasses import dataclass

from shared.config import positive_int, positive_number, required


@dataclass(frozen=True)
class Settings:
    db_path: str
    jwt_secret: str
    course_service_url: str
    http_timeout_seconds: float
    outbox_poll_seconds: float
    outbox_batch_size: int


def get_settings() -> Settings:
    return Settings(
        db_path=required("DB_PATH"),
        jwt_secret=required("JWT_SECRET", min_length=16),
        course_service_url=os.getenv("COURSE_SERVICE_URL", "http://localhost:8003"),
        http_timeout_seconds=positive_number("HTTP_TIMEOUT_SECONDS", 3),
        outbox_poll_seconds=positive_number("OUTBOX_POLL_SECONDS", 2),
        outbox_batch_size=positive_int("OUTBOX_BATCH_SIZE", 20),
    )

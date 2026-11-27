import os
from dataclasses import dataclass

from shared.config import positive_number, required


@dataclass(frozen=True)
class Settings:
    db_path: str
    jwt_secret: str
    enrollment_service_url: str
    course_service_url: str
    http_timeout_seconds: float


def get_settings() -> Settings:
    return Settings(
        db_path=required("DB_PATH"),
        jwt_secret=required("JWT_SECRET", min_length=16),
        enrollment_service_url=os.getenv("ENROLLMENT_SERVICE_URL", "http://localhost:8004"),
        course_service_url=os.getenv("COURSE_SERVICE_URL", "http://localhost:8003"),
        http_timeout_seconds=positive_number("HTTP_TIMEOUT_SECONDS", 3),
    )

import os
from dataclasses import dataclass

from shared.config import positive_int, positive_number, required


@dataclass(frozen=True)
class Settings:
    jwt_secret: str
    upstream_timeout_seconds: float
    dashboard_timeout_seconds: float
    rate_limit_per_minute: int
    auth_rate_limit_per_minute: int
    trusted_proxy_host: str


def get_settings() -> Settings:
    return Settings(
        jwt_secret=required("JWT_SECRET", min_length=16),
        upstream_timeout_seconds=positive_number("UPSTREAM_TIMEOUT_SECONDS", 10),
        # Two consecutive rounds of calls must fit into the 15 seconds nginx waits.
        dashboard_timeout_seconds=positive_number("DASHBOARD_TIMEOUT_SECONDS", 5),
        rate_limit_per_minute=positive_int("RATE_LIMIT_PER_MINUTE", 300),
        auth_rate_limit_per_minute=positive_int("AUTH_RATE_LIMIT_PER_MINUTE", 20),
        trusted_proxy_host=os.getenv("TRUSTED_PROXY_HOST", ""),
    )

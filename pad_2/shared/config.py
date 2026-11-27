"""Helpers for per-service configuration: every service describes its own settings in config.py."""

import os


class ConfigurationError(RuntimeError):
    """A required setting is missing or invalid; the service must not start."""


def required(name: str, *, min_length: int = 1) -> str:
    value = os.getenv(name, "")
    if len(value) < min_length:
        raise ConfigurationError(f"{name} must be set and contain at least {min_length} character(s)")
    return value


def positive_number(name: str, default: float) -> float:
    raw = os.getenv(name, str(default))
    try:
        value = float(raw)
    except ValueError as error:
        raise ConfigurationError(f"{name} must be a number") from error
    if not 0 < value < float("inf"):
        raise ConfigurationError(f"{name} must be greater than zero")
    return value


def positive_int(name: str, default: int) -> int:
    value = positive_number(name, default)
    if not value.is_integer():
        raise ConfigurationError(f"{name} must be an integer")
    return int(value)

import os


GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "")
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite")


def _parse_positive_int(value: str | None, default: int) -> int:
    try:
        parsed = int(value) if value is not None else default
    except (TypeError, ValueError):
        return default
    return parsed if parsed >= 1 else default


FORMULATION_RATE_LIMIT_RPM = _parse_positive_int(os.getenv("FORMULATION_RATE_LIMIT_RPM"), 12)
FORMULATION_RATE_LIMIT_RPD = _parse_positive_int(os.getenv("FORMULATION_RATE_LIMIT_RPD"), 450)

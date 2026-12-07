# Thresholds live here, not scattered across routers, so changing a policy is a one-line edit.
BREAK_LIMITS_SECONDS = {
    "bathroom": 5 * 60,     # 5 minutes
    "break": 60 * 60,       # 1 hour
}
DEFAULT_LIMIT_SECONDS = 60 * 60  # fallback for any future break type


def evaluate_break(break_type: str, duration_seconds: int):
    """Returns (flagged: bool, reason: str | None)."""
    limit = BREAK_LIMITS_SECONDS.get(break_type, DEFAULT_LIMIT_SECONDS)
    if duration_seconds > limit:
        over_by = duration_seconds - limit
        return True, f"{break_type} lasted {duration_seconds // 60}m {duration_seconds % 60}s " \
                      f"({over_by // 60}m {over_by % 60}s over the {limit // 60}m limit)"
    return False, None
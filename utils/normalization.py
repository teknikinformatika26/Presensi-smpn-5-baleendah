import re


def normalize_name(value):
    """Normalize whitespace and case without changing the stored display name."""
    if not isinstance(value, str):
        return ""
    return re.sub(r"\s+", " ", value.strip()).casefold()

"""IBM POST code notation. Keep identifiers as strings, including leading zeroes."""

import re


def normalize(value: str) -> str:
    value = value.strip().upper()
    return (
        re.sub(r"\s+", "", value) if re.fullmatch(r"I?[0-9A-JUX\s]+", value) else value
    )


def match_rank(query: str, pattern: str) -> int:
    """Exact before range before wildcard. A negative result is not a match."""
    if query == pattern:
        return 0
    low, sep, high = pattern.partition("..")
    if sep:
        if (
            query.isascii()
            and query.isdigit()
            and len(query) == len(low) == len(high)
            and low.replace("X", "0") <= query <= high.replace("X", "9")
        ):
            return 1
    elif "X" in pattern and len(pattern) == len(query):
        if re.fullmatch(re.escape(pattern).replace("X", "[0-9]"), query):
            return 1 + pattern.count("X")
    return -1

"""Stable JSON encodings for previews and durable task records."""
import json
from typing import Any


def portable_copy(value: Any) -> Any:
    """Reject process objects and non-finite numbers before checkpoint writes."""
    return json.loads(json.dumps(value, ensure_ascii=False, allow_nan=False))


def canonical_json(value: Any) -> str:
    """Sort keys of an already portable value for comparisons and previews."""
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False)


def storage_json(value: Any) -> str:
    """Normalize keys before sorting to preserve existing SQLite bytes and digests."""
    return canonical_json(portable_copy(value))

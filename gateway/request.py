"""What a caller may ask for, checked before anything else happens."""

import itertools
from dataclasses import dataclass, field
from typing import NamedTuple

from .errors import InvalidRequest

DEFAULT_MAX_TOKENS = 512
MAX_TOKENS = 4096
ROLES = ("system", "user", "assistant")
_ids = itertools.count(1)


class Chunk(NamedTuple):
    text: str
    finish_reason: str | None = None


@dataclass
class Request:
    tenant: str
    body: dict
    deadline: float  # on the event loop's clock
    id: int = field(default_factory=lambda: next(_ids))


def _is_number(value, low, high):
    return isinstance(value, int | float) and not isinstance(value, bool) and low <= value <= high


def _is_whole(value, low, high):
    return _is_number(value, low, high) and isinstance(value, int)


def _is_stop(value):
    items = value if isinstance(value, list) else [value]
    return len(items) <= 4 and all(isinstance(item, str) and item for item in items)


def _is_messages(value):
    return isinstance(value, list) and value != [] and all(
        isinstance(m, dict) and set(m) == {"role", "content"} and m["role"] in ROLES and isinstance(m["content"], str)
        for m in value
    )


CHECKS = {
    "model": (lambda v: isinstance(v, str), "a route name"),
    "messages": (_is_messages, "a list of {role, content} with text content"),
    "stream": (lambda v: isinstance(v, bool), "true or false"),
    "temperature": (lambda v: _is_number(v, 0, 2), "a number from 0 to 2"),
    "top_p": (lambda v: _is_number(v, 0, 1), "a number from 0 to 1"),
    "max_tokens": (lambda v: _is_whole(v, 1, MAX_TOKENS), f"a whole number from 1 to {MAX_TOKENS}"),
    "stop": (_is_stop, "a string or up to 4 strings"),
    "seed": (lambda v: _is_whole(v, 0, 2**32 - 1), "a whole number"),
}


def check_body(body):
    """Return a clean copy. Unknown fields are refused, so none can change the answer behind the cache's back."""
    if not isinstance(body, dict):
        raise InvalidRequest("The body must be a JSON object.")
    if unknown := sorted(set(body) - set(CHECKS)):
        raise InvalidRequest(f"Not supported: {', '.join(unknown)}.")
    if missing := [name for name in ("model", "messages") if name not in body]:
        raise InvalidRequest(f"Missing: {', '.join(missing)}.")
    for name, value in body.items():
        accepts, expected = CHECKS[name]
        if not accepts(value):
            raise InvalidRequest(f"{name} must be {expected}.")
    return {"max_tokens": DEFAULT_MAX_TOKENS, **body}

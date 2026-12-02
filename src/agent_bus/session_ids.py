"""The shape of a client conversation id, shared by the session registry and
dispatch (neither may import the other)."""

from __future__ import annotations

import re

_SESSION_ID = re.compile(r"[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}")


def is_session_id(value: object) -> bool:
    """A UUID-like token: the only form ever handed to a client's resume
    command or stored as a session key by a hook."""
    return isinstance(value, str) and _SESSION_ID.fullmatch(value) is not None

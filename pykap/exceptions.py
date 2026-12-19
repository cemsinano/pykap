"""Exceptions raised by pykap."""
from __future__ import annotations

__all__ = ["KAPRequestError"]


class KAPRequestError(ConnectionError):
    """A request to KAP failed: network error, timeout, or an error response.

    Subclasses :class:`ConnectionError` so code written against pykap < 0.3,
    which caught ``ConnectionError``, keeps working.
    """

"""Shared HTTP plumbing for talking to KAP.

Every network call in pykap goes through :func:`get` / :func:`post`, so they
share one connection pool, one User-Agent, one retry policy and one way of
turning failures into :class:`~pykap.exceptions.KAPRequestError`.
"""
from __future__ import annotations

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

from ._version import __version__
from .exceptions import KAPRequestError

BASE_URL = "https://www.kap.org.tr"
DEFAULT_TIMEOUT = 30

_session: requests.Session | None = None


def session() -> requests.Session:
    """Return the process-wide session, creating it on first use."""
    global _session
    if _session is None:
        s = requests.Session()
        s.headers["User-Agent"] = f"pykap/{__version__} (+https://github.com/cemsinano/pykap)"
        # Retry transient gateway/rate-limit errors only. KAP answers invalid
        # queries with a 500, so retrying 500 would just repeat a bad request.
        retry = Retry(
            total=3,
            backoff_factor=0.5,
            status_forcelist=(429, 502, 503, 504),
            allowed_methods=frozenset({"GET", "POST"}),
            raise_on_status=False,
        )
        s.mount("https://", HTTPAdapter(max_retries=retry))
        _session = s
    return _session


def _url(path_or_url: str) -> str:
    if path_or_url.startswith(("http://", "https://")):
        return path_or_url
    return BASE_URL + path_or_url


def _kap_error_detail(response: requests.Response | None) -> str:
    """Extract KAP's own error message from a failed response, if it sent one."""
    if response is None:
        return ""
    try:
        body = response.json()
    except ValueError:
        return ""
    if isinstance(body, dict) and body.get("errorMessage"):
        return f" (KAP says: {body['errorMessage']})"
    return ""


def request(method: str, path_or_url: str, *, what: str, **kwargs) -> requests.Response:
    """Send a request to KAP and return the response.

    Args:
        method: HTTP method.
        path_or_url: A path such as ``/tr/api/...`` or an absolute URL.
        what: Short description of the action, used in error messages
            ("fetch disclosures for THYAO").
        **kwargs: Passed to :meth:`requests.Session.request`.

    Raises:
        KAPRequestError: On network failure or a non-2xx response.
    """
    kwargs.setdefault("timeout", DEFAULT_TIMEOUT)
    response = None
    try:
        response = session().request(method, _url(path_or_url), **kwargs)
        response.raise_for_status()
    except requests.RequestException as e:
        raise KAPRequestError(f"Failed to {what}: {e}{_kap_error_detail(response)}") from e
    return response


def get(path_or_url: str, *, what: str, **kwargs) -> requests.Response:
    return request("GET", path_or_url, what=what, **kwargs)


def post(path_or_url: str, *, what: str, **kwargs) -> requests.Response:
    return request("POST", path_or_url, what=what, **kwargs)

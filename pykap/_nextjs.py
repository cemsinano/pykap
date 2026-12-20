"""Read the data that KAP's Next.js pages embed for the browser.

Pages rendered on KAP's server carry their data as React Server Components
"flight" chunks: ``self.__next_f.push([1, "<JSON-escaped text>"])`` scripts.
Joined, the chunks hold the page's props as JSON fragments, such as
``"fundDetail":[{...}, ...]``.
"""
from __future__ import annotations

import json
import re
from typing import Any

_PUSH_RE = re.compile(r'self\.__next_f\.push\(\[1,"((?:[^"\\]|\\.)*)"\]\)', re.DOTALL)


def flight_data(html: str) -> str:
    """Return the joined flight chunks of a Next.js page ('' if it has none)."""
    parts = []
    for chunk in _PUSH_RE.findall(html):
        try:
            parts.append(json.loads(f'"{chunk}"'))
        except ValueError:
            continue
    return "".join(parts)


def find_json(data: str, key: str) -> Any:
    """Return the first JSON object or array stored under ``"key":`` in ``data``.

    Values that are not an object or array (React often stores a reference
    string such as ``"$37:props:..."`` first) are skipped. Returns ``None``
    if there is none.
    """
    decoder = json.JSONDecoder()
    for match in re.finditer(re.escape(f'"{key}":'), data):
        start = match.end()
        if start < len(data) and data[start] in "[{":
            try:
                return decoder.raw_decode(data, start)[0]
            except ValueError:
                continue
    return None

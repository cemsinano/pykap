"""Disclosures across KAP: the market-wide feed, single disclosures and attachments."""
from __future__ import annotations

import logging
import os
import re
import struct
from datetime import date, datetime, timedelta, timezone
from typing import Iterable, Iterator

from bs4 import BeautifulSoup

from . import _http
from .get_general_info import get_general_info

__all__ = ["get_disclosure_list", "get_disclosure", "download_attachments", "download_file"]

logger = logging.getLogger(__name__)

FINANCIAL_REPORT_SUBJECT = "4028328c594bfdca01594c0af9aa0057"
OPERATING_REVIEW_SUBJECT = "4028328d594c04f201594c5155dd0076"

#: Friendly names accepted wherever a subject OID is expected.
SUBJECT_ALIASES = {
    "financial report": FINANCIAL_REPORT_SUBJECT,
    "operating review": OPERATING_REVIEW_SUBJECT,
}

#: KAP's disclosure search rejects date windows longer than this (it answers
#: with an opaque "HTTP 500"), so longer ranges are fetched in chunks.
MAX_QUERY_DAYS = 365

#: KAP's disclosure search silently returns at most this many disclosures
#: (the newest ones), so a full result is followed by a query for older ones.
MAX_QUERY_RESULTS = 2000

_SEARCH_PATH = "/tr/api/disclosure/members/byCriteria"
_DETAIL_PATH = "/tr/api/notification/attachment-detail/{index}"
_FILE_PATH = "/tr/api/file/download/{obj_id}"

#: KAP dates disclosures in Istanbul time (UTC+3 all year since 2016).
_ISTANBUL = timezone(timedelta(hours=3), "Europe/Istanbul")

_OID_RE = re.compile(r"^[0-9A-Fa-f]{32}$")
_INVALID_FILENAME_CHARS = re.compile(r'[\\/:*?"<>|\x00-\x1f]+')


# ---------------------------------------------------------------------------
# Arguments
# ---------------------------------------------------------------------------

def _to_date(value: date | datetime | str, name: str) -> date:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if isinstance(value, str):
        try:
            return date.fromisoformat(value)
        except ValueError:
            raise ValueError(f"{name} must be a date or a 'YYYY-MM-DD' string, got {value!r}") from None
    raise TypeError(f"{name} must be a date or a 'YYYY-MM-DD' string, got {type(value).__name__}")


def _today() -> date:
    """Today's date in Istanbul, where KAP's disclosure dates are."""
    return datetime.now(_ISTANBUL).date()


def _resolve_date_range(fromdate, todate, default_days: int = MAX_QUERY_DAYS) -> tuple[date, date]:
    end = _today() if todate is None else _to_date(todate, "todate")
    start = end - timedelta(days=default_days) if fromdate is None else _to_date(fromdate, "fromdate")
    if start > end:
        raise ValueError(f"fromdate ({start}) is after todate ({end})")
    return start, end


def _date_windows(start: date, end: date, max_days: int = MAX_QUERY_DAYS) -> Iterator[tuple[date, date]]:
    """Split ``[start, end]`` into windows KAP accepts, newest window first."""
    window_end = end
    while window_end >= start:
        window_start = max(start, window_end - timedelta(days=max_days))
        yield window_start, window_end
        window_end = window_start - timedelta(days=1)


def _resolve_subjects(
    subject: str | Iterable[str] | None,
    aliases: dict[str, str] | None = None,
    subjects_hint: str = "pykap.get_disclosure_subjects()",
) -> list[str]:
    if subject is None:
        return []
    aliases = SUBJECT_ALIASES if aliases is None else aliases
    items = [subject] if isinstance(subject, str) else list(subject)
    resolved = []
    for item in items:
        oid = aliases.get(item.strip().lower(), item.strip())
        if not _OID_RE.match(oid):
            raise ValueError(
                f"Invalid subject {item!r}: pass a subject OID (see {subjects_hint}), "
                f"one of {sorted(aliases)}, or None for all subjects."
            )
        resolved.append(oid)
    return resolved


#: Disclosure classes KAP's search can filter by. KAP lists circuit-breaker
#: notices as "DKB" but filters them under its internal code "DUY".
DISCLOSURE_CLASSES = {"FR": "FR", "ODA": "ODA", "DG": "DG", "DKB": "DUY", "DUY": "DUY"}


def _resolve_disclosure_class(disclosure_class: str | None) -> str:
    if not disclosure_class:
        return ""
    code = DISCLOSURE_CLASSES.get(str(disclosure_class).strip().upper())
    if code is None:
        raise ValueError(
            f"Invalid disclosure class {disclosure_class!r}: use 'FR', 'ODA', 'DG', 'DKB' or None for all."
        )
    return code


def _resolve_tickers(tickers: str | Iterable[str] | None) -> list[str]:
    if tickers is None:
        return []
    items = [tickers] if isinstance(tickers, str) else list(tickers)
    oids = []
    for ticker in items:
        info = get_general_info(ticker)
        if info is None:
            raise ValueError(f"Ticker {ticker!r} not found in the BIST company list.")
        oids.append(info["company_id"])
    return oids


def _publish_day(disclosure: dict) -> date | None:
    try:
        return datetime.strptime(disclosure["publishDate"][:10], "%d.%m.%Y").date()
    except (KeyError, TypeError, ValueError):
        return None


# ---------------------------------------------------------------------------
# Search
# ---------------------------------------------------------------------------

def _search(path: str, criteria: dict, start: date, end: date, *, what: str) -> list[dict]:
    """POST a disclosure search to ``path`` for every date in ``[start, end]``.

    KAP's searches accept at most 365 days per query and return at most the
    newest 2000 matches. Longer ranges are split; when a query comes back
    full, the days it covered completely are kept and the remaining older
    days are queried again. ``criteria`` is the request body without dates.
    Results are newest first, without duplicates.
    """
    results: list[dict] = []
    seen: set = set()

    def keep(items: Iterable[dict]) -> None:
        for item in items:
            index = item.get("disclosureIndex")
            if index not in seen:
                seen.add(index)
                results.append(item)

    for window_start, window_end in _date_windows(start, end):
        while True:
            payload = {"fromDate": window_start.isoformat(), "toDate": window_end.isoformat(), **criteria}
            items = _http.post(path, json=payload, what=f"{what} ({window_start} to {window_end})").json()
            if len(items) < MAX_QUERY_RESULTS:
                keep(items)
                break
            # Full result: KAP kept only the newest matches. The oldest day in
            # it may be cut off; every later day is complete.
            days = [d for d in map(_publish_day, items) if d is not None]
            oldest = min(days) if days else None
            if oldest is None or oldest >= window_end or oldest < window_start:
                logger.warning(
                    "KAP returned its maximum of %d disclosures for %s to %s; some may be "
                    "missing. Narrow the query with disclosure_class or subject.",
                    MAX_QUERY_RESULTS, window_start, window_end,
                )
                keep(items)
                break
            keep(item for item in items if (_publish_day(item) or oldest) > oldest)
            window_end = oldest
    return results


def _query_disclosures(
    start: date,
    end: date,
    *,
    disclosure_class: str | None = None,
    subjects: list[str] = (),
    member_oids: list[str] = (),
    what: str = "fetch disclosures",
) -> list[dict]:
    """Search the disclosures of KAP members (companies and others, not funds)."""
    criteria = {
        "disclosureClass": _resolve_disclosure_class(disclosure_class),
        "subjectList": list(subjects),
        "mkkMemberOidList": list(member_oids),
        "inactiveMkkMemberOidList": [],
        "bdkMemberOidList": [],
        "fromSrc": False,
        "disclosureIndexList": [],
    }
    return _search(_SEARCH_PATH, criteria, start, end, what=what)


def get_disclosure_list(
    fromdate: date | datetime | str | None = None,
    todate: date | datetime | str | None = None,
    disclosure_class: str | None = None,
    subject: str | Iterable[str] | None = None,
    tickers: str | Iterable[str] | None = None,
) -> list[dict]:
    """List the disclosures published on KAP in a date range, across all members.

    This is KAP's disclosure feed: every company (and other KAP member, such
    as brokerages and unlisted banks) unless ``tickers`` narrows it down.
    Investment funds' disclosures are listed separately, by
    :func:`pykap.get_fund_disclosure_list`. Any
    date range and result size is accepted: KAP refuses queries longer than
    365 days and silently returns only the newest 2000 results, so larger
    queries are made in several requests.

    Args:
        fromdate: Start of the window (inclusive), as a ``date`` or
            ``'YYYY-MM-DD'``. Defaults to ``todate``, i.e. a single day.
        todate: End of the window (inclusive). Defaults to today (in Istanbul).
        disclosure_class: ``"FR"`` (financial reports), ``"ODA"`` (material
            event disclosures), ``"DG"`` (other), ``"DKB"`` (circuit breaker
            notices), or ``None`` for all.
        subject: Subject OID, a list of OIDs, or ``None`` for all subjects;
            ``pykap.get_disclosure_subjects()`` lists them. The names
            ``"financial report"`` and ``"operating review"`` are accepted too.
        tickers: A ticker or list of tickers to limit the list to, or ``None``
            for all of KAP. This includes what others publish about those
            companies (circuit breakers, rating reports, ...);
            ``relatedStocks`` names the companies a disclosure is about.

    Returns:
        A list of disclosure dicts, newest first, with KAP's keys:
        ``disclosureIndex``, ``publishDate`` (``'DD.MM.YYYY HH:MM:SS'``),
        ``kapTitle``, ``stockCodes``, ``disclosureClass``, ``subject``,
        ``summary``, ``attachmentCount`` and more. Pass ``disclosureIndex``
        to :func:`get_disclosure` for the content.

    Raises:
        ValueError: If the dates, class, subject or a ticker are invalid.
        KAPRequestError: If KAP cannot be reached or rejects the query.
    """
    end = _today() if todate is None else _to_date(todate, "todate")
    start, end = _resolve_date_range(fromdate if fromdate is not None else end, end)
    return _query_disclosures(
        start, end,
        disclosure_class=disclosure_class,
        subjects=_resolve_subjects(subject),
        member_oids=_resolve_tickers(tickers),
        what="fetch the KAP disclosure list",
    )


# ---------------------------------------------------------------------------
# Single disclosures and attachments
# ---------------------------------------------------------------------------

def _attachment_detail(disclosure_index: int | str) -> dict:
    response = _http.get(
        _DETAIL_PATH.format(index=disclosure_index),
        what=f"fetch disclosure {disclosure_index}",
    )
    data = response.json()
    if not data:
        raise ValueError(f"KAP has no disclosure {disclosure_index}")
    return data[0]


def _attachment_url(obj_id: str) -> str:
    return _http.BASE_URL + _FILE_PATH.format(obj_id=obj_id)


def _text_blocks(soup: BeautifulSoup) -> tuple[str | None, str | None]:
    """Return the Turkish and English text of a disclosure's text blocks.

    Most disclosure templates keep their prose in XBRL "text block" fields
    (e.g. ``oda_ExplanationTextBlock``), with one value cell per language.
    """
    languages: dict[str, str] = {}  # column number -> "tr" / "en"
    for header in soup.select("td.report-lang-header"):
        number = next((c[len("col-index-"):] for c in header.get("class", []) if c.startswith("col-index-")), None)
        text = header.get_text(" ", strip=True).lower()
        if number:
            languages[number] = "en" if ("ingilizce" in text or text.startswith("english")) else "tr"

    texts: dict[str, list[str]] = {"tr": [], "en": []}
    for name in soup.select(".taxonomy-field-name"):
        if not name.get_text(strip=True).split("|")[0].endswith("TextBlock"):
            continue
        row = name.find_parent("tr")
        cells = row.find_all("td", class_=re.compile(r"^taxonomy-context-value"), recursive=False) if row else []
        for position, cell in enumerate(cells):
            classes = cell.get("class", [])
            number = next((c[len("col-order-class-"):] for c in classes if c.startswith("col-order-class-")), None)
            if "content-en" in classes or "content-tr" in classes:
                language = "en" if "content-en" in classes else "tr"
            else:
                language = languages.get(number) or ("tr" if position == 0 else "en")
            # The value sits in div.text-block-value; some cells also carry the
            # leftover markup of KAP's text editor (its dialogs and shortcuts).
            value = cell.select_one(".text-block-value") or cell
            text = value.get_text("\n", strip=True)
            if text:
                texts[language].append(text)
    return ("\n\n".join(texts["tr"]) or None), ("\n\n".join(texts["en"]) or None)


def get_disclosure(disclosure_index: int | str) -> dict:
    """Fetch one disclosure: its details, text and attachments.

    Args:
        disclosure_index: The disclosure's number, as in its KAP URL
            (``https://www.kap.org.tr/tr/Bildirim/<index>``) or the
            ``disclosureIndex`` of :func:`get_disclosure_list` results.

    Returns:
        A dict with KAP's keys for the disclosure (``disclosureIndex``,
        ``title``, ``companyTitle``, ``stockCode``, ``disclosureClass``,
        ``disclosureType``, ``publishDate`` as ``'DD.MM.YYYY HH:MM:SS'``,
        ``year``, ``period``, ``isLate``, ...) and:

        - ``text``, ``text_en``: the announcement's prose in Turkish and
          English, from the template's text fields, or ``None`` if it has
          none (e.g. financial reports and tabular forms).
        - ``attachments``: a list of ``{"fileName", "fileExtension",
          "objId", "url"}``. :func:`download_attachments` saves them all and
          :func:`download_file` one; a plain download of ``url`` gives the
          file wrapped in KAP's Java serialization.
        - ``html``: the body as KAP renders it, for tabular content.

    Raises:
        ValueError: If KAP has no such disclosure.
        KAPRequestError: If KAP cannot be reached.
    """
    detail = _attachment_detail(disclosure_index)
    info = dict(detail.get("disclosure", {}).get("disclosureBasic") or {})
    # This endpoint writes dates as 'YYYY.MM.DD HH:MM:SS'; the lists use 'DD.MM.YYYY HH:MM:SS'.
    published = info.get("publishDate")
    if isinstance(published, str) and re.match(r"^\d{4}\.\d{2}\.\d{2}", published):
        info["publishDate"] = f"{published[8:10]}.{published[5:7]}.{published[0:4]}{published[10:]}"

    html = "".join(part for part in detail.get("disclosureBody") or [] if isinstance(part, str))
    text, text_en = _text_blocks(BeautifulSoup(html, "html.parser"))
    attachments = [
        {
            "fileName": item.get("fileName"),
            "fileExtension": item.get("fileExtension"),
            "objId": item.get("objId"),
            "url": _attachment_url(item["objId"]),
        }
        for item in detail.get("attachments") or []
        if item.get("objId")
    ]
    return {**info, "text": text, "text_en": text_en, "attachments": attachments, "html": html}


# KAP's file endpoint serves attachments wrapped in Java serialization: the
# bytes of a serialized ``byte[]`` (magic AC ED 00 05, array of class "[B").
_JAVA_BYTE_ARRAY_PREFIX = bytes.fromhex("aced0005757200025b42")
_JAVA_BYTE_ARRAY_HEADER_LEN = 27


def _unwrap_java_byte_array(data: bytes) -> bytes:
    """Return the payload of a Java-serialized ``byte[]``, or ``data`` unchanged.

    Layout: magic+version (4) · TC_ARRAY, TC_CLASSDESC (2) · name "[B" (4) ·
    serialVersionUID (8) · flags (1) · field count (2) · TC_ENDBLOCKDATA,
    TC_NULL (2) · big-endian int32 length (4) · payload.
    """
    if not data.startswith(_JAVA_BYTE_ARRAY_PREFIX) or len(data) < _JAVA_BYTE_ARRAY_HEADER_LEN:
        return data
    if data[21:23] != b"\x78\x70":
        return data
    (length,) = struct.unpack(">i", data[23:_JAVA_BYTE_ARRAY_HEADER_LEN])
    payload = data[_JAVA_BYTE_ARRAY_HEADER_LEN:_JAVA_BYTE_ARRAY_HEADER_LEN + length]
    return payload if len(payload) == length else data


def _download_file(obj_id: str, what: str) -> tuple[bytes, str | None]:
    """Download an attachment; return its bytes and the Content-Type."""
    response = _http.get(_FILE_PATH.format(obj_id=obj_id), what=what, timeout=120)
    return _unwrap_java_byte_array(response.content), response.headers.get("Content-Type")


_FILE_ID_RE = re.compile(r"(?:/api/file/download/)?([0-9A-Za-z]{32})/?$")


def download_file(url_or_id: str, path: str | os.PathLike | None = None) -> bytes | str:
    """Download one file from KAP: an attachment or a fund document.

    KAP serves files wrapped in Java serialization, even when it labels them
    as PDF, so a plain download of the URL gives a damaged file. This removes
    the wrapper.

    Args:
        url_or_id: A file's ``url`` (from :func:`get_disclosure` or
            :meth:`pykap.Fund.get_documents`) or its 32-character ID.
        path: Where to save it. If omitted, the bytes are returned instead.

    Returns:
        The file's bytes, or ``path`` as a string once saved.

    Raises:
        ValueError: If ``url_or_id`` is not a KAP file URL or ID.
        KAPRequestError: If KAP cannot be reached.
    """
    match = _FILE_ID_RE.search(str(url_or_id).strip())
    if not match:
        raise ValueError(f"Not a KAP file URL or ID: {url_or_id!r}")
    content, _ = _download_file(match.group(1), what="download a file")
    if path is None:
        return content
    target = os.fspath(path)
    directory = os.path.dirname(target)
    if directory:
        os.makedirs(directory, exist_ok=True)
    with open(target, "wb") as f:
        f.write(content)
    return target


def _safe_filename(name: str) -> str:
    cleaned = _INVALID_FILENAME_CHARS.sub("_", name).strip(" .")
    return cleaned or "attachment"


def _unique_path(directory: str, filename: str, taken: set) -> str:
    stem, ext = os.path.splitext(filename)
    candidate, n = filename, 1
    while candidate in taken:
        n += 1
        candidate = f"{stem}_{n}{ext}"
    taken.add(candidate)
    return os.path.join(directory, candidate)


def download_attachments(
    disclosure_index: int | str,
    output_dir: str | os.PathLike | None = None,
) -> list[str]:
    """Download every attachment of a disclosure.

    Args:
        disclosure_index: The disclosure's number (see :func:`get_disclosure`).
        output_dir: Folder to save into; created if missing. Defaults to the
            current directory.

    Returns:
        The saved files' paths, in KAP's order. Files keep their names on
        KAP (made safe for the file system); a repeated name gets a suffix.

    Raises:
        ValueError: If KAP has no such disclosure.
        KAPRequestError: If KAP cannot be reached.
    """
    target = os.fspath(output_dir or os.getcwd())
    os.makedirs(target, exist_ok=True)
    detail = _attachment_detail(disclosure_index)
    paths: list[str] = []
    taken: set = set()
    for item in detail.get("attachments") or []:
        obj_id = item.get("objId")
        if not obj_id:
            continue
        content, _ = _download_file(obj_id, what=f"download an attachment of disclosure {disclosure_index}")
        path = _unique_path(target, _safe_filename(item.get("fileName") or obj_id), taken)
        with open(path, "wb") as f:
            f.write(content)
        logger.info("Saved %s", path)
        paths.append(path)
    return paths

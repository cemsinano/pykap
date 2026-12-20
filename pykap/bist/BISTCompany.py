from __future__ import annotations

import logging
import os
import re
import struct
from collections import Counter
from datetime import date, datetime, timedelta
from typing import Iterable, Iterator
from urllib.parse import urljoin

from bs4 import BeautifulSoup

from pykap import _http
from pykap.get_general_info import get_general_info

__all__ = ["BISTCompany"]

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

_OID_RE = re.compile(r"^[0-9A-Fa-f]{32}$")
_INVALID_FILENAME_CHARS = re.compile(r'[\\/:*?"<>|]+')


# ---------------------------------------------------------------------------
# Helpers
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


def _resolve_date_range(fromdate, todate) -> tuple[date, date]:
    end = date.today() if todate is None else _to_date(todate, "todate")
    start = end - timedelta(days=MAX_QUERY_DAYS) if fromdate is None else _to_date(fromdate, "fromdate")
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


def _resolve_subjects(subject: str | Iterable[str] | None) -> list[str]:
    if subject is None:
        return []
    items = [subject] if isinstance(subject, str) else list(subject)
    resolved = []
    for item in items:
        oid = SUBJECT_ALIASES.get(item.strip().lower(), item.strip())
        if not _OID_RE.match(oid):
            raise ValueError(
                f"Invalid subject {item!r}: pass a subject OID (see pykap.get_disclosure_subjects()), "
                f"one of {sorted(SUBJECT_ALIASES)}, or None for all subjects."
            )
        resolved.append(oid)
    return resolved


def _period_key(disclosure: dict) -> tuple[str, str]:
    term = disclosure.get("ruleType") or disclosure.get("ruleTypeTerm") or ""
    return f"{disclosure.get('year')}{term.replace(' ', '')}", term


def _parse_number(text: str) -> float | str:
    """Parse a KAP-formatted number ("1.234,5", "(1.234)") to float."""
    text = text.strip()
    if not text:
        return 0.0
    negative = text.startswith("(") and text.endswith(")")
    cleaned = text.strip("()").replace(".", "").replace(",", ".")
    try:
        number = float(cleaned)
    except ValueError:
        return text
    return -number if negative else number


def _parse_financial_statement(html: str) -> dict | None:
    """Parse the financial tables on a KAP announcement page.

    Returns a flat ``{line item: current-period value}`` dict covering every
    statement on the page, or ``None`` if the page has no financial tables.
    A line item that appears more than once (e.g. in both the balance sheet
    and the cash-flow statement) is keyed ``label``, ``label1``, ``label2`` …
    in page order.
    """
    soup = BeautifulSoup(html, "html.parser")
    rows = [
        row for row in soup.find_all("tr", class_="data-input-row")
        if "presentation-enabled" in row["class"] and any("_role_" in c for c in row["class"])
    ]
    if not rows:
        return None

    results: dict = {}
    occurrences: Counter = Counter()
    for row in rows:
        label_el = row.select_one("div.multi-language-content.content-tr")
        value_cell = row.find("td", class_="taxonomy-context-value")
        if label_el is None or value_cell is None:
            continue
        label = label_el.get_text(strip=True)
        occurrences[label] += 1
        key = label if occurrences[label] == 1 else f"{label}{occurrences[label] - 1}"

        # The cell's title attribute holds the raw number ("85290") while the
        # text is locale-formatted ("85.290"); prefer the former.
        raw = value_cell.find(attrs={"title": True})
        if raw is not None and re.fullmatch(r"-?\d+(\.\d+)?", raw["title"]):
            results[key] = float(raw["title"])
        else:
            results[key] = _parse_number(value_cell.get_text())
    return results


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


def _find_pdf_attachment(html: str) -> str | None:
    """Return the absolute URL of the first PDF attached to an announcement page."""
    soup = BeautifulSoup(html, "html.parser")
    links = soup.select('a[href*="/api/file/download/"]')
    pdfs = [a for a in links if a.get_text(strip=True).lower().endswith(".pdf")]
    chosen = (pdfs or links or [None])[0]
    if chosen is None:
        return None
    return urljoin(_http.BASE_URL, chosen["href"])


# ---------------------------------------------------------------------------
# BISTCompany
# ---------------------------------------------------------------------------

class BISTCompany(object):
    """Represents a BIST-listed company and wraps KAP API calls.

    Looks up company metadata on initialisation and exposes methods for
    retrieving disclosure lists, financial reports, and operating-review PDFs
    for that company.
    """

    VALID_DISCLOSURE_TYPES = {"FAR", "KYUR", "SUR", "KDP", "DEG", "UNV", "SYI"}

    def __init__(self, ticker: str) -> None:
        """Initialize BISTCompany by looking up company metadata for the given ticker."""
        general_info = get_general_info(tick=ticker)
        if general_info is None:
            raise ValueError(f"Ticker '{ticker}' not found in BIST company list.")
        self.ticker = general_info['ticker']
        self.name = general_info['name']
        self.summary_page = general_info['summary_page']
        self.city = general_info['city']
        self.auditor = general_info['auditor']
        self.company_id = general_info['company_id']
        self.financial_reports: dict = {}
        self.operating_reports: dict = {}
        self.output_dir: str | None = None

    def __repr__(self) -> str:
        return f"BISTCompany({self.ticker!r})"

    def get_expected_disclosure_list(self, count: int = 5) -> list:
        """Fetch the list of upcoming expected disclosures for this company.

        Args:
            count: Number of expected disclosures to retrieve.

        Returns:
            A list of dicts, each describing an expected disclosure event.
        """
        response = _http.post(
            "/tr/api/expected-disclosure-inquiry/company",
            json={"mkkMemberOidList": [self.company_id]},
            what=f"fetch expected disclosures for {self.ticker}",
        )
        result = response.json()
        return result[:count] if isinstance(result, list) else result

    def get_historical_disclosure_list(
        self,
        fromdate: date | datetime | str | None = None,
        todate: date | datetime | str | None = None,
        disclosure_type: str | None = "FR",
        subject: str | Iterable[str] | None = FINANCIAL_REPORT_SUBJECT,
    ) -> list:
        """Fetch the historical disclosure list for this company.

        Any date range is accepted: KAP limits a single query to 365 days, so
        longer ranges are fetched in several requests and merged.

        Args:
            fromdate: Start of the window (inclusive), as a ``date`` or
                ``'YYYY-MM-DD'``. Defaults to 365 days before ``todate``.
            todate: End of the window (inclusive). Defaults to today.
            disclosure_type: KAP disclosure class code (e.g. ``"FR"`` for
                financial reports, ``"ODA"``, ``"DG"``), or ``None`` for all.
            subject: Subject OID, a list of OIDs, or ``None`` for all subjects.
                ``pykap.get_disclosure_subjects()`` lists the OIDs. The names
                ``"financial report"`` and ``"operating review"`` are accepted
                as shortcuts for:

                - ``"4028328c594bfdca01594c0af9aa0057"`` — finansal rapor
                - ``"4028328d594c04f201594c5155dd0076"`` — faaliyet raporu

        Returns:
            A list of disclosure dicts, newest first.

        Raises:
            ValueError: If the dates or subject are invalid.
            KAPRequestError: If KAP cannot be reached or rejects the query.
        """
        start, end = _resolve_date_range(fromdate, todate)
        subjects = _resolve_subjects(subject)

        results: list = []
        seen: set = set()
        for window_start, window_end in _date_windows(start, end):
            payload = {
                "fromDate": window_start.isoformat(),
                "toDate": window_end.isoformat(),
                "disclosureClass": disclosure_type or "",
                "subjectList": subjects,
                "mkkMemberOidList": [self.company_id],
                "inactiveMkkMemberOidList": [],
                "bdkMemberOidList": [],
                "fromSrc": False,
                "disclosureIndexList": [],
            }
            response = _http.post(
                "/tr/api/disclosure/members/byCriteria",
                json=payload,
                what=f"fetch historical disclosures for {self.ticker} ({window_start} to {window_end})",
            )
            for item in response.json():
                index = item.get("disclosureIndex")
                if index in seen:
                    continue
                seen.add(index)
                results.append(item)
        return results

    def get_financial_reports(
        self,
        fromdate: date | datetime | str | None = None,
        todate: date | datetime | str | None = None,
    ) -> dict:
        """Fetch and parse the financial reports published in a date range.

        Args:
            fromdate: Start of the window. Defaults to 365 days before ``todate``.
            todate: End of the window. Defaults to today.

        Returns:
            A dict keyed by period string (e.g. ``'2023Yıllık'``), where each
            value is a dict containing ``year``, ``term``, ``disc_ind``, and
            ``results`` (the parsed financial line items). If a period was
            filed more than once (e.g. a correction), the newest filing is used.
        """
        fin_reports: dict = {}
        disclosures = self.get_historical_disclosure_list(
            fromdate=fromdate, todate=todate, subject=FINANCIAL_REPORT_SUBJECT
        )
        for disclosure in disclosures:  # newest first
            period, term = _period_key(disclosure)
            if period in fin_reports:
                continue
            fin_reports[period] = {
                'year': disclosure['year'],
                'term': term,
                'disc_ind': disclosure['disclosureIndex'],
                'results': self._get_announcement(disclosure['disclosureIndex']),
            }
        self.financial_reports = fin_reports
        return fin_reports

    def _get_announcement(self, disclosure_index: int | str, lang: str = 'tr') -> dict | None:
        """Parse financial statement data from a KAP announcement page.

        Returns:
            A dict mapping line item names to their current-period values, or
            ``None`` if the announcement has no financial tables.
        """
        html = _http.get(
            f"/{lang}/Bildirim/{disclosure_index}",
            what=f"fetch announcement {disclosure_index}",
        ).text
        return _parse_financial_statement(html)

    def get_disclosures(self, disclosure_type: str = "FAR") -> list[dict]:
        """Fetch disclosures of a given type for this company from KAP.

        Args:
            disclosure_type: Type code. Known values:
                - 'FAR'  — Faaliyet Raporu (Activity Reports)
                - 'KYUR' — Corporate Governance Compliance Report
                - 'SUR'  — Sustainability Compliance Report
                - 'KDP'  — Dividend Policy
                - 'DEG'  — Valuation Report

        Returns:
            List of disclosure dicts, each containing keys from disclosureBasic:
            title, stockCode, publishDate, disclosureIndex, year, period, summary.

        Raises:
            KAPRequestError: If the KAP API cannot be reached.
            ValueError: If an invalid disclosure_type is provided.
        """
        if disclosure_type not in self.VALID_DISCLOSURE_TYPES:
            raise ValueError(
                f"Invalid disclosure_type '{disclosure_type}'. "
                f"Must be one of: {sorted(self.VALID_DISCLOSURE_TYPES)}"
            )
        response = _http.get(
            f"/tr/api/company-detail/disclosures/{disclosure_type}/{self.company_id}",
            what=f"fetch {disclosure_type} disclosures for {self.ticker}",
        )
        return [item["disclosureBasic"] for item in response.json()]

    def save_operating_review(
        self,
        output_dir: str | os.PathLike | None = None,
        fromdate: date | datetime | str | None = None,
        todate: date | datetime | str | None = None,
    ) -> dict:
        """Download the operating review (faaliyet raporu) PDFs published in a date range.

        Args:
            output_dir: Folder to save into; created if missing. Defaults to
                ``self.output_dir`` if set, else the current directory.
            fromdate: Start of the window. Defaults to 365 days before ``todate``.
            todate: End of the window. Defaults to today.

        Returns:
            A dict keyed by period (e.g. ``'2026Yıllık'``) with ``year``,
            ``term``, ``disc_ind`` and ``filename`` (the saved path, or
            ``None`` if that announcement had no PDF).
        """
        target = os.fspath(output_dir or self.output_dir or os.getcwd())
        os.makedirs(target, exist_ok=True)

        oper_reports: dict = {}
        disclosures = self.get_historical_disclosure_list(
            fromdate=fromdate, todate=todate, subject=OPERATING_REVIEW_SUBJECT
        )
        for disclosure in disclosures:  # newest first
            period, term = _period_key(disclosure)
            if period in oper_reports:
                continue
            oper_reports[period] = {
                'year': disclosure['year'],
                'term': term,
                'disc_ind': disclosure['disclosureIndex'],
                'filename': self._save_operating_report_file(disclosure['disclosureIndex'], period, target),
            }
        self.operating_reports = oper_reports
        return oper_reports

    def _save_operating_report_file(
        self, disclosure_index: int | str, period: str, output_dir: str, lang: str = 'tr'
    ) -> str | None:
        """Download one announcement's PDF attachment into ``output_dir``.

        Returns:
            The saved file's path, or ``None`` if the announcement has no PDF.
        """
        html = _http.get(
            f"/{lang}/Bildirim/{disclosure_index}",
            what=f"fetch announcement {disclosure_index}",
        ).text
        url = _find_pdf_attachment(html)
        if url is None:
            logger.warning("No PDF attachment found for announcement %s", disclosure_index)
            return None

        response = _http.get(url, what=f"download attachment of announcement {disclosure_index}", timeout=120)
        content = _unwrap_java_byte_array(response.content)
        if b"%PDF" not in content[:1024]:
            logger.warning(
                "Attachment of announcement %s is not a PDF (Content-Type: %s); skipped",
                disclosure_index, response.headers.get("Content-Type"),
            )
            return None

        name = self.name.replace(' ', '').replace('.', '') + "_" + period
        path = os.path.join(output_dir, _INVALID_FILENAME_CHARS.sub("_", name) + ".pdf")
        with open(path, 'wb') as f:
            f.write(content)
        logger.info("Saved %s", path)
        return path

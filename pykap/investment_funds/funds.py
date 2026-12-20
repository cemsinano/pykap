"""Investment funds on KAP: fund lists, details, documents and disclosures."""
from __future__ import annotations

import logging
import re
from datetime import date, datetime
from typing import Any, Iterable

from bs4 import BeautifulSoup

from .. import _http, _nextjs
from ..disclosures import (
    _attachment_url,
    _resolve_date_range,
    _resolve_disclosure_class,
    _resolve_subjects,
    _search,
    _to_date,
    _today,
)
from ..exceptions import KAPRequestError

__all__ = ["Fund", "FUND_TYPES", "FUND_SUBJECT_ALIASES", "get_fund_list", "get_fund_disclosure_list"]

logger = logging.getLogger(__name__)

#: KAP's fund types, with the English names KAP gives them.
FUND_TYPES = {
    "YF": "Mutual Funds",
    "EYF": "Pension Funds",
    "OKS": "Auto-Enrolment System Pension Funds",
    "BYF": "ETFs",
    "YYF": "Foreign Funds",
    "GMF": "Real Estate Investment Funds",
    "GSF": "Venture Capital Investment Funds",
    "VFF": "Asset Finance Funds",
    "KFF": "Housing Finance Funds",
    "PFF": "Project Finance Funds",
}

#: Friendly names accepted wherever a fund disclosure subject OID is expected.
FUND_SUBJECT_ALIASES = {
    "portfolio report": "8aca490d502e34b801502e380044002b",  # Portföy Dağılım Raporu (monthly)
}

#: Fund document types on a fund's KAP page, in English.
DOCUMENT_TYPES = {
    "IZAHNAME": "prospectus",
    "ICTUZUK": "bylaws",
    "SEMSIYE_ICTUZUK": "umbrella fund bylaws",
    "BILGI_FORMU": "investor information form",
    "TANITIM_FORMU": "introductory form",
    "IHRAC_BELGESI": "issue document",
}

# When looking a fund up by code, try the types with the most funds first.
_LOOKUP_ORDER = ("YF", "EYF", "GSF", "GMF", "OKS", "BYF", "YYF", "VFF", "KFF", "PFF")

_FUND_SEARCH_PATH = "/tr/api/disclosure/funds/byCriteria"
_SUBJECTS_HINT = "pykap.get_disclosure_subjects(..., funds=True)"

# Fund lists by (type, active). Filled on first use; get_fund_list() refreshes.
_fund_cache: dict[tuple[str, bool], list[dict]] = {}


# ---------------------------------------------------------------------------
# Fund lists
# ---------------------------------------------------------------------------

def _resolve_fund_type(fund_type: str) -> str:
    code = str(fund_type).strip().upper()
    if code not in FUND_TYPES:
        raise ValueError(f"Invalid fund_type {fund_type!r}: use one of {sorted(FUND_TYPES)} or None for all.")
    return code


def _fund_entry(item: dict, fund_type: str, active: bool) -> dict:
    fund_id = item.get("fundOid")
    return {
        "code": item.get("fundCode"),
        "name": item.get("fundName"),
        "fund_type": item.get("fundType") or fund_type,
        "founder": item.get("title"),
        "founder_id": item.get("mkkMemberOid"),
        "fund_id": fund_id,
        "active": active,
        "summary_page": f"{_http.BASE_URL}/tr/fon-bilgileri/ozet/{fund_id}",
    }


def _fund_records(fund_type: str, active: bool, refresh: bool = False) -> list[dict]:
    key = (fund_type, active)
    if refresh or key not in _fund_cache:
        state = "Y" if active else "T"  # KAP: Y = active, T = liquidated (tasfiye)
        what = f"fetch the list of {'active' if active else 'liquidated'} {fund_type} funds"
        data = _http.get(f"/tr/api/fund/criteria/{fund_type}/{state}", what=what).json() or []
        _fund_cache[key] = [_fund_entry(item, fund_type, active) for item in data if item.get("fundOid")]
    return _fund_cache[key]


def get_fund_list(fund_type: str | None = None, include_liquidated: bool = False) -> list[dict]:
    """List the investment funds on KAP.

    Args:
        fund_type: One of :data:`FUND_TYPES` (e.g. ``"YF"`` for mutual funds,
            ``"EYF"`` for pension funds, ``"BYF"`` for ETFs), or ``None``
            for all types.
        include_liquidated: Also list liquidated funds.

    Returns:
        A list of dicts with keys ``code``, ``name``, ``fund_type``,
        ``founder``, ``founder_id``, ``fund_id``, ``active`` and
        ``summary_page``.

    Raises:
        ValueError: If ``fund_type`` is invalid.
        KAPRequestError: If KAP cannot be reached.
    """
    types = [_resolve_fund_type(fund_type)] if fund_type is not None else list(FUND_TYPES)
    funds: list[dict] = []
    for code in types:
        funds += [dict(f) for f in _fund_records(code, True, refresh=True)]
        if include_liquidated:
            funds += [dict(f) for f in _fund_records(code, False, refresh=True)]
    return funds


def _find_fund(code: str) -> dict:
    wanted = str(code).strip().upper()
    for active in (True, False):
        for fund_type in _LOOKUP_ORDER:
            for fund in _fund_records(fund_type, active):
                if (fund["code"] or "").upper() == wanted:
                    return fund
    raise ValueError(f"Fund {code!r} not found on KAP; pykap.get_fund_list() lists the funds.")


# ---------------------------------------------------------------------------
# Disclosures
# ---------------------------------------------------------------------------

def _publish_time(disclosure: dict) -> datetime:
    try:
        return datetime.strptime(disclosure["publishDate"], "%d.%m.%Y %H:%M:%S")
    except (KeyError, TypeError, ValueError):
        return datetime.min


def _fund_criteria(fund_types: list[str], active: list[str], liquidated: list[str],
                   disclosure_class: str, subjects: list[str]) -> dict:
    return {
        "fundTypeList": fund_types,
        "mkkMemberOidList": [],
        "fundOidList": active,
        "passiveFundOidList": liquidated,
        "disclosureClass": disclosure_class,
        "isLate": "",
        "subjectList": subjects,
        "discIndex": [],
        "fromSrc": False,
        "srcCategory": "",
    }


def _query_fund_disclosures(
    start: date,
    end: date,
    *,
    fund_type: str | None = None,
    funds: Iterable[dict] = (),
    disclosure_class: str | None = None,
    subjects: list[str] = (),
    what: str = "fetch fund disclosures",
) -> list[dict]:
    disclosure_class = _resolve_disclosure_class(disclosure_class)
    subjects = list(subjects)
    funds = list(funds)
    if not funds:
        criteria = _fund_criteria([fund_type] if fund_type else [], [], [], disclosure_class, subjects)
        return _search(_FUND_SEARCH_PATH, criteria, start, end, what=what)

    # KAP filters by fund only together with the fund's type, uses only the
    # first type it is given, and finds liquidated funds only in their own
    # list. So: one query per type, active and liquidated funds apart.
    groups: dict[str, tuple[list[str], list[str]]] = {}
    for fund in funds:
        active, liquidated = groups.setdefault(fund["fund_type"], ([], []))
        (active if fund["active"] else liquidated).append(fund["fund_id"])
    results: list[dict] = []
    for group_type, (active, liquidated) in groups.items():
        criteria = _fund_criteria([group_type], active, liquidated, disclosure_class, subjects)
        results += _search(_FUND_SEARCH_PATH, criteria, start, end, what=what)
    if len(groups) > 1:
        unique = {d.get("disclosureIndex"): d for d in results}
        results = sorted(unique.values(), key=lambda d: (_publish_time(d), d.get("disclosureIndex") or 0),
                         reverse=True)
    return results


def get_fund_disclosure_list(
    fromdate: date | datetime | str | None = None,
    todate: date | datetime | str | None = None,
    fund_type: str | None = None,
    funds: str | Iterable[str] | None = None,
    disclosure_class: str | None = None,
    subject: str | Iterable[str] | None = None,
) -> list[dict]:
    """List investment funds' disclosures on KAP in a date range.

    Any date range and result size is accepted: KAP refuses queries longer
    than 365 days and silently returns only the newest 2000 results, so
    larger queries are made in several requests.

    Args:
        fromdate: Start of the window (inclusive), as a ``date`` or
            ``'YYYY-MM-DD'``. Defaults to ``todate``, i.e. a single day.
        todate: End of the window (inclusive). Defaults to today (in Istanbul).
        fund_type: Limit to one of :data:`FUND_TYPES`, or ``None`` for all.
        funds: A fund code or list of codes (active or liquidated), or
            ``None`` for all funds.
        disclosure_class: ``"FR"`` (financial reports), ``"ODA"`` (material
            events, mostly ETFs), ``"DG"`` (other, most fund disclosures),
            ``"DKB"`` (regulatory), or ``None`` for all.
        subject: Subject OID, a list of OIDs, or ``None`` for all subjects;
            ``pykap.get_disclosure_subjects(..., funds=True)`` lists them.
            ``"portfolio report"`` selects the monthly portfolio reports.

    Returns:
        A list of disclosure dicts, newest first, with KAP's keys:
        ``disclosureIndex``, ``publishDate`` (``'DD.MM.YYYY HH:MM:SS'``),
        ``fundCode``, ``kapTitle`` (the fund's name), ``disclosureClass``,
        ``subject``, ``summary``, ``attachmentCount`` and more. Pass
        ``disclosureIndex`` to :func:`pykap.get_disclosure` for the content.

    Raises:
        ValueError: If the dates, fund type, a fund code, class or subject
            are invalid, or ``funds`` are not of ``fund_type``.
        KAPRequestError: If KAP cannot be reached or rejects the query.
    """
    end = _today() if todate is None else _to_date(todate, "todate")
    start, end = _resolve_date_range(fromdate if fromdate is not None else end, end)
    fund_type = _resolve_fund_type(fund_type) if fund_type is not None else None
    subjects = _resolve_subjects(subject, FUND_SUBJECT_ALIASES, _SUBJECTS_HINT)
    _resolve_disclosure_class(disclosure_class)
    entries = []
    if funds is not None:
        for code in [funds] if isinstance(funds, str) else list(funds):
            entry = _find_fund(code)
            if fund_type and entry["fund_type"] != fund_type:
                raise ValueError(f"Fund {entry['code']} is of type {entry['fund_type']}, not {fund_type}.")
            entries.append(entry)
    return _query_fund_disclosures(
        start, end,
        fund_type=fund_type,
        funds=entries,
        disclosure_class=disclosure_class,
        subjects=subjects,
        what="fetch fund disclosures",
    )


# ---------------------------------------------------------------------------
# Fund details
# ---------------------------------------------------------------------------

_KAP_DATE_RE = re.compile(r"^(\d{4})(\d{2})(\d{2})000000$")
_HTML_RE = re.compile(r"^<[A-Za-z!]")


def _clean(value: Any) -> Any:
    """Tidy a value of KAP's fund form: dates, HTML, choices, whitespace."""
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return None
        match = _KAP_DATE_RE.match(text)
        if match:
            try:
                return date(int(match[1]), int(match[2]), int(match[3]))
            except ValueError:
                return text
        if _HTML_RE.match(text):
            return BeautifulSoup(text, "html.parser").get_text("\n", strip=True) or None
        return text
    if isinstance(value, list):
        return [_clean(v) for v in value]
    if isinstance(value, dict):
        if set(value) == {"key", "text"}:  # a choice from a list: keep its label
            return _clean(value["text"])
        return {k: _clean(v) for k, v in value.items()}
    return value


def _page_data(path: str, what: str) -> str:
    return _nextjs.flight_data(_http.get(path, what=what).text)


class Fund(object):
    """An investment fund on KAP, looked up by its code (e.g. ``"AU1"``).

    Attributes:
        code, name, fund_type, founder, founder_id, fund_id, active,
        summary_page: as in :func:`get_fund_list`.
    """

    def __init__(self, code: str) -> None:
        entry = _find_fund(code)
        self._entry = dict(entry)
        self.code: str = entry["code"]
        self.name: str = entry["name"]
        self.fund_type: str = entry["fund_type"]
        self.founder: str | None = entry["founder"]
        self.founder_id: str | None = entry["founder_id"]
        self.fund_id: str = entry["fund_id"]
        self.active: bool = entry["active"]
        self.summary_page: str = entry["summary_page"]

    def __repr__(self) -> str:
        return f"Fund({self.code!r})"

    def get_disclosure_list(
        self,
        fromdate: date | datetime | str | None = None,
        todate: date | datetime | str | None = None,
        disclosure_class: str | None = None,
        subject: str | Iterable[str] | None = None,
    ) -> list[dict]:
        """List this fund's disclosures.

        Args:
            fromdate: Start of the window (inclusive), as a ``date`` or
                ``'YYYY-MM-DD'``. Defaults to 365 days before ``todate``.
            todate: End of the window (inclusive). Defaults to today (in Istanbul).
            disclosure_class, subject: as in :func:`get_fund_disclosure_list`.

        Returns:
            A list of disclosure dicts, newest first.
        """
        start, end = _resolve_date_range(fromdate, todate)
        return _query_fund_disclosures(
            start, end,
            funds=[self._entry],
            disclosure_class=disclosure_class,
            subjects=_resolve_subjects(subject, FUND_SUBJECT_ALIASES, _SUBJECTS_HINT),
            what=f"fetch disclosures of fund {self.code}",
        )

    def get_info(self, lang: str = "en") -> dict:
        """Fetch the fund's details from its KAP page.

        The fields depend on the fund type: ISIN code, founder, portfolio
        manager, custodian, auditor, benchmark, risk indicator, fees, trading
        hours, fund managers, umbrella fund, public offering date and more.

        Args:
            lang: ``"en"`` for English field names, ``"tr"`` for Turkish. The
                values are as KAP has them, mostly in Turkish.

        Returns:
            A dict of field name to value. Dates become ``datetime.date``,
            HTML becomes text, empty fields ``None``. Tables (such as fund
            managers or fees) are lists of dicts with KAP's field names.

        Raises:
            KAPRequestError: If KAP cannot be reached or its page has no
                fund details.
        """
        lang = "tr" if str(lang).lower() == "tr" else "en"
        data = _page_data(f"/{lang}/fon-bilgileri/genel/{self.fund_id}", f"fetch details of fund {self.code}")
        items = _nextjs.find_json(data, "fundDetail")
        if not isinstance(items, list):
            raise KAPRequestError(
                f"KAP's page for fund {self.code} has no fund details; KAP may have changed the page."
            )
        info: dict[str, Any] = {}
        for item in items:
            if not isinstance(item, dict):
                continue
            name = (item.get("itemName") or item.get("itemKey") or "").strip()
            value = _clean(item.get("value"))
            if name and (name not in info or info[name] is None):
                info[name] = value
        return info

    def get_documents(self) -> list[dict]:
        """List the fund's documents: prospectus, bylaws, information forms.

        Returns:
            A list of dicts with ``document`` (one of :data:`DOCUMENT_TYPES`'
            values, e.g. ``"prospectus"``), ``fileName``, ``fileExtension``,
            ``disclosureIndex`` (the disclosure that published it) and
            ``url``. Save one with :func:`pykap.download_file`.

        Raises:
            KAPRequestError: If KAP cannot be reached or its page has no
                document list.
        """
        data = _page_data(f"/tr/fon-bilgileri/ozet/{self.fund_id}", f"fetch documents of fund {self.code}")
        groups = _nextjs.find_json(data, "fundDocuments")
        if not isinstance(groups, dict):
            raise KAPRequestError(
                f"KAP's page for fund {self.code} has no document list; KAP may have changed the page."
            )
        documents = []
        for kind, files in groups.items():
            for item in files or []:
                if not isinstance(item, dict) or not item.get("fileOid"):
                    continue
                documents.append({
                    "document": DOCUMENT_TYPES.get(kind, kind.lower()),
                    "fileName": item.get("fileName"),
                    "fileExtension": item.get("extension"),
                    "disclosureIndex": item.get("disclosureIndex"),
                    "url": _attachment_url(item["fileOid"]),
                })
        return documents

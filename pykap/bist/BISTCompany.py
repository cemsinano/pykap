from __future__ import annotations

import logging
import os
from datetime import date, datetime
from typing import Iterable

import pandas as pd

from pykap import _http
from pykap.disclosures import (  # noqa: F401  (re-exported for compatibility)
    FINANCIAL_REPORT_SUBJECT,
    MAX_QUERY_DAYS,
    OPERATING_REVIEW_SUBJECT,
    SUBJECT_ALIASES,
    _attachment_detail,
    _date_windows,
    _download_file,
    _query_disclosures,
    _resolve_date_range,
    _resolve_subjects,
    _safe_filename,
    _to_date,
    _unwrap_java_byte_array,
)
from pykap.get_general_info import get_general_info

from ._statements import (  # noqa: F401  (_parse_number is re-exported for compatibility)
    STATEMENT_TYPES,
    _parse_financial_statement,
    _parse_financial_tables,
    _parse_flat_report,
    _parse_number,
    _statements_frame,
)

__all__ = ["BISTCompany"]

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _resolve_statements(statement: str | Iterable[str] | None) -> set[str]:
    if statement is None:
        return set()
    items = {statement} if isinstance(statement, str) else set(statement)
    unknown = sorted(items - set(STATEMENT_TYPES))
    if unknown:
        raise ValueError(f"Unknown statement {unknown}: use one of {list(STATEMENT_TYPES)}, or None for all.")
    return items


def _period_key(disclosure: dict) -> tuple[str, str]:
    term = disclosure.get("ruleType") or disclosure.get("ruleTypeTerm") or ""
    return f"{disclosure.get('year')}{term.replace(' ', '')}", term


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

        Any date range is accepted: KAP limits a single query to 365 days and
        2000 results, so larger queries are made in several requests and merged.

        Args:
            fromdate: Start of the window (inclusive), as a ``date`` or
                ``'YYYY-MM-DD'``. Defaults to 365 days before ``todate``.
            todate: End of the window (inclusive). Defaults to today (in Istanbul).
            disclosure_type: KAP disclosure class code: ``"FR"`` (financial
                reports), ``"ODA"`` (material events), ``"DG"`` (other),
                ``"DKB"`` (circuit breaker notices), or ``None`` for all.
            subject: Subject OID, a list of OIDs, or ``None`` for all subjects.
                ``pykap.get_disclosure_subjects()`` lists the OIDs. The names
                ``"financial report"`` and ``"operating review"`` are accepted
                as shortcuts for:

                - ``"4028328c594bfdca01594c0af9aa0057"`` — finansal rapor
                - ``"4028328d594c04f201594c5155dd0076"`` — faaliyet raporu

        Returns:
            A list of disclosure dicts, newest first.

        Raises:
            ValueError: If the dates, disclosure type or subject are invalid.
            KAPRequestError: If KAP cannot be reached or rejects the query.
        """
        start, end = _resolve_date_range(fromdate, todate)
        return _query_disclosures(
            start, end,
            disclosure_class=disclosure_type,
            subjects=_resolve_subjects(subject),
            member_oids=[self.company_id],
            what=f"fetch historical disclosures for {self.ticker}",
        )

    def get_financial_reports(
        self,
        fromdate: date | datetime | str | None = None,
        todate: date | datetime | str | None = None,
        consolidated: bool | None = None,
    ) -> dict:
        """Fetch and parse the financial reports published in a date range.

        Args:
            fromdate: Start of the window. Defaults to 365 days before ``todate``.
            todate: End of the window. Defaults to today.
            consolidated: Some companies (all banks, and others such as
                EKGYO) file both a consolidated and an unconsolidated report
                for each period. ``None`` uses the consolidated one where both
                exist; ``True`` keeps only consolidated reports and ``False``
                only unconsolidated ones.

        Returns:
            A dict keyed by period string (e.g. ``'2023Yıllık'``), where each
            value is a dict containing ``year``, ``term``, ``disc_ind``,
            ``consolidation`` (``'consolidated'`` or ``'unconsolidated'``)
            and ``results`` (the current-period value of each line item; for
            banks' TC / FC / Total columns, the Total). If a period was filed
            more than once (e.g. a correction), the newest filing is used.

        See :meth:`get_financial_statements` for the same data as a table,
        with prior periods, English labels and the presentation unit.
        """
        fin_reports: dict = {}
        disclosures = self.get_historical_disclosure_list(
            fromdate=fromdate, todate=todate, subject=FINANCIAL_REPORT_SUBJECT
        )
        for disclosure in disclosures:  # newest first
            period, term = _period_key(disclosure)
            kept = fin_reports.get(period)
            if kept is not None and (consolidated is not None or kept['consolidation'] == 'consolidated'):
                continue  # already have the newest filing of the preferred kind
            index = disclosure['disclosureIndex']
            results, consolidation = _parse_flat_report(self._get_announcement_html(index))
            if consolidated is not None and (consolidation == 'consolidated') != consolidated:
                continue
            if kept is not None and consolidation != 'consolidated':
                continue  # an older filing that is no better than the one kept
            fin_reports[period] = {
                'year': disclosure['year'],
                'term': term,
                'disc_ind': index,
                'consolidation': consolidation,
                'results': results,
            }
        self.financial_reports = fin_reports
        return fin_reports

    def get_financial_statements(
        self,
        fromdate: date | datetime | str | None = None,
        todate: date | datetime | str | None = None,
        statement: str | Iterable[str] | None = None,
        consolidated: bool | None = None,
    ) -> pd.DataFrame:
        """Fetch the financial statements published in a date range as a tidy table.

        Each row of the result is one reported value: a line item of one
        statement, in one period column, of one report. Filter and pivot it
        with pandas, e.g. the balance sheets side by side::

            df = company.get_financial_statements(fromdate="2024-01-01", statement="balance_sheet")
            df[df.column == "current"].pivot_table(
                index=["concept", "label_en"], columns="period_end", values="value", sort=False)

        Args:
            fromdate: Start of the window (by publication date). Defaults to
                365 days before ``todate``.
            todate: End of the window. Defaults to today.
            statement: Keep only these statements: one name or a list of
                ``"balance_sheet"``, ``"income_statement"``,
                ``"comprehensive_income"``, ``"cash_flow"``, ``"equity"``
                (statement of changes in equity), ``"off_balance_sheet"``
                (banks) or ``"other"``. ``None`` keeps all.
            consolidated: ``True`` for consolidated reports only, ``False``
                for unconsolidated only, ``None`` for both. Most companies
                file one or the other; banks and some others file both.

        Returns:
            A DataFrame with the columns:

            - ``year``, ``term``: the report's fiscal year and period
              (e.g. ``2026``, ``"9 Aylık"``).
            - ``disclosure_index``, ``publish_date``: the KAP announcement.
            - ``consolidation``: ``"consolidated"`` or ``"unconsolidated"``.
            - ``statement``: one of the names above.
            - ``line``: the row number within the statement in that report,
              i.e. KAP's display order. It can shift when KAP updates its
              templates, so compare reports by ``concept`` instead.
            - ``concept``: the XBRL concept (e.g.
              ``"ifrs-full_CashAndCashEquivalents"``), stable across reports
              and shared by companies using the same template. A statement
              may show a concept twice (e.g. a repeated subtotal); ``line``
              tells the two apart.
            - ``label``, ``label_en``: the line item in Turkish and English.
            - ``level``: indentation depth as shown on KAP.
            - ``footnote``: the note reference, if any.
            - ``column``: the period column, e.g. ``"current"``, ``"prior"``,
              ``"current_3m"``, ``"prior_3m"``.
            - ``breakdown``: a further split of the value, or ``None``. In
              bank balance sheets, ``"TC"``, ``"FC"`` or ``"Total"``
              (Turkish currency, foreign currency, total). In the statement
              of changes in equity, the equity component (e.g.
              ``"Issued Capital"``, ``"Retained Earnings"``, or the total,
              ``"Equity"``); a name used under two groups is prefixed with
              its group, as in ``"<group> / <component>"``.
            - ``period_start``, ``period_end``: the period the value covers;
              ``period_start`` is ``NaT`` for balances (point-in-time values),
              including opening and closing balances (cash in the cash
              flow statement, equity in the statement of changes in equity),
              which are dated the day before the period starts and at its
              end.
            - ``value``: the number as presented.
            - ``currency``, ``scale``: the presentation unit; multiply
              ``value`` by ``scale`` for full currency units (KAP shows
              some companies in TL and others in thousands or millions).

            If a period was filed more than once (e.g. a correction), only
            the newest filing is used.

        Raises:
            ValueError: If the dates or statement names are invalid.
            KAPRequestError: If KAP cannot be reached.
        """
        wanted = _resolve_statements(statement)
        disclosures = self.get_historical_disclosure_list(
            fromdate=fromdate, todate=todate, subject=FINANCIAL_REPORT_SUBJECT
        )

        records: list[dict] = []
        seen: set = set()
        for disclosure in disclosures:  # newest first
            index = disclosure["disclosureIndex"]
            items = _parse_financial_tables(self._get_announcement_html(index))
            if not items:
                logger.info("Announcement %s has no financial tables; skipped", index)
                continue
            _, term = _period_key(disclosure)
            consolidation = items[0]["consolidation"]
            key = (disclosure.get("year"), term, consolidation)
            if key in seen:  # superseded by a newer filing for the same period
                continue
            seen.add(key)
            if consolidated is not None and (consolidation == "consolidated") != consolidated:
                continue
            report = {
                "year": disclosure.get("year"),
                "term": term,
                "disclosure_index": index,
                "publish_date": disclosure.get("publishDate"),
            }
            records.extend(
                {**report, **item} for item in items if not wanted or item["statement"] in wanted
            )
        return _statements_frame(records)

    def _get_announcement_html(self, disclosure_index: int | str, lang: str = 'tr') -> str:
        return _http.get(
            f"/{lang}/Bildirim/{disclosure_index}",
            what=f"fetch announcement {disclosure_index}",
        ).text

    def _get_announcement(self, disclosure_index: int | str, lang: str = 'tr') -> dict | None:
        """Parse financial statement data from a KAP announcement page.

        Returns:
            A dict mapping line item names to their current-period values, or
            ``None`` if the announcement has no financial tables.
        """
        return _parse_financial_statement(self._get_announcement_html(disclosure_index, lang))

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
        attachments = _attachment_detail(disclosure_index).get("attachments") or []
        pdfs = [
            a for a in attachments
            if a.get("objId") and ((a.get("fileExtension") or "").lower() == "pdf"
                                   or (a.get("fileName") or "").lower().endswith(".pdf"))
        ]
        if not pdfs:
            logger.warning("No PDF attachment found for announcement %s", disclosure_index)
            return None

        content, content_type = _download_file(
            pdfs[0]["objId"], what=f"download attachment of announcement {disclosure_index}"
        )
        if b"%PDF" not in content[:1024]:
            logger.warning(
                "Attachment of announcement %s is not a PDF (Content-Type: %s); skipped",
                disclosure_index, content_type,
            )
            return None

        name = self.name.replace(' ', '').replace('.', '') + "_" + period
        path = os.path.join(output_dir, _safe_filename(name) + ".pdf")
        with open(path, 'wb') as f:
            f.write(content)
        logger.info("Saved %s", path)
        return path

"""Parsing of the financial statement tables on KAP announcement pages.

A financial report page (``/tr/Bildirim/<index>``) renders each statement as
``<table class="financial-table tbl_<taxonomy>_role_<number>">``, preceded by
a small ``financial-header-table`` giving the presentation unit and whether
the statement is consolidated. Every label is rendered in Turkish and English
(one of the two hidden), so a single page serves both languages.
"""
from __future__ import annotations

import logging
import re
from collections import Counter
from datetime import date, datetime, timedelta
from typing import Iterable, Iterator

import pandas as pd
from bs4 import BeautifulSoup, Tag

logger = logging.getLogger(__name__)

#: Values of the ``statement`` column of ``BISTCompany.get_financial_statements()``.
STATEMENT_TYPES = (
    "balance_sheet",
    "off_balance_sheet",
    "income_statement",
    "comprehensive_income",
    "cash_flow",
    "equity",
    "other",
)

#: Columns of the DataFrame returned by ``BISTCompany.get_financial_statements()``.
STATEMENT_COLUMNS = [
    "year", "term", "disclosure_index", "publish_date", "consolidation",
    "statement", "line", "concept", "label", "label_en", "level", "footnote",
    "column", "breakdown", "period_start", "period_end", "value", "currency", "scale",
]

# KAP follows the IFRS taxonomy's role numbering: 2xxxxx financial position,
# 3xxxxx profit or loss, 4xxxxx other comprehensive income, 5xxxxx cash flows,
# 6xxxxx changes in equity. The general (210015, 310003, 520003), bank
# (210011, 310017, 420005, 510007) and insurance (210004, 310010, 510004)
# templates all follow it.
_ROLE_PREFIXES = {
    "2": "balance_sheet",
    "3": "income_statement",
    "4": "comprehensive_income",
    "5": "cash_flow",
    "6": "equity",
}

_CONSOLIDATION = {"konsolide": "consolidated", "konsolide olmayan": "unconsolidated"}

_TABLE_ROLE_RE = re.compile(r"^tbl_\w+_role_(\d+)$")
_ROW_NUMBER_RE = re.compile(r"_role_\d+-row-(\d+)$")
_DATE_RE = re.compile(r"\d{2}\.\d{2}\.\d{4}")
_RAW_NUMBER_RE = re.compile(r"-?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?")
_UNIT_RE = re.compile(r"^(?:(\d{1,3}(?:\.\d{3})*)\s+)?(\S+)$")
# Statement of changes in equity: header and value cells name their column.
_COMPONENT_INDEX_RE = re.compile(r"^col-index-(\d+)$")
_GROUP_TOTAL_INDEX_RE = re.compile(r"^col-abstract-index-(\d+)$")
_GROUP_START_RE = re.compile(r"^span-index-(\d+)$")
_VALUE_ORDER_RE = re.compile(r"^col-order-class-(\d+)$")
_MEMBER_SUFFIX_RE = re.compile(r"\s*\[member\]\s*$")


# ---------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------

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


def _cell_value(cell: Tag) -> float | None:
    """Return the number in a value cell, or ``None`` if it is empty or not numeric."""
    # The title attribute holds the raw number ("85290", "-0") while the text
    # is locale-formatted ("85.290"); prefer the former.
    raw = cell.find(attrs={"title": True})
    if raw is not None and _RAW_NUMBER_RE.fullmatch(raw["title"].strip()):
        return float(raw["title"]) + 0.0  # + 0.0 turns KAP's "-0" into 0.0
    text = cell.get_text(strip=True)
    if not text:
        return None
    value = _parse_number(text)
    return value + 0.0 if isinstance(value, float) else None


def _texts(element: Tag) -> tuple[str, str | None]:
    """Return an element's Turkish and English text (KAP renders both)."""
    tr = element.select_one(".content-tr")
    en = element.select_one(".content-en")
    tr_text = (tr or element).get_text(" ", strip=True)
    en_text = en.get_text(" ", strip=True) if en is not None else ""
    return tr_text, en_text or None


def _kap_date(text: str) -> date:
    return datetime.strptime(text, "%d.%m.%Y").date()


def _column_key(name: str) -> str:
    """'Current Period' -> 'current', 'Previous Period 3 Months' -> 'prior_3m'."""
    key = name.lower().replace("previous", "prior").replace("period", "")
    key = re.sub(r"(\d+)\s*months?", r"\1m", key)
    return "_".join(key.split()) or name


# ---------------------------------------------------------------------------
# Table structure
# ---------------------------------------------------------------------------

def _context(cell: Tag) -> dict:
    """Parse a period header such as 'Current Period 01.01.2026 - 30.09.2026'."""
    tr_text, en_text = _texts(cell)
    text = en_text or tr_text
    dates = _DATE_RE.findall(text)
    name = _DATE_RE.split(text, 1)[0].strip(" -") if dates else text
    start, end = None, None
    if len(dates) >= 2:
        start, end = _kap_date(dates[0]), _kap_date(dates[1])
    elif dates:
        end = _kap_date(dates[0])
    return {"column": _column_key(name), "period_start": start, "period_end": end}


def _columns(rows: list[Tag]) -> list[dict]:
    """Describe a table's value columns, left to right.

    Most statements have one header row of periods. Bank balance sheets add a
    second row splitting each period into TC / FC / Total (Turkish currency,
    foreign currency, total); those labels go to the ``breakdown`` key.
    Tables without period headers (the statement of changes in equity, a
    matrix of equity components) give an empty list.
    """
    header_rows = [r for r in rows if r.find("td", class_="context-header", recursive=False)]
    if not header_rows:
        return []
    periods = header_rows[0].find_all("td", class_="context-header", recursive=False)
    subheaders = (
        header_rows[1].find_all("td", class_="context-header", recursive=False)
        if len(header_rows) > 1 else []
    )
    if not subheaders:
        return [{**_context(cell), "breakdown": None} for cell in periods]

    columns = []
    remaining = iter(subheaders)
    for cell in periods:
        context = _context(cell)
        for _ in range(max(int(cell.get("colspan") or 1), 1)):
            sub = next(remaining, None)
            if sub is None:
                break
            tr_text, en_text = _texts(sub)
            columns.append({**context, "breakdown": en_text or tr_text})
    return columns


def _equity_components(rows: list[Tag]) -> dict[int, str]:
    """Map the value columns of a statement of changes in equity to components.

    The header is a tree of equity components spread over several rows, and
    each cell names its column: ``col-index-N`` for a component,
    ``span-index-M`` for a group covering columns M+1 to A, and, right after
    the group, ``col-abstract-index-A`` for the group's total column.
    Component names that repeat (e.g. "Exchange Differences on Translation"
    under two groups) are prefixed with their group: "Group / Component".
    Returns ``{column number: component}``, or an empty dict for any other
    kind of table.
    """
    def name(cell: Tag) -> str:
        tr_text, en_text = _texts(cell)
        return _MEMBER_SUFFIX_RE.sub("", en_text or tr_text).strip()

    components: dict[int, str] = {}
    groups: list[tuple[int, int, str]] = []  # (column before the first, total column, name)
    for row in rows:
        group = None  # (start, name) of the last group cell seen in this row
        for cell in row.find_all("td", recursive=False):
            classes = cell.get("class") or []
            component = _first_match(_COMPONENT_INDEX_RE, classes)
            total = _first_match(_GROUP_TOTAL_INDEX_RE, classes)
            start = _first_match(_GROUP_START_RE, classes)
            if component is not None:
                components[int(component)] = name(cell)
            elif total is not None and group is not None:
                components[int(total)] = group[1]
                groups.append((group[0], int(total), group[1]))
            if start is not None:
                group = (int(start), name(cell))

    repeated = {n for n, count in Counter(components.values()).items() if count > 1}
    for column, component in list(components.items()):
        enclosing = [g for g in groups if g[0] < column < g[1]]
        if component in repeated and enclosing:
            parent = min(enclosing, key=lambda g: g[1] - g[0])
            components[column] = f"{parent[2]} / {component}"
    return components


def _table_meta(table: Tag) -> dict:
    """Read the presentation unit and consolidation shown above a table."""
    header = table.find_previous_sibling("table", class_="financial-header-table")
    if header is None:
        header = table.find_previous("table", class_="financial-header-table")
    fields = {}
    if header is not None:
        for tr in header.find_all("tr"):
            cells = tr.find_all("td")
            if len(cells) >= 2:
                fields[cells[0].get_text(" ", strip=True)] = cells[1].get_text(" ", strip=True)

    unit = fields.get("Sunum Para Birimi", "")
    match = _UNIT_RE.match(unit)
    if match:
        currency = match.group(2)
        scale = int(match.group(1).replace(".", "")) if match.group(1) else 1
    else:
        currency, scale = unit or None, None

    nature = fields.get("Finansal Tablo Niteliği", "")
    consolidation = _CONSOLIDATION.get(nature.lower(), nature or None)
    return {"consolidation": consolidation, "currency": currency, "scale": scale}


def _statement_type(role: str | None, rows: list[Tag]) -> str:
    title_row = next((r for r in rows if "abstract-row" in (r.get("class") or [])), None)
    name_el = title_row.find(class_="taxonomy-field-name") if title_row is not None else None
    if name_el is not None and "OffBalanceSheet" in name_el.get_text():
        return "off_balance_sheet"
    return _ROLE_PREFIXES.get((role or "")[:1], "other")


def _instant(column: dict, label_role: str) -> dict:
    """Date balances shown in a period column at the right instant.

    A cash-flow statement column covers a period, but its opening and closing
    cash rows are balances: the same concept, told apart only by the label
    role (``periodStartLabel``, ``mkkperiodstartLabel``, ...). Opening
    balances are dated the day before the period starts, closing balances at
    its end.
    """
    if column["period_start"] is None:
        return column
    if "periodstart" in label_role:
        return {**column, "period_start": None, "period_end": column["period_start"] - timedelta(days=1)}
    if "periodend" in label_role:
        return {**column, "period_start": None}
    return column


def _first_match(pattern: re.Pattern, classes: Iterable[str]) -> str | None:
    for css_class in classes:
        match = pattern.search(css_class)
        if match:
            return match.group(1)
    return None


# ---------------------------------------------------------------------------
# Parsers
# ---------------------------------------------------------------------------

def _row_info(row: Tag, title_cell: Tag, table_info: dict) -> tuple[dict, str]:
    """Describe a data row; also return its label role (e.g. 'periodstartlabel')."""
    line = _first_match(_ROW_NUMBER_RE, row.get("class") or [])
    name_el = row.find(class_="taxonomy-field-name")
    # "ifrs-full_Equity|http://www.xbrl.org/2003/role/periodStartLabel"
    concept, _, label_role = (name_el.get_text(strip=True) if name_el else "").partition("|")
    footnote_el = row.find("td", class_="taxonomy-footnote-cell", recursive=False)
    label, label_en = _texts(title_cell)
    info = {
        **table_info,
        "line": int(line) if line else None,
        "concept": concept or None,
        "label": label,
        "label_en": label_en,
        "level": len(title_cell.select("span.space")),
        "footnote": (footnote_el.get_text(" ", strip=True) if footnote_el else "") or None,
    }
    return info, label_role.rsplit("/", 1)[-1].lower()


def _data_rows(rows: list[Tag]) -> Iterator[tuple[Tag, Tag]]:
    """Yield ``(row, title cell)`` for the rows the company filled in."""
    for row in rows:
        classes = row.get("class") or []
        if "data-input-row" not in classes or "presentation-enabled" not in classes:
            continue
        title_cell = row.find("td", class_="taxonomy-field-title", recursive=False)
        if title_cell is not None:
            yield row, title_cell


def _period_table_records(role: str | None, rows: list[Tag], columns: list[dict], table_info: dict) -> list[dict]:
    """Records of a table whose value columns are periods (all but equity)."""
    records = []
    for row, title_cell in _data_rows(rows):
        cells = row.find_all("td", class_="taxonomy-context-value", recursive=False)
        if len(cells) != len(columns):
            logger.warning(
                "Skipping a row of table role %s: %d values for %d columns",
                role, len(cells), len(columns),
            )
            continue
        info, label_role = _row_info(row, title_cell, table_info)
        for column, cell in zip(columns, cells):
            value = _cell_value(cell)
            if value is not None:
                records.append({**info, **_instant(column, label_role), "value": value})
    return records


def _equity_table_records(rows: list[Tag], components: dict[int, str], table_info: dict) -> list[dict]:
    """Records of a statement of changes in equity.

    Its value columns are equity components (the ``breakdown``); periods are
    blocks of rows, each opened by a row with a ``taxonomy-context-cell``.
    """
    records = []
    context = None
    for row in rows:
        context_cell = row.find("td", class_="taxonomy-context-cell", recursive=False)
        if context_cell is not None:
            context = _context(context_cell)
            continue
        if context is None:
            continue
        for data_row, title_cell in _data_rows([row]):
            info, label_role = _row_info(data_row, title_cell, table_info)
            for cell in data_row.find_all("td", class_="taxonomy-context-value", recursive=False):
                order = _first_match(_VALUE_ORDER_RE, cell.get("class") or [])
                component = components.get(int(order)) if order else None
                value = _cell_value(cell) if component else None
                if value is not None:
                    column = {**context, "breakdown": component}
                    records.append({**info, **_instant(column, label_role), "value": value})
    return records


def _parse_financial_tables(html: str) -> list[dict]:
    """Parse every statement on a KAP announcement page into tidy records.

    Returns one dict per reported value with the keys ``consolidation``,
    ``currency``, ``scale``, ``statement``, ``line``, ``concept``, ``label``,
    ``label_en``, ``level``, ``footnote``, ``column``, ``breakdown``,
    ``period_start``, ``period_end`` and ``value``. Rows the company left
    empty (``presentation-disabled``) and headings are skipped. Returns an
    empty list if the page has no tables.
    """
    soup = BeautifulSoup(html, "html.parser")
    records: list[dict] = []
    for table in soup.find_all("table", class_="financial-table"):
        role = _first_match(_TABLE_ROLE_RE, table.get("class") or [])
        body = table.find("tbody", recursive=False) or table
        rows = body.find_all("tr", recursive=False)
        table_info = {**_table_meta(table), "statement": _statement_type(role, rows)}

        columns = _columns(rows)
        if columns:
            records.extend(_period_table_records(role, rows, columns, table_info))
            continue
        components = _equity_components(rows)
        if components:
            records.extend(_equity_table_records(rows, components, table_info))
        else:
            logger.debug("Skipping table role %s: no period or component columns", role)
    return records


def _statements_frame(records: list[dict]) -> pd.DataFrame:
    """Build the ``get_financial_statements()`` DataFrame from tidy records."""
    df = pd.DataFrame.from_records(records, columns=STATEMENT_COLUMNS)
    df["period_start"] = pd.to_datetime(df["period_start"])
    df["period_end"] = pd.to_datetime(df["period_end"])
    df["publish_date"] = pd.to_datetime(df["publish_date"], format="%d.%m.%Y %H:%M:%S", errors="coerce")
    return df


def _parse_flat_report(html: str) -> tuple[dict | None, str | None]:
    """Parse a KAP announcement page into ``get_financial_reports()``'s format.

    Returns ``(results, consolidation)``. ``results`` maps every line item on
    the page to its current-period value, or is ``None`` if the page has no
    financial tables. For bank tables, which split each period into TC / FC /
    Total, the Total is used. A line item that appears more than once (e.g. in
    both the balance sheet and the cash-flow statement) is keyed ``label``,
    ``label1``, ``label2`` … in page order. ``consolidation`` is
    ``"consolidated"``, ``"unconsolidated"`` or ``None`` if not shown.
    """
    soup = BeautifulSoup(html, "html.parser")
    results: dict = {}
    occurrences: Counter = Counter()
    consolidation = None
    found = False
    for table in soup.find_all("table", class_="financial-table"):
        if consolidation is None:
            consolidation = _table_meta(table)["consolidation"]
        body = table.find("tbody", recursive=False) or table
        columns = _columns(body.find_all("tr", recursive=False))
        # The current period comes first; bank tables split it into TC / FC / Total.
        index = next((i for i, c in enumerate(columns) if c["breakdown"] in (None, "Total")), 0)

        for row in table.find_all("tr", class_="data-input-row"):
            classes = row["class"]
            if "presentation-enabled" not in classes or not any("_role_" in c for c in classes):
                continue
            found = True
            label_el = row.select_one("div.multi-language-content.content-tr")
            cells = row.find_all("td", class_="taxonomy-context-value")
            if label_el is None or not cells:
                continue
            value_cell = cells[index] if index < len(cells) else cells[0]
            label = label_el.get_text(strip=True)
            occurrences[label] += 1
            key = label if occurrences[label] == 1 else f"{label}{occurrences[label] - 1}"

            raw = value_cell.find(attrs={"title": True})
            if raw is not None and re.fullmatch(r"-?\d+(\.\d+)?", raw["title"]):
                results[key] = float(raw["title"])
            else:
                results[key] = _parse_number(value_cell.get_text())
    return (results if found else None), consolidation


def _parse_financial_statement(html: str) -> dict | None:
    """The ``results`` part of :func:`_parse_flat_report`."""
    return _parse_flat_report(html)[0]

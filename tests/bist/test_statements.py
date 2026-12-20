from __future__ import annotations

import logging
from datetime import date

import pandas as pd
import pytest

from pykap.bist._statements import (
    STATEMENT_COLUMNS,
    _column_key,
    _parse_financial_tables,
    _statements_frame,
)

from . import kap_html


@pytest.fixture(scope="module")
def general():
    return _parse_financial_tables(kap_html.general_report())


@pytest.fixture(scope="module")
def bank():
    return _parse_financial_tables(kap_html.bank_report())


def _find(records, concept, column="current", **extra):
    matches = [
        r for r in records
        if r["concept"] == concept and r["column"] == column
        and all(r[k] == v for k, v in extra.items())
    ]
    assert len(matches) == 1, matches
    return matches[0]


def test_balance_sheet_record(general):
    cash = _find(general, "ifrs-full_CashAndCashEquivalents")
    assert cash == {
        "consolidation": "consolidated",
        "currency": "TL",
        "scale": 1_000_000,
        "statement": "balance_sheet",
        "line": 4,
        "concept": "ifrs-full_CashAndCashEquivalents",
        "label": "Nakit ve Nakit Benzerleri",
        "label_en": "Cash and cash equivalents",
        "level": 3,
        "footnote": "5",
        "column": "current",
        "breakdown": None,
        "period_start": None,
        "period_end": date(2026, 9, 30),
        "value": 85290.0,
    }
    prior = _find(general, "ifrs-full_CashAndCashEquivalents", column="prior")
    assert (prior["period_end"], prior["value"]) == (date(2025, 12, 31), 86035.0)


def test_value_formats(general):
    allowance = "kap-fr_AllowanceForExpectedCreditLosses"
    assert _find(general, allowance)["value"] == 0.0           # title="-0"
    assert str(_find(general, allowance)["value"]) == "0.0"    # not -0.0
    assert _find(general, allowance, column="prior")["value"] == -1234.0  # "(1.234)", no title
    assert _find(general, "kap-fr_RestrictedCash")["value"] == 1234.5   # "1.234,5", no title
    eps = _find(general, "ifrs-full_BasicEarningsLossPerShare")
    assert eps["value"] == 0.25


def test_skips_empty_cells_disabled_rows_and_headings(general):
    concepts = {r["concept"] for r in general}
    assert "kap-fr_CashAccountsRegardingRealEstateProjects" not in concepts  # presentation-disabled
    assert "ifrs-full_CurrentAssetsAbstract" not in concepts                 # heading
    restricted = [r for r in general if r["concept"] == "kap-fr_RestrictedCash"]
    assert [r["column"] for r in restricted] == ["current"]                 # empty prior cell


def test_income_statement_columns(general):
    revenue = [r for r in general if r["concept"] == "ifrs-full_Revenue"]
    assert [(r["column"], r["period_start"], r["period_end"], r["value"]) for r in revenue] == [
        ("current", date(2026, 1, 1), date(2026, 9, 30), 981030.0),
        ("prior", date(2025, 1, 1), date(2025, 9, 30), 690825.0),
        ("current_3m", date(2026, 7, 1), date(2026, 9, 30), 395961.0),
        ("prior_3m", date(2025, 7, 1), date(2025, 9, 30), 282789.0),
    ]
    assert {r["statement"] for r in revenue} == {"income_statement"}


def test_cash_flow_opening_and_closing_balances_are_dated(general):
    cash = [r for r in general if r["concept"] == "kap-fr_CashAndCashEquivalentsForCashFlowStatement"]
    assert [(r["column"], r["period_start"], r["period_end"], r["value"]) for r in cash] == [
        ("current", None, date(2025, 12, 31), 83183.0),  # opening: day before the period
        ("prior", None, date(2024, 12, 31), 90164.0),
        ("current", None, date(2026, 9, 30), 81307.0),   # closing: end of the period
        ("prior", None, date(2025, 9, 30), 97114.0),
    ]
    assert {r["statement"] for r in cash} == {"cash_flow"}


def test_statement_of_changes_in_equity_is_skipped(general):
    assert {r["statement"] for r in general} == {"balance_sheet", "income_statement", "cash_flow"}


def test_bank_tables_have_currency_breakdown(bank):
    cash = [r for r in bank if r["concept"] == "ifrs-full_CashAndCashEquivalents"]
    assert [(r["column"], r["breakdown"], r["value"]) for r in cash] == [
        ("current", "TC", 245814.0), ("current", "FC", 445712.0), ("current", "Total", 691526.0),
        ("prior", "TC", 297053.0), ("prior", "FC", 324130.0), ("prior", "Total", 621183.0),
    ]
    assert {r["period_end"] for r in cash if r["column"] == "prior"} == {date(2025, 12, 31)}
    assert {(r["consolidation"], r["currency"], r["scale"]) for r in bank} == {("unconsolidated", "TL", 1)}


def test_bank_off_balance_sheet_is_recognised(bank):
    guarantees = [r for r in bank if r["concept"] == "kap-fr_GuaranteesAndWarranties"]
    assert len(guarantees) == 6
    assert {r["statement"] for r in guarantees} == {"off_balance_sheet"}


def test_row_with_wrong_number_of_values_is_skipped(caplog):
    with caplog.at_level(logging.WARNING, logger="pykap.bist._statements"):
        records = _parse_financial_tables(kap_html.bank_report())
    assert "kap-fr_Banks" not in {r["concept"] for r in records}
    assert "4 values for 6 columns" in caplog.text


def test_page_without_tables_gives_no_records():
    assert _parse_financial_tables("<html><body><div>Özel Durum Açıklaması</div></body></html>") == []


@pytest.mark.parametrize("name, key", [
    ("Current Period", "current"),
    ("Previous Period", "prior"),
    ("Current Period 3 Months", "current_3m"),
    ("Previous Period 6 Months", "prior_6m"),
    ("Cari Dönem", "cari_dönem"),
])
def test_column_key(name, key):
    assert _column_key(name) == key


@pytest.mark.parametrize("unit, currency, scale", [
    ("1.000.000 TL", "TL", 1_000_000),
    ("1.000 TL", "TL", 1_000),
    ("TL", "TL", 1),
    ("1.000 USD", "USD", 1_000),
])
def test_presentation_unit(unit, currency, scale):
    html = kap_html.page(kap_html.statement(kap_html.BS, [
        kap_html.header_row(kap_html.context("Cari Dönem", "Current Period", "30.09.2026")),
        kap_html.data_row(kap_html.BS, 4, "ifrs-full_Assets", "Varlıklar", "Assets", [("1", "1")]),
    ], unit=unit))
    (record,) = _parse_financial_tables(html)
    assert (record["currency"], record["scale"]) == (currency, scale)


def test_statements_frame_columns_and_types(general):
    report = {"year": 2026, "term": "9 Aylık", "disclosure_index": 1691983, "publish_date": "04.11.2026 08:00:18"}
    df = _statements_frame([{**report, **r} for r in general])
    assert list(df.columns) == STATEMENT_COLUMNS
    assert pd.api.types.is_datetime64_any_dtype(df["period_end"])
    assert pd.api.types.is_datetime64_any_dtype(df["period_start"])
    assert df["publish_date"].iloc[0] == pd.Timestamp("2026-11-04 08:00:18")
    # Balances have no start date: the balance sheet and the cash-flow opening/closing cash.
    balances = (df.statement == "balance_sheet") | (df.concept == "kap-fr_CashAndCashEquivalentsForCashFlowStatement")
    assert df.loc[balances, "period_start"].isna().all()
    assert df.loc[~balances, "period_start"].notna().all()


def test_statements_frame_empty():
    df = _statements_frame([])
    assert df.empty
    assert list(df.columns) == STATEMENT_COLUMNS

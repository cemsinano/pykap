"""Smoke tests against the real KAP website.

Skipped by default. Run with ``pytest --live``. These catch the failure the
mocked tests cannot: KAP changing its site or API underneath pykap.
"""
from __future__ import annotations

from datetime import date, timedelta

import pandas as pd
import pytest

import pykap

pytestmark = pytest.mark.live


@pytest.fixture(scope="module")
def thyao():
    return pykap.BISTCompany("THYAO")


def test_live_company_list():
    companies = pykap.get_bist_companies(online=True, output_format="dict")
    tickers = {c["ticker"] for c in companies}
    assert len(companies) > 500
    assert {"THYAO", "AKBNK", "AEFES", "GARAN"} <= tickers
    assert all(c["company_id"] for c in companies)


def test_live_search():
    assert any(r["ticker"] == "THYAO" for r in pykap.search_companies("Türk Hava"))


def test_live_disclosure_subjects():
    assert pykap.get_disclosure_subjects("FR")


def test_live_expected_disclosures(thyao):
    assert isinstance(thyao.get_expected_disclosure_list(), list)


def test_live_historical_multi_year(thyao):
    """Exercises the >365-day chunking against the real API."""
    today = date.today()
    disclosures = thyao.get_historical_disclosure_list(fromdate=today - timedelta(days=3 * 365), todate=today)
    years = {d["year"] for d in disclosures}
    assert len(disclosures) >= 8  # quarterly reports over three years
    assert len(years) >= 3


def test_live_financial_statement(thyao):
    latest = thyao.get_historical_disclosure_list()[0]
    data = thyao._get_announcement(latest["disclosureIndex"])
    assert data and len(data) > 50
    assert data.get("Nakit ve Nakit Benzerleri", 0) > 0


def test_live_financial_statements(thyao):
    """THYAO's 2025 annual report (published 2026-03-04): a general-template filing."""
    df = thyao.get_financial_statements(fromdate="2026-03-01", todate="2026-03-10")
    assert set(df[["year", "term", "consolidation"]].itertuples(index=False)) == {(2025, "Yıllık", "consolidated")}
    assert {"balance_sheet", "income_statement", "cash_flow"} <= set(df.statement)
    assert set(df.currency) == {"TL"} and set(df.scale) == {1_000_000}

    bs = df[(df.statement == "balance_sheet") & (df.column == "current")].set_index("concept")
    assert bs.loc["ifrs-full_CashAndCashEquivalents", "value"] > 0
    assert bs.loc["ifrs-full_Assets", "value"] == bs.loc["ifrs-full_EquityAndLiabilities", "value"]
    assert bs["label_en"].notna().all()
    assert set(bs.period_end) == {pd.Timestamp("2025-12-31")}

    revenue = df[(df.statement == "income_statement") & (df.concept == "ifrs-full_Revenue")]
    assert set(revenue.column) >= {"current", "prior"}
    assert set(revenue[revenue.column == "current"].period_start) == {pd.Timestamp("2025-01-01")}

    # The statement of changes in equity closes at the balance sheet's total equity.
    equity = df[(df.statement == "equity") & (df.concept == "ifrs-full_Equity") & (df.breakdown == "Equity")]
    closing = equity[equity.period_end == pd.Timestamp("2025-12-31")]
    assert closing.value.tolist() == [bs.loc["ifrs-full_Equity", "value"]]
    assert {"Issued Capital", "Retained Earnings", "Non-controlling interests"} <= set(df.breakdown.dropna())


def test_live_bank_financial_statements():
    """AKBNK's 9-month 2026 reports (2026-10-27): consolidated and unconsolidated, TC/FC/Total."""
    df = pykap.BISTCompany("AKBNK").get_financial_statements(fromdate="2026-10-25", todate="2026-10-30")
    assert set(df.consolidation) == {"consolidated", "unconsolidated"}
    assert {"balance_sheet", "off_balance_sheet", "income_statement", "cash_flow"} <= set(df.statement)
    bs = df[(df.statement == "balance_sheet") & (df.consolidation == "consolidated") & (df.column == "current")]
    by_breakdown = bs.pivot_table(index="line", columns="breakdown", values="value")
    assert len(by_breakdown) > 50
    assert ((by_breakdown.TC + by_breakdown.FC - by_breakdown.Total).abs() <= 1).all()


def test_live_bank_financial_reports():
    """get_financial_reports() prefers the consolidated report and uses bank totals."""
    reports = pykap.BISTCompany("AKBNK").get_financial_reports(fromdate="2026-10-25", todate="2026-10-30")
    report = reports["20269Aylık"]
    assert report["consolidation"] == "consolidated"
    assert report["results"]["VARLIKLAR TOPLAMI"] == 4197902.0  # Total, not the TC column (2644107)


def test_live_get_disclosures(thyao):
    assert thyao.get_disclosures("FAR")


def test_live_operating_review_pdf(thyao, tmp_path):
    today = date.today()
    result = thyao.save_operating_review(output_dir=tmp_path, fromdate=today - timedelta(days=200), todate=today)
    files = [r["filename"] for r in result.values() if r["filename"]]
    assert files
    with open(files[0], "rb") as f:
        assert f.read(4) == b"%PDF"


def test_live_market_wide_disclosure_list():
    # Five busy days: more than KAP's 2000-per-query limit, so pykap must page.
    items = pykap.get_disclosure_list("2026-12-14", "2026-12-18")
    indexes = [d["disclosureIndex"] for d in items]
    assert len(items) > 2000
    assert len(set(indexes)) == len(indexes)
    days = {d["publishDate"][:10] for d in items}
    assert days == {f"{day}.12.2026" for day in range(14, 19)}
    assert len({d["kapTitle"] for d in items}) > 100  # many companies, not one
    assert {d["disclosureClass"] for d in pykap.get_disclosure_list("2026-12-18", "2026-12-18", "DKB")} == {"DKB"}


def test_live_get_disclosure():
    d = pykap.get_disclosure(1713960)  # a material event disclosure with two PDFs
    assert d["stockCode"] and d["publishDate"] == "18.12.2026 22:54:24"
    assert "yönetim kurulu" in d["text"].lower()
    assert "board" in d["text_en"].lower()
    assert len(d["attachments"]) == 2
    assert all(a["fileExtension"] == "pdf" for a in d["attachments"])

    fr = pykap.get_disclosure(1691983)  # THYAO's 9M 2026 financial report
    assert fr["text"] is None
    assert "financial-table" in fr["html"]


def test_live_download_attachments(tmp_path):
    paths = pykap.download_attachments(1713960, tmp_path)
    assert len(paths) == 2
    for path in paths:
        with open(path, "rb") as f:
            assert f.read(5) == b"%PDF-"


def test_live_disclosure_subjects_companies_and_funds():
    company = {s["subjectOid"] for s in pykap.get_disclosure_subjects("FR")}
    funds = {s["subjectOid"] for s in pykap.get_disclosure_subjects("DG", funds=True)}
    assert "4028328c594bfdca01594c0af9aa0057" in company  # Finansal Rapor, the one pykap uses
    assert pykap.FUND_SUBJECT_ALIASES["portfolio report"] in funds


def test_live_fund_list():
    etfs = pykap.get_fund_list("BYF", include_liquidated=True)
    codes = [f["code"] for f in etfs]
    assert len(codes) > 20 and len(set(codes)) == len(codes)
    assert {f["fund_type"] for f in etfs} == {"BYF"}
    assert {True, False} == {f["active"] for f in etfs}


def test_live_fund():
    fund = pykap.Fund("AFT")  # Ak Portföy Yeni Teknolojiler, a long-standing mutual fund
    assert (fund.fund_type, fund.active) == ("YF", True)
    assert fund.get_info()["ISIN Code"].startswith("TR")
    documents = fund.get_documents()
    prospectus = next(d for d in documents if d["document"] == "prospectus")
    assert pykap.download_file(prospectus["url"])[:5] == b"%PDF-"

    reports = fund.get_disclosure_list("2026-01-01", "2026-12-18", subject="portfolio report")
    assert len(reports) == 12  # monthly
    assert {d["fundCode"] for d in reports} == {"AFT"}


def test_live_fund_disclosures():
    # One active mutual fund, one pension fund and one liquidated fund (DRS,
    # liquidated in 2026): three types of query, merged newest first.
    items = pykap.get_fund_disclosure_list("2026-01-01", "2026-12-18", funds=["AFT", "EAE", "DRS"])
    assert {"AFT", "EAE", "DRS"} <= {d["fundCode"] for d in items}
    feed = pykap.get_fund_disclosure_list("2026-11-01", "2026-12-18")  # more than 2000: pykap pages
    indexes = [d["disclosureIndex"] for d in feed]
    assert len(feed) > 2000 and len(set(indexes)) == len(indexes)

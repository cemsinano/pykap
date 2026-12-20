from __future__ import annotations

import importlib
from datetime import date, datetime
from unittest.mock import patch

import struct

import pandas as pd
import pytest

from pykap.bist._statements import STATEMENT_COLUMNS
from pykap.bist.BISTCompany import (
    BISTCompany,
    FINANCIAL_REPORT_SUBJECT,
    OPERATING_REVIEW_SUBJECT,
    _date_windows,
    _find_pdf_attachment,
    _parse_financial_statement,
    _unwrap_java_byte_array,
)

from . import kap_html

# Patch the module object, not a dotted string: pykap re-exports functions under
# their module's name (pykap.get_general_info is both), and before Python 3.11
# mock.patch('pykap.get_general_info.x') resolves to the function, not the module.
bc_module = importlib.import_module('pykap.bist.BISTCompany')

MOCK_GENERAL_INFO = {
    'ticker': 'THYAO',
    'name': 'Türk Hava Yolları',
    'summary_page': 'https://www.kap.org.tr/tr/sirket-bilgileri/ozet/abc123',
    'city': 'İstanbul',
    'auditor': 'KPMG',
    'company_id': 'abc123',
}


@pytest.fixture
def thyao():
    """Return a BISTCompany('THYAO') with get_general_info mocked out."""
    with patch.object(bc_module, 'get_general_info', return_value=MOCK_GENERAL_INFO):
        return BISTCompany('THYAO')


def _sent_json(kap, call_no=0):
    return kap.request.call_args_list[call_no].kwargs['json']


# ---------------------------------------------------------------------------
# Initialisation
# ---------------------------------------------------------------------------

def test_init_sets_attributes():
    """__init__ should set all attributes from the general-info dict."""
    with patch.object(bc_module, 'get_general_info', return_value=MOCK_GENERAL_INFO):
        company = BISTCompany('THYAO')

    assert company.ticker == 'THYAO'
    assert company.name == 'Türk Hava Yolları'
    assert company.summary_page == MOCK_GENERAL_INFO['summary_page']
    assert company.city == 'İstanbul'
    assert company.auditor == 'KPMG'
    assert company.company_id == 'abc123'
    assert company.financial_reports == {}
    assert repr(company) == "BISTCompany('THYAO')"


def test_init_normalises_ticker_case():
    with patch.object(bc_module, 'get_general_info', return_value=MOCK_GENERAL_INFO):
        assert BISTCompany('thyao').ticker == 'THYAO'


def test_init_raises_for_unknown_ticker():
    """__init__ should raise ValueError when get_general_info returns None."""
    with patch.object(bc_module, 'get_general_info', return_value=None):
        with pytest.raises(ValueError, match="UNKNOWN"):
            BISTCompany('UNKNOWN')


# ---------------------------------------------------------------------------
# get_expected_disclosure_list
# ---------------------------------------------------------------------------

def test_get_expected_disclosure_list(thyao, kap, make_response):
    """Should POST to the expected-disclosure-inquiry endpoint and return a sliced list."""
    payload = [{'kapTitle': 'TEST', 'ruleTypeTerm': t, 'year': 2025} for t in
               ('3 Aylık', 'Yıllık', '9 Aylık', '6 Aylık', '3 Aylık')]
    kap.request.return_value = make_response(payload)

    result = thyao.get_expected_disclosure_list(count=3)

    kap.request.assert_called_once()
    method, url = kap.request.call_args[0]
    assert method == 'POST'
    assert url.endswith('/tr/api/expected-disclosure-inquiry/company')
    assert _sent_json(kap) == {'mkkMemberOidList': ['abc123']}
    assert len(result) == 3
    assert result[0]['kapTitle'] == 'TEST'


# ---------------------------------------------------------------------------
# get_historical_disclosure_list
# ---------------------------------------------------------------------------

def test_get_historical_disclosure_list(thyao, kap, make_response):
    """Should POST to disclosure/members/byCriteria and return a list."""
    kap.request.return_value = make_response([{'disclosureIndex': 99, 'year': 2023, 'ruleType': 'Yıllık'}])

    result = thyao.get_historical_disclosure_list(fromdate=date(2023, 1, 1), todate=date(2023, 12, 31))

    kap.request.assert_called_once()
    assert kap.request.call_args[0][1].endswith('/tr/api/disclosure/members/byCriteria')
    body = _sent_json(kap)
    assert body['mkkMemberOidList'] == ['abc123']
    assert body['fromDate'] == '2023-01-01'
    assert body['toDate'] == '2023-12-31'
    assert body['subjectList'] == [FINANCIAL_REPORT_SUBJECT]
    assert body['disclosureClass'] == 'FR'
    assert body['fromSrc'] is False
    assert result == [{'disclosureIndex': 99, 'year': 2023, 'ruleType': 'Yıllık'}]


def test_default_window_is_last_365_days_evaluated_per_call(thyao, kap, make_response):
    """Defaults must be computed at call time, not frozen at import time."""
    kap.request.return_value = make_response([])
    with patch.object(bc_module, 'date') as mock_date:
        mock_date.today.return_value = date(2030, 6, 15)
        mock_date.fromisoformat = date.fromisoformat
        thyao.get_historical_disclosure_list()
    body = _sent_json(kap)
    assert (body['fromDate'], body['toDate']) == ('2029-06-15', '2030-06-15')


def test_long_range_is_split_into_365_day_windows(thyao, kap, make_response):
    """KAP rejects windows > 365 days, so a 3-year range needs several requests."""
    kap.request.side_effect = [
        make_response([{'disclosureIndex': 3}, {'disclosureIndex': 2}]),
        make_response([{'disclosureIndex': 2}, {'disclosureIndex': 1}]),  # 2 repeats: dedupe
        make_response([]),
    ]
    result = thyao.get_historical_disclosure_list(fromdate='2022-01-01', todate='2024-12-31')

    windows = [(_sent_json(kap, i)['fromDate'], _sent_json(kap, i)['toDate']) for i in range(3)]
    # Each window spans the maximum KAP accepts (end - start == 365 days).
    assert windows == [
        ('2024-01-01', '2024-12-31'),
        ('2022-12-31', '2023-12-31'),
        ('2022-01-01', '2022-12-30'),
    ]
    assert [d['disclosureIndex'] for d in result] == [3, 2, 1]


def test_date_windows_cover_range_without_gaps():
    start, end = date(2019, 3, 7), date(2026, 12, 19)
    windows = list(_date_windows(start, end))
    assert windows[0][1] == end and windows[-1][0] == start
    for (s, e) in windows:
        assert 0 <= (e - s).days <= 365
    for newer, older in zip(windows, windows[1:]):
        assert (newer[0] - older[1]).days == 1


@pytest.mark.parametrize("subject, expected", [
    ("operating review", [OPERATING_REVIEW_SUBJECT]),
    ("Financial Report", [FINANCIAL_REPORT_SUBJECT]),
    ("8aca490d502dd03b01502deede79010a", ["8aca490d502dd03b01502deede79010a"]),
    (["operating review", FINANCIAL_REPORT_SUBJECT], [OPERATING_REVIEW_SUBJECT, FINANCIAL_REPORT_SUBJECT]),
    (None, []),
])
def test_subject_accepts_aliases_oids_lists_and_none(thyao, kap, make_response, subject, expected):
    kap.request.return_value = make_response([])
    thyao.get_historical_disclosure_list(subject=subject)
    assert _sent_json(kap)['subjectList'] == expected


@pytest.mark.parametrize("kwargs, error", [
    ({'subject': 'annual report'}, "Invalid subject"),
    ({'fromdate': '2024-02-01', 'todate': '2024-01-01'}, "after todate"),
    ({'fromdate': '01.02.2024'}, "YYYY-MM-DD"),
])
def test_invalid_arguments_raise_before_any_request(thyao, kap, kwargs, error):
    with pytest.raises(ValueError, match=error):
        thyao.get_historical_disclosure_list(**kwargs)
    kap.request.assert_not_called()


def test_accepts_datetime_arguments(thyao, kap, make_response):
    kap.request.return_value = make_response([])
    thyao.get_historical_disclosure_list(fromdate=datetime(2024, 1, 1, 9, 30), todate=datetime(2024, 6, 1))
    assert _sent_json(kap)['fromDate'] == '2024-01-01'


def test_kap_error_message_is_surfaced(thyao, kap, make_response):
    """When KAP rejects a query, its own error text should reach the user."""
    import requests
    bad = make_response({"success": False, "errorMessage": "HTTP 400 - "})
    bad.raise_for_status.side_effect = requests.HTTPError("500 Server Error")
    kap.request.return_value = bad
    with pytest.raises(ConnectionError, match="KAP says: HTTP 400"):
        thyao.get_historical_disclosure_list()


# ---------------------------------------------------------------------------
# get_financial_reports
# ---------------------------------------------------------------------------

def _reports(company, disclosures, pages, **kwargs):
    """Call get_financial_reports with the disclosure list and pages mocked."""
    with patch.object(company, 'get_historical_disclosure_list', return_value=disclosures) as hist, \
            patch.object(company, '_get_announcement_html', side_effect=lambda i: pages[i]) as html:
        result = company.get_financial_reports(**kwargs)
    return result, hist, html


def test_get_financial_reports(thyao):
    """Builds a dict keyed by period from the disclosure list and announcement pages."""
    disclosures = [{'disclosureIndex': 42, 'year': 2023, 'ruleType': 'Yıllık'}]
    result, hist, html = _reports(thyao, disclosures, {42: kap_html.general_report()}, fromdate='2020-01-01')

    assert hist.call_args.kwargs['fromdate'] == '2020-01-01'
    html.assert_called_once_with(42)
    assert list(result) == ['2023Yıllık']
    report = result['2023Yıllık']
    assert {k: v for k, v in report.items() if k != 'results'} == {
        'year': 2023, 'term': 'Yıllık', 'disc_ind': 42, 'consolidation': 'consolidated',
    }
    assert report['results']['Nakit ve Nakit Benzerleri'] == 85290.0
    assert thyao.financial_reports is result


def test_get_financial_reports_keeps_newest_filing_per_period(thyao):
    disclosures = [  # KAP returns newest first; 51 corrects 50
        {'disclosureIndex': 51, 'year': 2023, 'ruleType': 'Yıllık'},
        {'disclosureIndex': 50, 'year': 2023, 'ruleType': 'Yıllık'},
    ]
    pages = {51: kap_html.general_report(cash="51"), 50: kap_html.general_report(cash="50")}
    result, _, html = _reports(thyao, disclosures, pages)
    assert result['2023Yıllık']['disc_ind'] == 51
    html.assert_called_once_with(51)  # the older consolidated filing is not fetched


def test_get_financial_reports_keeps_newest_unconsolidated_filing(thyao):
    disclosures = [
        {'disclosureIndex': 51, 'year': 2023, 'ruleType': 'Yıllık'},
        {'disclosureIndex': 50, 'year': 2023, 'ruleType': 'Yıllık'},
    ]
    pages = {i: kap_html.general_report(nature="Konsolide Olmayan") for i in (50, 51)}
    result, _, _ = _reports(thyao, disclosures, pages)
    assert (result['2023Yıllık']['disc_ind'], result['2023Yıllık']['consolidation']) == (51, 'unconsolidated')


BANK_FILINGS = [  # a bank files both, unconsolidated (newer) first
    {'disclosureIndex': 2, 'year': 2026, 'ruleType': '9 Aylık'},
    {'disclosureIndex': 1, 'year': 2026, 'ruleType': '9 Aylık'},
]
BANK_PAGES = {2: kap_html.bank_report("Konsolide Olmayan"), 1: kap_html.bank_report("Konsolide")}


@pytest.mark.parametrize("consolidated, disc_ind, consolidation", [
    (None, 1, 'consolidated'),      # preferred where both exist
    (True, 1, 'consolidated'),
    (False, 2, 'unconsolidated'),
])
def test_get_financial_reports_consolidation(thyao, consolidated, disc_ind, consolidation):
    result, _, _ = _reports(thyao, BANK_FILINGS, BANK_PAGES, consolidated=consolidated)
    assert (result['20269Aylık']['disc_ind'], result['20269Aylık']['consolidation']) == (disc_ind, consolidation)


def test_get_financial_reports_skips_periods_without_the_requested_kind(thyao):
    disclosures = [{'disclosureIndex': 1, 'year': 2026, 'ruleType': '9 Aylık'}]
    result, _, _ = _reports(thyao, disclosures, {1: kap_html.general_report()}, consolidated=False)
    assert result == {}


def test_get_financial_reports_uses_bank_totals(thyao):
    """Bank tables split each period into TC / FC / Total; results hold the Total."""
    result, _, _ = _reports(thyao, BANK_FILINGS[1:], BANK_PAGES)
    assert result['20269Aylık']['results']['Nakit ve Nakit Benzerleri'] == 691526.0


# ---------------------------------------------------------------------------
# Financial statement parsing (structure mirrors the live KAP pages, 2026)
# ---------------------------------------------------------------------------

# ---------------------------------------------------------------------------
# get_financial_statements
# ---------------------------------------------------------------------------

def _disclosure(index, year=2026, term="9 Aylık", published="04.11.2026 08:00:18"):
    return {"disclosureIndex": index, "year": year, "ruleType": term, "publishDate": published}


def _statements(company, disclosures, pages, **kwargs):
    """Call get_financial_statements with the disclosure list and pages mocked."""
    with patch.object(company, 'get_historical_disclosure_list', return_value=disclosures) as hist, \
            patch.object(company, '_get_announcement_html', side_effect=lambda i: pages[i]) as html:
        df = company.get_financial_statements(**kwargs)
    return df, hist, html


def test_get_financial_statements(thyao):
    df, hist, _ = _statements(
        thyao, [_disclosure(1691983)], {1691983: kap_html.general_report()},
        fromdate="2026-01-01", todate="2026-12-31",
    )
    assert hist.call_args.kwargs == {
        "fromdate": "2026-01-01", "todate": "2026-12-31", "subject": FINANCIAL_REPORT_SUBJECT,
    }
    assert list(df.columns) == STATEMENT_COLUMNS
    cash = df[(df.concept == "ifrs-full_CashAndCashEquivalents") & (df.column == "current")].iloc[0]
    assert (cash.year, cash.term, cash.disclosure_index) == (2026, "9 Aylık", 1691983)
    assert cash.publish_date == pd.Timestamp("2026-11-04 08:00:18")
    assert (cash.value, cash.period_end) == (85290.0, pd.Timestamp("2026-09-30"))
    assert set(df.statement) == {"balance_sheet", "income_statement", "cash_flow", "equity"}


def test_get_financial_statements_filters_statements(thyao):
    df, _, _ = _statements(
        thyao, [_disclosure(1)], {1: kap_html.general_report()}, statement=["balance_sheet", "cash_flow"],
    )
    assert set(df.statement) == {"balance_sheet", "cash_flow"}


def test_get_financial_statements_keeps_newest_filing_per_period(thyao):
    """A correction for the same period and consolidation replaces the older filing."""
    disclosures = [_disclosure(2), _disclosure(1), _disclosure(0, year=2025, term="Yıllık")]
    pages = {
        2: kap_html.general_report(cash="2"),
        1: kap_html.general_report(cash="1"),
        0: kap_html.general_report(cash="0"),
    }
    df, _, html = _statements(thyao, disclosures, pages)
    cash = df[(df.concept == "ifrs-full_CashAndCashEquivalents") & (df.column == "current")]
    assert cash[["disclosure_index", "value"]].values.tolist() == [[2, 2.0], [0, 0.0]]
    assert html.call_count == 3


def test_get_financial_statements_keeps_both_consolidations(thyao):
    """Banks file consolidated and unconsolidated reports for the same period."""
    disclosures = [_disclosure(2), _disclosure(1)]
    pages = {2: kap_html.bank_report("Konsolide Olmayan"), 1: kap_html.bank_report("Konsolide")}
    df, _, _ = _statements(thyao, disclosures, pages)
    assert df.groupby("consolidation").disclosure_index.unique().to_dict() == {
        "consolidated": [1], "unconsolidated": [2],
    }
    only, _, _ = _statements(thyao, disclosures, pages, consolidated=True)
    assert set(only.consolidation) == {"consolidated"}
    solo, _, _ = _statements(thyao, disclosures, pages, consolidated=False)
    assert set(solo.consolidation) == {"unconsolidated"}


def test_get_financial_statements_skips_pages_without_tables(thyao):
    df, _, _ = _statements(thyao, [_disclosure(1)], {1: "<html><body>PDF only</body></html>"})
    assert df.empty
    assert list(df.columns) == STATEMENT_COLUMNS


def test_get_financial_statements_rejects_unknown_statement(thyao, kap):
    with pytest.raises(ValueError, match="Unknown statement"):
        thyao.get_financial_statements(statement="balance sheet")
    kap.request.assert_not_called()


def test_get_announcement_html_fetches_bildirim_page(thyao, kap, make_response):
    kap.request.return_value = make_response(text="<html></html>")
    assert thyao._get_announcement_html(1691983) == "<html></html>"
    assert kap.request.call_args[0] == ('GET', 'https://www.kap.org.tr/tr/Bildirim/1691983')


# ---------------------------------------------------------------------------
# get_financial_reports parsing (flat dict, pykap <= 0.3 format)
# ---------------------------------------------------------------------------

def _row(role, label, current, prior="", enabled=True, raw=True):
    def cell(value, col):
        title = f' title="{value.replace(".", "")}"' if raw and value and value[0] != "(" else ""
        return (f'<td class="taxonomy-context-value col-order-class-{col}"><div>'
                f'<div class="gwt-Label taxonomy-label-field"{title}>{value}</div></div></td>')
    state = "presentation-enabled" if enabled else "presentation-disabled"
    return (
        f'<tr class="general_role_{role}-row-1 data-input-row {state}">'
        f'<td><div class="gwt-Label multi-language-content content-tr">{label}</div></td>'
        f'<td><div class="gwt-Label multi-language-content content-en">{label} (EN)</div></td>'
        f'{cell(current, 4)}{cell(prior, 5)}</tr>'
    )


FINANCIAL_PAGE = (
    '<html><body><div class="text-xl"><div>Finansal Rapor</div></div>'
    '<table class="financial-table tbl_general_role_210015"><tbody>'
    + _row(210015, "Nakit ve Nakit Benzerleri", "85.290", "86.035")
    + _row(210015, "Ticari Alacaklar", "229.277", "182.732")
    + _row(210015, "Satılmaya Hazır Finansal Varlıklar", "", enabled=False)
    + _row(210015, "Ticari Alacaklar", "1.000")
    + _row(210015, "Boş Kalem", "")
    + '</tbody></table><table class="financial-table tbl_general_role_310003"><tbody>'
    + _row(310003, "Dönem Karı (Zararı)", "(1.234)", raw=False)
    + _row(310003, "Hisse Başına Kazanç", "0,25", raw=False)
    + '</tbody></table>'
    # The same markup is repeated, escaped, inside the Next.js payload; it must be ignored.
    + '<script>self.__next_f.push([1,"\\u003ctr class=\\"data-input-row presentation-enabled\\"\\u003e"])</script>'
    + '</body></html>'
)


def test_parse_financial_statement_reads_current_period_values():
    result = _parse_financial_statement(FINANCIAL_PAGE)
    assert result["Nakit ve Nakit Benzerleri"] == 85290.0
    assert result["Ticari Alacaklar"] == 229277.0


def test_parse_financial_statement_numbers_repeated_labels():
    """Second occurrence of a label is keyed 'label1' (as in pykap <= 0.2)."""
    result = _parse_financial_statement(FINANCIAL_PAGE)
    assert result["Ticari Alacaklar1"] == 1000.0


def test_parse_financial_statement_handles_formats_and_blanks():
    result = _parse_financial_statement(FINANCIAL_PAGE)
    assert result["Boş Kalem"] == 0.0
    assert result["Dönem Karı (Zararı)"] == -1234.0
    assert result["Hisse Başına Kazanç"] == 0.25
    assert "Satılmaya Hazır Finansal Varlıklar" not in result  # presentation-disabled


def test_parse_financial_statement_returns_none_without_tables():
    assert _parse_financial_statement("<html><body><div>Özel Durum Açıklaması</div></body></html>") is None


def test_get_announcement_fetches_bildirim_page(thyao, kap, make_response):
    kap.request.return_value = make_response(text=FINANCIAL_PAGE)
    result = thyao._get_announcement(1691983)
    assert kap.request.call_args[0][1] == 'https://www.kap.org.tr/tr/Bildirim/1691983'
    assert result["Nakit ve Nakit Benzerleri"] == 85290.0


# ---------------------------------------------------------------------------
# Operating review PDFs
# ---------------------------------------------------------------------------

ATTACHMENT_PAGE = (
    '<html><body>'
    '<a href="/tr/sirket-bilgileri/ozet/abc123">THYAO</a>'
    '<a class="block pl-6" href="https://www.kap.org.tr/tr/api/file/download/4028aaa">Ek.xlsx</a>'
    '<a class="block pl-6" href="https://www.kap.org.tr/tr/api/file/download/4028bbb">Faaliyet Raporu.pdf</a>'
    '</body></html>'
)


def test_find_pdf_attachment_prefers_pdf_links():
    assert _find_pdf_attachment(ATTACHMENT_PAGE) == 'https://www.kap.org.tr/tr/api/file/download/4028bbb'


def test_find_pdf_attachment_resolves_relative_links():
    html = '<a href="/tr/api/file/download/4028ccc">x.pdf</a>'
    assert _find_pdf_attachment(html) == 'https://www.kap.org.tr/tr/api/file/download/4028ccc'


def test_find_pdf_attachment_none_when_absent():
    assert _find_pdf_attachment('<html><a href="/tr/foo">x</a></html>') is None


def test_save_operating_review_writes_pdfs(thyao, kap, make_response, tmp_path):
    disclosures = [{'disclosureIndex': 7, 'year': 2026, 'ruleType': '9 Aylık'}]
    kap.request.side_effect = [
        make_response(text=ATTACHMENT_PAGE),
        make_response(headers={'Content-Type': 'application/pdf'}, content=b'%PDF-1.7 test'),
    ]
    with patch.object(thyao, 'get_historical_disclosure_list', return_value=disclosures) as hist:
        result = thyao.save_operating_review(output_dir=tmp_path / "reports")

    assert hist.call_args.kwargs['subject'] == OPERATING_REVIEW_SUBJECT
    saved = tmp_path / "reports" / "TürkHavaYolları_20269Aylık.pdf"
    assert saved.read_bytes() == b'%PDF-1.7 test'
    assert result['20269Aylık']['filename'] == str(saved)
    assert thyao.operating_reports is result


def _java_byte_array(payload: bytes) -> bytes:
    """What KAP's /api/file/download endpoint actually sends (captured 2026-12)."""
    return (bytes.fromhex("aced0005757200025b42acf317f8060854e0020000" "7870")
            + struct.pack(">i", len(payload)) + payload)


def test_unwrap_java_byte_array():
    assert _unwrap_java_byte_array(_java_byte_array(b"%PDF-1.7 hello")) == b"%PDF-1.7 hello"


def test_unwrap_java_byte_array_passes_through_plain_bytes():
    assert _unwrap_java_byte_array(b"%PDF-1.7 plain") == b"%PDF-1.7 plain"
    truncated = _java_byte_array(b"%PDF-1.7 hello")[:-3]
    assert _unwrap_java_byte_array(truncated) == truncated


def test_save_operating_review_unwraps_kap_attachments(thyao, kap, make_response, tmp_path):
    disclosures = [{'disclosureIndex': 7, 'year': 2026, 'ruleType': '9 Aylık'}]
    kap.request.side_effect = [
        make_response(text=ATTACHMENT_PAGE),
        make_response(headers={'Content-Type': 'application/pdf'}, content=_java_byte_array(b'%PDF-1.7 real')),
    ]
    with patch.object(thyao, 'get_historical_disclosure_list', return_value=disclosures):
        result = thyao.save_operating_review(output_dir=tmp_path)
    with open(result['20269Aylık']['filename'], 'rb') as f:
        assert f.read() == b'%PDF-1.7 real'


def test_save_operating_review_skips_non_pdf(thyao, kap, make_response, tmp_path):
    disclosures = [{'disclosureIndex': 7, 'year': 2026, 'ruleType': 'Yıllık'}]
    kap.request.side_effect = [
        make_response(text=ATTACHMENT_PAGE),
        make_response(headers={'Content-Type': 'application/pdf'}, content=b'<html>error</html>'),
    ]
    with patch.object(thyao, 'get_historical_disclosure_list', return_value=disclosures):
        result = thyao.save_operating_review(output_dir=tmp_path)
    assert result['2026Yıllık']['filename'] is None
    assert list(tmp_path.iterdir()) == []


def test_save_operating_review_skips_missing_attachment(thyao, kap, make_response, tmp_path):
    disclosures = [{'disclosureIndex': 7, 'year': 2026, 'ruleType': 'Yıllık'}]
    kap.request.return_value = make_response(text='<html></html>')
    with patch.object(thyao, 'get_historical_disclosure_list', return_value=disclosures):
        result = thyao.save_operating_review(output_dir=tmp_path)
    assert result['2026Yıllık']['filename'] is None
    assert list(tmp_path.iterdir()) == []


# ---------------------------------------------------------------------------
# get_disclosures
# ---------------------------------------------------------------------------

def test_get_disclosures(thyao, kap, make_response):
    kap.request.return_value = make_response([{'disclosureBasic': {'title': 'Faaliyet Raporu'}}])
    assert thyao.get_disclosures('FAR') == [{'title': 'Faaliyet Raporu'}]
    assert kap.request.call_args[0][1].endswith('/tr/api/company-detail/disclosures/FAR/abc123')


def test_get_disclosures_rejects_unknown_type(thyao, kap):
    with pytest.raises(ValueError, match="Invalid disclosure_type"):
        thyao.get_disclosures('NOPE')
    kap.request.assert_not_called()

from __future__ import annotations

import importlib
import logging
import struct
from datetime import date, datetime, timezone
from unittest.mock import patch

import pytest

import pykap
from pykap.disclosures import MAX_QUERY_RESULTS

# Patch the module object (see the note in tests/bist/test_BISTCompany.py).
disclosures_module = importlib.import_module("pykap.disclosures")
company_module = importlib.import_module("pykap.bist.BISTCompany")

TODAY = date(2026, 12, 18)
REAL_TODAY = disclosures_module._today


@pytest.fixture(autouse=True)
def fixed_today():
    with patch.object(disclosures_module, "_today", return_value=TODAY):
        yield


def _sent_json(kap, call_no=0):
    return kap.request.call_args_list[call_no].kwargs["json"]


def _item(index: int, day: date, cls: str = "ODA") -> dict:
    """A disclosure as KAP's search lists it (the fields pykap relies on)."""
    return {
        "disclosureIndex": index,
        "publishDate": day.strftime("%d.%m.%Y") + " 10:00:00",
        "disclosureClass": cls,
        "kapTitle": "TEST A.Ş.",
    }


def _full_result(days: list[date], first_index: int = 10_000) -> list[dict]:
    """Exactly MAX_QUERY_RESULTS disclosures spread over ``days`` (newest first)."""
    per_day = -(-MAX_QUERY_RESULTS // len(days))
    items = [_item(first_index - n, days[min(n // per_day, len(days) - 1)]) for n in range(MAX_QUERY_RESULTS)]
    assert len(items) == MAX_QUERY_RESULTS
    return items


# ---------------------------------------------------------------------------
# get_disclosure_list
# ---------------------------------------------------------------------------

def test_disclosure_list_defaults_to_today_across_all_members(kap, make_response):
    kap.request.return_value = make_response([_item(1, TODAY)])
    assert pykap.get_disclosure_list() == [_item(1, TODAY)]

    method, url = kap.request.call_args[0]
    assert (method, url) == ("POST", "https://www.kap.org.tr/tr/api/disclosure/members/byCriteria")
    body = _sent_json(kap)
    assert (body["fromDate"], body["toDate"]) == ("2026-12-18", "2026-12-18")
    assert body["mkkMemberOidList"] == []
    assert body["disclosureClass"] == ""
    assert body["subjectList"] == []


def test_disclosure_list_from_a_day_until_today(kap, make_response):
    kap.request.return_value = make_response([])
    pykap.get_disclosure_list("2026-12-01")
    body = _sent_json(kap)
    assert (body["fromDate"], body["toDate"]) == ("2026-12-01", "2026-12-18")


@pytest.mark.parametrize("given, sent", [("FR", "FR"), ("oda", "ODA"), ("DG", "DG"), ("DKB", "DUY"), (None, "")])
def test_disclosure_list_classes(kap, make_response, given, sent):
    kap.request.return_value = make_response([])
    pykap.get_disclosure_list(disclosure_class=given)
    assert _sent_json(kap)["disclosureClass"] == sent


def test_disclosure_list_rejects_unknown_class(kap):
    with pytest.raises(ValueError, match="Invalid disclosure class"):
        pykap.get_disclosure_list(disclosure_class="XYZ")
    kap.request.assert_not_called()


def test_disclosure_list_subjects(kap, make_response):
    kap.request.return_value = make_response([])
    pykap.get_disclosure_list(subject="financial report")
    assert _sent_json(kap)["subjectList"] == ["4028328c594bfdca01594c0af9aa0057"]
    with pytest.raises(ValueError, match="Invalid subject"):
        pykap.get_disclosure_list(subject="not an oid")


def test_disclosure_list_tickers(kap, make_response):
    ids = {"THYAO": {"company_id": "a" * 32}, "AKBNK": {"company_id": "b" * 32}}
    kap.request.return_value = make_response([])
    with patch.object(disclosures_module, "get_general_info", side_effect=ids.get):
        pykap.get_disclosure_list(tickers=["THYAO", "AKBNK"])
        assert _sent_json(kap)["mkkMemberOidList"] == ["a" * 32, "b" * 32]
        with pytest.raises(ValueError, match="NOPE"):
            pykap.get_disclosure_list(tickers="NOPE")


def test_disclosure_list_rejects_reversed_dates(kap):
    with pytest.raises(ValueError, match="after todate"):
        pykap.get_disclosure_list("2026-12-18", "2026-12-01")


def test_disclosure_list_splits_long_ranges(kap, make_response):
    kap.request.side_effect = [make_response([_item(2, TODAY)]), make_response([_item(1, date(2025, 1, 5))])]
    result = pykap.get_disclosure_list("2025-01-01", "2026-12-18")
    windows = [(_sent_json(kap, n)["fromDate"], _sent_json(kap, n)["toDate"]) for n in range(2)]
    assert windows == [("2025-12-18", "2026-12-18"), ("2025-01-01", "2025-12-17")]
    assert [d["disclosureIndex"] for d in result] == [2, 1]


def test_full_results_are_followed_by_a_query_for_older_days(kap, make_response):
    """KAP silently keeps only the newest 2000 matches of a query."""
    full = _full_result([date(2026, 12, 18), date(2026, 12, 17), date(2026, 12, 16)])
    cut_day = [d for d in full if d["publishDate"].startswith("16.12.2026")]
    older = cut_day + [_item(n, date(2026, 12, 16)) for n in (50, 49)] + [_item(48, date(2026, 12, 15))]
    kap.request.side_effect = [make_response(full), make_response(older)]

    result = pykap.get_disclosure_list("2026-12-01", "2026-12-18")

    second = _sent_json(kap, 1)
    assert (second["fromDate"], second["toDate"]) == ("2026-12-01", "2026-12-16")
    indexes = [d["disclosureIndex"] for d in result]
    assert len(indexes) == len(set(indexes)) == MAX_QUERY_RESULTS + 3
    assert indexes[-3:] == [50, 49, 48]  # still newest first


def test_full_single_day_warns(kap, make_response, caplog):
    kap.request.return_value = make_response(_full_result([TODAY]))
    with caplog.at_level(logging.WARNING, logger="pykap.disclosures"):
        result = pykap.get_disclosure_list()
    assert len(result) == MAX_QUERY_RESULTS
    assert kap.request.call_count == 1
    assert "maximum of 2000" in caplog.text


def test_company_history_also_follows_full_results(kap, make_response):
    """BISTCompany.get_historical_disclosure_list shares the search."""
    full = _full_result([date(2026, 12, 18), date(2026, 12, 17)])
    cut_day = [d for d in full if d["publishDate"].startswith("17.12.2026")]
    kap.request.side_effect = [make_response(full), make_response(cut_day + [_item(1, date(2026, 11, 2))])]
    info = {"ticker": "THYAO", "name": "THY", "summary_page": "", "city": "", "auditor": "", "company_id": "c" * 32}
    with patch.object(company_module, "get_general_info", return_value=info):
        company = pykap.BISTCompany("THYAO")
    result = company.get_historical_disclosure_list("2026-11-01", "2026-12-18", disclosure_type=None, subject=None)
    assert _sent_json(kap, 1)["toDate"] == "2026-12-17"
    assert _sent_json(kap, 1)["mkkMemberOidList"] == ["c" * 32]
    assert len(result) == MAX_QUERY_RESULTS + 1


# ---------------------------------------------------------------------------
# get_disclosure
# ---------------------------------------------------------------------------

def _lang_cell(lang: str, text: str) -> str:
    style = "table-cell" if lang == "tr" else "none"
    return (f'<td class="taxonomy-context-value-summernote multi-language-content content-{lang}" colspan="2" '
            f'style="display: {style};"><div><div><div class="text-block-value">{text}</div></div></div></td>')


# The shape of a material event disclosure's body (KAP, December 2026), trimmed.
ODA_BODY = (
    '<table class="financial-table tbl_oda-10000_Material-Event-Disclosure-General"><tbody>'
    '<tr><td class="taxonomy-dimensional-header-cell col-index-3 multi-language-content content-tr report-lang-header">'
    '<div class="content-tr">Türkçe</div><div class="content-en">Turkish</div></td>'
    '<td class="taxonomy-dimensional-header-cell col-index-4 multi-language-content content-en report-lang-header">'
    '<div class="content-tr">İngilizce</div><div class="content-en">English</div></td></tr>'
    '<tr><td class="taxonomy-field-name-cell"><div class="taxonomy-field-name">oda_UpdateAnnouncementFlag|</div></td>'
    '<td class="taxonomy-field-title">Güncelleme mi?</td>'
    '<td class="taxonomy-context-value col-order-class-3">Hayır (No)</td>'
    '<td class="taxonomy-context-value col-order-class-4">Hayır (No)</td></tr>'
    '<tr><td class="taxonomy-field-name-cell"><div class="taxonomy-field-name">oda_ExplanationTextBlock|</div></td>'
    '<td class="taxonomy-dimensional-context-cell"></td>'
    + _lang_cell("tr", "<p>Yönetim kurulumuz toplandı.</p><p>Karar ekte.</p>")
    + _lang_cell("en", "<p>Our board met.</p><p>The resolution is attached.</p>")
    + '</tr></tbody></table>'
)


def _detail(body=(ODA_BODY,), attachments=()) -> list:
    return [{
        "disclosure": {
            "disclosureBasic": {
                "disclosureIndex": 1713960,
                "title": "Özel Durum Açıklaması (Genel)",
                "companyTitle": "TEST MAĞAZACILIK A.Ş.",
                "stockCode": "TEST",
                "disclosureClass": "ODA",
                "publishDate": "2026.12.18 22:54:24",
            },
            "disclosureDetail": {"memberType": "IGS"},
        },
        "disclosureBody": list(body),
        "attachments": list(attachments),
    }]


ATTACHMENTS = [
    {"objId": "4028aaa", "fileName": "Bağımsızlık beyanı.pdf", "fileExtension": "pdf"},
    {"objId": "4028bbb", "fileName": "Bağımsızlık beyanı.pdf", "fileExtension": "pdf"},
    {"objId": "4028ccc", "fileName": "../Özgeçmiş:2026?.pdf", "fileExtension": "pdf"},
]


def test_get_disclosure(kap, make_response):
    kap.request.return_value = make_response(_detail(attachments=ATTACHMENTS[:1]))
    d = pykap.get_disclosure(1713960)

    assert kap.request.call_args[0] == (
        "GET", "https://www.kap.org.tr/tr/api/notification/attachment-detail/1713960")
    assert d["disclosureIndex"] == 1713960
    assert d["stockCode"] == "TEST"
    assert d["publishDate"] == "18.12.2026 22:54:24"  # same format as the lists
    assert d["text"] == "Yönetim kurulumuz toplandı.\nKarar ekte."
    assert d["text_en"] == "Our board met.\nThe resolution is attached."
    assert d["attachments"] == [{
        "fileName": "Bağımsızlık beyanı.pdf", "fileExtension": "pdf", "objId": "4028aaa",
        "url": "https://www.kap.org.tr/tr/api/file/download/4028aaa",
    }]
    assert d["html"] == ODA_BODY


def test_get_disclosure_without_text_fields(kap, make_response):
    kap.request.return_value = make_response(_detail(body=("<table><tr><td>1</td></tr></table>", "<p>2</p>")))
    d = pykap.get_disclosure("1691983")
    assert d["text"] is None and d["text_en"] is None
    assert d["attachments"] == []
    assert d["html"] == "<table><tr><td>1</td></tr></table><p>2</p>"


def test_get_disclosure_unknown(kap, make_response):
    kap.request.return_value = make_response([])
    with pytest.raises(ValueError, match="no disclosure 42"):
        pykap.get_disclosure(42)


# ---------------------------------------------------------------------------
# download_attachments
# ---------------------------------------------------------------------------

def _java_byte_array(payload: bytes) -> bytes:
    """What KAP's /api/file/download endpoint sends (captured 2026-12)."""
    return (bytes.fromhex("aced0005757200025b42acf317f8060854e0020000" "7870")
            + struct.pack(">i", len(payload)) + payload)


def test_download_attachments(kap, make_response, tmp_path):
    kap.request.side_effect = [
        make_response(_detail(attachments=ATTACHMENTS)),
        make_response(content=_java_byte_array(b"%PDF one")),
        make_response(content=b"%PDF two"),
        make_response(content=_java_byte_array(b"%PDF three")),
    ]
    paths = pykap.download_attachments(1713960, tmp_path / "out")

    urls = [c[0][1] for c in kap.request.call_args_list[1:]]
    assert urls == [f"https://www.kap.org.tr/tr/api/file/download/{a['objId']}" for a in ATTACHMENTS]
    out = tmp_path / "out"
    assert paths == [str(out / "Bağımsızlık beyanı.pdf"), str(out / "Bağımsızlık beyanı_2.pdf"),
                     str(out / "_Özgeçmiş_2026_.pdf")]  # no "../", no dotfiles
    assert [open(p, "rb").read() for p in paths] == [b"%PDF one", b"%PDF two", b"%PDF three"]
    assert sorted(p.name for p in out.iterdir()) == sorted(p.rsplit("/", 1)[1] for p in paths)


def test_download_attachments_none(kap, make_response, tmp_path):
    kap.request.return_value = make_response(_detail())
    assert pykap.download_attachments(1713960, tmp_path) == []
    assert kap.request.call_count == 1


def test_today_is_the_date_in_istanbul():
    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):  # 22:30 UTC on 18 Dec is 01:30 on 19 Dec in Istanbul
            return datetime(2026, 12, 18, 22, 30, tzinfo=timezone.utc).astimezone(tz)

    with patch.object(disclosures_module, "datetime", Clock):
        assert REAL_TODAY() == date(2026, 12, 19)


# A text block as KAP renders some of them: its editor's dialogs and shortcut
# list left in the cell, next to the value (fund disclosure 1704954, 2026-12).
EDITOR_CELL = (
    '<td class="taxonomy-context-value-summernote multi-language-content content-{lang}">'
    '<div><div class="modal"><h4>Resim ekle</h4><p>Ctrl + Z Geri al</p><p>Summernote 0.6.16</p></div>'
    '<div><div class="text-block-value">{text}</div></div></div></td>'
)
EDITOR_BODY = (
    '<table><tr><td class="report-lang-header col-index-3 content-tr">Türkçe</td>'
    '<td class="report-lang-header col-index-4 content-en">İngilizce English</td></tr>'
    '<tr><td class="taxonomy-field-name-cell"><div class="taxonomy-field-name">oda_ExplanationTextBlock|</div></td>'
    + EDITOR_CELL.format(lang="tr", text="Fon'a İlişkin Kasım Ayı Portföy Dağılım Raporu ektedir.")
    + EDITOR_CELL.format(lang="en", text="")
    + "</tr></table>"
)


def test_get_disclosure_ignores_editor_markup(kap, make_response):
    kap.request.return_value = make_response(_detail(body=(EDITOR_BODY,)))
    d = pykap.get_disclosure(1704954)
    assert d["text"] == "Fon'a İlişkin Kasım Ayı Portföy Dağılım Raporu ektedir."
    assert d["text_en"] is None


def test_download_file(kap, make_response, tmp_path):
    kap.request.return_value = make_response(content=_java_byte_array(b"%PDF file"))
    url = "https://www.kap.org.tr/tr/api/file/download/4028328ca1fcb99301a28ab397e30199"
    assert pykap.download_file(url) == b"%PDF file"
    assert kap.request.call_args[0] == ("GET", url)

    saved = pykap.download_file("33E83438AC03023CE0530A4A622B5826", tmp_path / "docs" / "kid.pdf")
    assert saved == str(tmp_path / "docs" / "kid.pdf")
    assert open(saved, "rb").read() == b"%PDF file"
    assert kap.request.call_args[0][1].endswith("/tr/api/file/download/33E83438AC03023CE0530A4A622B5826")


def test_download_file_rejects_other_urls(kap):
    with pytest.raises(ValueError, match="Not a KAP file"):
        pykap.download_file("https://example.com/report.pdf")
    kap.request.assert_not_called()

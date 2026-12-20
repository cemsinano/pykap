from __future__ import annotations

import importlib
import json
from datetime import date
from unittest.mock import patch

import pytest

import pykap
from pykap import KAPRequestError, _nextjs

# Patch the module objects (see the note in tests/bist/test_BISTCompany.py).
funds_module = importlib.import_module("pykap.investment_funds.funds")
disclosures_module = importlib.import_module("pykap.disclosures")

TODAY = date(2026, 12, 18)
BASE = "https://www.kap.org.tr"


@pytest.fixture(autouse=True)
def fresh_state():
    """Empty the fund list cache and fix 'today' for every test."""
    funds_module._fund_cache.clear()
    with patch.object(funds_module, "_today", return_value=TODAY), \
            patch.object(disclosures_module, "_today", return_value=TODAY):
        yield
    funds_module._fund_cache.clear()


def _fund(code, oid, fund_type="YF", state="Y", founder="A1 CAPİTAL PORTFÖY YÖNETİMİ A.Ş."):
    """A fund as KAP's /api/fund/criteria lists it (captured 2026-12, trimmed)."""
    return {
        "fundOid": oid, "fundName": f"{code} FONU", "fundCode": code, "fundType": fund_type,
        "fundClass": "DG", "fundExpiry": "VS", "fundState": state,
        "mkkMemberOid": "8acae2c494bafc93019566721bf70ddf" if state == "Y" else None,
        "title": founder if state == "Y" else None,
    }


AU1 = _fund("AU1", "a" * 32)
EAE = _fund("EAE", "e" * 32, fund_type="EYF", founder="AGESA HAYAT VE EMEKLİLİK A.Ş.")
DRS = _fund("DRS", "d" * 32, state="T")


class FakeKAP:
    """Answers the fund list endpoints from fixed lists; anything else from ``other``."""

    def __init__(self, make_response, lists: dict, other=None):
        self.make_response = make_response
        self.lists = lists
        self.other = list(other or [])
        self.calls: list[tuple[str, str, dict | None]] = []

    def __call__(self, method, url, **kwargs):
        self.calls.append((method, url, kwargs.get("json")))
        prefix = f"{BASE}/tr/api/fund/criteria/"
        if url.startswith(prefix):
            fund_type, state = url[len(prefix):].split("/")
            return self.make_response(self.lists.get((fund_type, state), []))
        return self.other.pop(0)

    def posts(self):
        return [body for method, _, body in self.calls if method == "POST"]


@pytest.fixture
def fake(kap, make_response):
    def install(lists=None, other=None):
        lists = {("YF", "Y"): [AU1], ("EYF", "Y"): [EAE], ("YF", "T"): [DRS]} if lists is None else lists
        fake = FakeKAP(make_response, lists, other)
        kap.request.side_effect = fake
        return fake
    return install


def _item(index, published, code="AU1"):
    return {"disclosureIndex": index, "publishDate": published, "fundCode": code, "disclosureClass": "DG"}


# ---------------------------------------------------------------------------
# get_fund_list
# ---------------------------------------------------------------------------

def test_fund_list_one_type(fake):
    kap = fake()
    funds = pykap.get_fund_list("yf")
    assert [c[1] for c in kap.calls] == [f"{BASE}/tr/api/fund/criteria/YF/Y"]
    assert funds == [{
        "code": "AU1", "name": "AU1 FONU", "fund_type": "YF",
        "founder": "A1 CAPİTAL PORTFÖY YÖNETİMİ A.Ş.", "founder_id": "8acae2c494bafc93019566721bf70ddf",
        "fund_id": "a" * 32, "active": True,
        "summary_page": f"{BASE}/tr/fon-bilgileri/ozet/{'a' * 32}",
    }]


def test_fund_list_with_liquidated_and_all_types(fake):
    kap = fake()
    funds = pykap.get_fund_list(include_liquidated=True)
    assert len(kap.calls) == 2 * len(pykap.FUND_TYPES)
    assert [(f["code"], f["active"]) for f in funds] == [("AU1", True), ("DRS", False), ("EAE", True)]


def test_fund_list_rejects_unknown_type(fake):
    kap = fake()
    with pytest.raises(ValueError, match="Invalid fund_type"):
        pykap.get_fund_list("XYZ")
    assert kap.calls == []


def test_fund_list_returns_copies(fake):
    fake()
    pykap.get_fund_list("YF")[0]["name"] = "changed"
    assert pykap.Fund("AU1").name == "AU1 FONU"


# ---------------------------------------------------------------------------
# Fund
# ---------------------------------------------------------------------------

def test_fund_lookup(fake):
    kap = fake()
    fund = pykap.Fund("au1")
    assert repr(fund) == "Fund('AU1')"
    assert (fund.code, fund.fund_type, fund.fund_id, fund.active) == ("AU1", "YF", "a" * 32, True)
    assert fund.founder == "A1 CAPİTAL PORTFÖY YÖNETİMİ A.Ş."
    assert len(kap.calls) == 1  # mutual funds are searched first

    pykap.Fund("AU1")
    assert len(kap.calls) == 1  # cached


def test_fund_lookup_finds_liquidated_funds_after_active_ones(fake):
    kap = fake()
    fund = pykap.Fund("DRS")
    assert fund.active is False
    urls = [c[1] for c in kap.calls]
    assert all(u.endswith("/Y") for u in urls[:len(pykap.FUND_TYPES)])
    assert urls[-1] == f"{BASE}/tr/api/fund/criteria/YF/T"


def test_fund_lookup_unknown(fake):
    fake()
    with pytest.raises(ValueError, match="not found"):
        pykap.Fund("NOPE")


def test_fund_disclosure_list(fake, make_response):
    kap = fake(other=[make_response([_item(2, "02.12.2026 09:55:49")])])
    result = pykap.Fund("AU1").get_disclosure_list()
    assert result == [_item(2, "02.12.2026 09:55:49")]
    method, url, body = kap.calls[-1]
    assert (method, url) == ("POST", f"{BASE}/tr/api/disclosure/funds/byCriteria")
    assert (body["fromDate"], body["toDate"]) == ("2025-12-18", "2026-12-18")  # last 365 days
    assert body["fundTypeList"] == ["YF"]
    assert body["fundOidList"] == ["a" * 32]
    assert body["passiveFundOidList"] == []
    assert (body["disclosureClass"], body["subjectList"]) == ("", [])


def test_liquidated_fund_disclosures_use_the_passive_list(fake, make_response):
    kap = fake(other=[make_response([])])
    pykap.Fund("DRS").get_disclosure_list("2025-01-01", "2025-12-31")
    body = kap.posts()[-1]
    assert body["fundOidList"] == []
    assert body["passiveFundOidList"] == ["d" * 32]


def test_fund_disclosure_subjects(fake, make_response):
    kap = fake(other=[make_response([])])
    fund = pykap.Fund("AU1")
    fund.get_disclosure_list(subject="portfolio report", disclosure_class="dkb")
    body = kap.posts()[-1]
    assert body["subjectList"] == ["8aca490d502e34b801502e380044002b"]
    assert body["disclosureClass"] == "DUY"
    # Company subject names mean nothing for funds.
    with pytest.raises(ValueError, match=r"funds=True"):
        fund.get_disclosure_list(subject="financial report")


# ---------------------------------------------------------------------------
# get_fund_disclosure_list
# ---------------------------------------------------------------------------

def test_fund_feed_defaults_to_today_for_all_funds(fake, make_response):
    kap = fake(other=[make_response([_item(1, "18.12.2026 23:02:19", "MYI")])])
    assert len(pykap.get_fund_disclosure_list()) == 1
    body = kap.posts()[0]
    assert (body["fromDate"], body["toDate"]) == ("2026-12-18", "2026-12-18")
    assert (body["fundTypeList"], body["fundOidList"], body["passiveFundOidList"]) == ([], [], [])
    assert len(kap.calls) == 1  # no fund lists needed


def test_fund_feed_by_type(fake, make_response):
    kap = fake(other=[make_response([])])
    pykap.get_fund_disclosure_list("2026-12-01", fund_type="byf")
    assert kap.posts()[0]["fundTypeList"] == ["BYF"]


def test_fund_feed_mixed_types_are_queried_apart_and_merged(fake, make_response):
    """KAP uses only the first fund type of a query, so each type gets its own."""
    yf = [_item(5, "18.12.2026 10:00:00"), _item(3, "01.12.2026 10:00:00"), _item(2, "20.11.2026 10:00:00", "DRS")]
    eyf = [_item(4, "05.12.2026 10:00:00", "EAE"), _item(1, "02.11.2026 10:00:00", "EAE")]
    kap = fake(other=[make_response(yf), make_response(eyf)])

    result = pykap.get_fund_disclosure_list("2026-11-01", "2026-12-18", funds=["AU1", "EAE", "DRS"])

    bodies = kap.posts()
    assert [b["fundTypeList"] for b in bodies] == [["YF"], ["EYF"]]
    assert (bodies[0]["fundOidList"], bodies[0]["passiveFundOidList"]) == (["a" * 32], ["d" * 32])
    assert bodies[1]["fundOidList"] == ["e" * 32]
    assert [d["disclosureIndex"] for d in result] == [5, 4, 3, 2, 1]


def test_fund_feed_type_mismatch(fake):
    fake()
    with pytest.raises(ValueError, match="EAE is of type EYF, not YF"):
        pykap.get_fund_disclosure_list(fund_type="YF", funds="EAE")


def test_fund_feed_follows_full_results(fake, make_response):
    full = [_item(10_000 - n, ("18.12.2026" if n < 1500 else "17.12.2026") + " 10:00:00")
            for n in range(disclosures_module.MAX_QUERY_RESULTS)]
    cut_day = [d for d in full if d["publishDate"].startswith("17.12")]
    kap = fake(other=[make_response(full), make_response(cut_day + [_item(1, "01.12.2026 10:00:00")])])
    result = pykap.get_fund_disclosure_list("2026-12-01", "2026-12-18")
    assert kap.posts()[1]["toDate"] == "2026-12-17"
    assert len(result) == disclosures_module.MAX_QUERY_RESULTS + 1


# ---------------------------------------------------------------------------
# Fund details and documents
# ---------------------------------------------------------------------------

def _page(**props) -> str:
    """A Next.js page whose flight data carries ``props``, the way KAP's does:
    a reference string first, then the value, split over two chunks."""
    text = "".join(f'"{k}":"$37:props:{k}",' for k in props)
    text += "".join(f'"{k}":{json.dumps(v, ensure_ascii=False)},' for k, v in props.items())
    half = len(text) // 2
    return "<html><body>" + "".join(
        f"<script>self.__next_f.push([1,{json.dumps(part)}])</script>" for part in (text[:half], text[half:])
    ) + "</body></html>"


FUND_DETAIL = [  # from AU1's page (2026-12), trimmed
    {"itemName": "ISIN Code", "itemKey": "kpy81_acc1_ISIN", "value": "TRYA1PS00083"},
    {"itemName": "Liquidation Date of Fund", "itemKey": "kpy81_acc1_fon_tasfiye_tarih", "value": ""},
    {"itemName": "Establisment Date", "itemKey": "kpy81_acc1_kurulus_tarihi", "value": "20260206000000"},
    {"itemName": "Fund Volume", "itemKey": "kpy81_acc1_fon_tutari", "value": "10000000000"},
    {"itemName": "Investment Strategy of Fund", "itemKey": "kpy81_acc1_fon_amaci",
     "value": "<p>Fon toplam değerinin en az %80'i</p><p>altına yatırılır.</p>"},
    {"itemName": "Fund Manager", "itemKey": "kpy81_acc3_fon_mudur",
     "value": [{"adSoyad": "KADİR AYGÜN\t", "goreveAtanmaTarihi": None, "spTecrubesi": "30"}]},
    {"itemName": "Fund Benchmark", "itemKey": "kpy81_acc1_fon_karsilastirma_2",
     "value": [{"karsilastirmaOlcutu": {"key": "676", "text": "BIST-KYD ALTIN"}, "karsilastirmaOlcutununOrani": "95"}]},
    {"itemName": "Fund Benchmark", "itemKey": "kpy81_acc1_fon_karsilastirma", "value": ""},
]


def test_fund_info(fake, make_response):
    kap = fake(other=[make_response(text=_page(fundDetail=FUND_DETAIL))])
    info = pykap.Fund("AU1").get_info()
    assert kap.calls[-1][1] == f"{BASE}/en/fon-bilgileri/genel/{'a' * 32}"
    assert info == {
        "ISIN Code": "TRYA1PS00083",
        "Liquidation Date of Fund": None,
        "Establisment Date": date(2026, 2, 6),
        "Fund Volume": "10000000000",
        "Investment Strategy of Fund": "Fon toplam değerinin en az %80'i\naltına yatırılır.",
        "Fund Manager": [{"adSoyad": "KADİR AYGÜN", "goreveAtanmaTarihi": None, "spTecrubesi": "30"}],
        "Fund Benchmark": [{"karsilastirmaOlcutu": "BIST-KYD ALTIN", "karsilastirmaOlcutununOrani": "95"}],
    }


def test_fund_info_in_turkish(fake, make_response):
    kap = fake(other=[make_response(text=_page(fundDetail=[]))])
    assert pykap.Fund("AU1").get_info(lang="tr") == {}
    assert kap.calls[-1][1] == f"{BASE}/tr/fon-bilgileri/genel/{'a' * 32}"


def test_fund_info_page_changed(fake, make_response):
    fake(other=[make_response(text="<html>no data</html>")])
    with pytest.raises(KAPRequestError, match="no fund details"):
        pykap.Fund("AU1").get_info()


FUND_DOCUMENTS = {  # from AU1's page (2026-12), trimmed
    "IZAHNAME": [{"fileOid": "4028328d998eebe8019a1571fb10300c", "disclosureIndex": 1507684,
                  "fileName": "A1 Capital Portföy Altın Fonu İzahname.pdf", "extension": "pdf", "processName": "IZH"}],
    "TANITIM_FORMU": [],
    "BILGI_FORMU": [{"fileOid": "33E83438AC03023CE0530A4A622B5826", "disclosureIndex": 364750,
                     "fileName": "AU1.pdf", "extension": "pdf"}],
    "NEW_KIND": [{"fileOid": "4028328d998eebe8019a1571ff1c3016", "fileName": "x.pdf", "extension": "pdf"}],
}


def test_fund_documents(fake, make_response):
    kap = fake(other=[make_response(text=_page(generalInfo={"fundCode": "AU1"}, fundDocuments=FUND_DOCUMENTS))])
    documents = pykap.Fund("AU1").get_documents()
    assert kap.calls[-1][1] == f"{BASE}/tr/fon-bilgileri/ozet/{'a' * 32}"
    assert documents == [
        {"document": "prospectus", "fileName": "A1 Capital Portföy Altın Fonu İzahname.pdf", "fileExtension": "pdf",
         "disclosureIndex": 1507684, "url": f"{BASE}/tr/api/file/download/4028328d998eebe8019a1571fb10300c"},
        {"document": "investor information form", "fileName": "AU1.pdf", "fileExtension": "pdf",
         "disclosureIndex": 364750, "url": f"{BASE}/tr/api/file/download/33E83438AC03023CE0530A4A622B5826"},
        {"document": "new_kind", "fileName": "x.pdf", "fileExtension": "pdf",
         "disclosureIndex": None, "url": f"{BASE}/tr/api/file/download/4028328d998eebe8019a1571ff1c3016"},
    ]


def test_fund_documents_page_changed(fake, make_response):
    fake(other=[make_response(text=_page(generalInfo={}))])
    with pytest.raises(KAPRequestError, match="no document list"):
        pykap.Fund("AU1").get_documents()


# ---------------------------------------------------------------------------
# Next.js flight data
# ---------------------------------------------------------------------------

def test_flight_data_keeps_escaped_quotes_and_brackets():
    text = 'a "quoted"]) value'
    html = f"<script>self.__next_f.push([1,{json.dumps(text)}])</script><script>self.__next_f.push([1,\"!\"])</script>"
    assert _nextjs.flight_data(html) == text + "!"


def test_find_json_skips_references_and_broken_values():
    data = '"x":"$12:props:x","x":[1, {"a": ', ' "x":{"b": [2]}'
    assert _nextjs.find_json("".join(data), "x") == {"b": [2]}
    assert _nextjs.find_json('"y":1', "y") is None

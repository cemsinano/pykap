from __future__ import annotations

import json
from unittest.mock import patch

import pandas as pd
import pytest

from pykap.get_bist_companies import get_bist_companies

MINIMAL_COMPANIES = [
    {
        'ticker': 'THYAO',
        'name': 'Türk Hava Yolları',
        'summary_page': 'https://www.kap.org.tr/tr/sirket/123',
        'city': 'İstanbul',
        'auditor': 'KPMG',
    }
]

MINIMAL_JSON_BYTES = json.dumps(MINIMAL_COMPANIES, ensure_ascii=False).encode('utf-8')

# Minimal Next.js streaming HTML that mimics the KAP site's embedded company data.
# AEFES has a null cityName and SKBNK lists two share classes: both broke the
# pre-0.3 regex-based scraper.
_COMPANY_DATA = json.dumps([
    {"mkkMemberOid": "abc123", "kapMemberTitle": "Türk Hava Yolları",
     "relatedMemberTitle": "KPMG", "stockCode": "THYAO", "cityName": "İstanbul",
     "relatedMemberOid": "aud001", "kapMemberType": "IGS"},
    {"mkkMemberOid": "def456", "kapMemberTitle": "Anadolu Efes",
     "relatedMemberTitle": "PwC", "stockCode": "AEFES", "cityName": None,
     "relatedMemberOid": "aud002", "kapMemberType": "IGS"},
    {"mkkMemberOid": "ghi789", "kapMemberTitle": "Şekerbank",
     "relatedMemberTitle": "DRT", "stockCode": "SEK, SKBNK", "cityName": None,
     "relatedMemberOid": "aud003", "kapMemberType": "IGS"},
], ensure_ascii=False, separators=(',', ':'))
MINIMAL_HTML = (
    '<html><body>'
    '<script>self.__next_f.push([1,'
    + json.dumps(
        f'4:["$","div",null,{{"children":["$L3a",null,{{"data":'
        f'[{{"code":"T","content":{_COMPANY_DATA}}}]}}]}}]'
    )
    + '])</script>'
    '</body></html>'
)


def test_get_bist_companies_offline_returns_dataframe():
    """With online=False and output_format='pandas_df', should return a DataFrame."""
    with patch('pkgutil.get_data', return_value=MINIMAL_JSON_BYTES):
        result = get_bist_companies(online=False, output_format='pandas_df')
    assert isinstance(result, pd.DataFrame)
    assert 'ticker' in result.columns


def test_get_bist_companies_offline_returns_dict():
    """With online=False and output_format='dict', should return a list of dicts."""
    with patch('pkgutil.get_data', return_value=MINIMAL_JSON_BYTES):
        result = get_bist_companies(online=False, output_format='dict')
    assert isinstance(result, list)
    assert len(result) == 1
    assert result[0]['ticker'] == 'THYAO'


def test_get_bist_companies_offline_returns_json():
    """With online=False and output_format='json', should return a JSON string."""
    with patch('pkgutil.get_data', return_value=MINIMAL_JSON_BYTES):
        result = get_bist_companies(online=False, output_format='json')
    assert isinstance(result, str)
    parsed = json.loads(result)
    assert isinstance(parsed, list)
    assert parsed[0]['ticker'] == 'THYAO'


def test_get_bist_companies_online_scrapes_kap(kap, make_response):
    """With online=True, should scrape the KAP page and return data."""
    kap.request.return_value = make_response(text=MINIMAL_HTML)

    result = get_bist_companies(online=True, output_format='dict')

    kap.request.assert_called_once()
    assert kap.request.call_args[0][1].endswith('/tr/bist-sirketler')
    by_ticker = {c['ticker']: c for c in result}
    thyao = by_ticker['THYAO']
    assert thyao['name'] == 'Türk Hava Yolları'
    assert thyao['city'] == 'İstanbul'
    assert thyao['auditor'] == 'KPMG'
    assert thyao['company_id'] == 'abc123'
    assert thyao['summary_page'] == 'https://www.kap.org.tr/tr/sirket-bilgileri/ozet/abc123'


def test_online_keeps_companies_with_null_fields(kap, make_response):
    """A null field (e.g. cityName) must not drop the company."""
    kap.request.return_value = make_response(text=MINIMAL_HTML)
    result = get_bist_companies(online=True, output_format='dict')
    aefes = next(c for c in result if c['ticker'] == 'AEFES')
    assert aefes['city'] is None
    assert aefes['company_id'] == 'def456'


def test_online_splits_multiple_share_classes(kap, make_response):
    """'SEK, SKBNK' should yield one entry per ticker sharing the company_id."""
    kap.request.return_value = make_response(text=MINIMAL_HTML)
    result = get_bist_companies(online=True, output_format='dict')
    tickers = [c['ticker'] for c in result]
    assert tickers == sorted(tickers) == ['AEFES', 'SEK', 'SKBNK', 'THYAO']
    assert {c['company_id'] for c in result if c['ticker'] in ('SEK', 'SKBNK')} == {'ghi789'}


def test_online_raises_when_page_layout_changes(kap, make_response):
    kap.request.return_value = make_response(text='<html><script>nothing here</script></html>')
    with pytest.raises(ValueError, match="site structure may have changed"):
        get_bist_companies(online=True, output_format='dict')


@pytest.mark.parametrize("online", [False, True])
def test_invalid_output_format_raises(kap, online):
    with pytest.raises(ValueError, match="output_format"):
        get_bist_companies(online=online, output_format='csv')
    kap.request.assert_not_called()


def test_bundled_data_is_well_formed():
    """The shipped snapshot should have every field for every company."""
    data = get_bist_companies(output_format='dict')
    assert len(data) > 500
    keys = {'ticker', 'name', 'summary_page', 'city', 'auditor', 'company_id'}
    for c in data:
        assert set(c) == keys
        assert c['ticker'] and c['company_id']
        assert c['summary_page'].endswith(c['company_id'])
    assert len({c['ticker'] for c in data}) == len(data)

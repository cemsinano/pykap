from __future__ import annotations

import requests
import pytest

from pykap.search_companies import search_companies


_SAMPLE_API_RESPONSE = [
    {"category": "combined", "results": []},
    {"category": "subjects", "results": []},
    {
        "category": "companyOrFunds",
        "results": [
            {
                "searchValue": "TÜRK HAVA YOLLARI A.O.",
                "searchType": "C",
                "actionKey": "companyFundAction",
                "memberOrFundOid": "4028e4a140f2ed720140f376bebb01a7",
                "subjectOid": None,
                "marketOid": None,
                "discType": None,
                "year": -1,
                "period": -1,
                "cmpOrFundCode": "thyao",
                "indexList": None,
            }
        ],
    },
]

_FUND_API_RESPONSE = [
    {"category": "combined", "results": []},
    {"category": "subjects", "results": []},
    {
        "category": "companyOrFunds",
        "results": [
            {
                "searchValue": "SOME FUND",
                "searchType": "F",   # fund, not company
                "memberOrFundOid": "abc",
                "cmpOrFundCode": "sfnd",
            }
        ],
    },
]


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------

def test_search_companies_returns_filtered_list(kap, make_response):
    """Should return a list of company dicts (searchType == 'C') with correct keys."""
    kap.request.return_value = make_response(_SAMPLE_API_RESPONSE)
    result = search_companies("THYAO")

    assert isinstance(result, list)
    assert len(result) == 1
    company = result[0]
    assert company["name"] == "TÜRK HAVA YOLLARI A.O."
    assert company["ticker"] == "THYAO"
    assert company["company_id"] == "4028e4a140f2ed720140f376bebb01a7"


def test_search_companies_ticker_is_uppercased(kap, make_response):
    """Ticker should always be returned in uppercase regardless of API casing."""
    kap.request.return_value = make_response(_SAMPLE_API_RESPONSE)
    result = search_companies("thyao")

    assert result[0]["ticker"] == "THYAO"


def test_search_companies_filters_out_funds(kap, make_response):
    """Results with searchType != 'C' (e.g. funds) should be excluded."""
    kap.request.return_value = make_response(_FUND_API_RESPONSE)
    result = search_companies("sfnd")

    assert result == []


def test_search_companies_empty_results(kap, make_response):
    """Should return an empty list when companyOrFunds has no results."""
    empty_response = [
        {"category": "combined", "results": []},
        {"category": "subjects", "results": []},
        {"category": "companyOrFunds", "results": []},
    ]
    kap.request.return_value = make_response(empty_response)
    result = search_companies("XYZNOTFOUND")

    assert result == []


def test_search_companies_missing_category_returns_empty(kap, make_response):
    """If the companyOrFunds category is absent from the response, return empty list."""
    sparse_response = [
        {"category": "combined", "results": []},
    ]
    kap.request.return_value = make_response(sparse_response)
    result = search_companies("anything")

    assert result == []


def test_search_companies_network_failure_raises_connection_error(kap, make_response):
    """A requests.RequestException should be re-raised as ConnectionError."""
    kap.request.side_effect = requests.RequestException("timeout")
    with pytest.raises(ConnectionError, match="Failed to reach KAP search API"):
        search_companies("THYAO")

from __future__ import annotations

import importlib
from unittest.mock import patch

from pykap.bist_company_list import bist_company_list

# Patch the module object, not a dotted string: pykap re-exports functions under
# their module's name (pykap.get_general_info is both), and before Python 3.11
# mock.patch('pykap.get_general_info.x') resolves to the function, not the module.
bcl_module = importlib.import_module('pykap.bist_company_list')

MOCK_COMPANIES = [
    {'ticker': 'THYAO', 'name': 'Türk Hava Yolları', 'summary_page': 'https://www.kap.org.tr/tr/sirket/123', 'city': 'İstanbul', 'auditor': 'KPMG'},
    {'ticker': 'AKBNK', 'name': 'Akbank', 'summary_page': 'https://www.kap.org.tr/tr/sirket/456', 'city': 'İstanbul', 'auditor': 'Deloitte'},
]


def test_bist_company_list_returns_list():
    """bist_company_list() should return a plain Python list of strings."""
    with patch.object(bcl_module, 'get_bist_companies', return_value=MOCK_COMPANIES):
        result = bist_company_list()
    assert isinstance(result, list)
    assert all(isinstance(t, str) for t in result)


def test_bist_company_list_offline_uses_bundled_data(kap):
    """With online=False (default), no request may be sent to KAP."""
    with patch.object(bcl_module, 'get_bist_companies', return_value=MOCK_COMPANIES) as mock_gbc:
        bist_company_list(online=False)
    kap.request.assert_not_called()
    mock_gbc.assert_called_once_with(online=False, output_format='dict')


def test_bist_company_list_returns_tickers():
    """The returned list should contain the ticker strings from the mocked data."""
    with patch.object(bcl_module, 'get_bist_companies', return_value=MOCK_COMPANIES):
        result = bist_company_list()
    assert 'THYAO' in result
    assert 'AKBNK' in result
    assert len(result) == 2

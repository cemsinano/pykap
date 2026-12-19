from __future__ import annotations

from .get_bist_companies import get_bist_companies

__all__ = ["bist_company_list"]


def bist_company_list(online: bool = False) -> list[str]:
    """Return list of all BIST ticker symbols.

    Uses bundled data by default; pass ``online=True`` to fetch live from KAP.

    Args:
        online: When ``False`` (default) return tickers from the bundled JSON
            snapshot.  When ``True`` scrape the current list from KAP.

    Returns:
        A list of ticker symbol strings (e.g. ``['THYAO', 'AKBNK', ...]``).
    """
    c_dict = get_bist_companies(online=online, output_format='dict')
    return [c['ticker'] for c in c_dict]

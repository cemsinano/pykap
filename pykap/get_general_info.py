from __future__ import annotations

from .get_bist_companies import get_bist_companies

__all__ = ["get_general_info"]


def get_general_info(tick: str, online: bool = False) -> dict | None:
    """Return general info dict for a company by ticker, or None if not found.

    Args:
        tick: The ticker symbol to look up (e.g. ``'THYAO'``). Case-insensitive.
        online: When ``True``, fetch live data from KAP instead of using the
            bundled snapshot.  Defaults to ``False``.

    Returns:
        A dict with the keys ``ticker``, ``name``, ``summary_page``, ``city``,
        ``auditor`` and ``company_id``, or ``None`` if ``tick`` is not in the
        company list.
    """
    tick = tick.strip().upper()
    companies = get_bist_companies(online=online, output_format='dict')
    return next((c for c in companies if c['ticker'] == tick), None)

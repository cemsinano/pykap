from __future__ import annotations

import io
import json
import pkgutil
import re
import warnings

import pandas as pd
from bs4 import BeautifulSoup

from . import _http

__all__ = ["get_bist_companies", "get_mkkMemberOid"]

OUTPUT_FORMATS = ("pandas_df", "json", "dict")

SUMMARY_PAGE_URL = _http.BASE_URL + "/tr/sirket-bilgileri/ozet/{company_id}"

# Each company on the KAP listing page is a flat JSON object embedded in the
# Next.js payload. Match the whole object and json-decode it, rather than
# regex-matching individual fields: fields can be null (e.g. "cityName":null)
# and a field-by-field regex silently drops those companies.
_COMPANY_OBJECT_RE = re.compile(r'\{"mkkMemberOid":[^{}]*\}')


def _check_output_format(output_format: str) -> None:
    if output_format not in OUTPUT_FORMATS:
        raise ValueError(
            f"Invalid output_format {output_format!r}. Must be one of: {', '.join(OUTPUT_FORMATS)}"
        )


def _format(companies: list[dict], output_format: str) -> pd.DataFrame | str | list:
    if output_format == "dict":
        return companies
    as_json = json.dumps(companies, ensure_ascii=False, indent=4)
    if output_format == "json":
        return as_json
    return pd.read_json(io.StringIO(as_json))


def get_bist_companies(online: bool = False, output_format: str = 'pandas_df', **kwargs) -> pd.DataFrame | str | list:
    """Fetch the list of BIST-listed companies.

    By default (``online=False``) the function returns data from the bundled
    JSON snapshot shipped with the package, which avoids a network request.
    When ``online=True`` the data is scraped live from the KAP website and any
    extra keyword arguments are forwarded to :func:`_get_bist_companies`.

    Args:
        online: When ``False`` (default) use bundled data; when ``True``
            scrape live from KAP.
        output_format: Controls the return type.  Accepted values:

            - ``'pandas_df'`` — returns a :class:`pandas.DataFrame` (default)
            - ``'json'`` — returns a JSON-formatted string
            - ``'dict'`` — returns a plain Python list of dicts
        **kwargs: Additional keyword arguments forwarded to
            :func:`_get_bist_companies` when ``online=True``.

    Returns:
        Company data in the format specified by ``output_format``. Each
        company has the keys ``ticker``, ``name``, ``summary_page``,
        ``city``, ``auditor`` and ``company_id``.

    Raises:
        ValueError: If ``output_format`` is not one of the accepted values.
        KAPRequestError: If ``online=True`` and KAP cannot be reached.
    """
    _check_output_format(output_format)
    if online:
        return _get_bist_companies(output_format=output_format, **kwargs)
    raw = pkgutil.get_data(__name__, "data/bist_companies_general.json")
    if output_format == "pandas_df":
        return pd.read_json(io.StringIO(raw.decode("utf-8")))
    return _format(json.loads(raw), output_format)


def _parse_company_list(html: str) -> list[dict]:
    """Extract companies from the HTML of KAP's ``/tr/bist-sirketler`` page.

    A company with several share classes (``"stockCode": "SEK, SKBNK"``)
    yields one entry per ticker, all sharing the same ``company_id``.
    """
    soup = BeautifulSoup(html, "html.parser")
    scripts = [s.string for s in soup.find_all("script") if s.string]
    if not scripts:
        raise ValueError("Could not find company data in KAP page. The site structure may have changed.")
    raw_js = max(scripts, key=len)

    match = re.search(r'self\.__next_f\.push\(\[1,(".*")\]\)\s*$', raw_js, re.DOTALL)
    if not match:
        raise ValueError("Could not find company data in KAP page. The site structure may have changed.")
    content = json.loads(match.group(1))

    companies = []
    seen: set[str] = set()
    for m in _COMPANY_OBJECT_RE.finditer(content):
        try:
            item = json.loads(m.group(0))
        except ValueError:
            continue
        company_id = item.get("mkkMemberOid")
        for ticker in (t.strip() for t in (item.get("stockCode") or "").split(",")):
            if not ticker or ticker in seen:
                continue
            seen.add(ticker)
            companies.append({
                "ticker": ticker,
                "name": item.get("kapMemberTitle"),
                "summary_page": SUMMARY_PAGE_URL.format(company_id=company_id),
                "city": item.get("cityName"),
                "auditor": item.get("relatedMemberTitle"),
                "company_id": company_id,
            })

    if not companies:
        raise ValueError("Could not find company data in KAP page. The site structure may have changed.")
    companies.sort(key=lambda c: c["ticker"])
    return companies


def _get_bist_companies(
    output_format: str = 'pandas_df',
    local_jsoncopy: bool = False,
) -> pd.DataFrame | str | list:
    """Scrape the live BIST company list from KAP.

    Args:
        output_format: ``'pandas_df'`` (default), ``'json'`` or ``'dict'``.
        local_jsoncopy: When ``True``, also write the scraped data to
            ``./bist_companies_general.json`` in the current working directory.

    Returns:
        Company data in the format specified by ``output_format``.
    """
    _check_output_format(output_format)
    html = _http.get("/tr/bist-sirketler", what="fetch BIST company list from KAP").text
    companies = _parse_company_list(html)

    if local_jsoncopy:
        with open("./bist_companies_general.json", "w", encoding="utf-8") as f:
            json.dump(companies, f, ensure_ascii=False, indent=4)

    return _format(companies, output_format)


def get_mkkMemberOid(surl: str) -> str:
    """Deprecated: ``company_id`` is now included in every company record.

    Fetch the MKK member OID (company_id) from a company's KAP summary page.
    Kept for backwards compatibility; use
    ``pykap.get_general_info(ticker)['company_id']`` instead.
    """
    warnings.warn(
        "get_mkkMemberOid is deprecated and will be removed in a future release; "
        "use pykap.get_general_info(ticker)['company_id'] instead.",
        DeprecationWarning,
        stacklevel=2,
    )
    # Summary pages are now addressed by the OID itself.
    m = re.search(r"/ozet/([0-9A-Fa-f]{32})(?:[/?#]|$)", surl)
    if m:
        return m.group(1)
    html = _http.get(surl, what=f"fetch company summary page at {surl}").text
    m = re.search(r'"mkkMemberOid":"([0-9A-Fa-f]{32})"', html.replace('\\"', '"'))
    if not m:
        raise ValueError(f"Could not find company ID at {surl}")
    return m.group(1)

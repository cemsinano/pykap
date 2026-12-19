from __future__ import annotations

from . import _http

__all__ = ["search_companies"]


def search_companies(query: str) -> list[dict]:
    """Search BIST companies by name or ticker keyword using KAP's search API.

    Args:
        query: Search keyword (company name or ticker symbol).

    Returns:
        List of matching company dicts with keys: name, ticker, company_id.

    Raises:
        KAPRequestError: If the KAP API cannot be reached (a subclass of
            ``ConnectionError``).
    """
    response = _http.post(
        "/tr/api/search/combined",
        json={"keyword": query},
        what="reach KAP search API",
    )
    data = response.json()

    # The API returns a list of category objects; find the companyOrFunds category
    company_or_funds = []
    for category_obj in data:
        if category_obj.get("category") == "companyOrFunds":
            company_or_funds = category_obj.get("results", [])
            break

    return [
        {
            "name": item["searchValue"],
            "ticker": item["cmpOrFundCode"].upper(),
            "company_id": item["memberOrFundOid"],
        }
        for item in company_or_funds
        if item.get("searchType") == "C"
    ]

from __future__ import annotations

from . import _http

__all__ = ["get_disclosure_subjects", "VALID_DISCLOSURE_CLASSES"]

VALID_DISCLOSURE_CLASSES = {"FR", "ODA", "DG", "DKB"}

# KAP lists circuit-breaker and other regulatory notices as "DKB" but files
# their subjects under its internal code "DUY".
_KAP_CLASS_CODES = {"DKB": "DUY", "DUY": "DUY"}


def get_disclosure_subjects(disclosure_class: str = "FR", funds: bool = False) -> list[dict]:
    """Fetch the disclosure subjects of a disclosure class.

    Companies and investment funds have different subjects, with different
    OIDs: pass ``funds=True`` for the subjects of fund disclosures.

    Args:
        disclosure_class: Class code: 'FR' (financial reports), 'ODA'
            (material events), 'DG' (other) or 'DKB' (regulatory notices).
        funds: List fund subjects instead of company subjects.

    Returns:
        List of dicts with keys: disclosureClass, subject, subjectOid.

    Raises:
        KAPRequestError: If the KAP API cannot be reached (a subclass of
            ``ConnectionError``).
        ValueError: If an invalid disclosure_class is provided.
    """
    code = str(disclosure_class).strip().upper()
    if code not in VALID_DISCLOSURE_CLASSES and code not in _KAP_CLASS_CODES:
        raise ValueError(
            f"Invalid disclosure_class '{disclosure_class}'. "
            f"Must be one of: {sorted(VALID_DISCLOSURE_CLASSES)}"
        )
    code = _KAP_CLASS_CODES.get(code, code)
    # The last part of the path selects the subject list: "Y" for companies,
    # anything else for funds. (pykap up to 0.4.1 sent "IGS" and got fund subjects.)
    response = _http.get(
        f"/tr/api/disclosure/subjects/{code}/{'N' if funds else 'Y'}",
        what="reach KAP disclosure subjects API",
    )
    return response.json()

from __future__ import annotations

from . import _http

__all__ = ["get_disclosure_subjects", "VALID_DISCLOSURE_CLASSES"]

VALID_DISCLOSURE_CLASSES = {"FR", "ODA", "DG"}


def get_disclosure_subjects(disclosure_class: str = "FR") -> list[dict]:
    """Fetch available disclosure subjects for a given disclosure class.

    Args:
        disclosure_class: Class code. Known values: 'FR', 'ODA', 'DG'.

    Returns:
        List of dicts with keys: disclosureClass, subject, subjectOid.

    Raises:
        KAPRequestError: If the KAP API cannot be reached (a subclass of
            ``ConnectionError``).
        ValueError: If an invalid disclosure_class is provided.
    """
    if disclosure_class not in VALID_DISCLOSURE_CLASSES:
        raise ValueError(
            f"Invalid disclosure_class '{disclosure_class}'. "
            f"Must be one of: {sorted(VALID_DISCLOSURE_CLASSES)}"
        )

    response = _http.get(
        f"/tr/api/disclosure/subjects/{disclosure_class}/IGS",
        what="reach KAP disclosure subjects API",
    )
    return response.json()

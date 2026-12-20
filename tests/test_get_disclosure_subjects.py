from __future__ import annotations

import requests
import pytest

from pykap.get_disclosure_subjects import get_disclosure_subjects


_SAMPLE_FR_SUBJECTS = [
    {"disclosureClass": "FR", "subject": "Finansal Rapor", "subjectOid": "aaa111"},
    {"disclosureClass": "FR", "subject": "Faaliyet Raporu", "subjectOid": "bbb222"},
    {"disclosureClass": "FR", "subject": "Ara Dönem Faaliyet Raporu", "subjectOid": "ccc333"},
    {"disclosureClass": "FR", "subject": "Sermaye Piyasası Aracı Notu", "subjectOid": "ddd444"},
]


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------

def test_get_disclosure_subjects_returns_list(kap, make_response):
    """Should return the raw list of subject dicts from the API."""
    kap.request.return_value = make_response(_SAMPLE_FR_SUBJECTS)
    result = get_disclosure_subjects("FR")

    assert isinstance(result, list)
    assert len(result) == 4


def test_get_disclosure_subjects_correct_keys(kap, make_response):
    """Each returned dict should contain disclosureClass, subject, and subjectOid."""
    kap.request.return_value = make_response(_SAMPLE_FR_SUBJECTS)
    result = get_disclosure_subjects("FR")

    for item in result:
        assert "disclosureClass" in item
        assert "subject" in item
        assert "subjectOid" in item


def test_get_disclosure_subjects_default_class_is_fr(kap, make_response):
    """Default disclosure_class argument should be 'FR'."""
    kap.request.return_value = make_response(_SAMPLE_FR_SUBJECTS)
    get_disclosure_subjects()

    call_url = kap.request.call_args[0][1]
    assert call_url.endswith("/tr/api/disclosure/subjects/FR/Y")  # companies


def test_get_disclosure_subjects_calls_correct_url_for_oda(kap, make_response):
    """Should construct the correct URL for the ODA class."""
    kap.request.return_value = make_response([])
    get_disclosure_subjects("ODA")

    call_url = kap.request.call_args[0][1]
    assert call_url.endswith("/tr/api/disclosure/subjects/ODA/Y")


def test_get_disclosure_subjects_invalid_class_raises_value_error(kap, make_response):
    """An unknown class code should raise ValueError before any HTTP call is made."""
    with pytest.raises(ValueError, match="Invalid disclosure_class"):
        get_disclosure_subjects("INVALID")
    kap.request.assert_not_called()


def test_get_disclosure_subjects_all_valid_classes_accepted(kap, make_response):
    """All three documented valid class codes should be accepted without ValueError."""
    for cls in ("FR", "ODA", "DG"):
        kap.request.return_value = make_response([])
        result = get_disclosure_subjects(cls)
        assert isinstance(result, list)


def test_get_disclosure_subjects_network_failure_raises_connection_error(kap, make_response):
    """A requests.RequestException should be re-raised as ConnectionError."""
    kap.request.side_effect = requests.RequestException("connection refused")
    with pytest.raises(ConnectionError, match="Failed to reach KAP disclosure subjects API"):
        get_disclosure_subjects("FR")


def test_get_disclosure_subjects_for_funds(kap, make_response):
    """Fund subjects are a separate list ("N"), with their own OIDs."""
    kap.request.return_value = make_response(_SAMPLE_FR_SUBJECTS)
    get_disclosure_subjects("DG", funds=True)
    assert kap.request.call_args[0][1].endswith("/tr/api/disclosure/subjects/DG/N")


def test_get_disclosure_subjects_dkb_uses_kap_code(kap, make_response):
    kap.request.return_value = make_response([])
    get_disclosure_subjects("dkb")
    assert kap.request.call_args[0][1].endswith("/tr/api/disclosure/subjects/DUY/Y")

# PyKap

[![Tests](https://github.com/cemsinano/pykap/actions/workflows/tests.yml/badge.svg)](https://github.com/cemsinano/pykap/actions/workflows/tests.yml)
[![PyPI](https://img.shields.io/pypi/v/pykap)](https://pypi.org/project/pykap/)
[![Python](https://img.shields.io/pypi/pyversions/pykap)](https://pypi.org/project/pykap/)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue)](LICENSE)

Python wrapper for [KAP (Kamuyu Aydınlatma Platformu)](https://www.kap.org.tr) — the Public Disclosure Platform for Capital Markets Board of Turkey and Borsa Istanbul (BIST).

## Installation

```sh
pip install pykap
```

## Features

- List all BIST-listed companies (800+ tickers, bundled or live)
- Search companies by name or ticker
- Get company general info (name, city, auditor, company ID)
- Fetch expected disclosures, and historical disclosures over any date range
- Fetch disclosures by type (activity reports, corporate governance, sustainability, etc.)
- List available disclosure subjects
- Parse financial statement data from announcements, for as many years as you need
- Download operating review PDFs

---

## Usage

### List all BIST tickers

```python
import pykap

tickers = pykap.bist_company_list()
# ['A1CAP', 'A1YEN', 'ACSEL', ...]
```

### Get company list

```python
import pykap

# Offline (bundled data, fast — default)
df = pykap.get_bist_companies()                          # pandas DataFrame
companies = pykap.get_bist_companies(output_format='dict')  # list of dicts

# Live from KAP (always up to date)
df = pykap.get_bist_companies(online=True)
```

### Search companies by name or ticker

```python
import pykap

results = pykap.search_companies("Türk Hava")
# [{'name': 'TÜRK HAVA YOLLARI A.O.', 'ticker': 'THYAO', 'company_id': '...'}]

results = pykap.search_companies("AKBNK")
```

### Get general info for a specific company

```python
import pykap

info = pykap.get_general_info(tick='AKBNK')   # case-insensitive
# {'ticker': 'AKBNK', 'name': '...', 'city': '...', 'auditor': '...', 'company_id': '...',
#  'summary_page': 'https://www.kap.org.tr/tr/sirket-bilgileri/ozet/<company_id>'}
```

### List disclosure subjects

```python
import pykap

# disclosure_class: 'FR' (financial), 'ODA' (material events), 'DG' (other)
subjects = pykap.get_disclosure_subjects('FR')
# [{'disclosureClass': 'FR', 'subject': 'Finansal Rapor', 'subjectOid': '...'}, ...]
```

---

### BISTCompany class

```python
import pykap

comp = pykap.BISTCompany('BIMAS')
# Attributes: ticker, name, city, auditor, summary_page, company_id
```

#### Expected disclosures

```python
comp.get_expected_disclosure_list(count=5)
```

#### Historical disclosures

```python
from datetime import date

comp.get_historical_disclosure_list(
    fromdate=date(2020, 1, 1),      # or '2020-01-01'; default: 365 days ago
    todate=date(2025, 1, 1),        # default: today
    disclosure_type="FR",           # disclosure class, or None for all
    subject="financial report",     # alias, subject OID, list of OIDs, or None for all
)
```

KAP only answers queries of up to 365 days, so pykap splits longer ranges into
several requests and merges the results (newest first).

`subject` accepts the aliases `"financial report"` and `"operating review"`, or
any subject OID from `pykap.get_disclosure_subjects()`:
- `4028328c594bfdca01594c0af9aa0057` — Finansal Rapor (Financial Report)
- `4028328d594c04f201594c5155dd0076` — Faaliyet Raporu (Activity Report)

#### Disclosures by type

```python
# disclosure_type: 'FAR', 'KYUR', 'SUR', 'KDP', 'DEG'
reports = comp.get_disclosures('FAR')   # Faaliyet Raporu (Activity Reports)
reports = comp.get_disclosures('KYUR')  # Corporate Governance Compliance
reports = comp.get_disclosures('SUR')   # Sustainability Reports
reports = comp.get_disclosures('KDP')   # Dividend Policy
reports = comp.get_disclosures('DEG')   # Valuation Reports

# Each item: title, stockCode, publishDate, disclosureIndex, year, period, summary
print(reports[0]['title'], reports[0]['publishDate'])
```

#### Financial reports (parsed data)

```python
fin = comp.get_financial_reports(fromdate='2022-01-01')   # default: last 365 days
# {'2024Yıllık': {'year': 2024, 'term': 'Yıllık', 'disc_ind': ...,
#                 'results': {'Nakit ve Nakit Benzerleri': 95992.0, 'Hasılat': 745430.0, ...}}, ...}
```

`results` holds the current-period value of every line item in the report's
statements. A label that appears in more than one statement is keyed
`label`, `label1`, `label2`, … in page order.

#### Save operating review PDFs

```python
saved = comp.save_operating_review(output_dir='reports', fromdate='2024-01-01')
# {'2025Yıllık': {'year': 2025, 'term': 'Yıllık', 'disc_ind': ..., 'filename': 'reports/....pdf'}, ...}
```

`output_dir` defaults to the current directory.

---

### Errors

Network failures and error responses from KAP raise `pykap.KAPRequestError`
(a subclass of `ConnectionError`), with KAP's own error message when it sends
one. Invalid arguments raise `ValueError` before any request is made.

pykap logs through the standard `logging` module under the `pykap` logger.

---

## Development

```sh
pip install -e ".[dev]"
pytest                 # offline tests (KAP is mocked)
pytest --live          # also run smoke tests against the real KAP website
python scripts/refresh_company_data.py   # refresh the bundled company list
```

KAP changes its website from time to time; `pytest --live` is the quickest
way to tell whether pykap still works against it. GitHub Actions runs the
offline tests on every pull request and the live tests every Monday, opening
an issue if KAP has broken something.

To release, bump `pykap/_version.py`, add a `CHANGELOG.md` entry, and push a
tag such as `v0.3.0`: the publish workflow tests, builds and uploads to PyPI.

---

## License

MIT © Cem Sinan Ozturk

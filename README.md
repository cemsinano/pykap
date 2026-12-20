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
- The market-wide disclosure feed: everything published on KAP in a date range
- Read any disclosure's text and download its attachments
- Fetch disclosures by type (activity reports, corporate governance, sustainability, etc.)
- List available disclosure subjects
- Financial statements as a pandas table, with Turkish and English labels,
  current and prior periods, and units, for as many years as you need
- Download operating review PDFs
- Investment funds: about 3,500 active and 1,000 liquidated funds, with each fund's
  details (ISIN, founder, managers, benchmark, fees), documents and disclosures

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

# disclosure_class: 'FR' (financial), 'ODA' (material events), 'DG' (other), 'DKB' (regulatory)
subjects = pykap.get_disclosure_subjects('FR')
# [{'disclosureClass': 'FR', 'subject': 'Faaliyet Raporu', 'subjectOid': '...'}, ...]

fund_subjects = pykap.get_disclosure_subjects('DG', funds=True)   # investment funds' subjects
```

Companies and funds have separate subjects with different OIDs. Up to 0.4.1,
`get_disclosure_subjects()` returned the fund list by mistake.

---

### All disclosures on KAP

```python
import pykap

feed = pykap.get_disclosure_list()                          # today, every company
feed = pykap.get_disclosure_list('2026-12-01', '2026-12-18') # a date range
feed = pykap.get_disclosure_list('2026-12-01', disclosure_class='ODA')  # material events since 1 Dec
feed = pykap.get_disclosure_list('2026-01-01', tickers=['THYAO', 'PGSUS'])

feed[0]
# {'disclosureIndex': 1713960, 'publishDate': '18.12.2026 22:54:24', 'stockCodes': 'EBEBK',
#  'kapTitle': 'EBEBEK MAĞAZACILIK A.Ş.', 'disclosureClass': 'ODA',
#  'subject': 'Özel Durum Açıklaması (Genel)',
#  'summary': 'Bağımsız Yönetim Kurulu Üyesi Adayına İlişkin SPK Başvurusu',
#  'attachmentCount': 2, ...}
```

The list is newest first. `fromdate` defaults to `todate`, and `todate` to
today (in Istanbul). `disclosure_class` is `'FR'` (financial reports), `'ODA'`
(material events), `'DG'` (other), `'DKB'` (circuit-breaker notices), or
`None` for all. `subject` works as in
[historical disclosures](#historical-disclosures). The feed includes every
KAP member, such as brokerages and unlisted banks, not only listed companies.
With `tickers`, it also includes what others publish about those companies:
circuit breakers, rating reports, Takasbank notices. `relatedStocks` names the
companies a disclosure is about.

A weekday has 300–1,100 disclosures. KAP refuses queries longer than 365 days,
and returns only the newest 2,000 results of a larger query without saying so.
pykap works around both, so any range comes back complete (seven weeks, about
15,000 disclosures, takes under ten seconds).

#### One disclosure, and its attachments

```python
d = pykap.get_disclosure(1713960)   # the number in https://www.kap.org.tr/tr/Bildirim/1713960
d['title'], d['stockCode'], d['publishDate']
# ('Özel Durum Açıklaması (Genel)', 'EBEBK', '18.12.2026 22:54:24')
d['text_en']
# 'Following the resignation of Mr. Soner Canko from his position as an independent member ...'
d['attachments']
# [{'fileName': 'Sn_Orhan_Dağlıoğlugil_bağımsızlık_beyanı.pdf', 'fileExtension': 'pdf',
#   'objId': '...', 'url': 'https://www.kap.org.tr/tr/api/file/download/...'}, ...]

pykap.download_attachments(1713960, 'downloads')
# ['downloads/Sn_Orhan_Dağlıoğlugil_bağımsızlık_beyanı.pdf', 'downloads/Sn_Orhan_Dağlıoğlugil_özgeçmişi.pdf']

pykap.download_file(d['attachments'][0]['url'], 'statement.pdf')   # one file
```

KAP serves its files wrapped in Java serialization, even when it labels them as
PDF, so fetching a `url` yourself gives a damaged file. `download_file` and
`download_attachments` remove the wrapper.

`text` and `text_en` hold the announcement's prose in Turkish and English, or
`None` when the form has none, as with financial reports and tabular forms like
share buyback notices. `html` has the full body for those. Note that KAP names
some fields differently here than in the lists: `stockCode` and `companyTitle`
instead of `stockCodes` and `kapTitle`.

---

### Investment funds

```python
import pykap

pykap.get_fund_list('BYF')          # one type, or None for all; include_liquidated=True for closed funds
# [{'code': 'APGLD', 'name': 'AK PORTFÖY ALTIN KATILIM BORSA YATIRIM FONU', 'fund_type': 'BYF',
#   'founder': 'AK PORTFÖY YÖNETİMİ A.Ş.', 'founder_id': '...', 'fund_id': '...', 'active': True,
#   'summary_page': 'https://www.kap.org.tr/tr/fon-bilgileri/ozet/...'}, ...]

pykap.FUND_TYPES
# {'YF': 'Mutual Funds', 'EYF': 'Pension Funds', 'OKS': 'Auto-Enrolment System Pension Funds',
#  'BYF': 'ETFs', 'YYF': 'Foreign Funds', 'GMF': 'Real Estate Investment Funds',
#  'GSF': 'Venture Capital Investment Funds', ...}
```

#### One fund

```python
fund = pykap.Fund('AFT')     # by code, active or liquidated
fund.name, fund.fund_type, fund.founder, fund.active
# ('AK PORTFÖY YENİ TEKNOLOJİLER YABANCI HİSSE SENEDİ FONU', 'YF', 'AK PORTFÖY YÖNETİMİ A.Ş.', True)

info = fund.get_info()       # lang='tr' for Turkish field names
info['ISIN Code']
# 'TRYAKBK00144'
info['Fund Benchmark']
# [{'karsilastirmaOlcutu': 'MSCI USA Tech 125 Index (MXUSTECN Index)', 'karsilastirmaOlcutununOrani': '100', ...}]
info['Public Offering Date of Fund']
# [{'ihracSiraNumarasi': '1', 'halkaArzTarihleri': datetime.date(2010, 1, 25)}]

fund.get_documents()
# [{'document': 'prospectus', 'fileName': 'AFT izahnamesi 23022026.pdf', 'fileExtension': 'pdf',
#   'disclosureIndex': 1560160, 'url': 'https://www.kap.org.tr/tr/api/file/download/...'}, ...]
pykap.download_file(fund.get_documents()[0]['url'], 'AFT_prospectus.pdf')

fund.get_disclosure_list('2026-01-01', subject='portfolio report')   # default: the last 365 days
# [{'disclosureIndex': 1705476, 'publishDate': '02.12.2026 17:05:32', 'fundCode': 'AFT',
#   'subject': 'Portföy Dağılım Raporu', 'attachmentCount': 1, ...}, ...]
```

`get_info()` gives the fund's continuous disclosure form, with English field
names. Which fields it has depends on the fund type, and the values are as KAP
has them, mostly in Turkish. Dates become `datetime.date`, HTML becomes text,
and empty fields become `None`. Tables, such as fund managers, fees and
benchmarks, are lists of dicts with KAP's own field names.

Documents are the prospectus, bylaws, umbrella fund bylaws, investor
information form, introductory form and issue document, whichever the fund
has. The monthly portfolio reports (`subject='portfolio report'`) are PDF
attachments: pass a `disclosureIndex` to `pykap.download_attachments`.

#### All fund disclosures

```python
pykap.get_fund_disclosure_list()                                     # today, every fund
pykap.get_fund_disclosure_list('2026-12-01', fund_type='BYF')         # ETFs since 1 Dec
pykap.get_fund_disclosure_list('2026-01-01', funds=['AFT', 'TTE'], subject='portfolio report')
```

This works like [`get_disclosure_list`](#all-disclosures-on-kap): any range,
newest first, with KAP's 365-day and 2,000-result limits handled. Fund
disclosures are a separate feed from companies' disclosures, with their own
subjects: see `get_disclosure_subjects(..., funds=True)`. `get_disclosure()`
reads them like any other disclosure.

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

KAP only answers queries of up to 365 days and 2,000 results, so pykap splits
larger queries into several requests and merges the results (newest first).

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

#### Financial statements (as a table)

```python
thy = BISTCompany('THYAO')
df = thy.get_financial_statements(fromdate='2024-01-01')   # default: last 365 days
```

You get one pandas row per reported value, covering the balance sheet, income
statement, cash flow statement and statement of changes in equity (plus the
off-balance-sheet table for banks):

```
   year     term      statement                             concept                   label_en   column period_end     value
0  2026  9 Aylık  balance_sheet    ifrs-full_CashAndCashEquivalents  Cash and cash equivalents  current 2026-09-30   85290.0
1  2026  9 Aylık  balance_sheet    ifrs-full_CashAndCashEquivalents  Cash and cash equivalents    prior 2025-12-31   86035.0
2  2026  9 Aylık  balance_sheet  kap-fr_CurrentFinancialInvestments      Financial Investments  current 2026-09-30  229277.0
```

Each row also has `disclosure_index`, `publish_date`, `consolidation`, `line`,
`label` (Turkish), `level`, `footnote`, `breakdown`, `period_start`,
`currency` and `scale`. `column` names the period column: `current`, `prior`,
and for income statements `current_3m` and `prior_3m` (the quarter alone).

To put the balance sheets side by side:

```python
bs = df[(df.statement == 'balance_sheet') & (df.column == 'current')]
bs.pivot_table(index=['concept', 'label_en'], columns='period_end', values='value', sort=False)
#                            2025-12-31  2026-03-31  2026-06-30  2026-09-30
# Cash and cash equivalents     86035.0     71141.0     80346.0     85290.0
# Total assets                1996745.0   2158033.0   2360037.0   2583379.0
# Total equity                 911256.0    966363.0   1018453.0   1135049.0
```

A few points:

- **Units:** values are as KAP presents them. THYAO reports in millions of TL
  and some companies in TL, so use `value * scale` to compare companies.
- **Comparing reports:** use `concept`, the XBRL tag. It stays the same across
  a company's reports, and companies on the same template share it. `line`
  is only the display order and can change when KAP updates its templates.
- **Filters:** `statement='balance_sheet'` (or a list) limits the
  statements. Some companies (all banks, and others such as EKGYO and
  AGESA) file both consolidated and unconsolidated reports for each period;
  you get both, and `consolidated=True` or `False` picks one. Bank
  balance sheets split each value into `breakdown` `TC`, `FC` and `Total`
  (Turkish currency, foreign currency, total).
- **Equity statement:** in the statement of changes in equity, `breakdown`
  is the equity component:

  ```python
  eq = df[(df.statement == 'equity') & (df.column == 'current') & (df.year == 2026) & (df.term == '9 Aylık')]
  eq.pivot_table(index='label_en', columns='breakdown', values='value', sort=False)
  # (excerpt)
  # breakdown                      Issued Capital  Retained Earnings     Equity
  # Equity at beginning of period          1380.0           450634.0   911256.0
  # Profit (loss)                             0.0            80330.0    80228.0
  # Equity at end of period                1380.0           530655.0  1135049.0
  ```

#### Financial reports (flat dict)

```python
fin = comp.get_financial_reports(fromdate='2022-01-01')   # default: last 365 days
# {'2024Yıllık': {'year': 2024, 'term': 'Yıllık', 'disc_ind': ...,
#                 'results': {'Nakit ve Nakit Benzerleri': 95992.0, 'Hasılat': 745430.0, ...}}, ...}
```

`results` holds the current-period value of every line item in the report's
statements. A label that appears in more than one statement is keyed
`label`, `label1`, `label2`, … in page order. This is the format of earlier
pykap versions. `get_financial_statements()` gives the same data with prior
periods, English labels and units.

Where a company files both a consolidated and an unconsolidated report for a
period (all banks, and some others), the consolidated one is used. Each
period's `consolidation` says which one you got, and `consolidated=False`
asks for the unconsolidated reports instead. For bank balance sheets, which
split each value into Turkish currency, foreign currency and total, `results`
holds the total.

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

To release, bump `pykap/_version.py`, add a `## X.Y.Z` section to
`CHANGELOG.md`, and push a tag such as `v0.3.0`. The publish workflow tests,
builds and uploads to PyPI, then creates the GitHub release from that
CHANGELOG section (`python scripts/release_notes.py X.Y.Z` shows it), with the
wheel and sdist attached.

---

## License

MIT © Cem Sinan Ozturk

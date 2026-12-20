# Changelog

## 0.4.2 — 2026-12-20

### Added
- Investment funds, in `pykap.investment_funds`:
  - `get_fund_list()` lists KAP's funds (about 3,500 active, 1,000
    liquidated), by type (`FUND_TYPES`: mutual, pension, ETF, real estate,
    venture capital, ...).
  - `Fund(code)` looks a fund up by code. It has `get_disclosure_list()`,
    `get_info()` (the fund's continuous disclosure form: ISIN, founder,
    managers, custodian, auditor, benchmark, fees, risk indicator, ...) and
    `get_documents()` (prospectus, bylaws, information forms).
  - `get_fund_disclosure_list()` is the fund disclosure feed, filtered by
    fund type, funds, class or subject. `subject="portfolio report"`
    selects the monthly portfolio reports.
- `pykap.download_file()` downloads one KAP file from its URL or ID. KAP
  wraps files in Java serialization, so fetching an attachment's `url`
  directly gives a damaged file; this removes the wrapper.
- `get_disclosure_subjects(..., funds=True)` lists fund subjects, and
  `'DKB'` works as a class there too.

### Fixed
- `get_disclosure_subjects()` returned investment funds' subjects, not
  companies'. Its OIDs found nothing in company queries. It now asks KAP
  for the company list.
- `get_disclosure()`'s `text` could include the leftover markup of KAP's
  text editor ("Resim ekle", keyboard shortcuts). Only the text is kept now.

## 0.4.1 — 2026-12-19

### Added
- `pykap.get_disclosure_list()` lists everything published on KAP in a date
  range, across all companies and other KAP members. You can filter it by
  disclosure class, subject or tickers. It defaults to today's disclosures.
- `pykap.get_disclosure()` fetches one disclosure: its details, its text in
  Turkish and English, its attachments and its HTML body.
- `pykap.download_attachments()` saves a disclosure's attachments.
- `'DKB'` (circuit-breaker notices) works as a disclosure class. KAP filters
  these under its internal code `DUY`.

### Fixed
- KAP returns at most 2,000 results per query, and drops the rest without
  saying so. `BISTCompany.get_historical_disclosure_list()` could therefore
  miss older disclosures when queried without a subject filter. pykap now
  detects a full result and queries again for the older days.
- Dates default to today in Istanbul, where KAP's dates are, rather than on
  the computer's clock. Late-evening disclosures are no longer missed when
  run from the Americas.

### Changed
- An unknown `disclosure_type` raises `ValueError` instead of returning an
  empty list.
- Operating review PDFs are found through KAP's attachment API instead of
  scraping links from the announcement page.
- The disclosure search moved to `pykap/disclosures.py`, shared by the
  company and market-wide functions. The old names in `BISTCompany` still work.

## 0.4.0 — 2026-12-19

### Added
- `BISTCompany.get_financial_statements()` returns financial statements as a
  tidy pandas DataFrame, with one row per reported value. Each row has the
  statement, the XBRL concept, Turkish and English labels, the period column
  (current, prior, and the quarter alone for income statements) with its
  dates, the indentation level, the footnote reference, and the presentation
  unit (`currency`, `scale`). It covers the general, bank and insurance
  templates, including banks' TC / FC / Total columns and off-balance-sheet
  table. The statement of changes in equity is parsed too, with each equity
  component in the `breakdown` column. Companies that file both consolidated
  and unconsolidated reports (all banks, and some others) get both, and
  `consolidated=` picks one.

### Fixed
- `get_financial_reports()` gave bank balance sheet figures for the Turkish
  currency part only. For example, AKBNK's total assets came out as
  2,644,107 instead of 4,197,902. Bank tables split each period into TC / FC
  / Total, and the parser took the first column. It now uses the Total.
- For companies that file both a consolidated and an unconsolidated report
  per period (all banks, and others such as EKGYO and AGESA),
  `get_financial_reports()` used whichever was filed last. It now uses the
  consolidated one, and `consolidated=True/False` picks one explicitly.

### Changed
- Each period from `get_financial_reports()` now has a `consolidation` key.
- Announcement page parsing moved to `pykap/bist/_statements.py`.

## 0.3.0 — 2026-12-19

KAP rebuilt parts of its website in 2026, which broke several pykap features.
This release fixes them against the current site.

### Fixed
- `BISTCompany.get_financial_reports()` returned `results: None` for every
  period: the announcement page no longer has the `<h1>` the parser looked for.
  The parser now reads the financial tables directly, using the raw values
  KAP embeds instead of re-parsing Turkish number formatting.
- `BISTCompany.save_operating_review()` failed with "No PDF attachment found":
  attachment links changed. It now also unwraps the Java serialization header
  that KAP's download endpoint puts in front of every file; without this the
  saved PDFs would be corrupt.
- `BISTCompany.get_historical_disclosure_list()` failed with an opaque
  "500 Server Error" for ranges over 365 days. KAP limits queries to 365 days;
  longer ranges are now split into several requests and merged.
- Its default dates were computed once at import time, so a long-running
  process kept using a stale window. They are now computed on every call.
- `get_bist_companies(online=True)` silently dropped every company with an
  empty field on KAP (e.g. AEFES, SKBNK). Companies are now parsed as JSON.
- `summary_page` links pointed at a URL KAP no longer serves (404). They now
  use `https://www.kap.org.tr/tr/sirket-bilgileri/ozet/<company_id>`.
- The wheel installed a stray top-level `tests` package into site-packages.

### Added
- `fromdate` / `todate` on `get_financial_reports()` and `save_operating_review()`.
- `output_dir` on `save_operating_review()`, which now returns what it saved.
- `subject` accepts any subject OID, a list of OIDs, the aliases
  `"financial report"` / `"operating review"`, or `None` for all subjects.
  Dates may be given as `'YYYY-MM-DD'` strings or `datetime`s.
- `pykap.KAPRequestError` (subclass of `ConnectionError`, so existing
  `except ConnectionError` code still works), including KAP's error message.
- `pykap.__version__`.
- Shared HTTP session with connection reuse, a pykap User-Agent and retries on
  transient errors (429/502/503/504).
- `pytest --live` smoke tests against the real KAP site.
- GitHub Actions: tests on Python 3.9–3.14 for every pull request, a weekly
  live check against KAP that opens an issue on failure, and publishing to
  PyPI when a version tag is pushed.
- `scripts/refresh_company_data.py` to refresh the bundled company list.

### Changed
- Bundled company list refreshed: 759 → 803 companies.
- Tickers are case-insensitive (`BISTCompany('thyao')` works).
- `get_bist_companies()` raises `ValueError` for an unknown `output_format`
  instead of returning `None`.
- `get_financial_reports()` keeps the newest filing when a period was filed
  more than once (e.g. a correction); it previously kept the oldest.
- `save_operating_review()` logs a warning and continues when an announcement
  has no PDF, instead of aborting the whole download. It logs via `logging`
  instead of printing.
- `html5lib` is no longer a dependency.
- Requires Python 3.9 or newer (3.8 reached end of life in 2024).
- `pykap` no longer re-exports `requests`, `pandas`, `json` etc. at top level.

### Deprecated
- `get_mkkMemberOid()`: every company record already includes `company_id`.

## 0.2.0
- `search_companies()`, `get_disclosure_subjects()`, `BISTCompany.get_disclosures()`.
- Fixed KAP API endpoints that had moved.

## 0.1.0
- Error handling, type hints, tests, refreshed data, `pyproject.toml` packaging.

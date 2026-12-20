"""Builders for KAP financial report markup, mirroring the live pages (2026).

A statement on a ``/tr/Bildirim/<index>`` page is a ``financial-header-table``
(unit and consolidation) followed by ``<table class="financial-table
tbl_<taxonomy>_role_<number>">`` whose rows are period headers, abstract
(heading) rows and data rows. Labels are rendered in both languages.
"""
from __future__ import annotations

BS = "general_role_210015"
IS = "general_role_310003"
CF = "general_role_520003"
EQ = "general_role_610000"
BANK_BS = "banks_role_210011"
BANK_OFF = "banks_role_210500"


def _ml(tr: str, en: str) -> str:
    return (
        f'<div class="gwt-HTML multi-language-content content-tr" style="display:block">{tr}</div>'
        f'<div class="gwt-HTML multi-language-content content-en" style="display:none">{en}</div>'
    )


def context(tr: str, en: str, dates: str = "", colspan: int | None = None) -> str:
    """A period header cell, e.g. context("Cari Dönem", "Current Period", "30.09.2026")."""
    span = f' colspan="{colspan}"' if colspan else ""
    sep = "<br/>" if dates else ""
    return (
        f'<td align="center" class="context-header"{span}>'
        f'<div>{_ml(f"{tr}{sep}{dates}", f"{en}{sep}{dates}")}</div></td>'
    )


def header_row(*cells: str, footnote: bool = True) -> str:
    note = (
        '<td class="taxonomy-footnote-header" rowspan="1"><div>'
        + _ml("Dipnot Referansı", "Footnote Reference") + "</div></td>"
        if footnote else ""
    )
    return '<tr><td colspan="3" rowspan="1"><div class="gwt-Label"></div></td>' + note + "".join(cells) + "</tr>"


def _title_cell(tr: str, en: str, level: int) -> str:
    spaces = '<td align="left"><div class="gwt-HTML"><span class="space"></span></div></td>' * level
    return (
        '<td class="taxonomy-field-title"><table class="taxonomy-title-panel standardLabel"><tbody><tr>'
        + spaces
        + f'<td align="left"><div class="gwt-Label multi-language-content content-tr">{tr}</div></td>'
        + f'<td align="left"><div class="gwt-Label multi-language-content content-en">{en}</div></td>'
        + '<td align="left"><div aria-hidden="true" class="fa fa-question-circle '
          'taxonomy-field-documentation multi-language-content content-tr"></div></td>'
        + "</tr></tbody></table></td>"
    )


def abstract_row(role: str, n: int, concept: str, tr: str, en: str, level: int = 0, columns: int = 2) -> str:
    return (
        f'<tr class="{role}-row-{n} abstract-row">'
        f'<td class="taxonomy-field-name-cell"><div class="gwt-Label taxonomy-field-name">{concept}|</div></td>'
        '<td class="taxonomy-nondimensional-context-cell"></td>'
        + _title_cell(tr, en, level)
        + '<td class="taxonomy-table-black-cell"></td>' * (columns + 1)
        + "</tr>"
    )


def _value_cell(value) -> str:
    """None: empty cell; (raw, text): cell with a title attribute; str: text only."""
    if value is None:
        inner = '<div class="gwt-Label taxonomy-label-field"></div>'
    elif isinstance(value, tuple):
        raw, text = value
        inner = f'<div class="gwt-Label taxonomy-label-field monetary-field-default" title="{raw}">{text}</div>'
    else:
        inner = f'<div class="gwt-Label taxonomy-label-field">{value}</div>'
    return f'<td class="taxonomy-context-value"><div>{inner}</div></td>'


def data_row(
    role: str, n: int, concept: str, tr: str, en: str, values,
    level: int = 1, footnote: str = "", enabled: bool = True, label_role: str = "",
) -> str:
    state = "presentation-enabled" if enabled else "presentation-disabled"
    return (
        f'<tr class="{role}-row-{n} data-input-row {state}">'
        f'<td class="taxonomy-field-name-cell"><div class="gwt-Label taxonomy-field-name">{concept}|{label_role}</div></td>'
        '<td class="taxonomy-nondimensional-context-cell"></td>'
        + _title_cell(tr, en, level)
        + f'<td class="taxonomy-footnote-cell"><div><div class="taxonomy-footnote-value">{footnote}</div></div></td>'
        + "".join(_value_cell(v) for v in values)
        + "</tr>"
    )


def statement(role: str, rows: list[str], unit: str = "1.000.000 TL", nature: str = "Konsolide") -> str:
    return (
        '<div><table class="financial-header-table">'
        f'<tr><td class="financial-header-title">Sunum Para Birimi</td><td>{unit}</td></tr>'
        f'<tr><td class="financial-header-title">Finansal Tablo Niteliği</td><td>{nature}</td></tr>'
        f'</table><table class="financial-table tbl_{role}"><tbody>'
        + "".join(rows)
        + "</tbody></table><br/></div>"
    )


def page(*statements: str) -> str:
    return (
        '<html><body><div class="text-xl"><div>Finansal Rapor</div></div>'
        + "".join(statements)
        # The same markup is repeated, escaped, inside the Next.js payload; it must be ignored.
        + '<script>self.__next_f.push([1,"\\u003ctable class=\\"financial-table tbl_x_role_1\\"\\u003e"])</script>'
        + "</body></html>"
    )


# ---------------------------------------------------------------------------
# Sample pages
# ---------------------------------------------------------------------------

def general_report(nature: str = "Konsolide", cash: str = "85290") -> str:
    """A non-financial company's report: balance sheet, income, cash flow, equity."""
    balance_sheet = statement(BS, [
        header_row(
            context("Cari Dönem", "Current Period", "30.09.2026"),
            context("Önceki Dönem", "Previous Period", "31.12.2025"),
        ),
        abstract_row(BS, 1, "kap-fr_StatementOfFinancialPositionBalanceSheetAbstract",
                     "Finansal Durum Tablosu (Bilanço)", "Statement of Financial Position (Balance Sheet)"),
        abstract_row(BS, 2, "ifrs-full_CurrentAssetsAbstract", "DÖNEN VARLIKLAR", "CURRENT ASSETS", level=2),
        data_row(BS, 4, "ifrs-full_CashAndCashEquivalents", "Nakit ve Nakit Benzerleri",
                 "Cash and cash equivalents", [(cash, "85.290"), ("86035", "86.035")], level=3, footnote="5"),
        data_row(BS, 5, "kap-fr_CashAccountsRegardingRealEstateProjects",
                 "Gayrimenkul Projeleri Kapsamında Açılan Nakit Hesapları", "Cash Accounts", [None, None],
                 level=3, enabled=False),
        data_row(BS, 6, "kap-fr_AllowanceForExpectedCreditLosses", "Beklenen Zarar Karşılıkları",
                 "Allowance for expected credit losses", [("-0", "-0"), "(1.234)"], level=3),
        data_row(BS, 7, "kap-fr_RestrictedCash", "Kısıtlı Nakit", "Restricted cash", ["1.234,5", None], level=3),
        data_row(BS, 129, "ifrs-full_Assets", "TOPLAM VARLIKLAR", "Total assets",
                 [("2583379", "2.583.379"), ("1996745", "1.996.745")], level=2),
    ], nature=nature)
    income = statement(IS, [
        header_row(
            context("Cari Dönem", "Current Period", "01.01.2026 - 30.09.2026"),
            context("Önceki Dönem", "Previous Period", "01.01.2025 - 30.09.2025"),
            context("Cari Dönem 3 Aylık", "Current Period 3 Months", "01.07.2026 - 30.09.2026"),
            context("Önceki Dönem 3 Aylık", "Previous Period 3 Months", "01.07.2025 - 30.09.2025"),
        ),
        abstract_row(IS, 1, "kap-fr_StatementOfProfitOrLossAndOtherComprehensiveIncomeAbstract",
                     "Kar veya Zarar Tablosu", "Statement of Profit or Loss", columns=4),
        data_row(IS, 3, "ifrs-full_Revenue", "Hasılat", "Revenue",
                 [("981030", ""), ("690825", ""), ("395961", ""), ("282789", "")], level=2),
        data_row(IS, 66, "ifrs-full_BasicEarningsLossPerShare", "Pay Başına Kazanç", "Earnings per share",
                 [("0.25", "0,25"), ("0.2", "0,20"), ("0.1", "0,10"), ("0.05", "0,05")], level=2),
    ], nature=nature)
    cash_flow = statement(CF, [
        header_row(
            context("Cari Dönem", "Current Period", "01.01.2026 - 30.09.2026"),
            context("Önceki Dönem", "Previous Period", "01.01.2025 - 30.09.2025"),
        ),
        abstract_row(CF, 1, "kap-fr_StatementOfCashFlowsIndirectMethodAbstract",
                     "Nakit Akış Tablosu", "Statement of cash flows"),
        data_row(CF, 202, "kap-fr_CashAndCashEquivalentsForCashFlowStatement",
                 "DÖNEM BAŞI NAKİT VE NAKİT BENZERLERİ", "CASH AT THE BEGINNING OF THE PERIOD",
                 [("83183", ""), ("90164", "")], label_role="http://www.xbrl.org/2003/role/periodStartLabel"),
        data_row(CF, 203, "kap-fr_CashAndCashEquivalentsForCashFlowStatement",
                 "DÖNEM SONU NAKİT VE NAKİT BENZERLERİ", "CASH AT THE END OF THE PERIOD",
                 [("81307", ""), ("97114", "")], label_role="http://www.mkk.com.tr/2015/role/mkkperiodendLabel"),
    ], nature=nature)
    # A matrix of equity components: no period headers, so it is skipped.
    equity = statement(EQ, [
        '<tr><td colspan="3" rowspan="6"></td></tr>',
        '<tr><td class="taxonomy-dimensional-header-cell" colspan="20">Özkaynaklar</td></tr>',
        data_row(EQ, 9, "ifrs-full_Equity", "Dönem Başı Bakiyeler", "Opening balance",
                 [("1380", ""), ("1124", "")], label_role="http://www.xbrl.org/2003/role/periodStartLabel"),
    ], nature=nature)
    return page(balance_sheet, income, cash_flow, equity)


def bank_report(nature: str = "Konsolide Olmayan") -> str:
    """A bank's balance sheet (TC / FC / Total columns) and off-balance sheet."""
    def headers():
        return [
            header_row(
                context("Cari Dönem", "Current Period", "30.09.2026", colspan=3),
                context("Önceki Dönem", "Previous Period", "31.12.2025", colspan=3),
            ),
            header_row(*[context(tr, en) for tr, en in [("TP", "TC"), ("YP", "FC"), ("Toplam", "Total")] * 2],
                       footnote=False),
        ]
    values = [("245814", ""), ("445712", ""), ("691526", ""), ("297053", ""), ("324130", ""), ("621183", "")]
    balance_sheet = statement(BANK_BS, headers() + [
        abstract_row(BANK_BS, 2, "kap-fr_StatementOfFinancialPositionTFRSNineImpairementModelAppliedLineItems",
                     "Bilanço", "Balance Sheet", columns=6),
        data_row(BANK_BS, 5, "ifrs-full_CashAndCashEquivalents", "Nakit ve Nakit Benzerleri",
                 "Cash and cash equivalents", values, level=3),
        # A malformed row (too few values) is skipped rather than misaligned.
        data_row(BANK_BS, 6, "kap-fr_Banks", "Bankalar", "Banks", values[:4], level=4),
    ], unit="TL", nature=nature)
    off_balance = statement(BANK_OFF, headers() + [
        abstract_row(BANK_OFF, 1, "kap-fr_OffBalanceSheetItemsTFRSNineImpairementModelAppliedAbstract",
                     "Nazım Hesaplar", "Off-Balance Sheet Items", columns=6),
        data_row(BANK_OFF, 3, "kap-fr_GuaranteesAndWarranties", "GARANTİ ve KEFALETLER",
                 "GUARANTEES AND WARRANTIES", values, level=1),
    ], unit="TL", nature=nature)
    return page(balance_sheet, off_balance)

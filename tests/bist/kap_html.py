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
    equity = statement(EQ, equity_rows(), nature=nature)
    return page(balance_sheet, income, cash_flow, equity)


# Statement of changes in equity: columns are equity components, numbered 4-12.
#   Equity (total: 12)
#     Equity attributable to owners of parent (total: 10)
#       4 Issued Capital, 5 Treasury Shares (unused, hidden)
#       OCI not reclassified (total: 7): 6 Exchange Differences on Translation
#       OCI reclassified (total: 9):     8 Exchange Differences on Translation
#     11 Non-controlling interests
EQUITY_COLUMNS = range(4, 13)
HIDDEN_EQUITY_COLUMNS = {5}


def _dim(tr: str, en: str, classes: str, rowspan: int | None = None) -> str:
    hidden = ' style="display:none"' if "display-none" in classes else ""
    span = f' rowspan="{rowspan}"' if rowspan else ""
    return f'<td class="taxonomy-dimensional-header-cell {classes}"{span}{hidden}><div>{_ml(tr, en)}</div></td>'


def _total(index: int, parent: int, rowspan: int) -> str:
    return (
        f'<td class="taxonomy-dimensional-header-abstract-cell taxonomy-dimensional-header-last-cell '
        f'col-abstract-index-{index} abstract-parent-{parent}" rowspan="{rowspan}"></td>'
    )


def equity_context(tr: str, en: str, dates: str) -> str:
    return (
        '<tr><td></td><td class="taxonomy-context-cell" rowspan="4">'
        f'<div>{_ml(f"{tr}<br/>{dates}", f"{en}<br/>{dates}")}</div></td></tr>'
    )


def equity_row(n: int, concept: str, tr: str, en: str, values: dict, label_role: str = "") -> str:
    """A data row; ``values`` maps column number to the raw value."""
    cells = ""
    for col in EQUITY_COLUMNS:
        hidden = " display-none" if col in HIDDEN_EQUITY_COLUMNS else ""
        raw = values.get(col)
        inner = f'<div class="gwt-Label taxonomy-label-field" title="{raw}">{raw}</div>' if raw is not None else ""
        cells += f'<td class="taxonomy-context-value col-order-class-{col}{hidden}"><div>{inner}</div></td>'
    return (
        f'<tr class="{EQ}-row-{n} data-input-row presentation-enabled">'
        f'<td class="taxonomy-field-name-cell"><div class="gwt-Label taxonomy-field-name">{concept}|{label_role}</div></td>'
        + _title_cell(tr, en, 1)
        + '<td class="taxonomy-footnote-cell"><div></div></td>'
        + cells + "</tr>"
    )


def equity_rows() -> list[str]:
    start = "http://www.xbrl.org/2003/role/periodStartLabel"
    end = "http://www.xbrl.org/2003/role/periodEndLabel"
    xd_tr, xd_en = "Yabancı Para Çevrim Farkları", "Exchange Differences on Translation"
    header = [
        '<tr><td colspan="3" rowspan="5"></td><td class="taxonomy-footnote-header" rowspan="5"></td></tr>',
        "<tr>" + _dim("Özkaynaklar", "Equity [member]", "span-elem span-index-3") + _total(12, 3, 4) + "</tr>",
        "<tr>" + _dim("Ana Ortaklığa Ait Özkaynaklar", "Equity attributable to owners of parent [member]",
                      "span-elem span-index-3")
        + _total(10, 3, 3)
        + _dim("Kontrol Gücü Olmayan Paylar", "Non-controlling interests [member]", "col-index-11", rowspan=3)
        + "</tr>",
        "<tr>" + _dim("Ödenmiş Sermaye", "Issued Capital", "col-index-4", rowspan=2)
        + _dim("Geri Alınmış Paylar", "Treasury Shares", "col-index-5 display-none", rowspan=2)
        + _dim("Yeniden Sınıflandırılmayacak DKG", "OCI not reclassified", "span-elem span-index-5") + _total(7, 5, 2)
        + _dim("Yeniden Sınıflandırılacak DKG", "OCI reclassified", "span-elem span-index-7") + _total(9, 7, 2)
        + "</tr>",
        "<tr>" + _dim(xd_tr, xd_en, "col-index-6", rowspan=1) + _dim(xd_tr, xd_en, "col-index-8", rowspan=1) + "</tr>",
    ]

    def block(first: int, opening: int, profit: int) -> list[str]:
        closing = opening + profit
        return [
            abstract_row(EQ, first, "ifrs-full_StatementOfChangesInEquityAbstract",
                         "Özkaynaklar Değişim Tablosu", "Statement of changes in equity", columns=9),
            equity_row(first + 1, "ifrs-full_Equity", "Dönem Başı Bakiyeler", "Equity at beginning of period",
                       {4: "1380", 6: "5", 7: "5", 8: "-3", 9: "-3", 10: str(opening - 20), 11: "20", 12: str(opening)},
                       label_role=start),
            equity_row(first + 2, "ifrs-full_ProfitLoss", "Dönem Karı", "Profit (loss)",
                       {10: str(profit), 12: str(profit)}),
            equity_row(first + 3, "ifrs-full_Equity", "Dönem Sonu Bakiyeler", "Equity at end of period",
                       {4: "1380", 6: "5", 7: "5", 8: "-3", 9: "-3", 10: str(closing - 20), 11: "20", 12: str(closing)},
                       label_role=end),
        ]

    return (
        header
        + [equity_context("Önceki Dönem", "Previous Period", "01.01.2025 - 30.09.2025")] + block(7, 680012, 163939)
        + [equity_context("Cari Dönem", "Current Period", "01.01.2026 - 30.09.2026")] + block(41, 911256, 223793)
    )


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

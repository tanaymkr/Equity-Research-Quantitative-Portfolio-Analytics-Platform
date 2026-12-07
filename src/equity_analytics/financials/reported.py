"""Reconcile complete reported statements before they enter the database.

Every balance-sheet, cash-flow and disclosure identity is checked; differences
are reported, never plugged.
"""

from __future__ import annotations

from datetime import date
from math import isfinite


class ReportedStatementError(ValueError):
    """An input is invalid, incomplete, or fails an accounting reconciliation."""


ASSETS = {
    "ppe",
    "rou_assets",
    "cwip",
    "investment_property",
    "goodwill",
    "intangibles",
    "intangibles_under_development",
    "joint_venture",
    "other_noncurrent_financial_assets",
    "noncurrent_tax_assets",
    "deferred_tax_assets",
    "other_noncurrent_assets",
    "inventories",
    "current_investments",
    "receivables",
    "cash",
    "other_bank_balances",
    "current_loans",
    "other_current_financial_assets",
    "contract_assets",
    "current_tax_assets",
    "other_current_assets",
}
LIABILITIES = {
    "term_debt",
    "revolver",
    "leases",
    "other_noncurrent_financial_liabilities",
    "noncurrent_provisions",
    "deferred_tax_liabilities",
    "payables",
    "other_current_financial_liabilities",
    "current_provisions",
    "current_tax_liabilities",
    "other_current_liabilities",
}
EQUITY = {
    "share_capital",
    "retained_earnings",
    "other_reserves",
    "noncontrolling_interest",
}
INCOME = {
    "revenue",
    "other_income",
    "materials",
    "inventory_change_expense",
    "employee_expense",
    "other_expense",
    "finance_cost",
    "depreciation_amortisation",
    "joint_venture_profit",
    "profit_before_tax",
    "current_tax",
    "deferred_tax",
    "net_income",
    "other_comprehensive_income",
    "operating_ebitda",
    "operating_ebit",
}
TOTALS = {
    "assets",
    "liabilities",
    "equity",
    "current_assets",
    "current_liabilities",
    "noncurrent_borrowings",
    "current_borrowings",
    "current_term_maturities",
    "noncurrent_leases",
    "current_leases",
    "shares_outstanding_million",
    "accrued_term_interest",
    "accrued_short_term_interest",
}
ROUNDING_TOLERANCE = 0.02  # Source amounts are rounded to INR 0.01 million.


def keys(obj: object, required: set[str], name: str) -> None:
    if not isinstance(obj, dict) or obj.keys() != required:
        actual = set(obj) if isinstance(obj, dict) else set()
        raise ReportedStatementError(
            f"{name}: missing={sorted(required - actual)}, "
            f"unknown={sorted(actual - required)}"
        )


def number(
    value: object, name: str, low: float | None = None, high: float | None = None
) -> float:
    if type(value) not in (int, float) or not isfinite(value):
        raise ReportedStatementError(f"{name}: expected a finite number")
    if (low is not None and value < low) or (high is not None and value > high):
        raise ReportedStatementError(f"{name}: outside permitted range [{low}, {high}]")
    return float(value)


def _dates(value: object, name: str) -> date:
    try:
        parsed = date.fromisoformat(value)
        if parsed.isoformat() != value:
            raise ValueError
        return parsed
    except (TypeError, ValueError) as exc:
        raise ReportedStatementError(f"{name}: expected YYYY-MM-DD") from exc


def _numeric_map(
    obj: dict, required: set[str], name: str, nonnegative: bool = False
) -> None:
    keys(obj, required, name)
    for key, value in obj.items():
        number(value, f"{name}.{key}", 0 if nonnegative else None)


def asset_cohorts(case: dict) -> list[dict]:
    return case[
        "fy2025_asset_cohorts" if case["schema_version"] == 1 else "asset_cohorts"
    ]


def historical_rolls(case: dict) -> dict:
    return case[
        "fy2025_reconciliations" if case["schema_version"] == 1 else "reconciliations"
    ]


def reconcile_history(case: dict) -> list[dict]:
    """Return all audit residuals, including rounding; reject failed checks."""
    version = case.get("schema_version")
    if type(version) is not int or version not in (1, 2):
        raise ReportedStatementError("supported statement schema versions are 1 and 2")
    base_year = case.get("base_year")
    if type(base_year) is not int or not 2000 <= base_year <= 2100:
        raise ReportedStatementError("invalid base year")
    if version == 1 and base_year != 2025:
        raise ReportedStatementError("schema version 1 requires FY2025")
    supporting_keys = (
        {"fy2025_reconciliations", "fy2025_asset_cohorts"}
        if version == 1
        else {"reconciliations", "asset_cohorts", "base_year_disclosures"}
    )
    keys(
        case,
        {
            "schema_version",
            "company",
            "currency",
            "financial_unit",
            "statement_basis",
            "data_kind",
            "as_of",
            "base_year",
            "source",
            "notes",
            "annuals",
        }
        | supporting_keys,
        "case",
    )
    if (
        case["currency"],
        case["financial_unit"],
        case["statement_basis"],
        case["data_kind"],
    ) != ("INR", "million", "consolidated", "reported"):
        raise ReportedStatementError(
            "reported consolidated INR million statements are required"
        )
    source = case["source"]
    keys(
        source,
        {"title", "url", "published_on", "audit_report_date", "locators"},
        "source",
    )
    if not isinstance(source["url"], str) or not source["url"].startswith("https://"):
        raise ReportedStatementError("reported data requires an HTTPS source URL")
    published = _dates(source["published_on"], "published_on")
    if not (
        _dates(source["audit_report_date"], "audit_report_date")
        <= published
        <= _dates(case["as_of"], "as_of")
    ):
        raise ReportedStatementError("source dates are inconsistent with as_of")
    if not isinstance(case["annuals"], list) or len(case["annuals"]) != 2:
        raise ReportedStatementError(
            "two consecutive annual statements ending at base_year are required"
        )
    checks = []

    def check(name: str, calculated: float, reported: float) -> None:
        residual = calculated - reported
        checks.append(
            {
                "name": name,
                "calculated": calculated,
                "reported": reported,
                "residual": residual,
                "passed": abs(residual) <= ROUNDING_TOLERANCE + 1e-8,
            }
        )

    for year, row in zip([base_year - 1, base_year], case["annuals"], strict=True):
        keys(
            row,
            {
                "fiscal_year",
                "period_end",
                "assets",
                "liabilities",
                "equity",
                "income",
                "cash_flow",
                "reported_totals",
            },
            f"FY{year}",
        )
        if type(row["fiscal_year"]) is not int or row["fiscal_year"] != year:
            raise ReportedStatementError("annuals must be ordered and end at base_year")
        if (
            row["period_end"] != f"{year}-03-31"
            or _dates(row["period_end"], "period_end") > published
        ):
            raise ReportedStatementError("invalid fiscal period/source date")
        for section, names in [
            ("assets", ASSETS),
            ("liabilities", LIABILITIES),
            ("equity", EQUITY),
            ("income", INCOME),
            ("reported_totals", TOTALS),
        ]:
            _numeric_map(
                row[section],
                names,
                section,
                section in {"assets", "liabilities", "reported_totals"},
            )
        a, l, inc, cf, total = [
            row[k]
            for k in ["assets", "liabilities", "income", "cash_flow", "reported_totals"]
        ]
        if inc["revenue"] <= 0 or total["shares_outstanding_million"] <= 0:
            raise ReportedStatementError("revenue and shares must be positive")
        for section in ["assets", "liabilities", "equity"]:
            check(
                f"FY{year} {section} total", sum(row[section].values()), total[section]
            )
        check(
            f"FY{year} balance sheet",
            total["assets"],
            total["liabilities"] + total["equity"],
        )
        check(
            f"FY{year} borrowing pools",
            l["term_debt"] + l["revolver"],
            total["noncurrent_borrowings"] + total["current_borrowings"],
        )
        check(
            f"FY{year} term current maturities",
            l["term_debt"],
            total["noncurrent_borrowings"] + total["current_term_maturities"],
        )
        check(
            f"FY{year} lease pool",
            l["leases"],
            total["noncurrent_leases"] + total["current_leases"],
        )
        check(
            f"FY{year} operating EBITDA",
            inc["revenue"]
            - inc["materials"]
            - inc["inventory_change_expense"]
            - inc["employee_expense"]
            - inc["other_expense"],
            inc["operating_ebitda"],
        )
        check(
            f"FY{year} operating EBIT",
            inc["operating_ebitda"] - inc["depreciation_amortisation"],
            inc["operating_ebit"],
        )
        check(
            f"FY{year} profit before tax",
            inc["operating_ebit"]
            + inc["other_income"]
            + inc["joint_venture_profit"]
            - inc["finance_cost"],
            inc["profit_before_tax"],
        )
        check(
            f"FY{year} net income",
            inc["profit_before_tax"] - inc["current_tax"] - inc["deferred_tax"],
            inc["net_income"],
        )
        keys(
            cf,
            {
                "operating_adjustments",
                "working_capital_movements",
                "income_tax_paid",
                "investing",
                "financing",
                "operating_total",
                "investing_total",
                "financing_total",
                "opening_cash",
                "exchange_effect_on_cash",
                "closing_cash",
            },
            "cash_flow",
        )
        for name, value in cf.items():
            if isinstance(value, dict):
                if not value:
                    raise ReportedStatementError(f"empty cash flow section: {name}")
                for label, amount in value.items():
                    number(amount, f"cash_flow.{name}.{label}")
            else:
                number(value, f"cash_flow.{name}")
        check(
            f"FY{year} operating cash flow",
            inc["profit_before_tax"]
            + sum(cf["operating_adjustments"].values())
            + sum(cf["working_capital_movements"].values())
            + cf["income_tax_paid"],
            cf["operating_total"],
        )
        for category in ["investing", "financing"]:
            check(
                f"FY{year} {category} cash flow",
                sum(cf[category].values()),
                cf[f"{category}_total"],
            )
        check(
            f"FY{year} cash roll",
            cf["opening_cash"]
            + cf["operating_total"]
            + cf["investing_total"]
            + cf["financing_total"]
            + cf["exchange_effect_on_cash"],
            cf["closing_cash"],
        )
        check(f"FY{year} cash to balance sheet", cf["closing_cash"], a["cash"])
    check(
        f"FY{base_year} opening cash",
        case["annuals"][1]["cash_flow"]["opening_cash"],
        case["annuals"][0]["assets"]["cash"],
    )
    rolls = historical_rolls(case)
    expected_rolls = {
        "term_debt_including_accrued_interest",
        "short_term_debt_including_accrued_interest",
        "lease_liability",
        "ppe_net",
        "rou_net",
        "intangibles_net",
        "cwip",
        "intangibles_under_development",
        "equity",
    }
    keys(rolls, expected_rolls, "reconciliations")
    for name, row in rolls.items():
        if not isinstance(row, dict) or not {"opening", "closing"} <= row.keys():
            raise ReportedStatementError(f"{name}: missing opening/closing")
        for field, value in row.items():
            number(value, f"{name}.{field}")
        check(
            f"FY{base_year} {name} roll",
            sum(v for k, v in row.items() if k != "closing"),
            row["closing"],
        )
    links = {
        "lease_liability": ("liabilities", "leases"),
        "ppe_net": ("assets", "ppe"),
        "rou_net": ("assets", "rou_assets"),
        "intangibles_net": ("assets", "intangibles"),
        "cwip": ("assets", "cwip"),
        "intangibles_under_development": ("assets", "intangibles_under_development"),
        "equity": ("reported_totals", "equity"),
    }
    for roll_name, (section, field) in links.items():
        for index, endpoint in [(0, "opening"), (1, "closing")]:
            check(
                f"FY{base_year} {roll_name} {endpoint} to statement",
                rolls[roll_name][endpoint],
                case["annuals"][index][section][field],
            )
    for roll_name, pool, accrued in [
        ("term_debt_including_accrued_interest", "term_debt", "accrued_term_interest"),
        (
            "short_term_debt_including_accrued_interest",
            "revolver",
            "accrued_short_term_interest",
        ),
    ]:
        for index, endpoint in [(0, "opening"), (1, "closing")]:
            row = case["annuals"][index]
            check(
                f"FY{base_year} {roll_name} {endpoint} to statement",
                rolls[roll_name][endpoint],
                row["liabilities"][pool] + row["reported_totals"][accrued],
            )
    check(
        f"FY{base_year} D&A notes to income statement",
        -rolls["ppe_net"]["depreciation"]
        - rolls["rou_net"]["depreciation"]
        - rolls["intangibles_net"]["amortisation"],
        case["annuals"][1]["income"]["depreciation_amortisation"],
    )
    names = set()
    cohort_totals = {"ppe": 0.0, "rou_assets": 0.0, "intangibles": 0.0}
    if not isinstance(asset_cohorts(case), list):
        raise ReportedStatementError("asset cohorts must be a list")
    for row in asset_cohorts(case):
        keys(row, {"name", "account", "net_book_value"}, "asset cohort")
        if row["name"] in names or row["account"] not in cohort_totals:
            raise ReportedStatementError("duplicate asset cohort or invalid account")
        names.add(row["name"])
        cohort_totals[row["account"]] += number(row["net_book_value"], "book value", 0)
    for account, value in cohort_totals.items():
        check(
            f"FY{base_year} opening cohort {account}",
            value,
            case["annuals"][-1]["assets"][account],
        )
    if version == 2:
        _reconcile_disclosures(case, check)
    failed = [c for c in checks if not c["passed"]]
    if failed:
        raise ReportedStatementError(
            "historical reconciliation failed: "
            + "; ".join(f"{c['name']} residual={c['residual']:.6f}" for c in failed)
        )
    return checks


def _reconcile_disclosures(case, check):
    row = case["annuals"][-1]
    a, inc, cf, totals = [
        row[k] for k in ("assets", "income", "cash_flow", "reported_totals")
    ]
    details = case["base_year_disclosures"]
    required = {
        "income_totals",
        "oci_components",
        "cash_flow_subtotals",
        "cash_and_bank",
        "trade_payables",
        "segment_revenue",
        "equity_issue",
        "transaction_expense",
    }
    keys(details, required, "base_year_disclosures")
    for section, values in details.items():
        for key, value in (
            values.items() if isinstance(values, dict) else [(section, values)]
        ):
            number(value, f"{section}.{key}")
    tag = f"FY{case['base_year']}"

    def c(label, calculated, reported):
        check(f"{tag} {label}", calculated, reported)

    t = details["income_totals"]
    c("income total", inc["revenue"] + inc["other_income"], t["total_income"])
    c(
        "expense total",
        sum(
            inc[k]
            for k in (
                "materials",
                "inventory_change_expense",
                "employee_expense",
                "other_expense",
                "finance_cost",
                "depreciation_amortisation",
            )
        ),
        t["total_expenses"],
    )
    c(
        "pre-JV profit",
        t["total_income"] - t["total_expenses"],
        t["profit_before_jv_and_tax"],
    )
    c("total tax", inc["current_tax"] + inc["deferred_tax"], t["total_tax"])
    c(
        "OCI components",
        sum(details["oci_components"].values()),
        inc["other_comprehensive_income"],
    )
    c(
        "total comprehensive income",
        inc["net_income"] + inc["other_comprehensive_income"],
        t["total_comprehensive_income"],
    )
    c(
        "profit attribution",
        t["profit_attributable_to_owners"] + t["profit_attributable_to_nci"],
        inc["net_income"],
    )
    c(
        "OCI attribution",
        t["oci_attributable_to_owners"] + t["oci_attributable_to_nci"],
        inc["other_comprehensive_income"],
    )
    number(t["weighted_average_shares_million"], "weighted shares", 0.000001)
    c(
        "basic EPS",
        t["profit_attributable_to_owners"] / t["weighted_average_shares_million"],
        t["basic_eps_inr"],
    )
    c("diluted EPS (no dilutive instruments)", t["basic_eps_inr"], t["diluted_eps_inr"])
    subtotals = details["cash_flow_subtotals"]
    c(
        "pre-working-capital cash",
        inc["profit_before_tax"] + sum(cf["operating_adjustments"].values()),
        subtotals["operating_profit_before_working_capital"],
    )
    c(
        "cash generated from operations",
        subtotals["operating_profit_before_working_capital"]
        + sum(cf["working_capital_movements"].values()),
        subtotals["cash_generated_from_operations"],
    )
    c(
        "net cash increase before exchange",
        cf["operating_total"] + cf["investing_total"] + cf["financing_total"],
        subtotals["net_increase_before_exchange"],
    )
    bank = details["cash_and_bank"]
    c(
        "cash note",
        bank["cash_on_hand"]
        + bank["current_bank_accounts"]
        + bank["deposits_under_three_months"],
        a["cash"],
    )
    c(
        "other bank note",
        bank["other_bank_deposits"] + bank["unpaid_dividend_accounts"],
        a["other_bank_balances"],
    )
    number(
        bank["pledged_bank_deposits"],
        "pledged bank deposits",
        0,
        bank["other_bank_deposits"],
    )
    c(
        "payables note",
        sum(details["trade_payables"].values()),
        row["liabilities"]["payables"],
    )
    seg = details["segment_revenue"]
    c(
        "segment revenue",
        seg["consumables_gross"] + seg["equipment"] - seg["intersegment"],
        inc["revenue"],
    )
    issue = details["equity_issue"]
    c(
        "share issue cash",
        issue["new_shares"] * issue["issue_price_inr"] / 1e6 - issue["issue_cost"],
        cf["financing"]["equity_issuance"],
    )
    c(
        "share issue proceeds",
        issue["net_cash_proceeds"],
        cf["financing"]["equity_issuance"],
    )
    # Shares use actual units here, avoiding currency rounding tolerance on share counts.
    delta_shares = round(
        (
            totals["shares_outstanding_million"]
            - case["annuals"][-2]["reported_totals"]["shares_outstanding_million"]
        )
        * 1e6
    )
    c("issued share count", delta_shares, issue["new_shares"])
    rolls = historical_rolls(case)
    c(
        "term cash to debt roll",
        cf["financing"]["term_borrowing_proceeds"]
        + cf["financing"]["term_principal_repayment"],
        rolls["term_debt_including_accrued_interest"]["cash_principal_movement"],
    )
    c(
        "short debt cash to debt roll",
        cf["financing"]["short_term_net_borrowing"],
        rolls["short_term_debt_including_accrued_interest"]["cash_principal_movement"],
    )
    c(
        "lease cash to debt roll",
        cf["financing"]["lease_principal_paid"],
        rolls["lease_liability"]["cash_principal_movement"],
    )
    c(
        "cash interest to debt rolls",
        cf["financing"]["borrowing_interest_paid"],
        rolls["term_debt_including_accrued_interest"]["interest_paid"]
        + rolls["short_term_debt_including_accrued_interest"]["interest_paid"],
    )
    for year in case["annuals"]:
        aa, ll, tt = year["assets"], year["liabilities"], year["reported_totals"]
        current_assets = sum(
            aa[k]
            for k in (
                "inventories",
                "current_investments",
                "receivables",
                "cash",
                "other_bank_balances",
                "current_loans",
                "other_current_financial_assets",
                "contract_assets",
                "current_tax_assets",
                "other_current_assets",
            )
        )
        current_liabilities = (
            tt["current_borrowings"]
            + tt["current_leases"]
            + sum(
                ll[k]
                for k in (
                    "payables",
                    "other_current_financial_liabilities",
                    "current_provisions",
                    "current_tax_liabilities",
                    "other_current_liabilities",
                )
            )
        )
        check(
            f"FY{year['fiscal_year']} current assets",
            current_assets,
            tt["current_assets"],
        )
        check(
            f"FY{year['fiscal_year']} current liabilities",
            current_liabilities,
            tt["current_liabilities"],
        )


# Companies whose full reported statements (the "base_year" schema) are stored.
TICKERS = {"Tega Industries Limited": "TEGA.NS"}


def financial_history_payload(case):
    """Turn reconciled full statements into the ratio module's history schema."""
    ticker = TICKERS.get(case.get("company"))
    if ticker is None:
        raise ReportedStatementError(
            "No ticker is registered for this company's full statements; "
            "use the normalized financial-history schema instead"
        )
    reconcile_history(case)
    source = case["source"]
    source_id = f"{ticker.split('.')[0].lower()}_ar_{case['base_year']}"
    annuals = []
    for row in case["annuals"]:
        inc, a, li, eq, cf, total = [
            row[k]
            for k in (
                "income",
                "assets",
                "liabilities",
                "equity",
                "cash_flow",
                "reported_totals",
            )
        ]
        annuals.append(
            {
                "fiscal_year": row["fiscal_year"],
                "period_end": row["period_end"],
                "source_id": source_id,
                "revenue": inc["revenue"],
                "ebit": inc["operating_ebit"],
                "depreciation_amortisation": inc["depreciation_amortisation"],
                "net_income": inc["net_income"],
                "net_income_to_owners": inc["net_income"],
                "finance_costs": inc["finance_cost"],
                "total_assets": total["assets"],
                "total_liabilities": total["liabilities"],
                "total_equity": total["equity"],
                "equity_to_owners": total["equity"] - eq["noncontrolling_interest"],
                "current_assets": total["current_assets"],
                "current_liabilities": total["current_liabilities"],
                "cash_and_equivalents": a["cash"],
                "total_debt": li["term_debt"] + li["revolver"] + li["leases"],
                "operating_cash_flow": cf["operating_total"],
                "capex": -cf["investing"]["capital_asset_purchases"],
                "notes": (
                    "Derived from complete reported statements. EBIT excludes "
                    "other income and JV profit; debt includes leases."
                ),
            }
        )
    return {
        "schema_version": 1,
        "company": {
            "name": case["company"],
            "ticker": ticker,
            "currency": "INR",
            "financial_unit": "million",
            "statement_basis": "consolidated",
            "data_kind": "reported",
        },
        "as_of": case["as_of"],
        "sources": [
            {
                "source_id": source_id,
                "title": source["title"],
                "published_on": source["published_on"],
                "url": source["url"],
                "locator": source["locators"]["balance_sheet"]
                + "; "
                + source["locators"]["cash_flow"],
            }
        ],
        "annuals": annuals,
        "notes": (
            "Reported history, derived from the reconciled full statements. "
            "No forecast values. Returns use average balances."
        ),
    }

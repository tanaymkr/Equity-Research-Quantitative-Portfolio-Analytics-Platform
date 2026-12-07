# Platform architecture

All code is in the `equity_analytics` package under `src/`. The existing data,
universe and price modules use only the Python standard library (SQLite
included). pandas and NumPy are installed for the factor, backtest, index and
portfolio work that builds on them.

```mermaid
flowchart LR
    subgraph Sources
        AR[Annual reports<br/>JSON transcriptions]
        NSE[NSE index lists]
        YF[Yahoo Finance<br/>daily prices]
    end
    subgraph Storage
        RDB[(research.sqlite<br/>filing versions)]
        UDB[(universe.sqlite<br/>dated membership)]
        MDB[(market.sqlite<br/>price snapshots)]
    end
    AR --> data --> RDB
    NSE --> universe --> UDB
    YF --> market --> MDB
    universe -- price config --> market
    RDB --> financials --> screening
    MDB -.-> research[signals, backtest,<br/>index, portfolio<br/>planned]
    UDB -.-> research
    RDB -.-> research
```

## Packages

| Package | Responsibility |
| --- | --- |
| `financials` | Normalized annual-statement contract, validation, ratios and reports; reconciliation of complete reported statements (`reported.py`) |
| `data` | `research.sqlite`: immutable filing versions, publication dates, ingestion audit trail, as-of queries, company comparison |
| `screening` | Filters and ranks dated fundamentals; flags any zero-substituted metric without altering source data |
| `universe` | NSE constituent parsing, dated membership in `universe.sqlite`, survivorship guard, company master, price-config export |
| `market` | `market.sqlite`: immutable price snapshots, corporate actions, Yahoo adapter, benchmark-calendar returns and reports |

## Design rules

- **Dates are explicit.** Financial facts carry a publication date separate
  from the period end; index lists carry an effective date; price snapshots
  carry a retrieval time. Queries select by these dates, never by load order.
- **Stored records are immutable.** A changed filing, list or price history is
  stored as a new version; nothing is silently overwritten. Re-imports are
  idempotent and failed imports roll back.
- **Missing stays missing.** Prices and statements are never forward-filled or
  zero-filled. The screener's zero substitution is the one deliberate,
  flagged exception, applied at its output boundary.
- **Full statements must reconcile.** Complete reported statements are loaded
  only after every balance-sheet, cash-flow and disclosure check passes;
  differences are reported, never plugged.
- **Separate databases.** Financial, universe and price data live in separate
  SQLite files, so a schema change in one cannot corrupt another.

Storage details: [data layer](DATA_LAYER.md), [price data](guides/price-data.md),
[research universe](guides/universe.md).

## Planned flow

Dated prices and fundamentals feed factor signals; signals are analysed
(information coefficient, quantile spreads) before any backtest; portfolio
construction turns signals into holdings; backtests and index calculations
consume holdings, prices and costs. See the [roadmap](ROADMAP.md).

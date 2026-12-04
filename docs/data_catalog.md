# Data Catalog / Classification Note

## Owner

The NFL Prediction Market project team is responsible for maintaining the
project's data copies, transformations, and analytical outputs. NFLverse and
Polymarket remain the source providers; their applicable rights are unchanged.

## Source

| Source | Data used |
|---|---|
| [NFLverse schedules](https://github.com/nflverse/nflverse-data/releases/download/schedules/games.csv) | Games, seasons, weeks, teams, kickoff times, final scores, and sportsbook moneylines |
| [Polymarket Gamma API](https://gamma-api.polymarket.com) | Events, moneyline markets, outcome tokens, and settlement information |
| [Polymarket Data API](https://data-api.polymarket.com) and [CLOB API](https://clob.polymarket.com) | Trades, wallet identifiers, and historical prices |

Scope: 2024, 2025, and 2026 data collected to date. Raw captures are stored in
Bronze; Silver, Gold, Neo4j, and research outputs are derived from those sources.
Acquisition timestamps are recorded in Bronze metadata alongside run IDs. Refreshes are
manual, through the ingest and downstream pipeline scripts.

## License

| Source | License / terms |
|---|---|
| NFLverse | [CC BY 4.0](https://github.com/nflverse/nflverse-data/blob/main/LICENSE.md). Attribute NFLverse and applicable upstream providers. |
| Polymarket | Subject to [Polymarket Terms of Use](https://polymarket.com/tos). An unrestricted open-data redistribution license has not been established for this project. |

Derived data retain the applicable source restrictions. Public API access does
not establish unrestricted redistribution rights.

## Sensitivity

| Classification | Data |
|---|---|
| Public reference | NFL schedules, scores, teams, market metadata, prices, and non-wallet-level aggregate statistics |
| Pseudonymous / restricted | Wallet addresses, transaction hashes, pseudonyms, wallet-level trade histories, graph relationships, research profiles, and logs containing these fields |
| Secret | Database passwords, cloud credentials, and connection URLs containing credentials |

These are project classification labels, not a claim that access restrictions
are enforced everywhere. Wallet identifiers are publicly accessible but linkable;
they are not anonymous.

## Retention

The repository does not define project-wide automatic expiry or an agreed
post-grading deletion date. Local data remain until manually removed. Bronze captures
are kept unchanged; Gold is rebuilt from Silver, and graph reloads remove stale
graph elements. These operations do not constitute time-based retention.

## Any PII Handling

Consistent wallet identifiers are needed to link trades and analyze repeated
participation across NFL markets. The implementation currently uses full wallet
addresses for this purpose; displaying those addresses publicly is not necessary
for the analysis. Addresses and transaction histories can be linked to people,
so they are treated as pseudonymous rather than anonymous data. Excluding
unnecessary profile fields reduces exposure.

| Layer / output | Current handling |
|---|---|
| Bronze | Raw responses are preserved unchanged and can retain wallet identifiers, pseudonyms, or other returned profile fields. |
| Silver | Retains wallet addresses, transaction hashes, and wallet pseudonyms. Dedicated personal-profile name, bio, and image columns are not loaded. |
| Gold and Neo4j | Retain full wallet addresses but omit pseudonyms. Surrogate keys do not anonymize the underlying addresses. |
| Research outputs | Wallet-level files remain linkable. Phase A published summaries shorten addresses; this is not universal masking across all outputs. |
| Rejection logs | Can contain identifying fields from rejected rows; automatic redaction is not implemented. |
| Dashboard and SQL results | The Traders view displays full addresses and profile links; the wallet co-participation query returns addresses. The Network page reads Neo4j and shortens some display labels, but retains full addresses in data and some hover text. |

Credentials and generated `data/` files are excluded from Git. The deployed
dashboard is documented as using read-only Gold access and Secrets Manager.
These controls do not anonymize wallet data or restrict dashboard visitors.
PII handling is therefore partial, not uniform throughout the project.

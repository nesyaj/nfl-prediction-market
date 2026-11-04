# Polymarket API documentation bundle

Official documentation snapshot downloaded on 2026-11-03 UTC (2026-11-02 America/Chicago). Each endpoint file preserves the official Markdown, including embedded OpenAPI parameter and response schemas, and identifies its source and retrieval time. These are documentation downloads, not live endpoint behavior tests.

## Contents

- [01-trades](01-trades.md)
- [02-prices-history](02-prices-history.md)
- [03-data-api-overview](03-data-api-overview.md)
- [04-resolutions](04-resolutions.md)
- [05-tokens](05-tokens.md)
- [06-positions](06-positions.md)
- [07-events-keyset](07-events-keyset.md)
- [08-event-by-id](08-event-by-id.md)
- [09a-series](09a-series.md)
- [09b-sports](09b-sports.md)
- [10-rate-limits](10-rate-limits.md)
- [11-llms-index](11-llms-index.md)
- [12-api-reference-index](12-api-reference-index.md)
- [13-predictions-index](13-predictions-index.md)
- [14-v1-to-v2-migration](14-v1-to-v2-migration.md)
- [15-data-freshness](15-data-freshness.md)

## Reading notes

- Files 01–06 cover Data API v2 on `https://data-api.polymarket.com`, including the requested `/v2/trades`, `/v2/prices-history`, `/v2/resolutions`, `/v2/tokens`, and `/v2/positions` routes. Official page titles differ from some requested names; the embedded OpenAPI blocks identify the routes.
- Files 07–09 cover Gamma on `https://gamma-api.polymarket.com`; both series and sports pages are included.
- File 03 contains “Paginate With Cursors,” the response contract, identifier conventions, and price-history retention/grain details. File 10 contains the published rate-limit tables.
- Files 11–13 preserve the top-level llms.txt and its API Reference and Predictions subindexes. The top-level index now delegates endpoint discovery to these nested indexes.
- Additional relevant references: v1-to-v2 migration (14) and data freshness (15). The indexes also link to market keyset pagination, token-to-market lookup, tags, and series-by-ID if more discovery context is needed.

## Important field and lifecycle distinctions

- Trades: `side` is BUY/SELL from the row wallet’s perspective; `size` is filled shares, not USD; `timestamp` is block time in Unix epoch seconds. See file 01 for limits, filters, sorting, and route-specific time-window behavior.
- Prices: consult file 02 for the complete bucket-width constraints, interval defaults, price observation semantics, terminal settlement points, and `resolution_seconds`. Explicit bucket requests and automatic grain selection have different retention behavior.
- Positions: the docs allow both `user` and `condition`, with condition narrowing the user query, and define `CLOSED` as exited positions. Resolution alone does not make a position CLOSED: settled but unredeemed winners remain in OPEN and can be selected with REDEEMABLE. Therefore do not treat `status=CLOSED` as a general resolved-market filter. This bundle records the documented contract; it does not verify historical market completeness or every filter combination against live responses.
- The series and sports documentation describes discovery interfaces; it does not guarantee NFL season coverage before 2025.

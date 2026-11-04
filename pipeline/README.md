# pipeline

Python code that moves data through the layers. Run modules from the repo root, for example `python -m pipeline.ingest.gamma --season 2025`.

| Folder | Purpose | Phase |
|---|---|---|
| common/ | Shared helpers: HTTP client with retries and rate limiting, logging, S3 and MySQL connections, settings loader | 1 |
| ingest/ | One module per source. Pulls from the API or file and writes raw (bronze) files. No cleaning here. | 1, 3 |
| checks/ | Read local bronze and write reports (for example, capture coverage vs. NFLverse). No API calls | 1 |
| silver/ | Reads bronze, cleans and types data, runs data-quality checks, loads silver tables in MySQL | 4 |
| gold/ | Builds the star schema from silver using SQL in MySQL | 5 |

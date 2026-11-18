"""Write immutable raw API responses to the local bronze working area.

Files use the same key that sync_bronze.sh later uploads to S3, for example:
    Bronze/polymarket_data/prices_history/season=2026/dt=2026-11-03/<file>.json

Local:  <repo>/data/bronze/<key>

Bronze is immutable, so write_json refuses to overwrite an existing key.
"""

import json

from pipeline.common.settings import REPO_ROOT

LOCAL_ROOT = REPO_ROOT / "data" / "bronze"


def envelope(run_id, source, endpoint, url, params, resp, extracted_at_utc):
    """Wrap one raw API response in the standard bronze metadata envelope.

    `response` is the body exactly as returned (parsed JSON, or the raw text if it was not JSON).
    """
    if resp is None:
        status, trace_id, body = None, None, None
    else:
        status, trace_id = resp.status_code, resp.headers.get("x-trace-id")
        try:
            body = resp.json()
        except ValueError:
            body = {"_non_json_text": resp.text}
    return {
        "run_id": run_id,
        "source": source,
        "endpoint": endpoint,
        "url": url,
        "params": params,
        "http_status": status,
        "trace_id": trace_id,
        "extracted_at_utc": extracted_at_utc,
        "response": body,
    }


def bronze_key(prefix, source, endpoint, season, dt, *parts):
    """Build a bronze key. `parts` are extra folders and the file name, for example (slug, "file.json")."""
    return "/".join([prefix, source, endpoint, f"season={season}", f"dt={dt}", *parts])


class BronzeStorage:
    def __init__(self, backend=None):
        if backend not in (None, "local"):
            raise ValueError("BronzeStorage writes locally; use sync_bronze.sh to upload to S3")

    def describe(self):
        return str(LOCAL_ROOT)

    def exists(self, key):
        return (LOCAL_ROOT / key).exists()

    def write_bytes(self, key, data, content_type="application/octet-stream"):
        """Write raw bytes exactly as given. Raises FileExistsError rather than overwrite bronze."""
        if self.exists(key):
            raise FileExistsError(f"Bronze key already exists: {key}")
        path = LOCAL_ROOT / key
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        return key

    def write_json(self, key, record):
        """Write one JSON record. Raises FileExistsError rather than overwrite bronze."""
        body = json.dumps(record, ensure_ascii=False).encode("utf-8")
        return self.write_bytes(key, body, content_type="application/json")

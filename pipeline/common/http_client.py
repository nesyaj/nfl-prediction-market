"""HTTP client with rate limiting and retries.

- Waits between requests so we stay under max_requests_per_second.
- Retries 429 and 5xx responses, honoring the Retry-After header when present,
  otherwise backing off 1, 2, 4, 8... seconds.
- Retries network errors the same way.
- Never raises on an HTTP error status: returns a Response object so the caller
  can save the raw body and decide what to do.
"""

import time

import requests

RETRY_STATUSES = {429, 500, 502, 503, 504}


class HttpClient:
    def __init__(self, max_requests_per_second=5, timeout_seconds=60, max_retries=5, logger=None):
        self.min_interval = 1.0 / max_requests_per_second
        self.timeout = timeout_seconds
        self.max_retries = max_retries
        self.log = logger
        self.session = requests.Session()
        self.session.headers["User-Agent"] = "uchicago-adsp-nfl-pipeline/1.0"
        self._last_call = 0.0
        self.request_count = 0

    def _wait_for_slot(self):
        wait = self.min_interval - (time.time() - self._last_call)
        if wait > 0:
            time.sleep(wait)
        self._last_call = time.time()

    def get(self, url, params=None):
        """GET with retries. Returns the final requests.Response, or None if the network failed every time."""
        params = {k: v for k, v in (params or {}).items() if v is not None}
        for attempt in range(self.max_retries + 1):
            self._wait_for_slot()
            self.request_count += 1
            try:
                resp = self.session.get(url, params=params, timeout=self.timeout)
            except requests.RequestException as exc:
                if attempt == self.max_retries:
                    if self.log:
                        self.log.error(f"Network error, giving up on {url}: {exc}")
                    return None
                self._sleep_before_retry(None, attempt, f"network error: {exc}")
                continue

            if resp.status_code in RETRY_STATUSES and attempt < self.max_retries:
                self._sleep_before_retry(resp.headers.get("Retry-After"), attempt, f"HTTP {resp.status_code}")
                continue
            return resp
        return None

    def _sleep_before_retry(self, retry_after, attempt, reason):
        try:
            delay = float(retry_after) if retry_after else 2 ** attempt
        except ValueError:
            delay = 2 ** attempt
        if self.log:
            self.log.warning(f"{reason}; retrying in {delay:.0f}s (attempt {attempt + 1}/{self.max_retries})")
        time.sleep(delay)

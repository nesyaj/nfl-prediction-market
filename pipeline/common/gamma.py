"""Shared Gamma helpers: walk /events/keyset to bronze, and pick out game moneyline markets.

Used by pipeline.ingest.gamma_events, the trades ingest, and the checks.
"""

import json
import re
from datetime import datetime, timezone

from pipeline.common.run_context import utc_now_iso
from pipeline.ingest.storage import bronze_key, envelope

# Game events look like nfl-<away>-<home>-<YYYY-MM-DD>. Props and futures have longer slugs.
GAME_SLUG = re.compile(r"^nfl-([a-z]+)-([a-z]+)-(\d{4}-\d{2}-\d{2})$")

# Polymarket codes seen in 2024 slugs -> NFLverse codes. 2025 and 2026 already use NFLverse codes.
TEAM_CODE_ALIASES = {"LAR": "LA", "WSH": "WAS", "LAS": "LV"}


def parse_utc(value):
    """Parse Gamma timestamps such as '2026-09-10T00:20:00Z' or '2026-09-10 00:20:00+00'."""
    if not value:
        return None
    text = str(value).strip().replace(" ", "T").replace("Z", "+00:00")
    if re.search(r"[+-]\d{2}$", text):  # '+00' -> '+00:00'
        text += ":00"
    try:
        dt = datetime.fromisoformat(text)
    except ValueError:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def find_series_id(http, storage, gamma_url, series_slug, key_prefix, run_id):
    """Return the Gamma series id for a slug such as nfl-2025, or None if it does not exist."""
    url, params = f"{gamma_url}/series", {"slug": series_slug}
    resp = http.get(url, params)
    storage.write_json(bronze_key(*key_prefix("series"), "series.json"),
                       envelope(run_id, "polymarket_gamma", "/series", url, params, resp, utc_now_iso()))
    if resp is None or resp.status_code != 200:
        return None
    body = resp.json()
    return str(body[0]["id"]) if isinstance(body, list) and body else None


def walk_events(http, storage, gamma_url, filters, key_prefix, run_id):
    """Follow /events/keyset to the end, saving every page to bronze. Returns (events, pages)."""
    url = f"{gamma_url}/events/keyset"
    events, cursor, page = [], None, 0
    while True:
        params = {**filters, "limit": 100, "after_cursor": cursor}
        resp = http.get(url, params)
        storage.write_json(bronze_key(*key_prefix("events_keyset"), f"events_p{page:03d}.json"),
                           envelope(run_id, "polymarket_gamma", "/events/keyset", url, params, resp, utc_now_iso()))
        if resp is None or resp.status_code != 200:
            raise RuntimeError(f"Gamma events page {page} failed: "
                               f"{resp.status_code if resp is not None else 'network error'}")
        body = resp.json()
        events.extend(body.get("events") or [])
        cursor, page = body.get("next_cursor"), page + 1
        if not cursor:
            return events, page


def is_moneyline(market, event_slug):
    """2025 and 2026 markets carry sportsMarketType. Older ones may not, so fall back to the
    market whose slug equals the event slug and has exactly two outcomes (same rule as EDA 02)."""
    if market.get("sportsMarketType"):
        return market["sportsMarketType"] == "moneyline"
    try:
        outcomes = json.loads(market.get("outcomes") or "[]")
    except ValueError:
        return False
    return market.get("slug") == event_slug and len(outcomes) == 2


def moneyline_games(events):
    """One row per game event with a moneyline market. Token ids stay strings.

    Home/away come from event.teams[].ordering; if teams are missing, from the slug (away first).
    """
    rows = []
    for e in events:
        slug = e.get("slug", "")
        m_slug = GAME_SLUG.match(slug)
        if not m_slug:
            continue
        market = next((m for m in e.get("markets") or [] if is_moneyline(m, slug)), None)
        if market is None:
            continue
        teams = e.get("teams") or []
        home = next((t.get("abbreviation", "").upper() for t in teams if t.get("ordering") == "home"), None)
        away = next((t.get("abbreviation", "").upper() for t in teams if t.get("ordering") == "away"), None)
        team_source = "teams"
        if not (home and away):
            away, home, team_source = m_slug.group(1).upper(), m_slug.group(2).upper(), "slug"
        home, away = TEAM_CODE_ALIASES.get(home, home), TEAM_CODE_ALIASES.get(away, away)
        rows.append({
            "slug": slug,
            "event_id": str(e.get("id")),
            "market_id": str(market.get("id")),
            "condition_id": market.get("conditionId"),
            "home": home,
            "away": away,
            "team_source": team_source,
            "kickoff_utc": parse_utc(market.get("gameStartTime")) or parse_utc(e.get("startTime")),
            "slug_date": m_slug.group(3),
            "closed": bool(market.get("closed")),
            "volume_shares": market.get("volumeNum"),
            "outcomes": json.loads(market.get("outcomes") or "[]"),
            "token_ids": [str(t) for t in json.loads(market.get("clobTokenIds") or "[]")],
        })
    return rows

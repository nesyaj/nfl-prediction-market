"""Offline tests for the repeatability fingerprint (no Neo4j, no MySQL)."""

import time
from datetime import datetime, timezone

import pipeline.graph.repeatability as rep
from pipeline.graph.extract import write_jsonl_gz


def test_digest_ignores_row_order():
    rows = [{"a": 1, "b": 2.5}, {"a": 2, "b": 3.0}]
    assert rep.content_digest(rows) == rep.content_digest(list(reversed(rows)))


def test_digest_ignores_key_order_and_load_id():
    a = [{"x": 1, "y": "k", "load_id": "graph_load_1"}]
    b = [{"y": "k", "x": 1, "load_id": "graph_load_2"}]
    assert rep.content_digest(a) == rep.content_digest(b)


def test_digest_detects_value_change():
    a = [{"trades": 3, "notional_usd": 10.0}]
    b = [{"trades": 6, "notional_usd": 10.0}]          # e.g. an increment instead of an overwrite
    assert rep.content_digest(a) != rep.content_digest(b)


def test_digest_detects_float_drift():
    assert rep.content_digest([{"v": 0.1 + 0.2}]) != rep.content_digest([{"v": 0.3}])


def test_naive_and_utc_datetimes_match():
    naive = datetime(2026, 9, 10, 0, 20)
    aware = naive.replace(tzinfo=timezone.utc)
    assert rep.canonical_value(naive) == rep.canonical_value(aware)


def test_compare_flags_missing_and_changed_parts():
    a = {"node:Team": {"rows": 32, "sha256": "aa"}, "rel:TRADED": {"rows": 5, "sha256": "bb"}}
    b = {"node:Team": {"rows": 32, "sha256": "aa"}, "rel:TRADED": {"rows": 5, "sha256": "cc"},
         "node:Extra": {"rows": 1, "sha256": "dd"}}
    by_item = {r["item"]: r["passed"] for r in rep.compare_parts(a, b)}
    assert by_item == {"node:Team": True, "rel:TRADED": False, "node:Extra": False}


def test_extract_compare_ignores_file_order_and_gzip_timestamp(tmp_path):
    rows = {name: [{"id": i, "v": f"{name}{i}"} for i in range(5)] for name in rep.EXTRACT_FILES}
    a, b = tmp_path / "a", tmp_path / "b"
    a.mkdir(), b.mkdir()
    for name, r in rows.items():
        write_jsonl_gz(a / f"{name}.jsonl.gz", r)
    time.sleep(1.1)                                   # different gzip header mtime
    for name, r in rows.items():
        write_jsonl_gz(b / f"{name}.jsonl.gz", list(reversed(r)))
    assert (a / "traded.jsonl.gz").read_bytes() != (b / "traded.jsonl.gz").read_bytes()
    assert rep.extract_fingerprint(a)["overall_sha256"] == rep.extract_fingerprint(b)["overall_sha256"]


def test_extract_compare_detects_changed_row(tmp_path):
    a, b = tmp_path / "a", tmp_path / "b"
    a.mkdir(), b.mkdir()
    for name in rep.EXTRACT_FILES:
        write_jsonl_gz(a / f"{name}.jsonl.gz", [{"id": 1, "v": 1}])
        write_jsonl_gz(b / f"{name}.jsonl.gz", [{"id": 1, "v": 2 if name == "traded" else 1}])
    results = {r["item"]: r["passed"] for r in rep.compare_parts(
        rep.extract_fingerprint(a)["parts"], rep.extract_fingerprint(b)["parts"])}
    assert results["traded"] is False
    assert results["teams"] is True


class FakeResult(list):
    def single(self):
        return self[0]


class FakeSession:
    """Answers the fingerprint queries with one Team and one Game and no relationships."""

    def run(self, cypher, **params):
        if "db.labels" in cypher:
            return FakeResult([{"label": "Team"}, {"label": "Game"}])
        if "relationshipTypes" in cypher:
            return FakeResult([])
        if cypher.startswith("MATCH (n) RETURN count"):
            return FakeResult([{"c": 2}])
        if cypher.startswith("MATCH ()-[r]->() RETURN count"):
            return FakeResult([{"c": 0}])
        if "DISTINCT n.load_id" in cypher:
            return FakeResult([{"id": "graph_load_x"}])
        if "MATCH (n:Team)" in cypher:
            return FakeResult([{"p": {"team_code": "CHI", "load_id": "graph_load_x"}}])
        if "MATCH (n:Game)" in cypher:
            return FakeResult([{"p": {"game_id": "2026_01_DET_CHI", "load_id": "graph_load_x"}}])
        return FakeResult([])


def test_graph_fingerprint_shape_with_fake_session():
    fp = rep.graph_fingerprint(FakeSession())
    assert fp["parts"]["node:Team"]["rows"] == 1
    assert fp["parts"]["rel:TRADED"]["rows"] == 0
    assert fp["unexpected_nodes"] == 0 and fp["unexpected_relationships"] == 0
    assert fp["load_ids"] == ["graph_load_x"]


# ---------------- run-all pass/fail logic

def _fp(sha="aa", load_ids=("graph_load_1",), extra=0):
    return {"parts": {"node:Team": {"rows": 32, "sha256": sha}}, "load_ids": list(load_ids),
            "unexpected_nodes": extra, "unexpected_relationships": 0}


GOOD_LOAD = {"status": "success", "cleanup_deleted": {"relationships": 0, "nodes": 0}}
SAME_EXTRACT = [{"item": "traded", "passed": True}]


def test_run_all_passes_when_everything_matches():
    checks = rep.evaluate_run(_fp(), _fp(), _fp(), SAME_EXTRACT, GOOD_LOAD, GOOD_LOAD)
    assert all(c["passed"] for c in checks)


def test_run_all_fails_on_changed_graph_or_deletions():
    changed = rep.evaluate_run(_fp(), _fp("bb"), _fp(), SAME_EXTRACT, GOOD_LOAD, GOOD_LOAD)
    assert not all(c["passed"] for c in changed)
    deleted = {"status": "success", "cleanup_deleted": {"relationships": 5, "nodes": 0}}
    assert not all(c["passed"] for c in rep.evaluate_run(_fp(), _fp(), _fp(), SAME_EXTRACT, deleted, GOOD_LOAD))


def test_run_all_fails_on_extract_difference_or_stray_elements():
    diff = [{"item": "traded", "passed": False}]
    assert not all(c["passed"] for c in rep.evaluate_run(_fp(), _fp(), _fp(), diff, GOOD_LOAD, GOOD_LOAD))
    stray = rep.evaluate_run(_fp(), _fp(extra=3), _fp(), SAME_EXTRACT, GOOD_LOAD, GOOD_LOAD)
    assert not all(c["passed"] for c in stray)

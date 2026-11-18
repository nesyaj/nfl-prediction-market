"""Offline unit tests: SQL library, registry, validation failures, run files, S3 controls, notebook loader."""

import json
import math

import numpy as np
import pandas as pd
import pytest

from pipeline.features import dataset, extract, params, queries, registry, s3, validate

# ---------------- SQL library


def test_every_query_has_one_scope_filter_and_known_params():
    allowed = set(params.sql_params())
    for name in queries.QUERIES:
        sql = queries.compose(name)
        assert sql.count("WITH scope_trades AS") == 1
        assert sql.count("g.season = %(season)s") == 1
        assert set(queries.required_params(sql)) <= allowed, name
        body = queries.read_sql(queries.QUERIES[name])
        assert "gold.fact_trade" not in body, f"{name} must read trades through scope_trades only"


def test_inline_params_refuses_missing_and_quoted_values():
    with pytest.raises(KeyError):
        queries.inline_params("SELECT %(season)s, %(nope)s", {"season": 2026})
    with pytest.raises(ValueError):
        queries.inline_params("SELECT %(x)s", {"x": "a'b"})
    assert queries.inline_params("x >= %(c)s", {"c": params.THRESHOLDS["fav_cut"]}) == "x >= 0.65"


# ---------------- registry


def test_registry_entries_are_valid_and_unique():
    names = registry.columns()
    assert len(names) == len(set(names))
    for f in registry.FEATURES:
        assert f.unit in registry.UNITS and f.set in registry.SETS and f.role in registry.ROLES, f.name
        assert not f.support or f.support in names, f.name


def test_experiment_sets_follow_the_approved_rules():
    a, b = set(registry.experiment_inputs("A")), set(registry.experiment_inputs("B"))
    assert b < a
    scale = {"n_trades", "n_games", "buy_notional_usd", "sell_notional_usd", "total_notional_usd",
             "median_trade_notional", "weeks_active", "longest_streak_weeks"}
    assert scale <= a and not (scale & b)                      # B excludes absolute scale
    never = set(registry.by_set("D")) | set(registry.by_set("S"))
    assert not (never & a)
    assert {"token_flow_balance", "winner_token_buy_share", "winner_token_sell_share",
            "close_drift_prob", "seen_in_prior_seasons"} <= set(registry.by_set("D"))
    assert {"first_week", "top_buy_team_code", "is_censored"} <= set(registry.by_set("S"))
    assert not [n for n in registry.columns() if n.startswith("sim_")]   # similarity is a separate workstream


# ---------------- validation catches problems


def tiny_table():
    df = pd.DataFrame({name: [np.nan, np.nan] for name in registry.columns()})
    df["proxy_wallet"] = ["a", "b"]
    for c in registry.columns():
        f = registry.BY_NAME[c]
        if f.role == "support" or c in ("n_trades", "n_games", "weeks_active", "longest_streak_weeks"):
            df[c] = [1, 1]
        elif f.unit == "flag":
            df[c] = [0, 0]
    df["top_buy_team_code"] = ["AAA", "BBB"]
    return df


def test_validation_flags_unregistered_column_and_duplicates():
    df = tiny_table()
    df["extra"] = 1
    df.loc[1, "proxy_wallet"] = "a"
    checks = {c["check"]: c["passed"] for c in validate.structure(df, {"wallets": 2})}
    assert not checks["columns not in registry"] and not checks["one row per proxy_wallet"]


def test_validation_flags_out_of_range_and_bad_null_pattern():
    df = tiny_table()
    df["n_pre"] = [0, 1]
    df["pregame_trade_share"] = [1.5, 0.5]           # out of [0, 1]
    df["final_hour_share"] = [0.2, np.nan]           # value where support is 0, NULL where it is 1
    rng = {c["check"]: c["passed"] for c in validate.ranges(df, params.SCOPE)}
    assert not rng["V2 range pregame_trade_share"]
    sup = {c["check"]: c for c in validate.supports(df)}
    c = sup["V4 final_hour_share NULL iff n_pre < 1"]
    assert not c["passed"] and c["actual"] == {"value_when_undefined": 1, "null_when_defined": 1}


def test_reconciliation_detects_missing_trades():
    df = tiny_table()
    for c in ("n_trades", "n_pre", "n_sell", "n_games", "n_buy", "n_post"):
        df[c] = [1, 1]
    df["n_sell"], df["n_post"] = [0, 0], [0, 0]
    df["total_notional_usd"] = df["buy_notional_usd"] = [1.0, 1.0]
    df["sell_notional_usd"] = [0.0, 0.0]
    ref = {"trades": 3, "pregame_trades": 2, "sell_trades": 0, "wallet_games": 2, "notional_usd": "2.000000"}
    checks = {c["check"]: c["passed"] for c in validate.reconciliation(df, ref)}
    assert not checks["V1 sum n_trades = gold trades"]
    assert checks["V1 sum notional = gold notional (+/- $0.01)"]


# ---------------- content hash and run files


def test_content_hash_ignores_row_and_column_order_but_not_values():
    a = pd.DataFrame({"proxy_wallet": ["x", "y"], "v": [0.1, np.nan], "n": [1, 2]})
    b = a.iloc[::-1][["n", "v", "proxy_wallet"]]
    assert extract.content_sha256(a) == extract.content_sha256(b)
    c = a.copy()
    c.loc[0, "v"] = 0.1 + 1e-15
    assert extract.content_sha256(a) != extract.content_sha256(c)


def make_run(tmp_path, status="validated"):
    df = tiny_table()
    run_id = "trader_features_20990101T000000Z_test01"
    out = tmp_path / run_id
    checks = [{"check": "x", "passed": status == "validated", "actual": 1, "expected": 1, "detail": ""}]
    ref = {"wallets": 2}
    manifest = extract.write_run(out, df, ref, checks, {"source": "test"}, {}, run_id, "t0", params.SCOPE,
                                 params.THRESHOLDS, params.BURST_SECONDS, tmp_path)
    return out, manifest


def test_written_run_loads_through_the_notebook_loader(tmp_path):
    out, manifest = make_run(tmp_path)
    assert manifest["status"] == "validated" and manifest["files"]["wallet_features.parquet"]["rows"] == 2
    ds = dataset.load_features(out.name, root=tmp_path)
    assert list(ds.inputs("B", cohort=False).columns) == ["proxy_wallet"] + registry.experiment_inputs("B")
    assert ds.describe("burst_share")["unit"] == "share"
    assert set(ds.columns("D")) == set(registry.by_set("D"))


def test_loader_refuses_failed_or_modified_runs(tmp_path):
    out, _ = make_run(tmp_path, status="failed")
    with pytest.raises(dataset.DatasetError, match="not validated"):
        dataset.load_features(out.name, root=tmp_path)
    out2, _ = make_run(tmp_path / "ok")
    pq = out2 / "wallet_features.parquet"
    pq.write_bytes(pq.read_bytes() + b"x")
    with pytest.raises(dataset.DatasetError, match="hash"):
        dataset.load_features(out2.name, root=tmp_path / "ok")


# ---------------- S3 controls (stub client, no AWS)


class StubS3:
    def __init__(self, existing=False):
        self.existing, self.objects, self.calls = existing, {}, []

    def list_objects_v2(self, **kw):
        self.calls.append(("list", kw))
        return {"KeyCount": 1} if self.existing else {"KeyCount": 0}

    def put_object(self, Bucket, Key, Body, **kw):
        self.objects[Key] = (Body.read(), kw)

    def head_object(self, Bucket, Key):
        return {"ContentLength": len(self.objects[Key][0])}


def test_upload_encrypts_and_writes_manifest_last(tmp_path):
    out, manifest = make_run(tmp_path)
    stub = StubS3()
    keys = s3.upload_run(out, client=stub, bucket="b")
    assert keys[-1].endswith("manifest.json") and keys[0].startswith(f"Features/trader/{manifest['run_id']}/")
    assert all(kw["ServerSideEncryption"] == "AES256" for _, kw in stub.objects.values())


def test_upload_refuses_unvalidated_existing_or_changed_runs(tmp_path):
    out, _ = make_run(tmp_path, status="failed")
    with pytest.raises(s3.PublishError, match="not 'validated'"):
        s3.upload_run(out, client=StubS3(), bucket="b")
    out2, _ = make_run(tmp_path / "ok")
    with pytest.raises(s3.PublishError, match="never overwritten"):
        s3.upload_run(out2, client=StubS3(existing=True), bucket="b")
    (out2 / "registry.json").write_text(json.dumps({"changed": True}))
    with pytest.raises(s3.PublishError, match="changed"):
        s3.upload_run(out2, client=StubS3(), bucket="b")


def test_ratio_is_null_when_support_is_zero():
    from pipeline.features.derive import kickoff_slot, ratio

    r = ratio(pd.Series([1.0, 2.0]), pd.Series([0, 4]))
    assert math.isnan(r[0]) and r[1] == 0.5
    assert kickoff_slot(pd.Timestamp("2026-09-11 00:20")) == "TNF"          # Thu 20:20 ET
    assert kickoff_slot(pd.Timestamp("2026-09-13 13:30")) == "OTHER"        # Sun 09:30 ET (international)
    assert kickoff_slot(pd.Timestamp("2026-09-13 20:25")) == "SUN_LATE"     # Sun 16:25 ET
    assert kickoff_slot(pd.Timestamp("2026-09-15 00:15")) == "MNF"          # Mon 20:15 ET

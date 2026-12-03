"""Read-only Q3 comparison. Run from repo root: python sql/analytical_queries/optimization/benchmark.py."""
import argparse
from datetime import datetime, timezone
from pathlib import Path
from statistics import median
import sys
from time import perf_counter

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))
from sqlalchemy import text
from pipeline.common.run_context import new_run_id
from pipeline.silver.rds_load import create_rds_engine, load_rds_config


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--season', type=int, default=2025)
    args = parser.parse_args()
    folder = Path(__file__).resolve().parent
    queries = {name: (folder / f'{name}.sql').read_text() for name in ('before', 'after')}
    params = {'season': args.season}
    config = load_rds_config()
    config["database"] = "gold"
    engine = create_rds_engine(config)
    try:
        with engine.connect() as conn:
            conn.execute(text('SET SESSION TRANSACTION READ ONLY'))
            conn.commit()
            with conn.begin():
                conn.execute(text('START TRANSACTION WITH CONSISTENT SNAPSHOT'))
                version = conn.execute(text('SELECT VERSION()')).scalar()
                results = {name: conn.execute(text(sql), params).fetchall()
                           for name, sql in queries.items()}
                if not results['before'] or results['before'] != results['after']:
                    raise RuntimeError('Empty or unequal results; optimization cannot be validated.')
                # Warm both queries once, then alternate order to limit order bias.
                for sql in queries.values():
                    conn.execute(text(sql), params).fetchall()
                timings = {name: [] for name in queries}
                for repeat in range(6):
                    order = ('before', 'after') if repeat % 2 == 0 else ('after', 'before')
                    for name in order:
                        start = perf_counter()
                        conn.execute(text(queries[name]), params).fetchall()
                        timings[name].append((perf_counter() - start) * 1000)
                plans = {name: '\n'.join(str(row[0]) for row in conn.execute(
                    text('EXPLAIN ANALYZE ' + sql), params)) for name, sql in queries.items()}
        run_id = new_run_id('sql_optimization')
        output = folder / 'results' / run_id
        output.mkdir(parents=True)
        for name, plan in plans.items():
            (output / f'{name}_explain.txt').write_text(plan + '\n')
        before, after = (median(timings[name]) for name in ('before', 'after'))
        report = f'''# Q3 summary-table optimization

Run ID: {run_id}
UTC: {datetime.now(timezone.utc).isoformat()}
MySQL: {version}; season: {args.season}; identical result rows: {len(results['before'])}.

| Query | Median client time (ms), 6 runs |
|---|---|
| Before: fact_trade | {before:.3f} |
| After: agg_wallet_game | {after:.3f} |

Before / after ratio: {before / after:.3f}x. A ratio below 1 means no speedup.

Raw timings (ms): {timings}

See before_explain.txt and after_explain.txt for actual server iterator times,
rows, and loops. Client timings include network and result transfer; the plans
are single executions and not averaged. Both queries used one read-only snapshot.
The summary already exists and is refreshed by the Gold build. This comparison
excludes its storage and refresh cost, and applies only to all-trades game totals,
not pregame slices. Do not rebuild Gold during this benchmark.
'''
        (output / 'README.md').write_text(report)
        print(report)
        print(f'Evidence: {output}')
    finally:
        engine.dispose()


if __name__ == '__main__':
    main()

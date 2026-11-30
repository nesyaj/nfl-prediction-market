"""Run graph/sql/m1_source_checks.sql read-only and save every result to one text file.

Run from the repo root:
  python graph/sql/run_m1_checks.py
Output: graph/sql/m1_results.txt (paste it back for review). Credentials come from .env and are never printed.
"""

from pathlib import Path

import pymysql

HERE = Path(__file__).parent
SQL_FILE = HERE / "m1_source_checks.sql"
OUT_FILE = HERE / "m1_results.txt"


def read_env(path=".env"):
    env = {}
    for line in Path(path).read_text().splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            key, value = line.split("=", 1)
            env[key.strip()] = value.strip().strip('"').strip("'")
    return env


def statements(text):
    """Yield (label, sql). Comment lines are skipped; a statement ends at a line ending in ';'.

    The label is the latest '-- C<n>.' comment, so follow-up queries in the same check share it.
    """
    label, buffer = "", []
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith("--"):
            if stripped.startswith("-- C"):
                label = stripped.lstrip("- ").strip()
            continue
        if stripped:
            buffer.append(line)
        if stripped.endswith(";"):
            yield label, "\n".join(buffer).rstrip(";")
            buffer = []


def main():
    env = read_env()
    conn = pymysql.connect(
        host=env["MYSQL_HOST"], port=int(env.get("MYSQL_PORT") or 3306),
        user=env["MYSQL_USER"], password=env["MYSQL_PASSWORD"],
        database="gold", connect_timeout=15,
    )
    out = []
    with conn.cursor() as cur:
        for label, sql in statements(SQL_FILE.read_text()):
            cur.execute(sql)
            if cur.description is None:      # SET / USE statements
                continue
            cols = [d[0] for d in cur.description]
            rows = cur.fetchall()
            out.append(f"=== {label or sql.splitlines()[0]}")
            out.append(" | ".join(cols))
            out.extend(" | ".join(str(v) for v in row) for row in rows)
            if not rows:
                out.append("(0 rows)")
            out.append("")
    conn.close()
    OUT_FILE.write_text("\n".join(out))
    print(f"Saved {sum(1 for l in out if l.startswith('==='))} result sets to {OUT_FILE}")


if __name__ == "__main__":
    main()

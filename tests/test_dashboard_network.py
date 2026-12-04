"""Static checks for the dashboard Network page (no Streamlit or Neo4j needed, so CI can run them)."""
import ast
from pathlib import Path

from pipeline.similarity.params import SIM

ROOT = Path(__file__).resolve().parents[1]
GRAPH_PY = ROOT / "dashboard" / "lib" / "graph.py"


def _constants() -> dict:
    tree = ast.parse(GRAPH_PY.read_text())
    out = {}
    for node in tree.body:
        if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
            try:
                out[node.targets[0].id] = ast.literal_eval(node.value)
            except ValueError:
                pass
    return out


def test_reused_research_queries_exist():
    for name in _constants()["RESEARCH_QUERIES"].values():
        assert (ROOT / "graph" / "cypher" / name).is_file(), name


def test_validation_query_not_on_dashboard():
    assert "c1v_wallet_summary.cypher" not in _constants()["RESEARCH_QUERIES"].values()


def test_c3_research_query_kept_in_repository():
    # The page replaced the C3 panel with the team network; the research query itself must stay.
    assert (ROOT / "graph" / "cypher" / "c3_neighbour_markets.cypher").is_file()


def test_explorer_limits_are_bounded():
    c = _constants()
    assert c["TRADER_LIMITS"] == (10, 25, 50, 100)
    assert set(c["RANKS"]) == {"games", "trades", "usd"}
    text = GRAPH_PY.read_text()
    # every explorer query sizes itself from a checked parameter, never a free-form number
    for fn in ("def team_traders", "def game_traders", "def neighbours"):
        body = text.split(fn, 1)[1].split("\ndef ", 1)[0]
        assert "_check(window" in body, fn


def test_dashboard_parameters_match_approved_similarity_params():
    c = _constants()
    assert c["MIN_DEGREE"] == SIM["min_degree"]
    assert c["K"] == SIM["k"]


def test_docker_image_includes_cypher_and_driver():
    assert "COPY graph/cypher/ graph/cypher/" in (ROOT / "Dockerfile").read_text()
    assert "neo4j" in (ROOT / "dashboard" / "requirements.txt").read_text()


def test_dashboard_queries_are_read_only():
    text = GRAPH_PY.read_text().upper()
    for word in ("CREATE ", "MERGE ", "DELETE ", "SET ", "REMOVE ", "DETACH "):
        assert word not in text, word

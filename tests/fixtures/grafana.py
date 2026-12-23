"""Expected Grafana resources shared by schema and live provisioning tests."""

from pathlib import Path

from core.types import JsonObject, parse_json_object

OBSERVABILITY_DIR = Path(__file__).parents[2] / "deploy" / "helm" / "agent-lab" / "files"
ALERTS_DIR = OBSERVABILITY_DIR / "grafana-alerts"


def load_dashboards() -> dict[str, JsonObject]:
    return {
        path.name: parse_json_object(path.read_text(encoding="utf-8"))
        for path in sorted((OBSERVABILITY_DIR / "dashboards").glob("*.json"))
    }

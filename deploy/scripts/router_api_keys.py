"""Read selected platform Router credentials for GitVerse or a partial Helm update."""

import argparse
import json
import sys
from pathlib import Path

PROVIDERS = {
    "aitunnel": "llmAitunnelApiKey",
    "cloud_ru": "llmCloudRuApiKey",
    "requesty": "llmRequestyApiKey",
}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("provider", choices=[*PROVIDERS, "all"])
    target = parser.add_mutually_exclusive_group(required=True)
    target.add_argument("--gitverse-dir", type=Path)
    target.add_argument("--helm", action="store_true")
    args = parser.parse_args()
    if args.helm and (args.provider == "all" or sys.stdout.isatty()):
        parser.error("Helm requires a single provider and a pipe")
    config = Path(__file__).resolve().parents[2] / "conf.local.json"
    llm = json.loads(config.read_bytes())["llm"]
    for slug, field in PROVIDERS.items():
        if args.provider not in (slug, "all"):
            continue
        key = llm.get(slug, {}).get("api_key")
        if args.provider == "all" and slug == "requesty" and not key:
            continue
        if not isinstance(key, str) or not key or key.startswith("YOUR_") or not all("!" <= ch <= "~" for ch in key):
            sys.exit(f"Проверьте llm.{slug}.api_key")
        if args.helm:
            json.dump({field: key}, sys.stdout)
        else:
            (args.gitverse_dir / f"LLM__{slug.upper()}__API_KEY").write_text(key)


if __name__ == "__main__":
    main()

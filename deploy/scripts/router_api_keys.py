"""Read selected platform Router credentials for GitVerse or a partial Helm update."""

import argparse
import json
import sys
from pathlib import Path
from typing import NamedTuple


class RouterSecret(NamedTuple):
    variable: str
    helm_field: str
    required_in_batch: bool = True

    @property
    def provider(self) -> str:
        # The platform uses LLM__<provider>__API_KEY for llm.<provider>.api_key.
        return self.variable.split("__")[1].lower()


SECRETS = (
    RouterSecret("LLM__AITUNNEL__API_KEY", "llmAitunnelApiKey"),
    RouterSecret("LLM__CAILA__API_KEY", "llmCailaApiKey", required_in_batch=False),
    RouterSecret("LLM__CLOUD_RU__API_KEY", "llmCloudRuApiKey"),
    RouterSecret("LLM__REQUESTY__API_KEY", "llmRequestyApiKey", required_in_batch=False),
)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("provider", choices=[*(secret.provider for secret in SECRETS), "all"])
    target = parser.add_mutually_exclusive_group(required=True)
    target.add_argument("--gitverse-dir", type=Path)
    target.add_argument("--helm", action="store_true")
    args = parser.parse_args()
    if args.helm and (args.provider == "all" or sys.stdout.isatty()):
        parser.error("Helm requires a single provider and a pipe")
    config = Path(__file__).resolve().parents[2] / "conf.local.json"
    llm = json.loads(config.read_bytes())["llm"]
    for secret in SECRETS:
        slug = secret.provider
        if args.provider not in (slug, "all"):
            continue
        key = llm.get(slug, {}).get("api_key")
        if args.provider == "all" and not secret.required_in_batch and not key:
            continue
        if not isinstance(key, str) or not key or key.startswith("YOUR_") or not all("!" <= ch <= "~" for ch in key):
            sys.exit(f"Проверьте llm.{slug}.api_key")
        if args.helm:
            json.dump({secret.helm_field: key}, sys.stdout)
        else:
            (args.gitverse_dir / secret.variable).write_text(key)


if __name__ == "__main__":
    main()

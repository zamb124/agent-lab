"""Build the offline operator worksheet using public details from the site's legal notice."""

from __future__ import annotations

import json
from argparse import ArgumentParser, Namespace
from pathlib import Path

from core.config.models import LegalConfig
from core.types import parse_json_object, require_json_object


def worksheet(legal: LegalConfig) -> str:
    name = legal.company_name_ru
    if not name.startswith("ООО "):
        raise ValueError("Check the operator's legal form before using the ООО worksheet")
    public = {
        "full": f"{legal.legal_form_ru} {name.removeprefix('ООО ')}",
        "short": name,
        "inn": legal.inn,
        "registry_check": (
            "30.12.2026 в 16:27 мск по ИНН 9717194941 реестр РКН ответил «Записей не найдено»."
            if (legal.inn, legal.ogrn) == ("9717194941", "1267700280132")
            else ""
        ),
        "ogrn": legal.ogrn,
        "kpp": legal.kpp,
        "address": legal.legal_address_ru,
        "mail": legal.dpo_email,
        "phone": legal.phone,
        "cloud": f"{legal.cloud_provider} · {legal.cloud_region}",
    }
    encoded = json.dumps(public, ensure_ascii=False).replace("<", r"\u003c").replace(">", r"\u003e")
    template = Path(__file__).with_suffix(".html").read_text(encoding="utf-8")
    marker = '"RKN_OPERATOR_RECORD"'
    if template.count(marker) != 1:
        raise ValueError("Invalid RKN template")
    return template.replace(marker, encoded)


class Options(Namespace):
    output: Path = Path.home() / "Linnex-RKN.html"


def main() -> None:
    parser = ArgumentParser(description=__doc__)
    _ = parser.add_argument("--output", type=Path, default=Options.output)
    args = parser.parse_args(namespace=Options())
    settings = Path(__file__).resolve().parents[2] / "conf.json"
    brands = require_json_object(parse_json_object(settings.read_text(encoding="utf-8"))["platform_brands"])
    legal = require_json_object(require_json_object(brands["linnex.io"])["legal"])
    content = worksheet(LegalConfig.model_validate(legal))
    with args.output.open("x", encoding="utf-8") as file:
        _ = file.write(content)
    print(args.output.resolve())


if __name__ == "__main__":
    main()

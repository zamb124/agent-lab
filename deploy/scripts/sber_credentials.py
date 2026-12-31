"""Передать проверенный комплект Сбер ID в GitVerse или процесс сборки Helm values."""

import argparse
import os
import sys
from pathlib import Path

from core.config.models import AuthProviderConfig
from core.identity.providers.sber import SberProvider
from core.types import JsonObject, parse_json_object, require_json_object

ROOT = Path(__file__).resolve().parents[2]


class Options(argparse.Namespace):
    gitverse_dir: Path | None = None
    helm: bool = False


def _provider(source: Path) -> JsonObject:
    data = parse_json_object(source.read_bytes(), "config")
    for field in ("auth", "providers", "sber"):
        data = require_json_object(data[field], field)
    return data


def credentials() -> dict[str, str]:
    source = ROOT / "conf.local.json"
    if not source.is_file() or source.stat().st_mode & 0o077:
        sys.exit("Нужен закрытый conf.local.json с правами 0600")
    try:
        local = _provider(source)
        defaults = _provider(ROOT / "conf.json")
        values: dict[str, str] = {}
        for key in ("client_id", "client_secret", "sber_p12_base64", "sber_p12_password"):
            value = local[key]
            if not isinstance(value, str) or not value or "\x00" in value:
                raise ValueError("Invalid Sber ID credentials")
            values[key] = value
        config = AuthProviderConfig.model_validate({**defaults, **values})
        if SberProvider(config).validate_config():
            return {"AUTH_SBER_" + key.removeprefix("sber_").upper(): value for key, value in values.items()}
    except (KeyError, ValueError, TypeError, OSError):
        # Не выводить ValidationError с исходными значениями.
        pass
    sys.exit("Сбер ID не настроен или сертификат недействителен. Секреты не изменены.")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    target = parser.add_mutually_exclusive_group(required=True)
    _ = target.add_argument("--gitverse-dir", type=Path)
    _ = target.add_argument("--helm", action="store_true")
    args = parser.parse_args(namespace=Options())
    values = credentials()
    if args.helm:
        if any(os.getenv(key) for key in values):
            sys.exit("Выберите один источник реквизитов Сбер ID")
        env = {**os.environ, **values, "AUTH_SBER_FROM_LOCAL": "0"}
        os.execvpe("bash", ["bash", str(ROOT / "deploy/scripts/helm_platform_secrets_keep.sh")], env)
    if args.gitverse_dir is None:
        sys.exit("Укажите каталог для GitVerse")
    _ = os.umask(0o077)
    for name, value in values.items():
        with (args.gitverse_dir / name).open("x") as output:
            _ = output.write(value)


if __name__ == "__main__":
    main()

"""Check the rendered production profile against the operator's offline archive."""

from __future__ import annotations

import hashlib
import sys
from argparse import ArgumentParser, Namespace
from pathlib import Path

from core.config.models import LegalRelease, PlatformBrandConfig, ServerConfig
from core.identity.legal_access import current_release, edition
from core.types import parse_json_object, require_json_object

_ROOT = Path(__file__).resolve().parents[2]


def verify_package(directory: Path, release: LegalRelease) -> list[str]:
    """The directory is private. Never print filenames, contents or personal details."""
    hashes = {
        "contracts": release.contracts, "data_map": release.data_map,
        "security": release.security, "payments": release.payments, "corporate_cards": release.corporate_cards,
        **{f"outstanding_offers/{key}": digest for key, digest in release.outstanding_offers.items()},
        **{f"ai_routes/{route}": digest for route, digest in release.ai_routes.items()},
        **{f"shop/{key}": item.evidence_sha256 for key, item in release.shops.items()},
    }
    errors: list[str] = []
    for key, digest in hashes.items():
        if digest is None:
            continue
        path = directory / digest
        if not path.is_file() or path.is_symlink() or path.stat().st_size == 0:
            errors.append(key)
            continue
        with path.open("rb") as stream:
            if hashlib.file_digest(stream, "sha256").hexdigest() != digest:
                errors.append(key)
    return errors


def scope_matches(directory: Path, release: LegalRelease) -> bool:
    """Compare with the complete scope held by the custodian, independently of app-conf."""
    path = directory / f"approval-{release.terms_sha256}.json"
    try:
        if path.is_symlink() or not path.is_file():
            return False
        approval = LegalRelease.model_validate_json(path.read_bytes())
    except (OSError, ValueError):
        return False
    return approval == release


def problems(config: Path, archive: Path | None) -> list[str]:
    payload = parse_json_object(config.read_text(encoding="utf-8"))
    brands = require_json_object(payload["platform_brands"])
    server = ServerConfig.model_validate(payload.get("server", {}))
    if server.env != "production":
        raise ValueError("Ожидался производственный профиль.")
    public = set(brands) - {"localhost", "lvh.me"}
    if not public:
        raise ValueError("Не задан домен оператора.")
    errors: list[str] = []
    if archive is None or not archive.is_dir() or archive.is_symlink() or archive.resolve().is_relative_to(_ROOT):
        errors.append("Нужен закрытый архив LINNEX_LEGAL_EVIDENCE за пределами репозитория.")
        archive = None
    for domain in sorted(public):
        brand = PlatformBrandConfig.model_validate(brands[domain])
        digest = edition(domain, brand)
        item = server.legal_releases.get(domain)
        if item is None or not current_release(item, digest, payments=False):
            errors.append(f"{domain} · нет действующего допуска к редакции {digest}")
            continue
        if archive is not None:
            if not scope_matches(archive, item):
                errors.append(f"{domain} · условия выпуска не совпадают с утверждёнными или отсутствуют в архиве")
            for field in verify_package(archive, item):
                errors.append(f"{domain} · отсутствует или изменён документ {field}")
    return errors


class Options(Namespace):
    archive: str = ""
    warn_only: bool = False


def check(profile: Path, archive: Path | None, *, warn_only: bool = False) -> None:
    errors = problems(profile, archive)
    if not errors:
        print("Параметры выпуска, сроки и контрольные суммы комплекта совпадают.")
        return
    if not warn_only:
        raise SystemExit("Комплект юридических документов не подтверждён.\n" + "\n".join(errors))
    for error in errors:
        print(f"[WARN] {error}", file=sys.stderr)
    print("[WARN] Выкладка продолжается. Архив документов не управляет созданием компаний и пополнениями.", file=sys.stderr)


def main() -> None:
    parser = ArgumentParser(description=__doc__)
    _ = parser.add_argument("--archive", default="")
    _ = parser.add_argument("--warn-only", action="store_true", help="Report evidence issues without blocking deployment")
    args = parser.parse_args(namespace=Options())
    profile = _ROOT / "deploy/helm/agent-lab/files/app-conf.json"
    check(profile, Path(args.archive) if args.archive else None, warn_only=args.warn_only)


if __name__ == "__main__":
    main()

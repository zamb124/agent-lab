"""Obtain a single Play-signed APK for RuStore without changing Play tracks."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess
import time
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import TYPE_CHECKING
from urllib.parse import quote

if TYPE_CHECKING:
    from google.auth.transport.requests import AuthorizedSession


def sign_bundle(session: AuthorizedSession, app: str, build: int, path: Path) -> None:
    """Stage only the bundle. Never replace releases or cancel an ongoing review."""
    data = path.read_bytes()
    digest = hashlib.sha256(data).hexdigest()
    edit = session.post(f"{app}/edits", json={}, timeout=60)
    edit.raise_for_status()
    url = f"{app}/edits/{edit.json()['id']}"
    committed = False
    try:
        listing = session.get(f"{url}/bundles", timeout=60)
        listing.raise_for_status()
        for bundle in listing.json().get("bundles", []):
            if bundle["versionCode"] == build:
                if bundle["sha256"] != digest:
                    raise SystemExit("Different AAB already uploaded. Use a new BUILD.")
                return
        upload = session.post(
            url.replace("/androidpublisher/v3/", "/upload/androidpublisher/v3/") + "/bundles",
            params={"uploadType": "media"},
            headers={"Content-Type": "application/octet-stream"},
            data=data,
            timeout=240,
        )
        upload.raise_for_status()
        bundle = upload.json()
        if bundle["versionCode"] != build or bundle["sha256"] != digest:
            raise SystemExit("Uploaded versionCode or SHA-256 mismatch")
        session.post(f"{url}:validate", timeout=60).raise_for_status()
        session.post(
            f"{url}:commit", params={"changesInReviewBehavior": "ERROR_IF_IN_REVIEW"}, timeout=90
        ).raise_for_status()
        committed = True
    finally:
        if not committed:
            session.delete(url, timeout=30)


def rustore_download(variant: dict, package: str) -> str:
    """Require a complete base APK, not a language, density or ABI split."""
    apks = variant.get("unprotectedGeneratedSplitApks")
    if not apks:
        universal = variant.get("generatedUniversalApk")
        if universal:
            return universal["downloadId"]
        raise SystemExit("No universal APK in Play")
    info = variant.get("targetingInfo", {})
    if info.get("packageName") != package:
        raise SystemExit("Unexpected package in Play targeting")
    candidates = {}
    for target in info.get("variant", []):
        targeting = target["targeting"]
        if set(targeting) != {"sdkVersionTargeting"}:
            raise SystemExit("RuStore requires an APK for all device configurations")
        levels = targeting["sdkVersionTargeting"].get("value", [])
        if len(levels) != 1 or not isinstance(levels[0].get("min"), int):
            raise SystemExit("Missing minimum Android SDK")
        minimum = levels[0]["min"]
        if minimum in candidates:
            raise SystemExit("Ambiguous APK for Android SDK")
        files = [a for a in apks if a["variantId"] == target["variantNumber"]]
        if len(files) != 1 or files[0]["moduleName"] != "base" or files[0].get("splitId"):
            raise SystemExit("Missing complete base APK. Build for RuStore without splits.")
        candidates[minimum] = files[0]["downloadId"]
    if not candidates or len(candidates) != len(apks):
        raise SystemExit("No complete APK in Play")
    # The lowest SDK variant also runs on newer Android (compressed DEX).
    return candidates[min(candidates)]


def verify_rustore_manifest(manifest: str) -> None:
    if "com.pairip.licensecheck." in manifest:
        raise SystemExit("APK requires Google Play licensing. Do not submit it to RuStore.")
    if "com.android.vending.splits.required" in manifest or re.search(
        r'android:(?:isSplitRequired\(.*?\)=true|requiredSplitTypes\(.*?\)="[^"]+)', manifest
    ):
        raise SystemExit("APK requires additional splits")


def main() -> None:
    from google.auth.transport.requests import AuthorizedSession
    from google.oauth2.service_account import Credentials

    profiles = json.loads(
        (Path(__file__).resolve().parents[1] / "config/products.json").read_text()
    )
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("product", choices=profiles)
    parser.add_argument("build", type=int, help="Google Play versionCode")
    parser.add_argument("directory", type=Path)
    parser.add_argument("--bundle", type=Path, help="Upload AAB for signing only")
    args = parser.parse_args()
    if args.build < 1:
        parser.error("Expected a positive versionCode")
    package = profiles[args.product]["android"]
    home = Path.home()
    sdk = Path(os.environ.get("ANDROID_HOME", home / "Library/Android/sdk")) / "build-tools/35.0.0"
    key = os.environ.get(
        "PLAY_JSON", str(home / ".android-keys/linnex-mobile-releases/play-testing.json")
    )
    credentials = Credentials.from_service_account_file(
        key, scopes=["https://www.googleapis.com/auth/androidpublisher"]
    )
    app = f"https://androidpublisher.googleapis.com/androidpublisher/v3/applications/{package}"
    url = f"{app}/generatedApks/{args.build}"
    with AuthorizedSession(credentials) as session:
        if args.bundle:
            sign_bundle(session, app, args.build, args.bundle)
        deadline = time.monotonic() + (240 if args.bundle else 0)
        while True:
            listing = session.get(url, timeout=60)
            pending = listing.status_code in (404, 409) or (
                listing.ok and not listing.json().get("generatedApks")
            )
            if not pending or time.monotonic() >= deadline:
                break
            time.sleep(8)
        listing.raise_for_status()
        variants = listing.json().get("generatedApks", [])
        if len(variants) != 1:
            raise SystemExit("Check signing keys and APK availability in Play Console")
        variant = variants[0]
        expected = profiles[args.product]["playSha256"].replace(":", "").lower()
        if variant["certificateSha256Hash"].replace(":", "").lower() != expected:
            raise SystemExit("Play signing certificate differs from products.json")
        download = quote(rustore_download(variant, package), safe="")
        apk = session.get(
            f"{url}/downloads/{download}:download", params={"alt": "media"}, timeout=120
        )
        apk.raise_for_status()

    args.directory.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=args.directory) as work:
        path = Path(work) / "universal.apk"
        path.write_bytes(apk.content)
        env = os.environ.copy()
        if (
            not env.get("JAVA_HOME")
            and (
                jbr := Path("/Applications/Android Studio.app/Contents/jbr/Contents/Home")
            ).is_dir()
        ):
            env["JAVA_HOME"] = str(jbr)
        signatures = subprocess.check_output(
            [sdk / "apksigner", "verify", "--print-certs", path], text=True, env=env
        )
        if re.findall(r"Signer #\d+ certificate SHA-256 digest: ([0-9a-f]+)", signatures) != [
            expected
        ]:
            raise SystemExit("Signing certificate differs from Google Play")
        info = subprocess.check_output([sdk / "aapt2", "dump", "badging", path], text=True)
        prefix = f"package: name='{package}' versionCode='{args.build}' "
        version = re.search(r"versionName='([0-9]+\.[0-9]+\.[0-9]+)'", info.splitlines()[0])
        if not info.startswith(prefix) or not version:
            raise SystemExit("Unexpected package, versionCode or versionName")
        manifest = subprocess.check_output(
            [sdk / "aapt2", "dump", "xmltree", path, "--file", "AndroidManifest.xml"],
            text=True,
        )
        verify_rustore_manifest(manifest)
        target = args.directory / f"{package}-{version[1]}-{args.build}.apk"
        path.chmod(0o600)
        if target.exists():
            if target.read_bytes() != apk.content:
                raise SystemExit(f"Refusing to overwrite {target}")
        else:
            target.hardlink_to(path)
        print(target)


if __name__ == "__main__":
    main()

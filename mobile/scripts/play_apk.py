"""Download a Play-signed universal APK for a second store without changing a release."""

import argparse
import json
import os
import re
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import quote

from google.auth.transport.requests import AuthorizedSession
from google.oauth2.service_account import Credentials


def main() -> None:
    profiles = json.loads(
        (Path(__file__).resolve().parents[1] / "config/products.json").read_text()
    )
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("product", choices=profiles)
    parser.add_argument("build", type=int, help="Google Play versionCode")
    parser.add_argument("directory", type=Path)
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
    url = f"https://androidpublisher.googleapis.com/androidpublisher/v3/applications/{package}/generatedApks/{args.build}"
    with AuthorizedSession(credentials) as session:
        listing = session.get(url, timeout=60)
        listing.raise_for_status()
        variants = listing.json()["generatedApks"]
        if len(variants) != 1 or "generatedUniversalApk" not in variants[0]:
            raise SystemExit("Check signing keys and universal APK availability in Play Console")
        variant = variants[0]
        expected = variant["certificateSha256Hash"].replace(":", "").lower()
        download = quote(variant["generatedUniversalApk"]["downloadId"], safe="")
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
        if '"com.pairip.licensecheck.LicenseActivity"' in manifest:
            raise SystemExit(
                f"{package} ({args.build}) requires Google Play licensing. "
                "Do not submit this APK to RuStore. Use a separate release with "
                "the same app signing certificate and test it without Google Play."
            )
        target = args.directory / f"{package}-{version[1]}-{args.build}.apk"
        path.chmod(0o600)
        if target.exists():
            if target.read_bytes() != apk.content:
                raise SystemExit(f"Refusing to overwrite {target}")
        else:
            target.hardlink_to(path)
        if variant.get("unprotectedGeneratedSplitApks"):
            print(
                "Play automatic protection enabled. Test installation and launch outside Google Play."
            )
        print(target)


if __name__ == "__main__":
    main()

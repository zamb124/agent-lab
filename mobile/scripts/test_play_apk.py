"""Offline checks for the RuStore release path."""

import hashlib
import unittest
from pathlib import Path
from unittest.mock import Mock

from play_apk import rustore_download, sign_bundle, verify_rustore_manifest


class RuStoreTests(unittest.TestCase):
    def setUp(self):
        self.apks = []
        self.targets = []
        for sdk in (29, 24):
            self.apks.append({"variantId": sdk, "moduleName": "base", "downloadId": str(sdk)})
            self.targets.append(
                {
                    "variantNumber": sdk,
                    "targeting": {"sdkVersionTargeting": {"value": [{"min": sdk}]}},
                }
            )
        self.variant = {
            "targetingInfo": {"packageName": "io.test", "variant": self.targets},
            "unprotectedGeneratedSplitApks": self.apks,
            "generatedUniversalApk": {"downloadId": "protected"},
        }

    def test_uses_lowest_sdk_without_play_protection(self):
        self.assertEqual(rustore_download(self.variant, "io.test"), "24")

    def test_rejects_incomplete_or_ambiguous_apk(self):
        with self.assertRaises(SystemExit):
            rustore_download(self.variant, "io.other")
        for field, value in (("splitId", "config.ru"), ("moduleName", "feature")):
            with self.subTest(field=field), self.assertRaises(SystemExit):
                rustore_download(
                    {
                        **self.variant,
                        "unprotectedGeneratedSplitApks": [
                            self.apks[0],
                            {**self.apks[1], field: value},
                        ],
                    },
                    "io.test",
                )
        self.apks.append(dict(self.apks[1]))
        with self.assertRaises(SystemExit):
            rustore_download(self.variant, "io.test")

    def test_refuses_play_licensing_and_required_splits(self):
        verify_rustore_manifest('android:requiredSplitTypes(0x0101064e)=""')
        for line in (
            'android:name="com.pairip.licensecheck.LicenseActivity"',
            'android:name="com.android.vending.splits.required"',
            'android:requiredSplitTypes(0x0101064e)="base__density"',
            "android:isSplitRequired(0x01010591)=true",
        ):
            with self.subTest(line=line), self.assertRaises(SystemExit):
                verify_rustore_manifest(line)

    def test_missing_targeting(self):
        self.targets.clear()
        with self.assertRaises(SystemExit):
            rustore_download(self.variant, "io.test")


class SigningTests(unittest.TestCase):
    def setUp(self):
        self.path = Path(__file__)
        self.bundle = {
            "versionCode": 13,
            "sha256": hashlib.sha256(self.path.read_bytes()).hexdigest(),
        }
        self.http = Mock()
        self.http.get.return_value.json.return_value = {}
        self.http.post.return_value.json.side_effect = [{"id": "edit"}, self.bundle]

    def test_sign_only(self):
        sign_bundle(self.http, "app", 13, self.path)
        self.assertEqual(
            [call.args[0] for call in self.http.post.call_args_list],
            [
                "app/edits",
                "app/edits/edit/bundles",
                "app/edits/edit:validate",
                "app/edits/edit:commit",
            ],
        )
        self.assertEqual(
            self.http.post.call_args.kwargs["params"]["changesInReviewBehavior"],
            "ERROR_IF_IN_REVIEW",
        )
        self.http.delete.assert_not_called()

    def test_same_bundle_never_reuploaded(self):
        self.http.get.return_value.json.return_value = {"bundles": [self.bundle]}
        sign_bundle(self.http, "app", 13, self.path)
        self.http.post.assert_called_once()
        self.http.delete.assert_called_once()

    def test_mismatch_never_committed(self):
        self.bundle["sha256"] = "wrong"
        with self.assertRaises(SystemExit):
            sign_bundle(self.http, "app", 13, self.path)
        self.assertEqual(self.http.post.call_count, 2)
        self.http.delete.assert_called_once()

import plistlib
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from framework_signing import bundle_identifier, frameworks, sign_frameworks, signature_problems


class FrameworkSigningTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.framework = self.root / "Game.framework"
        self.framework.mkdir()
        (self.framework / "Game").write_bytes(b"binary")
        self.properties = {"CFBundleIdentifier": "org.example.framework.Game", "CFBundleExecutable": "Game"}
        self.write_info()

    def write_info(self):
        (self.framework / "Info.plist").write_bytes(plistlib.dumps(self.properties))

    def test_missing_or_unresolved_identity_is_refused_before_signing(self):
        for value in (None, "", "$(PRODUCT_BUNDLE_IDENTIFIER)"):
            self.properties["CFBundleIdentifier"] = value if value is not None else 12
            self.write_info()
            with mock.patch("framework_signing.subprocess.run") as run:
                with self.assertRaisesRegex(ValueError, "CFBundleIdentifier"):
                    sign_frameworks(self.root)
                run.assert_not_called()

    def test_missing_plist_or_executable_is_refused(self):
        (self.framework / "Game").unlink()
        with self.assertRaisesRegex(ValueError, "CFBundleExecutable"):
            bundle_identifier(self.framework)
        (self.framework / "Info.plist").unlink()
        with self.assertRaises(FileNotFoundError):
            bundle_identifier(self.framework)

    def test_nested_frameworks_are_signed_before_their_container(self):
        child = self.framework / "Frameworks/Child.framework"
        child.mkdir(parents=True)
        self.assertEqual(frameworks(self.root), [child, self.framework])

    @unittest.skipUnless(sys.platform == "darwin", "requires macOS codesign and clang")
    def test_bare_dylib_identity_is_corrected_and_survives_sign_on_copy(self):
        binary = self.framework / "Game"
        subprocess.run(["xcrun", "clang", "-dynamiclib", "-x", "c", "-", "-o", str(binary)],
                       input="int fixture(void) { return 1; }\n", text=True, check=True, capture_output=True)
        # LibraryBuilder signs a bare executable with its filename before the bundle plist exists.
        subprocess.run(["codesign", "--force", "--sign", "-", "--identifier", "Game", str(binary)],
                       check=True, capture_output=True)
        self.assertTrue(any("do not match" in problem for problem in signature_problems(self.framework)))
        sign_frameworks(self.root)
        self.assertEqual(signature_problems(self.framework), [])
        self.assertEqual(plistlib.loads((self.framework / "Info.plist").read_bytes()), self.properties)
        embedded = self.root / "app/Frameworks/Game.framework"
        shutil.copytree(self.framework, embedded)
        # The same metadata preservation Xcode uses for CodeSignOnCopy must keep the corrected ID.
        subprocess.run(["codesign", "--force", "--sign", "-", "--preserve-metadata=identifier,entitlements,flags",
                        "--generate-entitlement-der", str(embedded)], check=True, capture_output=True)
        self.assertEqual(signature_problems(embedded), [])


if __name__ == "__main__":
    unittest.main()

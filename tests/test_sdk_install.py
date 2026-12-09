import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from amp.agents.run import install_sdk


class SDKInstallTests(unittest.TestCase):
    def test_windows_link_stub_copies_original_modules_and_is_idempotent(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source = root / "harnesses/assisted/robolab_harness"
            source.mkdir(parents=True)
            manual = root / "harnesses/_sdk_basic/robolab_harness"
            manual.mkdir(parents=True)
            (manual / "__init__.py").write_text("ORIGINAL = True\n")
            (source / "__init__.py").write_text("from ._manual import *\n")
            (source / "_manual").write_text("../../_sdk_basic/robolab_harness")
            spec = SimpleNamespace(sdk_package="robolab_harness", sdk_exclude=("*.pyc",))
            sdk = install_sdk(spec, source, root / "episode")
            self.assertEqual((sdk / "robolab_harness/_manual/__init__.py").read_text(),
                             (manual / "__init__.py").read_text())
            self.assertTrue((source / "_manual").is_file())
            self.assertEqual(install_sdk(spec, source, root / "episode"), sdk)

    def test_directory_link_cannot_escape_the_harness_tree(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source = root / "harnesses/assisted/robolab_harness"
            source.mkdir(parents=True)
            outside = root / "outside"
            outside.mkdir()
            (source / "_manual").write_text("../../../outside")
            spec = SimpleNamespace(sdk_package="robolab_harness", sdk_exclude=())
            with self.assertRaises(ValueError):
                install_sdk(spec, source, root / "episode")


if __name__ == "__main__":
    unittest.main()

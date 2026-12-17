import os
import re
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))
import gen_imports  # noqa: E402

ROOT = os.path.join(os.path.dirname(__file__), "..", "infra", "terraform")


class ImportGeneratorTests(unittest.TestCase):
    def test_every_import_target_exists_in_main_tf(self):
        main = open(os.path.join(ROOT, "main.tf"), encoding="utf-8").read()
        declared = set(re.findall(r'resource "([a-z_0-9]+)" "([a-z_0-9]+)"', main))
        targets = re.findall(r"to = (\w+)\.(\w+)", gen_imports.build("111122223333"))
        self.assertEqual(len(targets), 15)
        for rtype, rname in targets:
            self.assertIn((rtype, rname), declared)

    def test_account_id_only_comes_from_the_argument(self):
        out = gen_imports.build("999988887777")
        self.assertIn("999988887777", out)
        main = open(os.path.join(ROOT, "main.tf"), encoding="utf-8").read()
        self.assertIsNone(re.search(r"\b\d{12}\b", main))  # no hard-coded account id

    def test_rejects_bad_account(self):
        with self.assertRaises(SystemExit):
            gen_imports.main(["12345", "--out", os.devnull])


if __name__ == "__main__":
    unittest.main()

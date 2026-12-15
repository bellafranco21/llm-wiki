"""Backup of the archive: local copy (temporary folders only), encryption round trip, never the token."""
import os
import shutil
import subprocess
import tarfile
import tempfile
import unittest
from pathlib import Path

TMP = Path(tempfile.mkdtemp())
os.environ["WIKI_ARCHIVE"] = str(TMP / "Archivio")
os.environ["WIKI_BACKUP_DIR"] = str(TMP / "Backups")
os.environ["WIKI_CONFIG_DIR"] = str(TMP / "config")

import sys  # noqa: E402
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import backup  # noqa: E402
from common import Archive  # noqa: E402


class Backup(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        a = Archive(TMP / "Archivio")
        a.init()
        (a.fonti / "tasse" / "finto.txt").write_text("documento finto")
        (a.wiki / "tasse.md").write_text("# Tasse\n")

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(TMP, ignore_errors=True)

    def test_local(self):
        r = backup.run_local()
        self.assertTrue(r["ok"], r)
        f = backup.LOCAL_DIR / r["file"]
        self.assertEqual(oct(os.stat(f).st_mode & 0o777), "0o600")
        with tarfile.open(f) as t:
            names = t.getnames()
        self.assertIn("Archivio/fonti/tasse/finto.txt", names)
        self.assertIn("Archivio/wiki/tasse.md", names)
        self.assertEqual(backup.status()["local"]["copies"], len(backup.local_list()))

    @unittest.skipUnless(shutil.which("openssl") and Path("/usr/bin/openssl").exists(), "openssl")
    def test_encrypt_roundtrip(self):
        with tempfile.TemporaryDirectory() as d:
            plain = Path(d) / "a.tar.gz"
            plain.write_bytes(os.urandom(5000))
            enc = backup.encrypt(plain, "password di prova", d)
            out = Path(d) / "b"
            subprocess.run(["/usr/bin/openssl", "enc", "-d", "-aes-256-cbc", "-pbkdf2", "-iter", "200000", "-md", "sha256",
                            "-pass", "pass:password di prova", "-in", str(enc), "-out", str(out)], check=True)
            self.assertEqual(out.read_bytes(), plain.read_bytes())

    def test_not_connected(self):
        self.assertFalse(backup.status()["cloud"]["connected"])
        r = backup.run_cloud()
        self.assertFalse(r["ok"])


if __name__ == "__main__":
    unittest.main()

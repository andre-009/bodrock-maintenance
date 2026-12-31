import fcntl
import io
import os
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "ops"))

from cpanel_deploy import Deployment
from deploy_workflow import deploy
from maintenance_release import FILES, package, read_archive, read_files


def write_files(root, files):
    (root / "assets").mkdir(parents=True, exist_ok=True)
    for name, content in files.items():
        (root / name).write_bytes(content)


class DeploymentTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        workspace = Path(self.tmp.name)
        self.root = workspace / "bodrock-maintenance"
        self.old = read_files(REPO)
        write_files(self.root, self.old)
        self.new = dict(self.old)
        self.new["index.html"] = self.old["index.html"].replace(
            b"Happy holidays from Bodrock", b"Happy New Year from Bodrock"
        )
        self.assertNotEqual(self.new["index.html"], self.old["index.html"])
        self.release = workspace / "release"
        write_files(self.release, self.new)
        self.archive = workspace / "release.zip"
        package(self.release, self.archive)
        self.blob = self.archive.read_bytes()
        self.htaccess = self.root / ".htaccess"
        self.htaccess.write_text("# Existing redirect configuration\n")
        self.other_site = workspace / "unrelated-site"
        self.other_site.mkdir()
        (self.other_site / "index.html").write_text("untouched")

    def test_publish_and_rollback_preserve_unrelated_files(self):
        def verify(files, run_id):
            self.assertEqual(run_id, "123-1")
            self.assertEqual(files, read_files(self.root))
        remote = Deployment(self.root, verify)
        remote.execute("deploy", "123-1", self.blob)
        self.assertEqual(read_files(self.root), self.new)
        remote.execute("rollback", "999-1")
        self.assertEqual(read_files(self.root), self.new)
        remote.execute("rollback", "123-1")
        self.assertEqual(read_files(self.root), self.old)
        self.assertEqual(self.htaccess.read_text(), "# Existing redirect configuration\n")
        self.assertEqual((self.other_site / "index.html").read_text(), "untouched")

    def test_failed_https_automatically_restores_previous_release(self):
        def verify(files, run_id):
            self.assertEqual(read_files(self.root), self.new)
            raise OSError("simulated HTTPS failure")
        with self.assertRaisesRegex(OSError, "simulated HTTPS failure"):
            Deployment(self.root, verify).execute("deploy", "123-1", self.blob)
        self.assertEqual(read_files(self.root), self.old)

    def test_runner_verification_failure_requests_rollback(self):
        remote = Deployment(self.root, lambda *_: None)
        ssh_calls = []
        def ssh(args, **kwargs):
            command, run_id = args[-2:]
            ssh_calls.append(command)
            self.assertIn("StrictHostKeyChecking=yes", args)
            self.assertTrue(any(a.startswith("UserKnownHostsFile=") for a in args))
            self.assertNotIn("CPANEL_SSH_PRIVATE_KEY", kwargs["env"])
            remote.execute(command, run_id, kwargs["input"])
        config = {
            "GITHUB_REF": "refs/heads/main", "GITHUB_RUN_ID": "123",
            "GITHUB_RUN_ATTEMPT": "1", "CPANEL_SSH_HOST": "example.test",
            "CPANEL_SSH_USER": "fixture", "CPANEL_SSH_PORT": "22",
            "CPANEL_SSH_PRIVATE_KEY": "test-key", "CPANEL_SSH_KNOWN_HOSTS": "test-host",
        }
        with patch.dict(os.environ, config), patch("deploy_workflow.subprocess.run", ssh), \
                patch("deploy_workflow.verify_site", side_effect=OSError("public verification failed")):
            with self.assertRaisesRegex(OSError, "public verification failed"):
                deploy(self.archive)
        self.assertEqual(ssh_calls, ["deploy", "rollback"])
        self.assertEqual(read_files(self.root), self.old)

    def test_remote_lock_rejects_parallel_deployment(self):
        remote = Deployment(self.root, lambda *_: None)
        with (remote.state / "lock").open("wb") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            with self.assertRaises(BlockingIOError):
                remote.execute("deploy", "123-1", self.blob)
        self.assertEqual(read_files(self.root), self.old)

    def test_malformed_archive_cannot_write_outside_site(self):
        for extra in ("../index.html", ".htaccess", "assets/logo.php", "index.html"):
            with self.subTest(extra=extra):
                archive = io.BytesIO()
                with zipfile.ZipFile(archive, "w") as bundle:
                    for name in FILES:
                        bundle.writestr(name, self.new[name])
                    if extra == "index.html":
                        with self.assertWarns(UserWarning):
                            bundle.writestr(extra, b"modified")
                    else:
                        bundle.writestr(extra, b"modified")
                with self.assertRaises(ValueError):
                    read_archive(archive.getvalue())
                self.assertEqual(read_files(self.root), self.old)

    def test_rejects_unrelated_root_and_symlinked_asset(self):
        with self.assertRaises(ValueError):
            Deployment(self.other_site)
        target = self.other_site / "index.html"
        path = self.root / "assets/bodrock-logo.png"
        path.unlink()
        path.symlink_to(target)
        with self.assertRaises(ValueError):
            Deployment(self.root, lambda *_: None).execute("deploy", "123-1", self.blob)
        self.assertEqual(target.read_text(), "untouched")

    def test_non_main_ref_cannot_deploy(self):
        with patch.dict(os.environ, {"GITHUB_REF": "refs/heads/feature"}):
            with self.assertRaisesRegex(ValueError, "Only main"):
                deploy(self.archive)


if __name__ == "__main__":
    unittest.main()

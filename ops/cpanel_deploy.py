#!/usr/bin/env python3
"""Server-side forced command for the one maintenance document root."""
import fcntl
import json
import os
import pwd
import re
import shutil
import sys
import tempfile
from pathlib import Path

from maintenance_release import FILES, MAX_BYTES, read_archive, read_files, verify_site

RUN_ID = re.compile(r"[0-9]{1,24}-[0-9]{1,8}")


def allowed_id(run_id):
    if not isinstance(run_id, str) or not RUN_ID.fullmatch(run_id):
        raise ValueError("Invalid deployment run ID")
    return run_id


def replace_file(path, content, mode=0o644):
    if path.is_symlink():
        raise ValueError("Refusing to replace a symbolic link")
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as temporary:
        temp = Path(temporary.name)
        try:
            os.fchmod(temporary.fileno(), mode)
            temporary.write(content)
            temporary.flush()
            os.fsync(temporary.fileno())
            os.replace(temp, path)
        finally:
            if temp.exists():
                temp.unlink()


class Deployment:
    def __init__(self, root, verify=verify_site):
        if not root.is_dir() or root.resolve() != root or root.name != "bodrock-maintenance":
            raise ValueError("The approved bodrock-maintenance document root is unavailable")
        self.root = root
        self.verify = verify
        self.state = root / ".bodrock-deployment"
        if self.state.is_symlink():
            raise ValueError("Deployment state must be a real directory")
        self.state.mkdir(mode=0o700, exist_ok=True)
        if self.state.stat().st_mode & 0o077:
            raise ValueError("Deployment state directory permissions must be 700")
        self.journal = self.state / "journal.json"

    def _save(self, run_id, status):
        replace_file(self.journal, json.dumps({"run": run_id, "status": status}).encode(), 0o600)

    def _previous(self):
        if self.journal.is_symlink():
            raise ValueError("Deployment journal must be a regular file")
        if not self.journal.exists():
            return None
        previous = json.loads(self.journal.read_text())
        allowed_id(previous["run"])
        if previous["status"] not in {"pending", "published", "restored"}:
            raise ValueError("Invalid deployment journal")
        return previous

    def _install(self, files):
        if (self.root / "assets").is_symlink():
            raise ValueError("The website asset directory must be a real directory")
        for name in (*FILES[1:], FILES[0]):
            replace_file(self.root / name, files[name])

    def _restore(self, run_id):
        backup = self.state / allowed_id(run_id)
        if backup.is_symlink():
            raise ValueError("Rollback directory must be a real directory")
        self._install(read_files(backup))
        self._save(run_id, "restored")
        print(f"Restored the previous release for {run_id}", flush=True)

    def _deploy(self, run_id, archive, previous):
        files = read_archive(archive)
        old_files = read_files(self.root)
        with tempfile.TemporaryDirectory(dir=self.state) as pending_dir:
            snapshot = Path(pending_dir) / "snapshot"
            snapshot.mkdir()
            (snapshot / "assets").mkdir()
            for name, content in old_files.items():
                (snapshot / name).write_bytes(content)
            snapshot.rename(self.state / run_id)
        self._save(run_id, "pending")
        try:
            self._install(files)
            self.verify(files, run_id)
            self._save(run_id, "published")
        except BaseException:
            self._restore(run_id)
            raise
        if previous and previous["run"] != run_id:
            old = self.state / previous["run"]
            if old.is_dir() and not old.is_symlink():
                shutil.rmtree(old)
        print(f"Published release {run_id}", flush=True)

    def execute(self, command, run_id, archive=b""):
        allowed_id(run_id)
        lock_fd = os.open(self.state / "lock", os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
        with os.fdopen(lock_fd, "rb") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            previous = self._previous()
            if previous and previous["status"] == "pending":
                self._restore(previous["run"])
                previous = self._previous()
            if command == "deploy":
                if previous and previous["run"] == run_id:
                    raise ValueError("This deployment attempt was already used")
                self._deploy(run_id, archive, previous)
            elif command == "rollback":
                if previous and previous["run"] == run_id and previous["status"] == "published":
                    self._restore(run_id)
                else:
                    print("No active release matches this deployment attempt", flush=True)
            else:
                raise ValueError("Only deploy and rollback commands are supported")


def main():
    raw = os.environ.get("SSH_ORIGINAL_COMMAND", "")
    match = re.fullmatch(r"(deploy|rollback) ([0-9]{1,24}-[0-9]{1,8})", raw)
    if not match:
        raise ValueError("Only deploy and rollback commands are supported")
    command, run_id = match.groups()
    root = Path(pwd.getpwuid(os.getuid()).pw_dir).resolve() / "bodrock-maintenance"
    archive = sys.stdin.buffer.read(MAX_BYTES + 1) if command == "deploy" else b""
    Deployment(root).execute(command, run_id, archive)


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        print(f"Deployment failed: {error}", file=sys.stderr)
        sys.exit(1)

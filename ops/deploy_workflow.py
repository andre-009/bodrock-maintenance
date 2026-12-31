"""CI transport using a dedicated key and pinned SSH host identity."""
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

from maintenance_release import read_archive, verify_site


def deploy(archive_path):
    if os.environ.get("GITHUB_REF") != "refs/heads/main":
        raise ValueError("Only main may deploy")
    run_id = f"{os.environ['GITHUB_RUN_ID']}-{os.environ['GITHUB_RUN_ATTEMPT']}"
    if not re.fullmatch(r"[0-9]{1,24}-[0-9]{1,8}", run_id):
        raise ValueError("Invalid GitHub Actions attempt ID")
    host = os.environ["CPANEL_SSH_HOST"]
    user = os.environ["CPANEL_SSH_USER"]
    port = int(os.environ.get("CPANEL_SSH_PORT") or "22")
    if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9.-]*", host) or not re.fullmatch(r"[a-zA-Z0-9_][a-zA-Z0-9_-]*", user) or not 1 <= port <= 65535:
        raise ValueError("Invalid hosting connection settings")
    key = os.environ["CPANEL_SSH_PRIVATE_KEY"].strip()
    known_hosts = os.environ["CPANEL_SSH_KNOWN_HOSTS"].strip()
    if not key or not known_hosts:
        raise ValueError("A deployment key and pinned host key are required")
    archive = archive_path.read_bytes()
    files = read_archive(archive)

    with tempfile.TemporaryDirectory() as directory:
        directory = Path(directory)
        identity = directory / "key"
        identity.touch(mode=0o600)
        identity.write_text(key + "\n")
        pinned = directory / "known_hosts"
        pinned.write_text(known_hosts + "\n")
        child_environment = {k: v for k, v in os.environ.items() if k not in {
            "CPANEL_SSH_PRIVATE_KEY", "CPANEL_SSH_KNOWN_HOSTS"
        }}
        ssh = [
            "ssh", "-F", "/dev/null", "-T", "-p", str(port), "-i", str(identity),
            "-o", "StrictHostKeyChecking=yes", "-o", f"UserKnownHostsFile={pinned}",
            "-o", "GlobalKnownHostsFile=/dev/null", "-o", "BatchMode=yes",
            "-o", "IdentitiesOnly=yes", "-o", "IdentityAgent=none",
            "-o", "ClearAllForwardings=yes", "-o", "ConnectTimeout=10",
            "-o", "ServerAliveInterval=10", "-o", "ServerAliveCountMax=3",
            f"{user}@{host}",
        ]
        try:
            subprocess.run(ssh + ["deploy", run_id], input=archive,
                           check=True, timeout=225, env=child_environment)
            verify_site(files, run_id + "-runner")
        except Exception:
            print("Deployment or independent HTTPS check failed. Requesting guarded rollback.",
                  file=sys.stderr, flush=True)
            subprocess.run(ssh + ["rollback", run_id], input=b"",
                           check=True, timeout=45, env=child_environment)
            raise


if __name__ == "__main__":
    try:
        deploy(Path(sys.argv[1]))
    except Exception as error:
        print(f"Deployment workflow failed: {error}", file=sys.stderr)
        sys.exit(1)

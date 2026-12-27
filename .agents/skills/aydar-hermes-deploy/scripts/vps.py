"""Run via python3 - on a dedicated Linux host, without sudo."""
import fcntl
import hashlib
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import tempfile

REV = "4f19896848cf7d09d934ec99c12f1c2e6c7de6ec"
URL = "https://raw.githubusercontent.com/NousResearch/hermes-agent/" + REV + "/scripts/install.sh"
DIGEST = "4ce214a9ab9b862c1c950f2fa7fc5cb7d8da4e62fae82e3f775e82ce8ed0265c"


def state(home, osfile=Path("/etc/os-release")):
    if os.getuid() == 0:
        return "use_non_root"
    if not osfile.is_file() or platform.system() != "Linux":
        return "unsupported"
    fields = dict(line.split("=", 1) for line in osfile.read_text().splitlines() if "=" in line)
    distro = fields.get("ID", "").strip('"')
    if distro not in ("debian", "ubuntu") or platform.machine() not in ("x86_64", "aarch64"):
        return "unsupported"
    if any(os.getenv(k) for k in ("HERMES_HOME", "HERMES_INSTALL_DIR", "HERMES_PROFILE")):
        return "custom_profile"
    if shutil.which("hermes") or any(os.path.lexists(home / p) for p in (
            ".hermes", ".local/bin/hermes", ".config/systemd/user/hermes-gateway.service")):
        return "existing"
    if any(Path("/etc/systemd/system").glob("hermes*.service")):
        return "system_service"
    for tool in ("git", "bash", "curl"):
        if not shutil.which(tool):
            return "missing_" + tool
    if shutil.disk_usage(home).free < 5 * 1024**3:
        return "disk_review"
    return "ready"


def install(home):
    # Lock the home directory without creating a persistent lock file.
    fd = os.open(str(home), os.O_RDONLY | os.O_DIRECTORY)
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return "busy"
        result = state(home)
        if result != "ready":
            return result
        os.umask(0o077)
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "install.sh"
            subprocess.run(["curl", "-q", "--proto", "=https", "-fsS", "--max-time", "90",
                            "-o", str(src), URL], check=True)
            if hashlib.sha256(src.read_bytes()).hexdigest() != DIGEST:
                return "digest_mismatch"
            subprocess.run(["bash", str(src), "--channel", "stable", "--non-interactive",
                            "--no-gateway-service", "--skip-browser", "--skip-computer-use"],
                           stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL, check=True, cwd=tmp)
        cli = home / ".local/bin/hermes"
        if not cli.is_file() or not os.access(cli, os.X_OK):
            return "check_path"
        subprocess.run([str(cli), "--version"], check=True, stdin=subprocess.DEVNULL)
        return "cli_verified"
    finally:
        os.close(fd)


def main(args):
    home = Path.home()
    if args == ["check"]:
        status = state(home)
    elif args == ["install", "--approved"]:
        status = install(home)
    else:
        status = "usage_check_or_install_approved"
    print("aydar=" + status)
    return 0 if status in ("ready", "cli_verified") else 2


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except (OSError, subprocess.SubprocessError) as error:
        print("aydar=failed", type(error).__name__, getattr(error, "returncode", ""))
        sys.exit(1)

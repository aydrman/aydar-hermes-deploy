"""Offline checks. No system changes, network or real installer."""
import sys
import unittest
from pathlib import Path
from unittest.mock import patch, MagicMock
import tempfile
import hashlib

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / ".agents/skills/aydar-hermes-deploy/scripts"))
with patch.dict(sys.modules, {"fcntl": MagicMock()}):
    import vps
sys.modules["vps"] = vps


class VPS(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        self.release = self.home / "release"
        self.release.write_text('ID="ubuntu"')
        self.uid = self.mock("os.getuid", create=True, return_value=1000)
        self.mock("platform.system", return_value="Linux")
        self.mock("platform.machine", return_value="x86_64")
        self.mock("shutil.which", side_effect=lambda t: None if t == "hermes" else t)
        self.mock("shutil.disk_usage").return_value.free = 10**10
        self.run = self.mock("subprocess.run")
        self.mock("os.getenv", return_value=None)

    def mock(self, name, **options):
        p = patch("vps." + name, **options)
        self.addCleanup(p.stop)
        return p.start()

    def test_check(self):
        self.assertEqual(vps.state(self.home, self.release), "ready")
        self.run.assert_not_called()

    def test_existing(self):
        (self.home / ".hermes").mkdir()
        self.assertEqual(vps.state(self.home, self.release), "existing")

    def test_root(self):
        self.uid.return_value = 0
        self.assertEqual(vps.state(self.home, self.release), "use_non_root")

    def test_unsupported(self):
        self.release.write_text("ID=other")
        self.assertEqual(vps.state(self.home, self.release), "unsupported")

    def test_consent(self):
        installer = self.mock("install")
        self.assertNotEqual(vps.main(["install"]), 0)
        installer.assert_not_called()

    def simulate(self, state="ready", valid=False, busy=False):
        self.mock("state", return_value=state)
        self.mock("os.O_DIRECTORY", create=True, new=0)
        self.mock("os.umask")
        if valid:
            self.mock("DIGEST", new=hashlib.sha256(b"mock").hexdigest())
        cli = self.home / ".local/bin/hermes"
        cli.parent.mkdir(parents=True)
        cli.touch(mode=0o700)
        def run(args, **kw):
            if args[0] == "curl":
                Path(args[args.index("-o")+1]).write_bytes(b"mock")
        self.run.side_effect = run
        with patch.object(vps, "fcntl") as lock, patch.object(vps, "os", wraps=vps.os) as host:
            host.open.return_value = 88
            host.close.return_value = None
            host.O_DIRECTORY = host.O_RDONLY = 0
            host.access.return_value = True
            if busy:
                lock.flock.side_effect = BlockingIOError
            return vps.install(self.home)

    def test_changed_download(self):
        self.assertEqual(self.simulate(), "digest_mismatch")
        self.assertEqual(self.run.call_count, 1)

    def test_busy(self):
        self.assertEqual(self.simulate(busy=True), "busy")
        self.run.assert_not_called()

    def test_retry(self):
        self.assertEqual(self.simulate("existing"), "existing")
        self.run.assert_not_called()

    def test_install(self):
        self.assertEqual(self.simulate(valid=True), "cli_verified")
        self.assertEqual(self.run.call_count, 3)
        self.assertIn("--no-gateway-service", self.run.call_args_list[1].args[0])
        self.assertIn("--version", self.run.call_args.args[0])

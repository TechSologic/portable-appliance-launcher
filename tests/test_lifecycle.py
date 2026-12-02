import contextlib
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "config/includes.chroot/usr/local/lib/appliance_launcher"))
import launcher


class TransientDomainTests(unittest.TestCase):
    def test_exit_between_list_and_lookup(self):
        session = {"domain": "test-identity", "token": "owned"}
        gone = subprocess.CompletedProcess([], 1, "", "failed to get domain")
        with (patch.object(launcher, "virsh", side_effect=["test-identity", ""]) as listing,
              patch.object(launcher.subprocess, "run", return_value=gone)):
            self.assertFalse(launcher.running(session))
            self.assertEqual(listing.call_count, 2)

    def test_lookup_error_for_active_or_unreachable_domain(self):
        failed = subprocess.CompletedProcess([], 1, "", "cannot query domain")
        with patch.object(launcher.subprocess, "run", return_value=failed):
            with patch.object(launcher, "virsh", return_value="test-identity"):
                with self.assertRaisesRegex(ValueError, "cannot query domain"):
                    launcher.active_command("test-identity", "dumpxml")
            with patch.object(launcher, "virsh", side_effect=subprocess.CalledProcessError(1, "virsh")):
                with self.assertRaises(subprocess.CalledProcessError):
                    launcher.active_command("test-identity", "dumpxml")


class ApplianceSelectionTests(unittest.TestCase):
    def test_discovery_continues_after_a_rejected_guest(self):
        parts = [dict(uuid=name, number=f"8:{n}", diskseq="123", device=f"/dev/test{n}")
                 for n, name in enumerate(("first", "second", "third", "released"), start=1)]
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            for part in parts:
                paths = launcher.AppliancePaths(root / part["uuid"])
                paths.volume.mkdir(parents=True)
                (paths.volume / launcher.MARKER).touch()
            (root / "released/last-attachment").write_text("123")
            with (patch.object(launcher, "RUN", root), patch.object(launcher, "partitions", return_value=parts),
                  patch.object(launcher, "mounted", return_value={}),
                  patch.object(launcher, "read_volume", return_value=contextlib.nullcontext()),
                  patch.object(launcher, "definition_bytes", return_value=(b"xml", "digest")),
                  patch.object(launcher, "compile_domain"),
                  patch.object(launcher, "start", side_effect=[ValueError("rejected"), None]) as start,
                  contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO())):
                launcher.scan(automatic=True, launch=True)
            self.assertEqual([call.args for call in start.call_args_list],
                             [(parts[0], "digest"), (parts[1], "digest")])

    def test_active_session_blocks_discovery_and_manual_start(self):
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            (root / "first").mkdir()
            (root / "first/session.json").touch()
            with (patch.object(launcher, "RUN", root), patch.object(launcher, "partitions") as partitions,
                  patch.object(launcher, "mount_volume") as mount):
                launcher.scan(automatic=True, launch=True)
                with self.assertRaisesRegex(ValueError, "already"):
                    launcher.start({"uuid": "second"}, "a" * 64)
                mount.assert_not_called()
                partitions.assert_not_called()

    def test_shutdown_signals_all_guests_before_waiting(self):
        events = []
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            for name in ("first", "second"):
                paths = launcher.AppliancePaths(root / name)
                paths.directory.mkdir()
                paths.state.write_text(json.dumps({"domain": name}))
            with (patch.object(launcher, "RUN", root), patch.object(launcher, "running", return_value=True),
                  patch.object(launcher, "active_command", side_effect=lambda name, cmd: events.append((cmd, name))),
                  patch.object(launcher, "reconcile",
                               side_effect=lambda action, paths, session, deadline: events.append((action, session["domain"])))):
                launcher.reconcile_all("stop")
        self.assertEqual(events, [("shutdown", "first"), ("shutdown", "second"),
                                  ("stop", "first"), ("stop", "second")])


if __name__ == "__main__":
    unittest.main()

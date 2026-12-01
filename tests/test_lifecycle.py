from pathlib import Path
import subprocess
import sys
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


if __name__ == "__main__":
    unittest.main()

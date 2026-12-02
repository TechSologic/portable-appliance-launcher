import hashlib
import re
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from xml.etree import ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "config/includes.chroot/usr/local/lib/appliance_launcher"))
from definition import MARKER, compile_domain, definition_bytes, open_regular


class PortableDefinitionTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.volume = Path(temporary.name)
        self.xml = (ROOT / "examples" / MARKER).read_bytes()
        (self.volume / MARKER).write_bytes(self.xml)
        subprocess.run(["qemu-img", "create", "-q", "-f", "vmdk", "-o", "subformat=monolithicSparse",
                        str(self.volume / "system.vmdk"), "16M"], check=True)

    def compile(self, xml):
        return compile_domain(self.volume, xml, Path("/var/lib/libvirt/images/test"),
                              lambda handle, destination: None)

    def test_native_definition_and_schema(self):
        self.assertEqual(definition_bytes(self.volume), (self.xml, hashlib.sha256(self.xml).hexdigest()))
        runtime, identity, ram, cores = self.compile(self.xml)
        self.assertEqual((identity, ram, cores), ("82bed8d5-cc7b-47e2-af2b-ff209e1d10c1", 4096, 2))
        devices = ET.fromstring(runtime).find("devices")
        self.assertEqual(devices.find("video/model").get("type"), "vga")
        self.assertEqual(devices.find("graphics").attrib, {"type": "spice"})
        self.assertEqual(devices.find("graphics/listen").attrib,
                         {"type": "socket", "socket": "/run/portable-appliance-display/guest.sock"})
        out = self.volume / "runtime.xml"
        out.write_bytes(runtime)
        subprocess.run(["virt-xml-validate", str(out), "domain"], check=True)
        self.assertEqual(ET.fromstring(runtime).find("devices/disk/source").get("file"),
                         "/var/lib/libvirt/images/test/disk-0/system.vmdk")
        self.assertEqual((self.volume / MARKER).read_bytes(), self.xml)

    def test_uefi_firmware_and_variables(self):
        firmware = Path("/usr/share/OVMF/OVMF_VARS_4M.fd")
        variables = self.volume / "firmware-vars.fd"
        variables.write_bytes(firmware.read_bytes())
        xml = self.xml.replace(b"<os>", b'<os firmware="efi">').replace(
            b"</os>", b"<nvram>firmware-vars.fd</nvram></os>")
        runtime, _, _, _ = self.compile(xml)
        parsed = ET.fromstring(runtime)
        self.assertEqual(parsed.findtext("os/nvram"), "/var/lib/libvirt/images/test/firmware-vars.fd")
        self.assertEqual(parsed.findtext("os/loader"), "/usr/share/OVMF/OVMF_CODE_4M.fd")
        result = self.volume / "runtime.xml"
        result.write_bytes(runtime)
        subprocess.run(["virt-xml-validate", str(result), "domain"], check=True)
        variables.write_bytes(b"incomplete")
        with self.assertRaisesRegex(ValueError, "UEFI variables"):
            self.compile(xml)

    def test_qemu_content_id_after_guest_write(self):
        disk = self.volume / "system.vmdk"
        with disk.open("r+b") as handle:
            handle.seek(512)
            descriptor = handle.read(512)
            for cid, allowed in ((b"816e9b5", True), (b"0", True), (b"100000000", False), (b"", False)):
                with self.subTest(cid=cid):
                    rewritten = re.sub(rb"(?m)^CID=[0-9a-fA-F]+$", b"CID=" + cid, descriptor)
                    handle.seek(512)
                    handle.write(rewritten[:512].ljust(512, b"\0"))
                    handle.flush()
                    if allowed:
                        self.compile(self.xml)
                    else:
                        with self.assertRaisesRegex(ValueError, "expected standalone"):
                            self.compile(self.xml)

    def test_disk_subdirectory(self):
        (self.volume / "disks").mkdir()
        (self.volume / "system.vmdk").rename(self.volume / "disks/system.vmdk")
        self.compile(self.xml.replace(b'file="system.vmdk"', b'file="disks/system.vmdk"'))

    def test_unapproved_definition(self):
        for xml in (self.xml.replace(b'type="kvm"', b'type="qemu"'),
                    self.xml.replace(b'network="default"', b'network="other"'),
                    self.xml.replace(b'4096', b'999999'), self.xml.replace(b'</devices>', b'<extra/></devices>'),
                    self.xml.replace(b'</devices>', b'<graphics type="vnc" port="5900"/></devices>'),
                    self.xml.replace(b'<uuid>', b'<name>duplicate</name><uuid>')):
            with self.subTest(xml=xml), self.assertRaises(ValueError):
                self.compile(xml)

    def test_refuse_symlinks_and_parent_paths(self):
        (self.volume / "alias.vmdk").symlink_to(self.volume / "system.vmdk")
        for path in ("alias.vmdk", "../system.vmdk", "/system.vmdk"):
            with self.subTest(path=path), self.assertRaises((OSError, ValueError)):
                open_regular(self.volume, path)

    def test_refuse_distribution_disk(self):
        disk = self.volume / "system.vmdk"
        disk.unlink()
        subprocess.run(["qemu-img", "create", "-q", "-f", "vmdk", "-o", "subformat=streamOptimized",
                        str(disk), "16M"], check=True)
        with self.assertRaises(ValueError):
            self.compile(self.xml)


if __name__ == "__main__":
    unittest.main()

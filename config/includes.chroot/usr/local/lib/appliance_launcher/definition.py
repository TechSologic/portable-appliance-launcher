"""Validate the portable subset before passing a reconstructed definition to libvirt."""
import hashlib
import os
from pathlib import Path
import re
import stat
import struct
import uuid
from xml.etree import ElementTree as ET

from defusedxml.ElementTree import fromstring

DISPLAY_SOCKET = "/run/portable-appliance-display/guest.sock"
MARKER = "portable-appliance-launcher.xml"
MAX_XML = 65536
NAME = r"[A-Za-z0-9][A-Za-z0-9_.-]{0,62}"


def require(condition, message):
    if not condition:
        raise ValueError(message)


def open_regular(root, relative):
    parts = relative.split("/")
    require(1 <= len(parts) <= 8 and all(re.fullmatch(NAME, p) for p in parts),
            "expected a relative path of simple file names")
    dir_flags = os.O_NOFOLLOW | os.O_DIRECTORY | os.O_RDONLY
    parent = os.open(root, dir_flags)
    try:
        device = os.fstat(parent).st_dev
        for part in parts[:-1]:
            child = os.open(part, dir_flags, dir_fd=parent)
            os.close(parent)
            parent = child
            require(os.fstat(parent).st_dev == device, "unexpected nested mount")
        fd = os.open(parts[-1], os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=parent)
    finally:
        os.close(parent)
    handle = os.fdopen(fd, "rb")
    info = os.fstat(fd)
    if not (stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and info.st_dev == device):
        handle.close()
        raise ValueError("expected a regular file on the appliance volume")
    return handle


def definition_bytes(root):
    with open_regular(root, MARKER) as handle:
        data = handle.read(MAX_XML + 1)
    require(len(data) <= MAX_XML, "definition too large")
    return data, hashlib.sha256(data).hexdigest()


def check_vmdk(handle, basename):
    # Read only the fixed header and bounded embedded descriptor. Do not follow
    # paths embedded in media or invoke format autodetection on the host.
    header = handle.read(512)
    require(len(header) == 512 and header[:4] == b"KDMV", "expected sparse VMDK header")
    version, flags, capacity, grain, offset, count = struct.unpack_from("<IIQQQQ", header, 4)
    require(version == 1 and flags in (1, 3) and 0 < capacity <= 2**33 and
            8 <= grain <= 2048 and grain & (grain - 1) == 0 and offset == 1 and
            1 <= count <= 128, "unsupported sparse VMDK geometry or flags")
    descriptor = handle.read(count * 512)
    require(len(descriptor) == count * 512, "incomplete VMDK descriptor")
    raw, _, padding = descriptor.partition(b"\0")
    require(not padding.strip(b"\0"), "unexpected descriptor padding")
    values = {}
    extents = []
    for rawline in raw.decode("ascii").splitlines():
        line = rawline.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("RW "):
            extents.append(line)
            continue
        key, sep, value = line.partition("=")
        key, value = key.strip(), value.strip()
        require(sep and key not in values, "unexpected VMDK descriptor entry")
        if key.startswith("ddb."):
            require(re.fullmatch(r'ddb\.[A-Za-z0-9.]+', key) and
                    re.fullmatch(r'"[A-Za-z0-9 .:_-]{0,160}"', value), "unsupported VMDK metadata")
        else:
            require(key in ("version", "CID", "parentCID", "createType", "encoding"),
                    "unknown VMDK descriptor key")
        values[key] = value
    # QEMU may omit leading zeroes when it updates the 32-bit CID on a write.
    require(values.get("version") == "1" and re.fullmatch("[0-9a-fA-F]{1,8}", values.get("CID", ""))
            and values.get("createType") == '"monolithicSparse"' and values.get("parentCID") == "ffffffff"
            and values.get("encoding", '"UTF-8"') == '"UTF-8"', "expected standalone monolithicSparse VMDK")
    require(len(extents) == 1 and re.fullmatch(
        rf'RW\s+{capacity}\s+SPARSE\s+"{re.escape(basename)}"', extents[0]),
        "expected a single sparse extent naming the disk itself")


def layout(node, attributes=(), children=(), repeated=(), text=False):
    require(set(node.attrib) <= set(attributes), f"unexpected attribute on {node.tag}")
    require(text or not (node.text or "").strip(), f"unexpected text in {node.tag}")
    seen = set()
    for child in node:
        require(child.tag in children and (child.tag in repeated or child.tag not in seen)
                and not (child.tail or "").strip(), f"unexpected or duplicate child in {node.tag}")
        seen.add(child.tag)


def child(node, tag):
    item = node.find(tag)
    require(item is not None, f"missing {tag}")
    return item


def leaf(node, tag, attributes=(), text=False):
    item = child(node, tag)
    layout(item, attributes, text=text)
    return item


def compile_domain(root, xml, pinned, bind_file):
    """bind_file receives an open file and a host-owned destination, or does a dry run."""
    domain = fromstring(xml, forbid_dtd=True)
    require(domain.tag == "domain" and domain.attrib == {"type": "kvm"}, "expected KVM domain")
    layout(domain, ("type",), ("name", "uuid", "memory", "vcpu", "os", "devices"))
    name = leaf(domain, "name", text=True).text or ""
    require(re.fullmatch(NAME, name), "invalid domain name")
    identity = str(uuid.UUID(leaf(domain, "uuid", text=True).text or ""))
    memory = leaf(domain, "memory", ("unit",), text=True)
    require(memory.attrib == {"unit": "MiB"}, "expected memory in MiB")
    ram = int(memory.text or "0")
    cpus = int(leaf(domain, "vcpu", text=True).text or "0")
    require(64 <= ram <= 32768 and 1 <= cpus <= 16, "unsupported memory or vCPU count")

    os_node = child(domain, "os")
    layout(os_node, ("firmware",), ("type", "boot", "nvram"))
    kind = leaf(os_node, "type", ("arch", "machine"), text=True)
    require(kind.get("arch") == "x86_64" and kind.text == "hvm", "expected x86-64 hvm")
    require(leaf(os_node, "boot", ("dev",)).attrib == {"dev": "hd"}, "expected disk boot")
    machine = kind.get("machine", "pc-i440fx-10.0")
    require(machine in ("pc-i440fx-10.0", "pc-q35-10.0"), "unsupported machine type")
    kind.set("machine", machine)
    firmware = os_node.attrib.pop("firmware", "bios")
    require(firmware in ("efi", "bios"), "unsupported firmware")
    if firmware == "efi":
        nvram = leaf(os_node, "nvram", text=True)
        require(nvram.text and nvram.text.endswith(".fd"), "expected a UEFI variables file")
        with open_regular(root, nvram.text) as handle:
            template = Path("/usr/share/OVMF/OVMF_VARS_4M.fd")
            require(os.fstat(handle.fileno()).st_size == template.stat().st_size,
                    "UEFI variables must match the host 4M firmware layout")
            dest = pinned / "firmware-vars.fd"
            bind_file(handle, dest)
            nvram.text = str(dest)
        ET.SubElement(os_node, "loader", readonly="yes", type="pflash").text = "/usr/share/OVMF/OVMF_CODE_4M.fd"
    else:
        require(os_node.find("nvram") is None, "unexpected NVRAM for BIOS")

    devices = child(domain, "devices")
    layout(devices, children=("disk", "interface", "console"), repeated=("disk",))
    disks = devices.findall("disk")
    require(1 <= len(disks) <= 8, "expected one to eight disks")
    targets, files = set(), set()
    for index, disk in enumerate(disks):
        layout(disk, ("type", "device"), ("driver", "source", "target"))
        require(disk.attrib == {"type": "file", "device": "disk"}, "expected a file disk")
        require(leaf(disk, "driver", ("name", "type")).attrib == {"name": "qemu", "type": "vmdk"},
                "expected explicitly typed VMDK")
        source = leaf(disk, "source", ("file",))
        relative = source.get("file", "")
        basename = relative.split("/")[-1]
        require(relative.endswith(".vmdk") and relative not in files, "invalid or duplicate disk path")
        files.add(relative)
        target = leaf(disk, "target", ("dev", "bus"))
        dev = target.get("dev", "")
        require(target.get("bus") == "virtio" and re.fullmatch("vd[a-h]", dev) and dev not in targets,
                "expected a unique VirtIO disk target")
        targets.add(dev)
        with open_regular(root, relative) as handle:
            check_vmdk(handle, basename)
            dest = pinned / f"disk-{index}" / basename
            bind_file(handle, dest)
            source.set("file", str(dest))
        ET.SubElement(disk, "backingStore")

    nic = child(devices, "interface")
    layout(nic, ("type",), ("mac", "source", "model"))
    require(nic.attrib == {"type": "network"} and leaf(nic, "source", ("network",)).attrib ==
            {"network": "default"} and leaf(nic, "model", ("type",)).attrib == {"type": "virtio"},
            "expected VirtIO on the default NAT network")
    mac = leaf(nic, "mac", ("address",)).get("address", "")
    require(re.fullmatch(r"(?:[0-9a-fA-F]{2}:){5}[0-9a-fA-F]{2}", mac) and
            not int(mac[:2],16) & 1 and mac != "00:00:00:00:00:00", "invalid MAC address")
    require(leaf(devices, "console", ("type",)).attrib == {"type": "pty"}, "expected a PTY console")
    # Only the launcher chooses the local display endpoint.
    graphics = ET.SubElement(devices, "graphics", type="spice")
    ET.SubElement(graphics, "listen", type="socket", socket=DISPLAY_SOCKET)
    ET.SubElement(graphics, "clipboard", copypaste="no")
    ET.SubElement(graphics, "filetransfer", enable="no")
    ET.SubElement(ET.SubElement(devices, "video"), "model", type="vga")
    ET.SubElement(ET.SubElement(domain, "features"), "acpi")
    cpu = ET.SubElement(domain, "cpu", mode="custom", match="exact")
    ET.SubElement(cpu, "model", fallback="forbid").text = "qemu64"
    return ET.tostring(domain), identity, ram, cpus

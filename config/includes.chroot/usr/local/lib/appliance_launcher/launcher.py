"""USB discovery and the lifecycle of one transient libvirt domain."""
import argparse
import contextlib
import fcntl
import ipaddress
import json
import os
from pathlib import Path
import pwd
import re
import shutil
import stat
import subprocess
import sys
import time
from xml.etree import ElementTree as ET

from definition import MARKER, compile_domain, definition_bytes, require

RUN = Path("/run/appliance-launcher")
VOLUME = RUN / "volume"
STATE = RUN / "session.json"
FAULT = RUN / "fault"
PINNED = Path("/var/lib/libvirt/images/portable-appliance")
SYS = Path("/sys/class/block")
VIRSH = ("virsh", "-c", "qemu:///system")


def run(*args, **kwargs):
    return subprocess.run(args, text=True, check=True, **kwargs)


def output(*args):
    return run(*args, stdout=subprocess.PIPE).stdout.strip()


def virsh(*args):
    return output(*VIRSH, *args)


def mounted():
    # Targets created by this program have fixed paths without mountinfo escapes.
    lines = (line.split() for line in Path("/proc/self/mountinfo").read_text().splitlines())
    return {fields[4]: fields[2] for fields in lines}


def usb_partition(entry):
    path = entry.resolve(strict=True)
    if not (path / "partition").is_file() or not any(re.fullmatch(r"usb[0-9]+", p.name) for p in path.parents):
        return None
    if any((path / "holders").iterdir()):
        return None
    device = Path("/dev") / entry.name
    raw = output("udevadm", "info", "--query=property", "--path", str(path))
    props = dict(line.split("=", 1) for line in raw.splitlines() if "=" in line)
    filesystem = props.get("ID_FS_TYPE")
    if filesystem not in ("ext4", "ntfs") or props.get("ID_FS_USAGE") != "filesystem":
        return None
    fsid = props.get("ID_FS_UUID", "")
    pattern = r"[0-9A-Fa-f]{16}" if filesystem == "ntfs" else r"[a-f0-9]{8}-(?:[a-f0-9]{4}-){3}[a-f0-9]{12}"
    if not re.fullmatch(pattern, fsid):
        return None
    if props.get("ID_PART_ENTRY_TYPE", "").lower() in (
        "0xef", "c12a7328-f81f-11d2-ba4b-00a0c93ec93b", "21686148-6449-6e6f-744e-656564454649",
        "0657fd6d-a4ab-43c4-84e5-0933c84b4f4f", "0x82",
    ) or int(props.get("ID_PART_ENTRY_FLAGS", "0"), 0) & 0x84:
        return None
    return {"device": str(device), "uuid": fsid, "filesystem": filesystem, "number": (path / "dev").read_text().strip(),
            "diskseq": (path.parent / "diskseq").read_text().strip()}


def partitions():
    for entry in sorted(SYS.iterdir()):
        try:
            candidate = usb_partition(entry)
        except (FileNotFoundError, subprocess.CalledProcessError):
            continue  # Removal while enumerating.
        if candidate:
            yield candidate


def mount_volume(part, readonly):
    require(not VOLUME.is_mount() and part["number"] not in mounted().values(), "partition already mounted")
    with contextlib.ExitStack() as stack:
        fd = os.open(part["device"], os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        stack.callback(os.close, fd)
        info = os.fstat(fd)
        require(stat.S_ISBLK(info.st_mode) and f"{os.major(info.st_rdev)}:{os.minor(info.st_rdev)}" ==
                part["number"] and usb_partition(SYS / Path(part["device"]).name) == part, "USB device changed")
        device = f"/proc/self/fd/{fd}"
        flags = "nodev,nosuid,noexec"
        if part["filesystem"] == "ntfs":
            if not readonly:
                volume_info = subprocess.run(["ntfsinfo", "-m", device], pass_fds=(fd,), capture_output=True,
                                             text=True, env={**os.environ, "LC_ALL": "C"})
                volume_flags = re.search(r"^\s*Volume Flags:\s*0x([0-9a-fA-F]+)\s*$", volume_info.stdout, re.M)
                require(volume_info.returncode == 0 and volume_flags and not int(volume_flags[1], 16) & 1,
                        "NTFS volume is dirty or unreadable; check it in Windows and safely eject it")
            qemu = pwd.getpwnam("libvirt-qemu")
            # Use host ownership even when the drive carries its own NTFS user mapping.
            options = (f"{'ro' if readonly else 'rw'},{flags},norecover,usermapping=/dev/null,"
                       f"uid={qemu.pw_uid},gid={qemu.pw_gid},fmask=0177,dmask=0077,posix_nlink,streams_interface=none")
            run("ntfs-3g", "-o", options, device, str(VOLUME), pass_fds=(fd,))
        else:
            access = "ro,noload" if readonly else "rw"
            run("mount", "-n", "-i", "-c", "-t", "ext4", "-o", f"{access},{flags}", device, str(VOLUME), pass_fds=(fd,))
        try:
            require(mounted().get(str(VOLUME)) == part["number"]
                    and usb_partition(SYS / Path(part["device"]).name) == part, "unexpected mounted device")
            require(bool(os.statvfs(VOLUME).f_flag & os.ST_RDONLY) == readonly,
                    "volume could not be mounted in the requested mode; cleanly shut down Windows and safely eject it")
        except BaseException:
            run("umount", str(VOLUME))
            raise


@contextlib.contextmanager
def read_volume(part):
    mount_volume(part, True)
    try:
        yield
    finally:
        run("umount", str(VOLUME))


def scan(automatic=False):
    if STATE.exists():
        print("Session in progress. Use appliance status.")
        return
    for part in partitions():
        if automatic and (RUN / f"released-{part['diskseq']}").exists():
            continue
        if part["number"] in mounted().values():
            continue
        try:
            with read_volume(part):
                if (VOLUME / MARKER).is_symlink() or not (VOLUME / MARKER).is_file():
                    continue
                xml, digest = definition_bytes(VOLUME)
                compile_domain(VOLUME, xml, PINNED, lambda handle, dest: None)
                print(f'{part["device"]}  {part["uuid"]}  {digest}', flush=True)
        except (OSError, ValueError, ET.ParseError, subprocess.CalledProcessError) as exc:
            print(f'{part["device"]}: {exc}', file=sys.stderr)


def write_state(session):
    temp = STATE.with_suffix(".tmp")
    temp.write_text(json.dumps(session))
    temp.replace(STATE)


def bind_file(handle, target):
    target.parent.mkdir(mode=0o755, exist_ok=True, parents=True)
    target.touch(mode=0o600, exist_ok=False)
    run("mount", "-n", "-i", "-c", "--bind", f"/proc/self/fd/{handle.fileno()}", str(target),
        pass_fds=(handle.fileno(),))


def cleanup(media_present=True):
    for target in sorted(mounted(), key=len, reverse=True):
        if target.startswith(str(PINNED) + "/"):
            run("umount", target)
    if VOLUME.is_mount():
        if media_present:
            run("sync", "-f", str(VOLUME))
        run("umount", str(VOLUME))
    if PINNED.exists():
        shutil.rmtree(PINNED)
    (RUN / "domain.xml").unlink(missing_ok=True)
    STATE.unlink(missing_ok=True)


def prepare_network():
    xml = ET.fromstring(virsh("net-dumpxml", "default"))
    require(xml.find("forward") is not None and xml.find("forward").get("mode") == "nat",
            "default network must use NAT")
    node = next(n for n in xml.findall("ip") if n.get("family", "ipv4") == "ipv4")
    bridge = xml.find("bridge").get("name")
    routes = json.loads(output("ip", "-j", "-4", "route", "show"))
    occupied = [ipaddress.ip_network(r["dst"], strict=False) for r in routes
                if r.get("dst", "default") != "default" and r.get("dev") != bridge]
    network = ipaddress.ip_network(f'{node.get("address")}/{node.get("netmask") or node.get("prefix")}', strict=False)
    active = "default" in virsh("net-list", "--name").splitlines()
    if any(network.overlaps(route) for route in occupied):
        require(not active, "active NAT subnet overlaps an upstream route; stop the default network and retry")
        available = (ipaddress.ip_network(f"192.168.{i}.0/24") for i in range(1, 255))
        network = next((n for n in available if all(not n.overlaps(r) for r in occupied)), None)
        require(network is not None, "no available NAT subnet")
        node.attrib.clear()
        node.attrib.update(address=str(network[1]), netmask=str(network.netmask))
        dhcp = node.find("dhcp/range")
        require(dhcp is not None, "default NAT network lacks a DHCP range")
        dhcp.attrib.update(start=str(network[2]), end=str(network[-2]))
        config = RUN / "network.xml"
        config.write_bytes(ET.tostring(xml))
        virsh("net-define", str(config))
    if not active:
        virsh("net-start", "default")


def start(fsid, digest):
    require(not STATE.exists() and not FAULT.exists(), "use appliance status and resolve the existing session or fault")
    require(re.fullmatch("[a-f0-9]{64}", digest), "expected the SHA-256 printed by appliance scan")
    matches = [p for p in partitions() if p["uuid"] == fsid]
    require(len(matches) == 1, "expected exactly one eligible USB partition with that filesystem UUID")
    part = matches[0]
    require(os.access("/dev/kvm", os.R_OK | os.W_OK), "hardware virtualization is unavailable")
    with read_volume(part):
        xml, seen = definition_bytes(VOLUME)
        require(seen == digest, "definition changed since approval")
        _, identity, ram, cpus = compile_domain(VOLUME, xml, PINNED, lambda handle, dest: None)
    free = int(re.search(r"^MemAvailable:\s+(\d+)", Path("/proc/meminfo").read_text(), re.M)[1]) // 1024
    require(ram + 384 <= free and cpus <= len(os.sched_getaffinity(0)), "insufficient host memory or vCPUs")
    require(not virsh("list", "--uuid"), "another guest is active")
    require(identity not in virsh("list", "--all", "--uuid").splitlines(), "domain UUID is already defined")
    require(ET.fromstring(xml).findtext("name") not in virsh("list", "--all", "--name").splitlines(),
            "domain name is already defined")
    require(not PINNED.exists(), "stale disk bindings need operator inspection")
    prepare_network()
    session = dict(part, domain=identity, token=os.urandom(16).hex())
    write_state(session)
    try:
        mount_volume(part, False)
        xml, seen = definition_bytes(VOLUME)
        require(seen == digest, "definition changed while mounting read-write")
        runtime, _, _, _ = compile_domain(VOLUME, xml, PINNED, bind_file)
        domain = ET.fromstring(runtime)
        metadata = ET.SubElement(domain, "metadata")
        ET.SubElement(metadata, "{urn:portable-appliance-launcher}session").text = session["token"]
        config = RUN / "domain.xml"
        config.write_bytes(ET.tostring(domain))
        run("virt-xml-validate", str(config), "domain")
        virsh("create", "--validate", str(config))
    except BaseException:
        # A lost libvirt reply may follow a successful creation. Keep disks
        # mounted if the domain exists or its status cannot be established.
        if not running(session):
            cleanup()
        raise
    state = active_command(identity, "domstate", "--reason") or "stopped"
    print(f"Domain {identity}: {state}")


def active_command(identity, command, *args):
    # A transient domain may vanish between a successful lookup and this call.
    result = subprocess.run([*VIRSH, command, identity, *args], text=True, capture_output=True)
    if result.returncode == 0:
        return result.stdout.strip()
    if identity in virsh("list", "--uuid").splitlines():
        raise ValueError(result.stderr.strip() or f"virsh {command} failed")
    return None


def running(session):
    if session["domain"] not in virsh("list", "--uuid").splitlines():
        return False
    xml = active_command(session["domain"], "dumpxml")
    if xml is None:
        return False
    current = ET.fromstring(xml)
    require(current.findtext("metadata/{urn:portable-appliance-launcher}session") == session["token"],
            "domain ownership changed; retaining the mounted volume")
    return True


def reconcile(action):
    if not STATE.exists():
        if action == "status":
            print(FAULT.read_text().strip() if FAULT.exists() else "Idle")
        return
    session = json.loads(STATE.read_text())
    # udev properties may be briefly unavailable during a change event.
    # Confirm removal or replacement against the kernel device generation.
    try:
        device = (SYS / Path(session["device"]).name).resolve(strict=True)
        present = ((device / "dev").read_text().strip() == session["number"] and
                   (device.parent / "diskseq").read_text().strip() == session["diskseq"])
    except FileNotFoundError:
        present = False
    if not present:
        if not FAULT.exists():
            FAULT.write_text("USB media lost during a session. Inspect the disk offline before acknowledging the fault.\n")
        if running(session):
            active_command(session["domain"], "destroy")
        print(FAULT.read_text().strip(), file=sys.stderr)
    elif action == "status":
        state = active_command(session["domain"], "domstate", "--reason") if running(session) else None
        print(f'{session["device"]}  {session["domain"]}  {state or "stopped"}')
        return
    elif action == "stop" and running(session):
        active_command(session["domain"], "shutdown")
        deadline = time.monotonic() + 90
        while running(session):
            require(time.monotonic() < deadline, "guest shutdown timed out; disk is still mounted")
            time.sleep(1)
    if not running(session):
        cleanup(media_present=present)
        if present:
            # Closing a writable NTFS mount can queue another USB discovery event.
            # A reattached disk receives a new kernel disk sequence number.
            (RUN / f"released-{session['diskseq']}").touch()
            print("Guest stopped and filesystem unmounted. Safe to remove.")


def main():
    parser = argparse.ArgumentParser(prog="appliance")
    commands = parser.add_subparsers(dest="command", required=True)
    discover = commands.add_parser("scan")
    discover.add_argument("--automatic", action="store_true", help="skip drives already released on this attachment")
    for name in ("status", "stop", "maintain", "acknowledge-fault"):
        commands.add_parser(name)
    launch = commands.add_parser("start", help="approve and start the definition shown by scan")
    launch.add_argument("filesystem_uuid")
    launch.add_argument("sha256")
    args = parser.parse_args()
    require(os.geteuid() == 0, "run from the local root console")
    RUN.mkdir(mode=0o700, exist_ok=True)
    VOLUME.mkdir(mode=0o700, exist_ok=True)
    with (RUN / "lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if args.command == "scan":
            scan(automatic=args.automatic)
        elif args.command == "start":
            start(args.filesystem_uuid, args.sha256)
        elif args.command == "acknowledge-fault":
            require(not STATE.exists(), "session still needs cleanup")
            FAULT.unlink(missing_ok=True)
        else:
            reconcile(args.command)


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, ET.ParseError, subprocess.CalledProcessError) as error:
        sys.exit(f"appliance: {error}")

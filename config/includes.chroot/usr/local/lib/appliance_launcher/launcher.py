"""USB discovery and the lifecycle of transient libvirt domains."""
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

from definition import DISPLAY_SOCKET, MARKER, compile_domain, definition_bytes, require
from growth import grow_disks
from progress import report

RUN = Path("/run/appliance-launcher")
PINNED = Path("/var/lib/libvirt/images/portable-appliance")
SYS = Path("/sys/class/block")
VIRSH = ("virsh", "-c", "qemu:///system")
WINDOWS_CHECK = "In Windows, run chkdsk X: /f using the appliance drive's letter, then safely eject it."


class AppliancePaths:
    """Paths for one filesystem UUID already validated by USB discovery."""
    def __init__(self, directory):
        self.directory = directory
        self.volume = directory / "volume"
        self.state = directory / "session.json"
        self.fault = directory / "fault"
        self.attempt = directory / "last-attachment"
        self.pinned = PINNED / directory.name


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


def ntfs_flags(device, fd):
    # ntfsinfo always opens read-only. --force lets it report a scheduled check.
    result = subprocess.run(["ntfsinfo", "--force", "-m", device], pass_fds=(fd,),
                            capture_output=True, text=True, env={**os.environ, "LC_ALL": "C"})
    flags = re.search(r"^\s*Volume Flags:\s*0x([0-9a-fA-F]+)\b", result.stdout, re.M)
    require(result.returncode == 0 and flags, WINDOWS_CHECK)
    return int(flags[1], 16)


def prepare_ntfs(part, device, fd):
    flags = ntfs_flags(device, fd)
    if flags == 0:
        return
    require(flags == 1, WINDOWS_CHECK)
    report("The NTFS appliance drive is marked dirty. Checking it. Keep the drive connected.")
    # Information mode walks the MFT and checks cluster allocation against the
    # bitmap. --force admits the dirty flag for this read-only check only.
    check = subprocess.run(["ntfsresize", "--info", "--no-action", "--force", "--no-progress-bar", device],
                           pass_fds=(fd,), stdout=subprocess.DEVNULL)
    require(check.returncode == 0, WINDOWS_CHECK)
    require(usb_partition(SYS / Path(part["device"]).name) == part and part["number"] not in mounted().values(),
            "The appliance drive changed during its filesystem check.")
    helper = Path(__file__).with_name("ntfs-repair")
    result = subprocess.run([helper, device], pass_fds=(fd,), capture_output=True, text=True)
    if result.stdout.strip():
        report(result.stdout.strip())
    if result.returncode:
        if result.stderr:
            print(result.stderr.rstrip(), file=sys.stderr, flush=True)
        raise ValueError("NTFS recovery stopped. If Windows was hibernated, resume it first. " + WINDOWS_CHECK)
    require(ntfs_flags(device, fd) == 0, WINDOWS_CHECK)
    report("NTFS check finished. The dirty flag was cleared.")


def mount_volume(part, volume, readonly):
    require(not volume.is_mount() and part["number"] not in mounted().values(), "partition already mounted")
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
                prepare_ntfs(part, device, fd)
            qemu = pwd.getpwnam("libvirt-qemu")
            # Use host ownership even when the drive carries its own NTFS user mapping.
            options = (f"{'ro' if readonly else 'rw'},{flags},norecover,usermapping=/dev/null,"
                       f"uid={qemu.pw_uid},gid={qemu.pw_gid},fmask=0177,dmask=0077,posix_nlink,streams_interface=none")
            try:
                run("ntfs-3g", "-o", options, device, str(volume), pass_fds=(fd,))
            except subprocess.CalledProcessError:
                if readonly:
                    raise
                raise ValueError("NTFS refused write access. If Windows was hibernated, resume it first. " +
                                 WINDOWS_CHECK) from None
        else:
            access = "ro,noload" if readonly else "rw"
            # The kernel retains this source name in /proc/mounts. A source
            # named /proc/self/fd/N would resolve to an unrelated drive when
            # NTFS-3G checks mounts in a later process that reuses descriptor N.
            source = volume.parent / "block-source"
            source.unlink(missing_ok=True)
            source.symlink_to(f"/proc/{os.getpid()}/fd/{fd}")
            stack.callback(source.unlink)
            run("mount", "-n", "-i", "-c", "-t", "ext4", "-o", f"{access},{flags}", str(source), str(volume))
        try:
            require(mounted().get(str(volume)) == part["number"]
                    and usb_partition(SYS / Path(part["device"]).name) == part, "unexpected mounted device")
            require(bool(os.statvfs(volume).f_flag & os.ST_RDONLY) == readonly,
                    "volume could not be mounted in the requested mode; cleanly shut down Windows and safely eject it")
        except BaseException:
            run("umount", str(volume))
            raise


@contextlib.contextmanager
def read_volume(part, volume):
    mount_volume(part, volume, True)
    try:
        yield
    finally:
        run("umount", str(volume))


def scan(automatic=False, launch=False):
    if launch and any(RUN.glob("*/session.json")):
        return
    searching = False
    waiting = launch
    for part in partitions():
        paths = AppliancePaths(RUN / part["uuid"])
        if paths.state.exists() or part["number"] in mounted().values():
            continue
        try:
            if automatic and (paths.fault.exists() or
                              (paths.attempt.exists() and paths.attempt.read_text() == part["diskseq"])):
                waiting = False  # Keep the failure or safe-removal message on screen.
                continue
            if launch and not searching:
                report("Searching for an appliance drive...")
                searching = True
            paths.volume.mkdir(parents=True, exist_ok=True, mode=0o700)
            with read_volume(part, paths.volume):
                marker = paths.volume / MARKER
                if marker.is_symlink() or not marker.is_file():
                    continue
                xml, digest = definition_bytes(paths.volume)
                compile_domain(paths.volume, xml, paths.pinned, lambda handle, dest: None)
                print(f'{part["device"]}  {part["uuid"]}  {digest}', flush=True)
            if launch:
                report("Appliance drive found. Preparing the appliance...")
                start(part, digest)
                return
        except (OSError, ValueError, ET.ParseError, subprocess.CalledProcessError) as exc:
            waiting = False
            report(f'{part["device"]}: {exc}', error=True)
            if launch and paths.state.exists():
                return  # Creation or cleanup is unresolved. Keep the only slot reserved.
    if waiting:
        if not searching:
            report("Searching for an appliance drive...")
        report("Waiting for an appliance drive. Connect the USB drive containing your appliance.")


def write_state(paths, session):
    temp = paths.state.with_suffix(".tmp")
    temp.write_text(json.dumps(session))
    temp.replace(paths.state)


def bind_file(handle, target):
    target.parent.mkdir(mode=0o755, exist_ok=True, parents=True)
    target.touch(mode=0o600, exist_ok=False)
    run("mount", "-n", "-i", "-c", "--bind", f"/proc/self/fd/{handle.fileno()}", str(target),
        pass_fds=(handle.fileno(),))


def cleanup(paths, media_present=True):
    for target in sorted(mounted(), key=len, reverse=True):
        if target.startswith(str(paths.pinned) + "/"):
            run("umount", target)
    if paths.volume.is_mount():
        if media_present:
            run("sync", "-f", str(paths.volume))
        run("umount", str(paths.volume))
    if paths.pinned.exists():
        shutil.rmtree(paths.pinned)
    (paths.directory / "domain.xml").unlink(missing_ok=True)
    paths.state.unlink(missing_ok=True)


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


def unique_partition(fsid):
    matches = [part for part in partitions() if part["uuid"] == fsid]
    require(len(matches) == 1, "expected exactly one eligible USB partition with that filesystem UUID")
    return matches[0]


def start(part, digest):
    require(not any(RUN.glob("*/session.json")), "an appliance session is already active or awaiting cleanup")
    require(not virsh("list", "--uuid"), "a VM is already running")
    require(unique_partition(part["uuid"]) == part, "USB device changed")
    paths = AppliancePaths(RUN / part["uuid"])
    require(not paths.state.exists() and not paths.fault.exists(), "resolve this appliance session or fault first")
    require(re.fullmatch("[a-f0-9]{64}", digest), "expected the SHA-256 printed by appliance scan")
    paths.volume.mkdir(parents=True, exist_ok=True, mode=0o700)
    require(os.access("/dev/kvm", os.R_OK | os.W_OK), "hardware virtualization is unavailable")
    with read_volume(part, paths.volume):
        xml, seen = definition_bytes(paths.volume)
        require(seen == digest, "definition changed after discovery")
        _, identity, ram, cpus, _ = compile_domain(paths.volume, xml, paths.pinned, lambda handle, dest: None)
    available = re.search(r"^MemAvailable:\s+(\d+)", Path("/proc/meminfo").read_text(), re.M)
    require(available and ram + 384 <= int(available[1]) // 1024 and cpus <= len(os.sched_getaffinity(0)),
            "insufficient host memory or vCPUs")
    require(identity not in virsh("list", "--all", "--uuid").splitlines(), "domain UUID is already defined")
    require(ET.fromstring(xml).findtext("name") not in virsh("list", "--all", "--name").splitlines(),
            "domain name is already defined")
    require(not paths.pinned.exists(), "stale disk bindings need operator inspection")
    prepare_network()
    session = dict(part, domain=identity, token=os.urandom(16).hex())
    paths.attempt.write_text(part["diskseq"])
    write_state(paths, session)
    try:
        mount_volume(part, paths.volume, False)
        xml, seen = definition_bytes(paths.volume)
        require(seen == digest, "definition changed while mounting read-write")
        runtime, _, _, _, growth = compile_domain(paths.volume, xml, paths.pinned, lambda handle, dest: None)
        domain = ET.fromstring(runtime)
        metadata = ET.SubElement(domain, "metadata")
        ET.SubElement(metadata, "{urn:portable-appliance-launcher}session").text = session["token"]
        config = paths.directory / "domain.xml"
        config.write_bytes(ET.tostring(domain))
        run("virt-xml-validate", str(config), "domain")
        grow_disks(paths.volume, growth)
        compile_domain(paths.volume, xml, paths.pinned, bind_file)
        report("Starting the appliance...")
        virsh("create", "--validate", str(config))
    except BaseException:
        # A lost libvirt reply may follow a successful creation. Keep disks
        # mounted if the domain exists or its status cannot be established.
        if not running(session):
            cleanup(paths)
        raise
    state = active_command(identity, "domstate", "--reason") or "stopped"
    if state != "stopped":
        run("systemctl", "--no-block", "start", "appliance-display.service")
    print(f'Appliance {part["uuid"]}: domain {identity} {state}', flush=True)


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


def reconcile(action, paths, session, deadline):
    # udev properties may be briefly unavailable during a change event.
    # Confirm removal or replacement against the kernel device generation.
    try:
        device = (SYS / Path(session["device"]).name).resolve(strict=True)
        present = ((device / "dev").read_text().strip() == session["number"] and
                   (device.parent / "diskseq").read_text().strip() == session["diskseq"])
    except FileNotFoundError:
        present = False
    if not present:
        if not paths.fault.exists():
            paths.fault.write_text("USB media lost during a session. Inspect the disk offline before acknowledging the fault.\n")
        if running(session):
            active_command(session["domain"], "destroy")
        report(paths.fault.read_text().strip(), error=True)
    elif action == "status":
        state = active_command(session["domain"], "domstate", "--reason") if running(session) else None
        print(f'{session["device"]}  {session["domain"]}  {state or "stopped"}')
        return
    elif action == "stop":
        while running(session):
            require(time.monotonic() < deadline, "guest shutdown timed out; disk is still mounted")
            time.sleep(1)
    if not running(session):
        run("systemctl", "stop", "appliance-display.service")
        Path(DISPLAY_SOCKET).unlink(missing_ok=True)
        cleanup(paths, media_present=present)
        if present:
            report(f'{session["uuid"]}: Guest stopped and filesystem unmounted. Safe to remove.')


def reconcile_all(action, fsid=None):
    sessions = [(AppliancePaths(file.parent), json.loads(file.read_text()))
                for file in sorted(RUN.glob("*/session.json")) if fsid is None or file.parent.name == fsid]
    errors = []
    deadline = time.monotonic() + 90
    if action == "stop":
        # Signal every guest first so the host shutdown budget is shared.
        for paths, session in sessions:
            try:
                if running(session):
                    active_command(session["domain"], "shutdown")
            except (OSError, ValueError, subprocess.CalledProcessError) as exc:
                errors.append(f"{paths.directory.name}: {exc}")
    for paths, session in sessions:
        try:
            reconcile(action, paths, session, deadline)
        except (OSError, ValueError, subprocess.CalledProcessError) as exc:
            errors.append(f"{paths.directory.name}: {exc}")
    if action == "status":
        faults = sorted(RUN.glob("*/fault"))
        for fault in faults:
            print(f"{fault.parent.name}: {fault.read_text().strip()}")
        if not sessions and not faults:
            print("Idle")
    require(not errors, "\n".join(errors))


def main():
    parser = argparse.ArgumentParser(prog="appliance")
    commands = parser.add_subparsers(dest="command", required=True)
    discover = commands.add_parser("scan")
    discover.add_argument("--automatic", action="store_true", help="skip drives already released on this attachment")
    for name in ("status", "maintain", "discover"):
        commands.add_parser(name)
    for name in ("stop", "acknowledge-fault"):
        commands.add_parser(name).add_argument("filesystem_uuid", nargs="?")
    launch = commands.add_parser("start", help="approve and start the definition shown by scan")
    launch.add_argument("filesystem_uuid")
    launch.add_argument("sha256")
    args = parser.parse_args()
    require(os.geteuid() == 0, "run from the local root console")
    RUN.mkdir(mode=0o700, exist_ok=True)
    with (RUN / "lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if args.command == "discover":
            maintenance = "appliance.maintenance" in Path("/proc/cmdline").read_text().split()
            scan(automatic=True, launch=not maintenance)
        elif args.command == "scan":
            scan(automatic=args.automatic)
        elif args.command == "start":
            start(unique_partition(args.filesystem_uuid), args.sha256)
        elif args.command == "acknowledge-fault":
            faults = [f for f in RUN.glob("*/fault") if args.filesystem_uuid in (None, f.parent.name)]
            require(len(faults) <= 1, "specify the filesystem UUID of the recovered appliance")
            for fault in faults:
                require(not fault.with_name("session.json").exists(), "session still needs cleanup")
                fault.unlink()
        else:
            reconcile_all(args.command, getattr(args, "filesystem_uuid", None))


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, ET.ParseError, subprocess.CalledProcessError) as error:
        report(f"appliance: {error}", error=True)
        sys.exit(1)

"""Grow an offline standalone VMDK and publish the verified copy on its own volume."""
import os
from pathlib import Path
import stat
import subprocess
import tempfile

from definition import MAX_EXTENT_BYTES, check_vmdk, open_regular, require
from progress import report


def sync_directory(directory):
    fd = os.open(directory, os.O_DIRECTORY | os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def grow_disks(volume, plan):
    if plan.save_weights is not None:
        with tempfile.NamedTemporaryFile(prefix=".pal-grow-", dir=volume, delete=False) as staged:
            temporary = Path(staged.name)
            try:
                staged.write(plan.save_weights)
                staged.flush()
                os.fsync(staged.fileno())
                os.replace(temporary, volume / plan.checkpoint)
                sync_directory(volume)
            finally:
                temporary.unlink(missing_ok=True)
    for relative, size in plan.targets.items():
        grow_disk(volume, relative, size)
    if plan.checkpoint:
        (volume / plan.checkpoint).unlink()
        sync_directory(volume)


def copy_vmdk(source, staged, basename, size):
    # Expose only these two disks and the libraries needed by QEMU. Keep the
    # original read-only even when its USB file permissions require DAC override.
    original = "/input/" + basename
    enlarged = "/output/" + basename
    proc = f"/proc/{os.getpid()}/fd"
    sandbox = [
        "bwrap", "--die-with-parent", "--new-session", "--unshare-pid", "--unshare-net",
        "--unshare-ipc", "--unshare-uts", "--clearenv", "--cap-drop", "ALL",
        "--cap-add", "CAP_DAC_OVERRIDE", "--ro-bind", "/usr/bin/qemu-img", "/usr/bin/qemu-img",
        "--ro-bind", "/usr/lib", "/usr/lib", "--ro-bind", "/usr/lib64", "/usr/lib64",
        "--symlink", "usr/lib", "/lib", "--symlink", "usr/lib64", "/lib64", "--dev", "/dev",
        "--ro-bind", f"{proc}/{source.fileno()}", original,
        "--bind", f"{proc}/{staged.fileno()}", enlarged, "--remount-ro", "/", "/usr/bin/qemu-img",
    ]

    def qemu_img(*args):
        result = subprocess.run([*sandbox, *args], stdin=subprocess.DEVNULL)
        require(result.returncode == 0, f"{basename}: qemu-img {args[0]} failed during growth")

    qemu_img("create", "-q", "-f", "vmdk", "-o", "subformat=monolithicSparse", enlarged, str(size))
    # The initial logical file length includes both grain tables and alignment.
    require(os.fstat(staged.fileno()).st_size + size <= MAX_EXTENT_BYTES,
            f"{basename}: requested capacity plus VMDK metadata exceeds the single-extent limit of 2 TiB")
    qemu_img("convert", "-n", "--target-is-zero", "-f", "vmdk", "-O", "vmdk", original, enlarged)
    qemu_img("compare", "-q", "-f", "vmdk", "-F", "vmdk", original, enlarged)
    require(check_vmdk(staged, basename) == size, "unexpected capacity after VMDK growth")


def grow_disk(volume, relative, size):
    path = volume / relative
    with open_regular(volume, relative) as source:
        current = check_vmdk(source, path.name)
        if size <= current:
            return
        report(f"Growing {relative} from {current} to {size} bytes. Keep the USB drive connected.")
        info = os.fstat(source.fileno())
        with tempfile.NamedTemporaryFile(prefix=".pal-grow-", dir=path.parent, delete=False) as staged:
            temporary = Path(staged.name)
            try:
                copy_vmdk(source, staged, path.name, size)
                stage_info = os.fstat(staged.fileno())
                if (stage_info.st_uid, stage_info.st_gid) != (info.st_uid, info.st_gid):
                    os.fchown(staged.fileno(), info.st_uid, info.st_gid)
                if stat.S_IMODE(stage_info.st_mode) != info.st_mode & 0o777:
                    os.fchmod(staged.fileno(), info.st_mode & 0o777)
                os.fsync(staged.fileno())
                require(os.path.samestat(info, path.stat(follow_symlinks=False)), "source disk changed during growth")
                os.replace(temporary, path)
                sync_directory(path.parent)
            finally:
                temporary.unlink(missing_ok=True)

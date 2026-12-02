"""Boot the ISO with disposable compressed NTFS partitions and check write refusal."""
import argparse
import functools
import hashlib
from pathlib import Path
import tempfile

from boot_image import appliance_disk, boot, guest_command


def check_media(vm, fsid, digest, *, original_hash, state):
    guest_command(vm, f'dev=/dev/disk/by-uuid/{fsid}; test -b "$dev" && '
                      f'test "$(sha256sum "$dev" | cut -d" " -f1)" = {original_hash}')
    guest_command(vm, 'ntfsinfo -F /system.vmdk "$dev" | grep -F COMPRESSED')
    # These tools modify only the throwaway USB partition created by this test.
    if state == "hibernated":
        guest_command(vm, 'printf HIBR >/run/qa-hibernation && truncate -s 4096 /run/qa-hibernation && '
                          'ntfscp "$dev" /run/qa-hibernation /hiberfil.sys')
    else:
        guest_command(vm, 'ntfsfix "$dev" && ntfsinfo -f -m "$dev" | grep -F "0x0001"')
    guest_command(vm, 'before=$(sha256sum "$dev")')
    result = guest_command(vm, f'! appliance start {fsid} {digest}')
    if not any(term in result.lower() for term in ("ntfs", "hibernat", "shut down windows")):
        raise RuntimeError("launch failed without an NTFS diagnostic")
    guest_command(vm, f'test -z "$(virsh list --uuid)" && ! mountpoint -q /run/appliance-launcher/{fsid}/volume && '
                      f'test ! -f /run/appliance-launcher/{fsid}/session.json && test "$(sha256sum "$dev")" = "$before"')


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("iso", type=Path)
    iso = parser.parse_args().iso.resolve(strict=True)
    for cold, state in ((True, "hibernated"), (False, "dirty")):
        with tempfile.TemporaryDirectory(prefix="launcher-ntfs-") as work:
            directory = Path(work)
            media = appliance_disk(directory, "windows", filesystem="ntfs")
            with media[0].open("rb") as disk:
                disk.seek(1024**2)
                original_hash = hashlib.file_digest(disk, "sha256").hexdigest()
            check = functools.partial(check_media, original_hash=original_hash, state=state)
            boot(iso, directory, cold, media, exercise=check, host_memory=6144)
        print(f"Read-only discovery passed and {state} NTFS refused guest writes.", flush=True)

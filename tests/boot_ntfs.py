"""Boot the ISO with disposable compressed NTFS partitions and check limited dirty-volume recovery."""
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
    if state != "hibernated":
        guest_command(vm, 'ntfsfix "$dev" && ntfsinfo -f -m "$dev" | grep -F "0x0001"')
    if state in ("hibernated", "dirty-hibernated"):
        guest_command(vm, 'printf HIBR >/run/qa-hibernation && truncate -s 4096 /run/qa-hibernation && '
                          'ntfscp -f "$dev" /run/qa-hibernation /hiberfil.sys')
    if state in ("bad-bitmap", "bad-journal"):
        # Change an allocation bit or invalidate the journal restart pages.
        inode, mutation = ((6, "b[400] ^= 1") if state == "bad-bitmap" else (2, "b[:8192] = bytes(8192)"))
        guest_command(vm, f'ntfscat -f -i {inode} "$dev" > /run/qa-meta && '
                          f'python3 -c \'from pathlib import Path; p=Path("/run/qa-meta"); '
                          f'b=bytearray(p.read_bytes()); {mutation}; p.write_bytes(b)\' && '
                          f'ntfscp -f -i "$dev" /run/qa-meta {inode}')
    if state in ("blank-boot-copy", "conflicting-boot-copy"):
        guest_command(vm, 'offset=$(( $(blockdev --getsize64 "$dev") - 512 )); '
                          'dd if=/dev/zero of="$dev" bs=512 count=1 oflag=seek_bytes '
                          'seek="$offset" conv=notrunc status=none')
        if state == "conflicting-boot-copy":
            guest_command(vm, 'printf X | dd of="$dev" bs=1 seek="$offset" conv=notrunc status=none')
    guest_command(vm, 'before=$(sha256sum "$dev")')
    guest_command(vm, f'appliance scan | grep -Fq {digest} && ! appliance start {fsid} ' + '0' * 64 +
                      ' && test "$(sha256sum "$dev")" = "$before"')

    if state in ("dirty", "blank-boot-copy"):
        # This fixture has no bootable guest OS to modify either file.
        guest_command(vm, 'vmdk=$(ntfscat -f "$dev" /system.vmdk | sha256sum)')
        result = guest_command(vm, f'appliance start {fsid} {digest}')
        if "The dirty flag was cleared" not in result:
            raise RuntimeError("missing successful repair message")
        if state == "blank-boot-copy" and "Restored the blank NTFS backup boot sector" not in result:
            raise RuntimeError("missing boot sector repair message")
        guest_command(vm, 'virsh destroy example-appliance && appliance maintain')
        guest_command(vm, 'ntfsinfo -m "$dev" | grep -F "0x0000" && '
                          'test "$(ntfscat "$dev" /system.vmdk | sha256sum)" = "$vmdk" && '
                          f'ntfscat "$dev" /portable-appliance-launcher.xml | sha256sum | grep -Fq {digest}')
        if state == "blank-boot-copy":
            guest_command(vm, 'cmp -n 512 -i "0:$offset" "$dev" "$dev"')
    else:
        result = guest_command(vm, f'! appliance start {fsid} {digest}')
        if not any(term in result.lower() for term in ("chkdsk", "shut down windows")):
            raise RuntimeError("missing recovery instructions")
        guest_command(vm, 'test "$(sha256sum "$dev")" = "$before"')
    guest_command(vm, f'test -z "$(virsh list --uuid)" && ! mountpoint -q /run/appliance-launcher/{fsid}/volume && '
                      f'test ! -f /run/appliance-launcher/{fsid}/session.json')


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("iso", type=Path)
    iso = parser.parse_args().iso.resolve(strict=True)
    for cold, state in ((True, "hibernated"), (False, "dirty"), (True, "dirty-hibernated"),
                        (False, "bad-bitmap"), (True, "bad-journal"), (False, "blank-boot-copy"),
                        (True, "conflicting-boot-copy")):
        with tempfile.TemporaryDirectory(prefix="launcher-ntfs-") as work:
            directory = Path(work)
            media = appliance_disk(directory, "windows", filesystem="ntfs")
            with media[0].open("rb") as disk:
                disk.seek(1024**2)
                original_hash = hashlib.file_digest(disk, "sha256").hexdigest()
            check = functools.partial(check_media, original_hash=original_hash, state=state)
            boot(iso, directory, cold, media, exercise=check, host_memory=6144)
        print(f"Read-only discovery and {state} NTFS launch checks passed.", flush=True)

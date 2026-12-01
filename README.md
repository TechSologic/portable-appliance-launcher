# Portable Virtual Appliance Launcher

Boot Debian Live from one USB drive and run an existing virtual appliance from an ext4 partition on USB storage. The guest runs under KVM and libvirt and writes directly to its VMDK. After shutting down the guest, you can move the drives to another compatible x86-64 computer and boot the same appliance.

## Build the development image

Use a dedicated Debian 13 amd64 VM with internet access, at least 20 GiB of free disk space and a Git checkout of this repository. From the checkout, run:

```sh
sudo apt-get update
sudo apt-get install live-build debootstrap xorriso squashfs-tools dosfstools mtools isolinux syslinux-common grub-pc-bin grub-efi-amd64-bin ca-certificates git
sudo ./build.sh
```

The script prints the artifact directory under `dist/`. It contains the BIOS/UEFI hybrid ISO, installed package versions, build information and `SHA256SUMS`. Run `sha256sum -c SHA256SUMS` in that directory. To sign the manifest, provide a GnuPG signing key accessible to the build user through `SIGNING_KEY`. Verify the detached signature with your independently trusted public key. A dedicated builder can reuse a root-owned live-build cache directory through `LIVE_BUILD_CACHE`.

## Prepare a test appliance

1. Use an ext4 partition on an external USB flash drive or USB SSD. Copy an existing **offline, standalone, writable monolithicSparse VMDK** onto it as `system.vmdk`. The filename in its embedded extent descriptor must match the file on disk. Keep the original appliance backup.
2. Place the [example definition](examples/portable-appliance-launcher.xml) at the root of the partition under the exact name `portable-appliance-launcher.xml`. Use the existing appliance's UUID, MAC, disk order and boot mode when moving it. Generate distinct identifiers for each new appliance. Adjust RAM and vCPU counts to fit the host. The example needs a BIOS guest with a VirtIO boot disk and a serial console.
3. Boot the ISO on a test machine that exposes hardware virtualization. For a physical trial, write the hybrid ISO to a dedicated boot USB using a disk-image writer and check the selected device before confirming. Connect the data drive before or after boot. Set a local root password at the console and log in as `root`. The password and host configuration last for this boot.

### Disposable Debian test appliance

If you need a guest for a portability trial, use a verified Debian 13 `genericcloud-amd64.qcow2` image. On a Linux machine with `qemu-utils`, `genisoimage`, `openssl` and `python3`, run the fixture builder from a directory with room for the converted image:

```sh
umask 077
openssl rand -hex 16 > test-password
/path/to/launcher/tests/make-test-appliance.sh debian-13-genericcloud-amd64.qcow2 test-password
```

Copy the three files in the printed directory to the test appliance partition. Keep `test-password` on the test operator's machine. Log in to the guest serial console as `operator` with that password. Run `cat /var/lib/portable-test-marker` and record the value. After stopping the guest and moving its storage to another launcher, the same value and guest UUID should be present. The guest reports its marker and default route in `journalctl -bu test-appliance-marker`.

## Run the guest

```sh
appliance scan
appliance start FILESYSTEM_UUID DEFINITION_SHA256
appliance status
virsh -c qemu:///system console example-appliance
appliance stop
```

Use the filesystem UUID and definition digest printed together by `scan` for the intended drive. The `start` command approves that definition for this launch. Check the appliance's provenance separately. Discovery on boot and USB attachment is logged in the system journal. Run `scan` again to list candidates at the console. Only one guest can run at a time.

Use **Ctrl+]** to leave the guest's serial console. Wait for the safe-removal message before disconnecting the drive. A guest that shuts itself down is also released by the lifecycle monitor. If the drive disconnects during use, run `appliance status`, inspect the disk offline and use `appliance acknowledge-fault` after recovery.

The initial disk interface supports one to eight explicitly typed VirtIO VMDKs, including files in subdirectories. The supported machine types are `pc-i440fx-10.0` and `pc-q35-10.0`. For a UEFI guest, use `<os firmware="efi">` and include `<nvram>firmware-vars.fd</nvram>` within it. Supply the appliance's matching 4 MiB OVMF-layout variable store. Keep that file with the disks on every move.

## Networking

Use `appliance-net status` to view interface state and default routes. Ethernet has the preferred route. Use `appliance-net wifi` to select a wireless network at the console. If settings fail following a hardware change, `appliance-net reset` clears the running Wi-Fi profiles and restarts network selection. Settings are volatile. The guest uses the host's libvirt NAT network.

## Tests and release status

On Debian 13 with `qemu-utils`, `ovmf`, `python3-defusedxml`, `libvirt-clients` and `libxml2-utils` installed, run `python3 tests/test_definition.py` to check the portable XML contract against real VMDKs and the libvirt schema.

To boot the built ISO and test USB discovery, install `qemu-system-x86`, `qemu-utils`, `python3-pexpect`, `fdisk` and `e2fsprogs` on a Linux test host with access to `/dev/kvm`, then run:

```sh
python3 tests/boot_image.py dist/BUILD_DIRECTORY/portable-appliance-launcher-amd64.hybrid.iso
```

The test boots the BIOS image twice. It attaches an emulated USB SSD at boot and after boot, checks that the local console requires a password, verifies discovery and rejection of an unapproved digest, and compares the internal control disk byte-for-byte after shutdown.

Use disposable data for development testing. Physical portability, Wi-Fi adapter coverage and the production verified-boot chain require validation before a production release. The [design specification](docs/design.md) defines the compatibility and security acceptance criteria.

## License

[GNU Affero General Public License v3.0 only](LICENSE) (`AGPL-3.0-only`).

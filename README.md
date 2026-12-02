# Portable Virtual Appliance Launcher

Boot Debian Live from one USB drive and run an existing virtual appliance from an ext4 or NTFS partition on USB storage. The guest runs under KVM and libvirt and writes directly to its VMDK. After shutting down the guest, you can move the drives to another compatible x86-64 computer and boot the same appliance.

## Download and verify the signed ISO

The `v0.1.0-alpha.7` development ISO sets up networking, boots one appliance from an ext4 or NTFS data drive and shows its screen on the local monitor. Its public upload is pending. When the release is published, download these three files from **Assets** into the same folder. [Project releases](https://github.com/TechSologic/portable-appliance-launcher/releases)

- `portable-appliance-launcher-amd64.hybrid.iso` — the bootable USB image.
- `portable-appliance-launcher-amd64.hybrid.iso.asc` — the signature for that exact ISO.
- `release-key.asc` — the public signing key. A copy is also available in [the source repository](keys/release-key.asc).

With GnuPG installed, open a terminal in the download folder and run `gpg --show-keys --with-fingerprint release-key.asc`. Check that it shows one primary key and that its full fingerprint matches the project fingerprint below. On a first download, confirm this fingerprint through a trusted copy of the project documentation or with the maintainer.

```text
EFDA 60AD BAFB 1249 52D4  523A 2832 B3F4 5429 3693
```

```sh
gpg --dearmor --output launcher-release.gpg release-key.asc
gpgv --keyring ./launcher-release.gpg portable-appliance-launcher-amd64.hybrid.iso.asc portable-appliance-launcher-amd64.hybrid.iso
```

After `gpgv` reports **Good signature** from **Portable Appliance Launcher Release Signing** and exits successfully, continue to [Create a bootable USB](#create-a-bootable-usb). If verification fails, stop before flashing and download the files again.

## Build from source (optional)

Use a dedicated Debian 13 amd64 VM with internet access, at least 20 GiB of free disk space and a Git checkout of this repository. From the checkout, run:

```sh
sudo apt-get update
sudo apt-get install live-build debootstrap xorriso squashfs-tools dosfstools mtools isolinux syslinux-common grub-pc-bin grub-efi-amd64-bin ca-certificates git
sudo ./build.sh
```

The script prints the artifact directory under `dist/`. It contains the BIOS/UEFI hybrid ISO, installed package versions, build information and `SHA256SUMS`. Run `sha256sum -c SHA256SUMS` in that directory. A dedicated builder can reuse a root-owned live-build cache directory through `LIVE_BUILD_CACHE`. Maintainers can sign an existing tested build on a separate signing machine or select a build-time key with `SIGNING_KEY`. [Release instructions](docs/releases.md)

## Create a bootable USB

Use a spare USB flash drive larger than the ISO. **Flashing erases the entire selected drive.** Unplug the appliance data drive containing your VMDK before you begin. You can test the launcher with just the boot USB.

1. On the computer that will write the USB, locate the verified `portable-appliance-launcher-amd64.hybrid.iso`. For a downloaded image, use the signature check above. For a local build, use the ISO in the artifact directory printed by `./build.sh`.
2. Plug in the spare USB and open balenaEtcher on the computer that will write it. Etcher is available for Windows, macOS and Linux. [Download balenaEtcher](https://etcher.balena.io/).
3. Choose **Flash from file** and open the ISO. Choose **Select target** and match the USB drive by its name and capacity. Choose **Flash!** and wait for writing and validation to finish. If the operating system offers to format the drive afterward, cancel that prompt and safely eject the USB.
4. Plug the boot USB into the target x86-64 PC. Power it on, open its one-time boot menu and select the USB drive. If the menu offers a UEFI entry for the drive, choose it. Let the default launcher entry start.
5. Wait for **Portable Appliance Launcher ready**. Connect your prepared appliance drive, or leave it attached before power-on. The first appliance that can start takes over the monitor. Scan QR codes directly from the guest screen and use the host keyboard for guest prompts. Startup needs no keyboard, password or login.

**Using Rufus on Windows.** For steps 2–3, select the spare boot USB under **Device**, select the verified ISO, and click **Start**. At the ISOHybrid prompt, choose **Write in DD Image mode**. This preserves the ISO9660 filesystem the launcher requires at startup. Rufus ISO Image mode extracts the files onto a new filesystem and can reach the boot menu before startup fails. When Rufus shows **READY**, safely eject the USB and continue with step 4. [Rufus FAQ](https://github.com/pbatard/rufus/wiki/FAQ)

## Prepare a test appliance

1. Use an ext4 or NTFS partition on an external USB flash drive or USB SSD. Copy an **offline, standalone, writable monolithicSparse VMDK** onto it. Keep its original filename so it matches the embedded VMDK descriptor. Set the XML disk source to that name. Keep a backup of the original appliance.
2. Place the [example definition](examples/portable-appliance-launcher.xml) at the root of the partition under the exact name `portable-appliance-launcher.xml`. Use the existing appliance's UUID, MAC, disk order and boot mode when moving it. Generate distinct identifiers for each new appliance. Adjust RAM and vCPU counts to fit the host. The example needs a BIOS guest with a VirtIO boot disk and a serial console.
3. Boot the launcher on a machine with hardware virtualization enabled. You can connect the prepared data drive before or after boot.

For a Windows NTFS drive, put the XML at the root of the data partition and safely eject the drive in Windows before connecting it to the launcher. Existing NTFS-compressed appliance files are supported. If a launch reports a dirty or hibernated volume, return the drive to Windows, check it for errors, and safely eject it.

### Disposable Debian test appliance

If you need a guest for a portability trial, use a verified Debian 13 `genericcloud-amd64.qcow2` image. On a Linux machine with `qemu-utils`, `genisoimage`, `openssl` and `python3`, run the fixture builder from a directory with room for the converted image:

```sh
umask 077
openssl rand -hex 16 > test-password
/path/to/launcher/tests/make-test-appliance.sh debian-13-genericcloud-amd64.qcow2 test-password
```

Copy the three files in the printed directory to the test appliance partition. Keep `test-password` on the test operator's machine. Log in to the guest serial console as `operator` with that password. Run `cat /var/lib/portable-test-marker` and record the value. After stopping the guest and moving its storage to another launcher, the same value and guest UUID should be present. The guest reports its marker and default route in `journalctl -bu test-appliance-marker`.

## Run appliances

Supply one root-level XML definition per data partition. The launcher runs one VM at a time. If multiple drives are present, it tries eligible partitions in Linux device-name order until one starts. Additional drives stay idle while it runs. Connect only the appliance you want if the selection matters. The launcher treats attaching a prepared drive as permission to run its guest, so only connect appliance media you trust. The signed ISO authenticates the launcher download. Guest sign-in and application unlock continue inside each guest.

Shut down the guest through its application or operating system. The monitor returns to launcher status. Wait for the **Safe to remove** message before unplugging its drive. To switch appliances, boot the launcher with only the next appliance drive connected. A stopped guest stays stopped until its drive is reattached or the launcher reboots.

### Optional maintenance console

For local diagnostics or manual launch, edit the boot entry for one boot. In the UEFI GRUB menu press **e**, append `appliance.maintenance` to the line starting with `linux`, then press **Ctrl+X**. In the BIOS menu press **Tab**, append a space and `appliance.maintenance`, then press **Enter**. Set a temporary password when prompted and log in as `root`. Maintenance mode lists candidates and waits for manual launch. Anyone with physical access to edit the boot entry can select it. On a normal boot the local root password is freshly randomized and locked in RAM, and the login consoles are disabled.

```sh
appliance scan
appliance start FILESYSTEM_UUID DEFINITION_SHA256
appliance status
virsh -c qemu:///system console example-appliance
appliance stop FILESYSTEM_UUID
```

Use the filesystem UUID and definition digest printed together by `scan` for the intended drive. The `start` command approves that definition for this launch. Run `appliance status` to see the active VM. Running `appliance stop` requests its shutdown.

Use **Ctrl+]** to leave the guest's serial console. Wait for the safe-removal message before disconnecting the drive. A guest that shuts itself down is also released by the lifecycle monitor. If the drive disconnects during use, run `appliance status`, inspect the disk offline and use `appliance acknowledge-fault` after recovery.

The initial disk interface supports one to eight explicitly typed VirtIO VMDKs, including files in subdirectories. The supported machine types are `pc-i440fx-10.0` and `pc-q35-10.0`. For a UEFI guest, use `<os firmware="efi">` and include `<nvram>firmware-vars.fd</nvram>` within it. For a new UEFI appliance, copy Debian's `/usr/share/OVMF/OVMF_VARS_4M.fd` to the partition as `firmware-vars.fd` once. For an existing appliance, use its populated variables file from the same OVMF layout. Keep that file with the disks on every move.

## Networking

On normal boot, a wired default route starts the appliance hands-free. If the launcher finds a Wi-Fi adapter and has no default route after 12 seconds, the local screen shows **Wi-Fi setup** before any VM starts. Press **Enter**, select your network and enter its password. After connecting, press **Esc** to leave the network list and start the VM. To boot offline, type **O** at the setup prompt and press **Enter**. A host with no detected Wi-Fi adapter continues offline automatically. Wi-Fi credentials last for this boot only.

From the maintenance console, use `appliance-net status` to view interface state and default routes. Ethernet has the preferred route. Use `appliance-net wifi` to select a wireless network at the console. If settings fail following a hardware change, `appliance-net reset` clears the running Wi-Fi profiles and restarts network selection. Settings are volatile. The guest uses the host's libvirt NAT network.

If Wi-Fi rejects a saved password, run `appliance-net reset`, reopen `appliance-net wifi` and enter the current password. If Ethernet has a link and a default route but its upstream connection fails, connect Wi-Fi first. Find the wired interface name with `appliance-net status`, then run `nmcli device disconnect WIRED_INTERFACE` to use Wi-Fi while the cable stays connected. Run `nmcli device connect WIRED_INTERFACE` to restore wired preference.

## Tests and release status

On Debian 13 with `qemu-utils`, `ovmf`, `python3-defusedxml`, `libvirt-clients` and `libxml2-utils` installed, run `python3 -m unittest discover -s tests -p 'test_*.py'` to check the portable XML contract against real VMDKs, the libvirt schema and transient-domain cleanup.

To boot the built ISO and test USB discovery, install `qemu-system-x86`, `qemu-utils`, `python3-pexpect`, `fdisk` and `e2fsprogs` on a Linux test host with access to `/dev/kvm`, then run:

```sh
python3 tests/boot_image.py dist/BUILD_DIRECTORY/portable-appliance-launcher-amd64.hybrid.iso
```

On a host with working nested KVM, install GNU binutils, NTFS-3G, `qrencode` and `zbar-tools` and run `python3 tests/boot_unattended.py PATH_TO_ISO` to exercise normal boot without keyboard input. The test decodes a disposable QR from the host monitor and checks that a second appliance disk stays byte-identical. Add `--both-at-boot` to attach both drives before power-on. The `--emulate-host` option simulates an AMD host with virtualization extensions on machines without working nested KVM.

The `boot_image.py` test boots the BIOS image in maintenance mode four times. It attaches an emulated USB SSD or removable flash drive at boot and after boot. It checks console authentication, rejects an unapproved digest, ignores alternate, nested and symlinked definitions on another USB drive, and compares the internal control disk byte-for-byte after shutdown.

With `ntfs-3g` installed on the test host, run `python3 tests/boot_ntfs.py PATH_TO_ISO` to check compressed NTFS discovery at boot and on hot-plug, read-only scanning, and refusal to write dirty or hibernated media. The guest portability test below also accepts `--filesystem ntfs`.

To test network failover, run `python3 tests/boot_network.py PATH_TO_ISO` on the same test host. The disposable launcher VM installs access-point tools into RAM from the Debian repositories and uses the interactive `appliance-net wifi` command with two simulated radios to establish WPA2, resolve a test hostname, switch routes on cable removal and reconnection, and clear its Wi-Fi profile.

To exercise the normal boot prompt, run `python3 tests/boot_network_startup.py PATH_TO_ISO MODE` with `wired`, `skip`, or `no-radio`. For `wifi` mode, prepare a test-tools ISO on Debian 13 amd64 with the commands below and pass `--ap-tools /path/to/ap-tools.iso`. The test connects through the boot console and checks DNS and routing before the VM starts. Add `--emulate-host` to verify that the guest QR appears on the local monitor.

```sh
mkdir ap-tools
(cd ap-tools && apt download hostapd iw)
xorriso -as mkisofs -R -o ap-tools.iso ap-tools
```

To exercise the guest lifecycle, run the following on a test host that supports nested KVM. Use the fixture directory and password file from the disposable appliance instructions.

```sh
python3 tests/boot_appliance.py dist/BUILD_DIRECTORY/portable-appliance-launcher-amd64.hybrid.iso ./portable-test-appliance.FIXTURE ./test-password
```

The test boots two launcher VMs with different chipsets and Ethernet MACs. It moves a temporary copy of the same appliance storage between them, checks its guest password, UUID, MAC and persistent marker, and requests a unique value from a loopback-only HTTP server through guest NAT. Each host must confirm safe removal. The original fixture stays available for another test.

Use disposable data for development testing. See the [VM validation record](docs/validation.md) for measured results and the [design specification](docs/design.md) for the production acceptance criteria.

## License

[GNU Affero General Public License v3.0 only](LICENSE) (`AGPL-3.0-only`).

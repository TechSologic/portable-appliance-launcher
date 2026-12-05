# Portable Virtual Appliance Launcher

The UnoLock Federated Node uses this launcher so operators can patch the host operating system and hypervisor independently of the node application, but you can too.

Even an up-to-date node depends on the security of the kernel and hypervisor beneath it. When a launcher release includes a fix for either, an operator can flash the updated image to a boot USB and reboot the host with the existing appliance drive attached. There is no need to wait for a node release, reinstall the application or migrate its data. [Host update instructions](#update-the-host-os-and-hypervisor)

The host and the appliance live on separate drives.

| Drive | What it carries |
| --- | --- |
| **Boot USB** | A read-only Debian Live system with KVM, QEMU and libvirt. Boot the PC from this drive to run appliances without installing software on its internal disk. |
| **Appliance drive** | The guest operating system, application and persistent data in writable VMDKs, plus an XML file describing the VM. UEFI guests also carry their firmware settings here. |

Other compatible virtual appliances can use the same launcher. If you replace the PC, shut down the guest and move both drives. The appliance boots on the new machine with its saved data and virtual hardware identity.

## Quick start

You'll need an x86-64 PC that can boot from USB, with Intel VT-x or AMD-V enabled and enough RAM for Debian Live and the guest. Have a spare USB stick for the launcher and a separate USB drive or external USB SSD for the appliance. For a first trial without an existing VM, use the [disposable Debian test appliance](#disposable-debian-test-appliance).

1. **Get the launcher ISO.** [Build it from source](#build-from-source) on Debian 13, or [verify a signed ISO](#download-and-verify-the-signed-iso) if one is available from the project releases.
2. **Write the boot USB.** Disconnect the appliance drive first. The launcher requires a direct, byte-for-byte write of the ISO to the spare stick. In Rufus, select **Write in DD Image mode**. balenaEtcher writes directly by default. Flashing erases the selected drive. [USB writing instructions](#create-a-bootable-usb)
3. **Prepare the appliance drive.** With the guest shut down, copy its VMDKs and any UEFI variables file to an ext4 or NTFS partition. Place `portable-appliance-launcher.xml` at the partition root. Use the appliance's supplied XML or adapt the example to match your guest. [Example XML](examples/portable-appliance-launcher.xml) · [Supported disks and drive layout](#prepare-the-appliance-drive) · [UnoLock Flatcar appliance](#unolock-flatcar-appliance)
4. **Boot the appliance.** Plug in both drives, select the boot USB in the PC's boot menu and let the default entry start. Use Ethernet with a default route for a hands-free boot. If **Wi-Fi setup** appears, connect to a network or type **O** and press **Enter** to continue offline. The guest takes over the monitor and keyboard.
5. **Shut down before moving.** Shut down from inside the guest. Wait for **Safe to remove** before unplugging the appliance drive. To run it on another compatible PC, power down the launcher and repeat step 4 there with the same two drives.

The launcher is in alpha. The portability test moved a guest between two virtual hosts and verified its UUID, MAC address and a value written to its disk. Physical PC and Wi-Fi adapter coverage is still pending. [Validation results](docs/validation.md)

## Download and verify the signed ISO

For a signed release, download the following three files from the same release’s **Assets** into one folder. If there is no published ISO, use the [source build instructions](#build-from-source). [Project releases](https://github.com/TechSologic/portable-appliance-launcher/releases)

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

## Create a bootable USB

**Direct (DD) writing is required.** Write the launcher ISO byte-for-byte to the whole boot USB so it retains the ISO9660 filesystem the launcher needs at startup. Use a spare USB drive larger than the ISO and disconnect your appliance drive before writing. **Flashing erases the entire selected drive.**

1. Open balenaEtcher, choose **Flash from file** and select `portable-appliance-launcher-amd64.hybrid.iso`. [Download balenaEtcher](https://etcher.balena.io/)
2. Choose **Select target** and identify the boot USB by its name and capacity. Choose **Flash!** and wait for writing and validation to finish.
3. If the operating system offers to format the drive afterward, cancel the prompt. Safely eject the boot USB.

**Rufus on Windows.** Select the spare boot USB under **Device**, select the ISO and click **Start**. At the ISOHybrid prompt, choose **Write in DD Image mode**. The **ISO Image mode** option extracts the files onto a new filesystem. A stick written that way can show the boot menu and then fail to find the live filesystem. When Rufus shows **READY** after the DD write, safely eject the USB. [Rufus FAQ](https://github.com/pbatard/rufus/wiki/FAQ)

## Update the host OS and hypervisor

1. Verify the updated launcher ISO and write it directly to a spare boot USB on another computer using balenaEtcher or Rufus in **DD Image mode**. The node can keep running while you prepare the stick. [Verify the ISO](#download-and-verify-the-signed-iso) · [Write the boot USB](#create-a-bootable-usb)
2. Shut down the node from inside the guest. Wait for **Safe to remove**, then power off the launcher PC.
3. Swap the old boot USB for the updated one. Leave the existing appliance drive connected, boot from the new stick and confirm the node starts.

Keep the previous boot USB until you have checked the guest console and reached the service. To return to that host version, shut down cleanly and swap the boot sticks again. Check that the older image accepts the appliance's XML first, especially if you have enabled disk growth. Swapping boot sticks selects a host version. Restoring earlier guest data requires an appliance backup. Guest OS and UnoLock application updates are managed inside the appliance.

## Prepare the appliance drive

The example BIOS appliance has two files at the root of an ext4 or NTFS partition.

```text
portable-appliance-launcher.xml
system.vmdk
```

Use the exact XML filename shown above. The launcher reads a restricted subset of libvirt domain XML, up to 64 KiB. Set each `<source file="…"/>` relative to the partition root. Paths may contain up to eight components. Each component starts with a letter or digit and contains up to 63 ASCII letters, digits, periods, underscores or hyphens in total. Use ordinary files with a single link on that filesystem. Keep each VMDK's original filename so it matches its embedded descriptor. Start with a backup made while the guest is shut down. [Example definition](examples/portable-appliance-launcher.xml)

| Guest setting | What to put on the drive or in the XML |
| --- | --- |
| Disks | One to eight standalone, writable `monolithicSparse` VMDKs attached as VirtIO disks. Give each disk its own source file and VirtIO target (`vda` through `vdh`). Preserve the original disk order. The guest needs VirtIO disk support. |
| Identity and resources | Keep the existing guest UUID and virtual NIC MAC address when moving an appliance. Give new appliances distinct identifiers. Set 64–32768 MiB RAM and 1–16 vCPUs. At launch the host needs at least the guest RAM plus 384 MiB available, and at least as many available logical CPUs as requested vCPUs. |
| Machine and boot mode | Match the guest's BIOS or UEFI boot mode and virtual machine type. The launcher supports `pc-i440fx-10.0` and `pc-q35-10.0`. The example uses BIOS and includes a serial console. |
| UEFI settings | Set `<os firmware="efi">` and include `<nvram>firmware-vars.fd</nvram>` inside it. Bring an existing guest's populated OVMF variables file from the matching 4 MiB layout. For a new guest, copy Debian's `/usr/share/OVMF/OVMF_VARS_4M.fd` to the drive as `firmware-vars.fd` once. Keep that file with the disks. |

Use one VirtIO interface on the `default` NAT network and one `<console type="pty"/>`. The launcher supplies the graphical display. Its local monitor shows the guest VGA console during normal boot. A guest serial login also requires the guest OS to enable its serial console.

On Windows, safely eject the NTFS drive after copying. Existing NTFS-compressed appliance files are supported. If the selected drive is marked dirty after an unclean disconnect, leave it connected while the launcher checks the USB filesystem that holds the appliance files. It checks cluster allocation and the two copies of the NTFS boot sector. If the backup copy is blank and the primary copy matches the partition layout, it can restore the backup. Once the checks pass and NTFS allows writes with a clean journal, the launcher clears the dirty flag and continues automatically.

If the launcher asks for a Windows check, connect the drive to Windows and run `chkdsk X: /f` in an Administrator terminal, replacing `X:` with the appliance drive’s letter. If Windows was hibernated with the drive attached, resume that Windows session first. Safely eject the drive before reconnecting it to the launcher.

### UnoLock Flatcar appliance

For a launcher-ready UnoLock KVM bundle, verify the appliance files against the bundle's manifest before first boot. Copy `portable-appliance-launcher.xml`, `firmware-vars.fd` and the writable VMDK together to the appliance partition. The supplied definition already selects UEFI, the VirtIO disk and the virtual network interface. For an existing node, move its current files together after shutdown so you keep its identity and data.

If you are preparing a **fresh** UnoLock appliance from a standalone VMDK, keep the verified download and put a writable copy on the appliance drive. Start with the example XML, give the VM its own UUID and MAC address, use 1 vCPU and 4096 MiB RAM, and set the disk source to the exact VMDK filename. Replace the example's BIOS `<os>` block with the following block and supply the new guest's OVMF variables file as described above.

```xml
<os firmware="efi">
  <type arch="x86_64" machine="pc-q35-10.0">hvm</type>
  <boot dev="hd"/>
  <nvram>firmware-vars.fd</nvram>
</os>
```

Connect the host to the internet for first registration. When the fresh node shows its invitation on the private guest screen, scan it with the UnoLock app. After a registered node restarts, sign in to the saved node and unlock it. [UnoLock appliance verification and first setup](https://docs.unolock.com/self-hosted/install.html)

### Grow a VMDK automatically

Use a build with per-disk sizing to set a minimum capacity for each disk or share a capacity budget across disks. The signed `v0.1.0-alpha.7` image and the first disk-growth development image both reject `size` on `<disk>`. The `per-disk-growth-20261202` development image accepts it. [Build compatibility and checksums](docs/validation.md#disk-sizing-compatibility) Back up the VMDKs with the guest shut down. In `portable-appliance-launcher.xml`, set `size` on each `<disk>` you want to grow. These three disk entries belong inside `<devices>`.

```xml
<disk type="file" device="disk" size="30GiB">
  <driver name="qemu" type="vmdk"/>
  <source file="system.vmdk"/>
  <target dev="vda" bus="virtio"/>
</disk>
<disk type="file" device="disk" size="auto">
  <driver name="qemu" type="vmdk"/>
  <source file="data.vmdk"/>
  <target dev="vdb" bus="virtio"/>
</disk>
<disk type="file" device="disk" size="auto">
  <driver name="qemu" type="vmdk"/>
  <source file="archive.vmdk"/>
  <target dev="vdc" bus="virtio"/>
</disk>
```

The launcher grows fixed-size disks first. Fixed minima accept positive whole numbers in `MiB`, `GiB`, or `TiB`. Omitting a disk's size setting preserves its capacity. If you move a setting from an earlier XML definition, remove the old `<metadata><storage><disk>` entry for that target.

The appliance's shared budget for automatic growth is **90% of the total capacity of the ext4 or NTFS filesystem holding its VMDKs**. The launcher deducts the final virtual capacities of fixed and unsized disks. It divides the remainder among the `auto` disks in proportion to their current virtual capacities, rounding to 512-byte sectors. For example, on a 100 GiB filesystem with a 30 GiB fixed disk, 10 GiB and 20 GiB auto disks grow to **20 GiB and 40 GiB**. If the existing and fixed disks already consume the budget, automatic growth stops. Each grown VMDK and its metadata must fit within the format's 2 TiB single-extent limit. Actual USB space is consumed as data is written and is shared with other files.

On the next launch, the host checks the current virtual capacity. If growth is needed, it makes a sparse copy on the same USB filesystem, compares the guest-visible contents, and replaces the VMDK at its original filename before starting the guest. Allow free space for a second copy of the disk's used data and its VMDK metadata. Keep the drive connected until startup finishes. If you applied special permissions or NTFS compression to the individual USB file, check those settings on the replacement. Later launches skip the copy once the target is met. Lowering or removing the setting never shrinks a disk.

If the drive fills during copying, free space on the appliance partition and retry with the same XML. On normal boot, reattach the safely released drive or reboot the launcher to trigger another attempt. For multi-disk automatic growth, keep the launcher's `pal-growth-*.pending` file on the USB drive until the operation finishes. It records the original sizes so a retry or reboot preserves the ratio. If power is lost, check the USB filesystem offline first. An interrupted copy can leave a temporary file named `.pal-grow-…` beside the VMDK. Once you have verified the original VMDK and its backup, you can remove the abandoned temporary file.

To check a running guest from the launcher maintenance console, run `virsh -c qemu:///system domblkinfo DOMAIN vda` with the guest's domain name and disk target. **Capacity** is the virtual disk size in bytes. Inside a Linux guest, `lsblk` shows disk and partition sizes, and `df -h` shows mounted filesystem capacity. Flatcar expands its root partition and filesystem at boot. Other guests may need their own partition and filesystem expansion tools. [Flatcar disk expansion](https://www.flatcar.org/docs/latest/os-config/storage/adding-disk-space/)

## Run appliances

You can connect the appliance drive before power-on or when **Waiting for an appliance drive** appears. The launcher shows when it finds the drive, checks a dirty NTFS volume and starts the appliance. A normal boot automatically runs the first eligible appliance, so connect only appliance media you trust. Guest sign-in and application unlock take place inside the guest.

The launcher runs one VM at a time. If several drives are present, it tries eligible partitions in Linux device-name order. To choose a particular guest, attach only its drive. Once the guest is on screen, use the local keyboard for its prompts or scan a QR code if the guest displays one.

Shut down through the guest's application or operating system. The launcher unmounts the data drive and displays **Safe to remove**. A stopped guest stays stopped until you reattach its drive or reboot the launcher. To switch guests, remove the released drive and boot the launcher with the next appliance drive attached.

## Networking

On normal boot, a wired default route starts the appliance hands-free. If the launcher finds a Wi-Fi adapter and has no default route after 12 seconds, the local screen shows **Wi-Fi setup** before any VM starts. Press **Enter**, select your network and enter its password. After connecting, press **Esc** to leave the network list and start the VM. To boot offline, type **O** at the setup prompt and press **Enter**. A host with no detected Wi-Fi adapter continues offline automatically. Wi-Fi credentials last for this boot only.

From the maintenance console, use `appliance-net status` to view interface state and default routes. Ethernet has the preferred route. Use `appliance-net wifi` to select a wireless network at the console. If settings fail following a hardware change, `appliance-net reset` clears the running Wi-Fi profiles and restarts network selection. The guest sees the same virtual Ethernet interface on wired and wireless hosts. Libvirt provides outbound connectivity through NAT. A detected default route allows startup even if the upstream network lacks internet access.

If Wi-Fi rejects a saved password, run `appliance-net reset`, reopen `appliance-net wifi` and enter the current password. If Ethernet has a link and a default route but its upstream connection fails, connect Wi-Fi first. Find the wired interface name with `appliance-net status`, then run `nmcli device disconnect WIRED_INTERFACE` to use Wi-Fi while the cable stays connected. Run `nmcli device connect WIRED_INTERFACE` to restore wired preference.

## Maintenance console

For local diagnostics or manual launch, edit the boot entry for one boot. In the UEFI GRUB menu press **e**, append `appliance.maintenance` to the line starting with `linux`, then press **Ctrl+X**. In the BIOS menu press **Tab**, append a space and `appliance.maintenance`, then press **Enter**. Set a temporary password when prompted and log in as `root`. Maintenance mode lists candidates and waits for manual launch. Anyone with physical access to edit the boot entry can select it. On a normal boot the local root password is freshly randomized and locked in RAM, and the login consoles are disabled.

```sh
appliance scan
appliance start FILESYSTEM_UUID DEFINITION_SHA256
appliance status
virsh -c qemu:///system console example-appliance
appliance stop FILESYSTEM_UUID
```

The scan is read-only. Its three columns are the device path, filesystem UUID and SHA-256 of the XML. Use the last two values from the same row. Replace `example-appliance` in the console command with the name in your XML. Maintenance mode uses the serial console and skips the automatic fullscreen viewer. The `start` command approves that definition for this launch. Run `appliance status` to see the active VM. Running `appliance stop` requests its shutdown.

Use **Ctrl+]** to leave the guest's serial console. Wait for the safe-removal message before disconnecting the drive. A guest that shuts itself down is also released by the lifecycle monitor. If the drive disconnects during use, run `appliance status`, inspect the disk offline and use `appliance acknowledge-fault FILESYSTEM_UUID` after recovery. Scan again before manually starting it.

## Troubleshooting startup

On a normal boot, record the on-screen error before rebooting because host logs are held in RAM. In the [maintenance console](#maintenance-console), run `appliance status` and `appliance scan`. For discovery and shutdown messages from the current boot, use `journalctl -b -u appliance-lifecycle.service -u appliance-maintain.service`.

| What you see | What to check |
| --- | --- |
| **Waiting for an appliance drive** stays on screen | Confirm that the data drive is attached by USB and has an ext4 or NTFS **partition** with the XML at its root. Check the scan output for a device-specific validation error. The launcher skips partitions that are already mounted. |
| `expected exactly one eligible USB partition with that filesystem UUID` | Connect only the intended drive. A sector-for-sector clone carries the same filesystem UUID as its source. |
| `unexpected attribute on disk` after adding `size="auto"` | Check the **boot** image. In maintenance run `sha256sum /usr/local/lib/appliance_launcher/definition.py` and compare it with the [tested parser hashes](docs/validation.md#disk-sizing-compatibility). If using an older image, flash a compatible boot USB and keep the appliance XML. If the parser matches, check every disk tag for extra attributes. |
| `hardware virtualization is unavailable` or `insufficient host memory or vCPUs` | Check the PC's firmware virtualization setting and the requested guest memory and vCPUs. If the launcher itself runs in a VM, that VM needs access to KVM through nested virtualization. |
| `definition changed after discovery` | Run `appliance scan` again and use the new digest for the intended filesystem. |
| `guest shutdown timed out; disk is still mounted` | Leave the drive connected. Finish shutdown from inside the guest, then check status and wait for **Safe to remove**. |

## Disposable Debian test appliance

To try the launcher with a disposable guest, download `debian-13-genericcloud-amd64.qcow2` and verify it against Debian's checksum. [Debian 13 cloud images and checksums](https://cloud.debian.org/images/cloud/trixie/latest/)

On Linux, install `qemu-utils`, `genisoimage`, `openssl` and `python3`. From the launcher checkout, run the following commands with the downloaded image path. The script creates the appliance in the current directory, so allow room for the converted disk.

```sh
umask 077
openssl rand -hex 16 > test-password
./tests/make-test-appliance.sh /path/to/debian-13-genericcloud-amd64.qcow2 test-password
```

Copy the three files in the printed directory to the test appliance partition. Keep `test-password` on the test operator's machine. Log in to the guest serial console as `operator` with that password. Run `cat /var/lib/portable-test-marker` and record the value. After stopping the guest and moving its storage to another launcher, the same value and guest UUID should be present. The guest reports its marker and default route in `journalctl -bu test-appliance-marker`.

## Build from source

Use a dedicated Debian 13 amd64 VM with internet access and at least 20 GiB of free disk space. Run these commands from the root of a checkout of this repository.

```sh
sudo apt-get update
sudo apt-get install live-build debootstrap xorriso squashfs-tools dosfstools mtools isolinux syslinux-common grub-pc-bin grub-efi-amd64-bin ca-certificates git gcc libc6-dev ntfs-3g-dev
sudo ./build.sh
```

The script prints the artifact directory under `dist/`. It contains the BIOS/UEFI hybrid ISO, installed package versions, build information and `SHA256SUMS`. Run `sha256sum -c SHA256SUMS` in that directory. A dedicated builder can reuse a root-owned live-build cache directory through `LIVE_BUILD_CACHE`. Maintainers can sign an existing tested build on a separate signing machine or select a build-time key with `SIGNING_KEY`. [Release instructions](docs/releases.md)

## Test the launcher

On Debian 13 with `qemu-utils`, `ovmf`, `python3-defusedxml`, `libvirt-clients` and `libxml2-utils` installed, run `python3 -m unittest discover -s tests -p 'test_*.py'` to check the portable XML contract against real VMDKs, the libvirt schema and transient-domain cleanup.

To boot the built ISO and test USB discovery, install `qemu-system-x86`, `qemu-utils`, `python3-pexpect`, `fdisk` and `e2fsprogs` on a Linux test host with access to `/dev/kvm`. Pass the path to your built ISO to the test script.

```sh
python3 tests/boot_image.py dist/BUILD_DIRECTORY/portable-appliance-launcher-amd64.hybrid.iso
```

On a host with working nested KVM, install GNU binutils, NTFS-3G, `qrencode` and `zbar-tools` and run `python3 tests/boot_unattended.py PATH_TO_ISO` to exercise normal boot without keyboard input. The test decodes a disposable QR from the host monitor and checks that a second appliance disk stays byte-identical. Add `--both-at-boot` to attach both drives before power-on. The `--emulate-host` option simulates an AMD host with virtualization extensions on machines without working nested KVM.

The `boot_image.py` test boots the BIOS image in maintenance mode four times. It attaches an emulated USB SSD or removable flash drive at boot and after boot. It checks console authentication, rejects an unapproved digest, ignores alternate, nested and symlinked definitions on another USB drive, and compares the internal control disk byte-for-byte after shutdown.

With `ntfs-3g` installed on the test host, run `python3 tests/boot_ntfs.py PATH_TO_ISO` to check read-only discovery, recovery of a dirty compressed NTFS drive, and refusal of hibernated volumes, inconsistent allocation maps and damaged journals. Run `python3 tests/boot_network_startup.py PATH_TO_ISO ntfs-recovery` to check the local screen while waiting for a USB drive and automatically starting its appliance after recovery. The guest portability test below also accepts `--filesystem ntfs`.

Run `python3 tests/boot_disk_growth.py PATH_TO_ISO ext4` and repeat with `ntfs` to check a four-disk appliance on virtual USB storage. The test verifies read-only discovery, fixed-first growth, proportional auto sizes, an unsized disk, guest data and a repeat launch. The ext4 test also boots a fresh launcher after running out of space midway through growth.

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

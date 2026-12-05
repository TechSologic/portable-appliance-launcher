# Development image validation

## NTFS recovery and local startup messages

The unsigned `ntfs-recovery-20261204` ISO has SHA-256 `c19c7350bce03724ea94a7c032c9d301e029fc6adbf3773634abce0f4a4223e8`. The launcher, progress and disk-growth Python modules, both systemd units and the compiled NTFS helper in the ISO matched the build sources and helper binary.

On the preceding per-disk-growth image, hot-plugging a disposable NTFS appliance with the dirty flag set reached read-only discovery. The journal recorded rejection before the writable mount, the disk hash stayed unchanged and no VM started. On the new image the same sequence displayed the search and wait messages on the active local console. After hot-plug, the console reported discovery, the filesystem check, the cleared flag and guest startup. An ext4 guest also launched normally. The four-disk test on clean compressed NTFS verified guest data, disk capacities and a repeat launch.

Seven virtual USB cases exercised the packaged launcher. It started the appliance with a dirty flag alone and with a dirty flag plus a blank backup boot sector. Both retained the original XML and VMDK contents after shutdown. The repaired backup matched the primary sector byte-for-byte. Hibernation with and without the dirty flag, inconsistent cluster allocation, an unreadable journal and conflicting boot-sector copies all left the partition hash unchanged and the guest stopped. In every case, scanning and supplying the wrong XML digest left the partition unchanged.

A default boot with no keyboard input displayed the waiting prompt on VGA. Connecting a dirty, hibernated appliance then displayed the Windows recovery instructions on that screen. A separate emulated AMD host displayed the running guest's QR after recovering a dirty NTFS drive. These checks used disposable virtual drives. Physical USB recovery remains untested.

## Disk sizing compatibility

All three builds below use the ISO filename `portable-appliance-launcher-amd64.hybrid.iso`. Identify the image with `sha256sum portable-appliance-launcher-amd64.hybrid.iso`. On an already booted launcher, use `sha256sum /usr/local/lib/appliance_launcher/definition.py` in the [maintenance console](../README.md#maintenance-console) and compare the first 12 characters. The parser hash identifies the validator for diagnosis. Use the signed ISO verification procedure to authenticate a release download.

| Build | Disk sizing syntax | ISO SHA-256 prefix | Booted parser SHA-256 prefix |
| --- | --- | --- | --- |
| Signed `v0.1.0-alpha.7` | Uses the existing VMDK capacities. Rejects a disk `size` attribute. | `b48308fffc46` | `22bcbc7dd48d` |
| Unsigned `vmdk-growth-20261202` | Accepts sizing in the earlier storage metadata. Rejects `size` on a device disk and gives each auto disk its own budget. | `c76baf91ac0e` | `55662770420e` |
| Unsigned `per-disk-growth-20261202` | Accepts `size` on each device disk. Grows fixed disks first, then divides one budget among auto disks in their original proportions. | `4bb236dbbb81` | `cd3571825507` |

The local development artifact is under `dist/per-disk-growth-20261202/` in the build workspace. A fresh checkout can produce its own ISO with the [source build instructions](../README.md#build-from-source). The full ISO hashes and test observations for these three builds follow.

## Per-disk sizing and proportional growth

The local unsigned development ISO has SHA-256 `4bb236dbbb8193abf51c901e76a801551cd382c2de32c18b2f237bd364e4424f`. Its packaged parser, growth helper and launcher matched the tested sources byte-for-byte. All 19 unit tests passed.

The previous disk-growth ISO rejected a `size` attribute on `<devices><disk>` during USB discovery. With its supported metadata syntax, the running guest received 280,381,440 bytes across four disks on a compressed NTFS test drive. The intended shared budget was 125,510,656 bytes. Each of the two auto disks had received the whole budget before the fixed and unsized disks were counted.

The revised ISO ran the same four-disk layout on virtual ext4 and compressed NTFS drives. On NTFS the 4 MiB fixed disk grew to 24 MiB first, the unsized disk kept its 4 MiB capacity, and the 8 MiB and 16 MiB auto disks grew to 32,050,176 and 64,100,352 bytes. The four guest-visible capacities totaled 125,510,656 bytes, exactly the shared budget. A repeat launch retained all four inodes.

On ext4, the test filled the disposable drive so the fixed disk and first auto disk completed before the second auto copy failed. After freeing space and booting a fresh launcher VM, only the second auto disk needed growth. The four final capacities totaled the 102,422,528-byte budget and the auto disks retained their 1:2 proportions to within one sector. Both tests verified data inside the grown disks and the SHA-256 of the unsized disk. Run `tests/boot_disk_growth.py` with each filesystem to repeat the checks.

A normal unattended boot on a hardware-accelerated launcher VM selected the four-disk ext4 appliance and started its domain. Libvirt reported 23,244,800 and 46,489,088 bytes for the two auto disks, 8 MiB for the fixed disk and 2 MiB for the unsized disk. Their sum matched the 80,219,648-byte USB budget. On a software-emulated AMD host, the initial test deadline expired during service startup. A trace observed the start job in progress, then verified the final capacities and decoded the running guest's QR from the launcher monitor.

## First XML-directed VMDK growth build

The local unsigned development ISO has SHA-256 `c76baf91ac0edf49169a4edf81d065e6aa1e39fdd1e98c65063d98027b3710be`. The parser, growth helper and launcher extracted from its SquashFS matched the tested sources byte-for-byte. All 16 definition and lifecycle tests passed.

On the alpha.7 ISO, read-only USB discovery rejected the new storage metadata before listing the appliance. A disposable Debian 13 trial with QEMU 10.0.13 confirmed that the VMDK driver refused in-place resizing. Creating a larger monolithicSparse VMDK, converting into it and comparing the guest-visible contents preserved markers at the first and last sectors of the original disk. The new tail read back as zero.

On virtual ext4 and compressed NTFS USB storage, the growth test compared the entire partition hash before and after discovery. It started a domain with an 8 MiB boot disk set to `auto` and a 4 MiB secondary disk set to `24MiB` in the domain-level metadata. A second launch retained both VMDK inodes. Offline reads recovered the original marker and a zero-filled final sector.

With only 2 MiB free on an ext4 test drive, conversion reported insufficient space. The launcher released the mount, the original VMDK retained its SHA-256 and the staging file was removed. Freeing space and retrying started the guest.

On a normal boot with a virtual ext4 USB drive and simulated AMD virtualization, the launcher automatically selected and grew a 2 MiB test guest to 51,922,944 bytes. The running domain reported exactly 90% of the mounted filesystem's total bytes rounded down to a sector. The guest's QR decoded from the launcher monitor.

A separate KVM trial used a disposable copy of the UnoLock Flatcar UEFI appliance. On a 36 GiB ext4 image, the launcher's growth code enlarged the 20 GiB VMDK to 33,956,374,016 bytes. After a boot and ACPI shutdown, offline GPT and ext4 superblock inspection showed the root filesystem grew from 6,627,000,320 to 27,442,601,984 bytes.

## v0.1.0-alpha.7

The signed 657,457,152-byte image was built from `5f801d03a3398f21a1d1924c23d8adfb6b0a258f`. Its SHA-256 is `b48308fffc466be907986f5db60c0cbfa258ed7c90b55e0ea51e9d6d5878d65c`.

- On alpha.6, a normal virtual USB boot with two disconnected Wi-Fi radios, no wired adapter and no default route created the appliance domain before the operator had a chance to configure Wi-Fi.
- On alpha.7, the same network conditions displayed **Wi-Fi setup** on the active local console. The appliance remained stopped while the operator used the emulated keyboard to select a WPA2 access point and enter its password. Before leaving the picker, the launcher had a Wi-Fi default route and reached a test host by DNS name. After Esc, the launcher started the appliance. A separate run on a simulated AMD virtualization host decoded the guest's QR from the host monitor after the same Wi-Fi setup.
- With a drive attached during setup, leaving the picker without connecting returned to the prompt. The VM started after an explicit offline choice. An Ethernet default route started the VM without interaction even with Wi-Fi radios present. A host with neither adapter also launched offline without interaction. A default UEFI USB boot with wired networking reached launcher readiness.
- The maintenance-mode WPA2 credential recovery, cable failover, DNS and reset tests passed, along with all twelve definition and lifecycle unit tests. The Wi-Fi tests used simulated radios. Association on the physical Dell remains to be checked.
- The signed source tag and both detached signatures verified, all manifest checksums matched, and altering one byte invalidated the ISO signature.

## v0.1.0-alpha.6

The signed 657,457,152-byte image was built from `2944dde15b986da8972876368298622229a285b0`. Its SHA-256 is `4c63b55f29a67477f8b6361ce649d51ff84280496a3f099ec1500a01089fc461`.

- On alpha.5, both disposable guests wrote their boot records while the host monitor showed launcher logs. On alpha.6, a QR reader decoded the selected guest's test code from the host monitor. With both drives connected at power-on, the BIOS run selected ext4 and the UEFI run selected NTFS. When a second drive was added during a running guest, it stayed idle. The unselected disk was byte-identical in all three runs. The default boots required no input.
- A local keyboard test booted a disposable Debian guest, displayed a QR on its first virtual terminal, accepted Enter from the host keyboard and displayed a second, independently decoded QR. A second Enter shut the guest down. The host returned to tty1 and reported safe removal. This test used the release image with a maintenance-mode viewer override, hardware acceleration for the host VM and CPU emulation for the inner Debian guest. A separate default-boot test exercised keyboard input with the launcher's own KVM and a small BIOS guest.
- Two supplementary tests on the simulated AMD host timed out. A full Debian cloud guest remained at its kernel loading screen, and a newly reattached second test drive did not show its QR within the timeout after the first guest had shut down cleanly. Cold selection of either filesystem, first-guest keyboard input and the return to the safe-removal screen were observed independently. A cold boot with only the desired drive attached is the tested way to change appliances on that setup.
- The display service ran as the dedicated `appliance-screen` user and connected through a Unix socket. The live host's TCP listening sockets included the NAT DNS service and no graphical console listener. The maintenance-mode console, four ext4 USB discovery cases, clean NTFS discovery and refusal of dirty or hibernated NTFS all passed. All twelve definition and lifecycle unit tests passed.
- The source tag and detached ISO and manifest signatures verified with the project key. All three manifest hashes matched, and changing one byte of the ISO invalidated its signature. The Dell panel and a phone-camera scan remain hardware checks.

## v0.1.0-alpha.5

The signed 530,579,456-byte Debian 13 image was built from `e1312cdb9d1d8d995c166ebeeab5134003434545`. Its SHA-256 is `60f0119ac1fa2b2d7813dbf2059e959b6a1735ee0ac2a88794e230ea5e4fbb37`. It supersedes alpha.4 for unattended startup.

- Default virtual USB boots reached the ready message on VGA without keyboard input under BIOS and UEFI. The UEFI test used OVMF with enrolled Microsoft keys. The original alpha.3 stopped at password creation on the same UEFI test. The root setup script produced distinct locked shadow entries across two invocations.
- Two disposable BIOS guests each wrote a distinct boot record with both drives present at power-on. The same check passed with an ext4 guest already executing when the NTFS drive was attached, and with two distinct NTFS drives present at power-on. The outer virtual machine simulated AMD virtualization extensions. Libvirt used the release's KVM configuration for both guests.
- Removing one virtual drive faulted its guest while the other domain and its mount survived. The maintenance tests also passed for cold and hot ext4 USB flash drives and USB SSDs. Dirty and hibernated NTFS volumes retained their original hashes after write refusal. All eleven definition and lifecycle unit tests passed.
- In alpha.4 the short-lived USB discovery service stopped the NTFS userspace filesystem process after starting the guest. Its journal recorded the unmount as the service exited. In alpha.5 the daemon remained in the lifecycle service's control group and the hot-plugged VMDK stayed readable after discovery finished.
- Release verification checked the ISO and manifest signatures against the tracked public key and verified all three checksums. A test copy with one changed byte failed signature verification. Physical boot of this revision is pending.

## v0.1.0-alpha.3

The NTFS release was rebuilt on Debian 13 from source commit `22dd0a7b6a72002178f36b434ff84f2d0c896094`. The 530,579,456-byte ISO has SHA-256 `0de29bdd80549a0464db56c5c19b5f3240e1477f2815a44beb0336fbb4e28d83`.

- Read-only scans discovered compressed NTFS appliance files at boot and on hot-plug. Dirty and hibernated test volumes refused writes and retained their original hashes.
- All four ext4 boot and hot-plug tests passed for USB flash drives and USB SSDs. Internal control disks retained their original hashes.
- The default UEFI boot entry reached the password prompt on VGA. The operator logged in, verified AppArmor was active and powered off. All nine definition and lifecycle unit tests passed.
- USB writing mode was tested under OVMF with Microsoft Secure Boot keys enrolled. Writing the released ISO byte-for-byte to a virtual USB disk reached the launcher login, and the running kernel reported Secure Boot enabled. A FAT32 reconstruction using boot files read from a Rufus ISO-mode stick reached GRUB, then the initramfs reported that it could not find the live filesystem. A serial trace confirmed that it found the `PAL_LIVE` volume as `vfat` and required `iso9660`.
- On a simulated Intel VMX host, the release ISO used its own KVM and libvirt to boot a small guest twice from a compressed NTFS VMDK. The guest wrote a marker on the first boot and read it back on the second. Both QEMU processes ran as `libvirt-qemu`, held an open `/dev/kvm` and had an enforcing per-domain AppArmor profile. Both shutdowns released the mount.
- A Flatcar UEFI appliance booted from a compressed NTFS VMDK. It reached its serial login and exposed its guest screen through local libvirt. QEMU ran as a non-root user under its enforcing AppArmor profile. This test ran the launcher under hardware KVM and used software CPU emulation for the inner guest.
- After guest shutdown, a repeated systemd discovery event left the released drive unmounted. An explicit operator scan still found it. Disconnecting and reconnecting the emulated USB assigned a fresh kernel disk sequence number and restored automatic discovery. Offline inspection found clean NTFS, unchanged XML and a first-boot machine ID inside the VMDK.
- The project release key signed the ISO, its checksum manifest and the source tag. Both detached signatures verified against the tracked public key in a fresh keyring. The ISO, package list and build manifest all matched their checksums. A one-byte change to an ISO copy produced a bad signature.

## v0.1.0-alpha.2

The Debian 13 amd64 ISO built on 1 December 2026 from source commit `493fe8486ff33ab9432279be0e9802c0d549c361` has SHA-256 `67ef43855b9be936243098c516840f8675a3a030c24337c71537b0687389ee82`.

A full guest shutdown exposed a race in this candidate. After the writable NTFS mount closed, systemd ran the USB discovery service and briefly reopened the same drive read-only after the launcher had confirmed safe removal. The journal recorded the device name, read-only mount and subsequent unmount. This image was kept local.

| Check | Observation |
|---|---|
| NTFS discovery | The previous release skipped the Windows-formatted test volume. This release discovered compressed appliance files on NTFS at boot and on hot-plug. The volume matched its original byte-for-byte hash after read-only scanning. |
| Windows recovery states | The launcher refused to launch from dirty and hibernated NTFS fixtures. Both volumes matched their original hashes after the test. |
| Existing USB support | All four ext4 combinations passed, covering USB SSDs and removable flash drives attached at boot or after boot. Each internal control disk retained its original hash. |
| UEFI host boot | The default boot entry reached the local VGA login, accepted the test password and powered off with AppArmor enforcing. |
| UEFI guest on compressed NTFS | A Flatcar QEMU guest reached its serial login under libvirt with a non-root QEMU process and an enforcing per-domain AppArmor profile. After shutdown, offline inspection found clean NTFS, unchanged launcher XML and a newly initialized machine ID inside the written VMDK. The launcher ran under hardware KVM. A test-only wrapper in its RAM filesystem selected software CPU emulation for this guest. |
| Guest hardware acceleration | The same pristine Flatcar appliance booted on first-level hardware KVM, processed its first-boot configuration and accepted an ACPI shutdown. A second boot reached the private guest console and started its preloaded container. The tests used isolated networking. |
| NTFS writes under launcher KVM | On a simulated Intel VMX host, the ISO ran a small guest under libvirt with an open `/dev/kvm` and an enforcing AppArmor profile. The guest wrote a marker, powered off, read that marker after a second launch and powered off again. Both stops released the USB mount. |
| Release signatures | A fresh keyring containing the project's tracked public key verified the detached signatures for the ISO and checksum manifest. All three manifest entries matched. Flipping one byte of an ISO copy caused verification to fail. |

These trials used virtual USB devices. Physical PC boot and physical Wi-Fi adapter coverage are still pending.

## v0.1.0-alpha.1

These trials used disposable virtual machines and disk images on 1 December 2026. The final test ISO came from source commit `4a4ec7f` and had SHA-256 `2716b2c839fbf8ca2a306f4ec73b4279091adbcb548a9753b97926d2234804fa`. The same Debian 13 generic cloud image supplied the guest for the BIOS and UEFI trials. The test appliance builder converted its system disk to a standalone writable VMDK and added a second VMDK with the initial guest configuration.

| Check | Observation |
|---|---|
| Boot and console | The hybrid ISO booted from virtual USB under BIOS and UEFI. UEFI reached the local VGA password prompt with the default boot entry. The launcher ran with an OverlayFS root, ISO9660 boot medium, AppArmor active and no swap. |
| Storage discovery | Both cold attachment and hot-plug passed for emulated removable flash and fixed USB SSDs. A second USB volume with alternate, nested and symlinked definitions was ignored. An internal control disk with a valid appliance remained byte-for-byte identical after shutdown. |
| Combined USB layout | The launcher booted from an emulated USB disk with an additional ext4 data partition. It discovered the data partition and left the boot area byte-for-byte unchanged. |
| Guest disk format | Nine parser and lifecycle tests passed, including both firmware layouts, libvirt schema validation, and reopening a VMDK after QEMU wrote a short content ID. |
| Wi-Fi credentials | A saved profile with an incorrect WPA2 password failed activation. The supplicant reported `WRONG_KEY`. The operator reset the profile and connected through `appliance-net wifi` with the correct password. |
| Network selection | Cable removal moved the preferred route to Wi-Fi, where DNS and ICMP succeeded. Restoring the cable returned the route to Ethernet. With the cable still connected, disconnecting the wired interface through NetworkManager also moved traffic to Wi-Fi, and reconnecting it restored wired preference. These checks used simulated Wi-Fi radios. |
| Guest firmware | A KVM guest using OVMF booted twice with its writable variable store. Both boots returned the same guest UUID and disk marker through an authenticated serial login. |
| Portability and NAT | An emulated Q35 host cold-attached the disk, then an i440FX host hot-attached it. The guest rejected a wrong password and accepted its configured password on both. Its UUID, MAC and guest-written disk marker matched. Each guest fetched a fresh token over HTTP through libvirt NAT. Both launchers confirmed safe removal and released the USB mounts. |
| Host shutdown | Powering off a launcher with its guest running preserved a guest-written marker. Offline inspection found both the external ext4 filesystem and the ext4 guest root clean. |
| Removal fault | Disconnecting the emulated USB during a running session recorded a fault, stopped the domain and released all disk mounts. The local acknowledgement command returned the launcher to idle. |
| Release signature | The project release key signed the tested ISO and its checksum manifest for `v0.1.0-alpha.1`. With a fresh GnuPG keyring, both detached signatures verified and all three checksums matched. Changing one byte of a copy of the ISO caused its signature check to fail. Changing the manifest also produced a bad signature. |

The two-host portability, host shutdown and running-guest removal trials used KVM for each launcher VM and software CPU emulation for the appliance guest. The test changed the inner libvirt accelerator in the launcher’s temporary RAM filesystem. The project build uses KVM. Separate first-level hardware-accelerated BIOS and UEFI guest boots verified the VMDKs and guest identity. Native nested KVM on the available Windows-hosted Linux VM paused at firmware entry with hardware error `0x7`. A minimal guest in that environment reproduced the failure. In a software-simulated AMD virtualization host, the launcher created a KVM domain and the guest reached GRUB, then timed out before login.

### Moving the USB appliance between two KVM launchers

Two fresh launcher VMs booted the development ISO as read-only optical media inside a software-simulated Intel host. Each used the ISO's libvirt and KVM to run the guest from the same emulated USB SSD. The simulator provided Intel VMX, and the launchers used software page tables (`kvm_intel.ept=0`). On the second launcher, live inspection found a `kvm` domain, QEMU running with `-accel kvm`, an open `/dev/kvm` and a KVM vCPU file descriptor. QEMU ran as `libvirt-qemu` under its enforcing per-domain AppArmor profile.

The operator logged in to the guest on both launchers. The guest UUID, MAC address and guest-written disk marker matched across boots, and the guest reached the upstream gateway through NAT on each host. On both launchers, `appliance stop` confirmed safe removal. A separate check on each found the USB mount released and the libvirt domain gone. An offline copy of the USB filesystem taken after the first stop reported a clean ext4 state. Its VMDKs also booted under first-level hardware KVM with the same marker, guest UUID and working IPv4.

In both slow Intel simulations, Debian initially timed out waiting for its EFI partition. Acknowledging the recovery prompt allowed Debian to mount the partition and reach its normal multi-user target. The operator retried the first guest login after its user session manager started.

During host poweroff, Debian reported that the read-only live medium and its loop device were busy. The appliance volume had already been released in the two-host portability trial.

These alpha.1 trials used local console approval. Current builds automatically start an eligible appliance on normal boot. Boot with `appliance.maintenance` to select it manually. The [test instructions](../README.md#test-the-launcher) cover the VM harnesses. Physical hardware qualification and production verification of the complete boot chain remain open.

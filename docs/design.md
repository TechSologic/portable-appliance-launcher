# Portable Virtual Appliance Launcher
**Design and development specification**  
Version 0.4 • 1 December 2026 • Architecture baseline

First implementation session: 1 December 2026

## 1. Purpose and design decisions

Build a reusable, bootable Debian USB environment that runs existing virtual appliances directly from external storage. The launcher can boot different appliances from the same host image. Each appliance carries its guest operating system, applications and persistent state on its own volume.

The product is a live hypervisor, not an installer or a VM import utility. It must be possible to shut down an appliance, move its storage to another compatible computer, boot that computer from the same launcher USB and resume operating the existing guest with its persistent state intact. Moving means a cold boot, not live migration or resuming a RAM snapshot.

**Agreed requirements**

- Immutable Debian base image on a read-only filesystem; volatile RAM overlay permitted. No persistent operating-system overlay or machine-specific state in the boot filesystem.
- KVM/QEMU with libvirt; launch existing VM disks directly from a native libvirt domain XML file named `portable-appliance-launcher.xml` at the filesystem root. VMDK is the first supported format, not a permanent restriction.
- Support USB flash drives and external SSDs attached by USB, both at boot and after boot. Do not discover or mount internal SATA/NVMe storage automatically.
- Prefer physical wired Ethernet; Wi-Fi support is mandatory. Recover from changed network hardware and failed saved settings without requiring a rebuilt USB.
- Reuse the same boot USB across different physical systems; no fixed interface names, disk paths or machine-bound host configuration.
- Use standard Debian terminal tools and services. Implement the minimum orchestration in shell scripts where practical. No custom GUI, web administration console or interactive menu framework.
- Provide one automated shell build entry point (`./build.sh`) for the generic bootable image; never require manual image assembly or write to physical storage during a build.
- Release the launcher independently of appliance images and guest applications. Publish the launcher under the GNU Affero General Public License v3.0 only (AGPL-3.0-only).

**Initial scope (proposed defaults)**: Debian 13 (trixie), x86-64, hardware-accelerated KVM, one active guest with its graphical console on the host monitor, UEFI boot with legacy BIOS where supported, NAT networking, ext4 or NTFS appliance storage, standalone writable VMDK disks. These choices simplify the prototype without preventing later expansion. ARM64, other hypervisors, additional formats and advanced networking are future extensions. No production security or hardware compatibility is claimed before testing.

## 2. Architecture and filesystem layout

```text
Physical computer (UEFI/BIOS, CPU, RAM, Ethernet/Wi-Fi)
  Boot USB: Debian Live / read-only SquashFS
    RAM: volatile overlay, /run, logs, temporary configs
    NetworkManager | systemd/udev | libvirt | QEMU/KVM
                  |
                  | virtual hardware + NAT
                  v
  Appliance volume: portable-appliance-launcher.xml + writable virtual disks
    Guest operating system
      Appliance applications
```

| Layer | Persistent state | Responsibility |
|---|---|---|
| Boot filesystem | Signed release image; trusted policy/key material | Kernel, drivers, firmware, packages, scripts and trust policy |
| RAM | None across reboot | Runtime root overlay, temporary network profiles, generated XML, logs, locks and libvirt runtime state |
| Appliance volume | Guest disks, definition, optional UEFI variables and approved host settings | Portable appliance identity and state |
| Internal drives | Untouched | Not used for mounts, swap, hibernation or appliance discovery |

Use Debian Live's compressed read-only SquashFS lower layer and its RAM-backed writable overlay in the first release [1]. Do not enable live-boot's disk-backed `persistence` mechanism [2]. Ordinary runtime changes to `/etc`, `/var` and other paths may occur in RAM; none should survive reboot. Explicit host state may be exported to the external appliance drive, but never load it as a general root overlay. NetworkManager and libvirt must work using normal Debian paths rather than unnecessary custom replacements.

A read-only filesystem is not automatically tamper-proof. Production must cryptographically authenticate the bootloader, kernel, initramfs, root filesystem and applicable boot policy. Prefer a signed boot chain with dm-verity and an authenticated root hash [7]. Secure Boot by itself does not verify every byte in a custom live root. Legacy BIOS may be useful for compatibility, but it is not equivalent to verified UEFI boot. The exact signing and trust-enrollment approach remains open.

## 3. Portable appliance contract

On-disk convention (one discoverable VM definition per eligible filesystem):

```text
APPLIANCE-DATA/                        # Filesystem root
  portable-appliance-launcher.xml      # Native domain XML
  portable-appliance-launcher.xml.sig  # Signature (if used)
  system.vmdk                          # Existing writable boot disk
  data.vmdk                            # Optional additional disk
  firmware-vars.fd                     # Persistent guest UEFI, if needed
  host-state/
    network/                           # Optional host-managed settings
```

`/portable-appliance-launcher.xml` is the fixed, case-sensitive discovery path and the sole VM definition on an eligible filesystem. The filename is reserved for this launcher; do not accept aliases, glob patterns, nested copies or symbolic links. The marker identifies a candidate, not an authorized appliance. No new general-purpose configuration schema is required. A small documented portability convention permits file paths relative to the filesystem root (including disk subdirectories), which the launcher converts to absolute paths before handing the generated XML to libvirt. Do not edit the source XML to reflect host mount paths. Retain the guest UUID, MAC address, disk bus/order, machine type, boot mode and any necessary firmware state when changing physical hosts. Choose a compatible virtual CPU and machine baseline rather than host-specific CPU passthrough when portability is important.

Illustrative definition (prototype, BIOS guest; UEFI uses a tested host-provided OVMF template and explicit persistent variables where required):

```xml
<domain type="kvm">
  <name>example-appliance</name>
  <uuid>82bed8d5-cc7b-47e2-af2b-ff209e1d10c1</uuid>
  <memory unit="MiB">4096</memory>
  <vcpu>2</vcpu>
  <os><type arch="x86_64">hvm</type><boot dev="hd"/></os>
  <devices>
    <disk type="file" device="disk">
      <driver name="qemu" type="vmdk"/>
      <source file="system.vmdk"/>
      <target dev="vda" bus="virtio"/>
    </disk>
    <interface type="network">
      <mac address="52:54:00:42:01:01"/>
      <source network="default"/>
      <model type="virtio"/>
    </interface>
    <console type="pty"/>
  </devices>
</domain>
```

The example UUID/MAC must be unique for each appliance and the disk bus and firmware must match the actual guest. The portable template is not passed verbatim to libvirt. Resolve paths under the selected filesystem root, validate policy and XML schema, then write `/run/appliance-launcher/<id>/domain.xml`. Use `virsh -c qemu:///system create --validate <runtime-xml>` [3]. This starts a transient domain; no permanent domain registration or import is needed. Do not use `--autodestroy` for a detached guest. Schema validation alone does not establish that a domain is safe to run.

Prefer single-file `monolithicSparse` VMDK with no backing chain for the initial writable disk format [4]. A distribution VMDK may be stream-optimized or otherwise unsuitable for direct writes; prepare a compatible runtime disk once during appliance provisioning, never silently convert on boot. Disk image access must be exclusive. Never share one writable VMDK between concurrently running hypervisors. OVF/OVA, VMware VMX and VirtualBox definitions can be generated separately if desired, but are not required by the launcher.

## 4. Discovery, hot-plug and VM lifecycle

**Boot sequence**

1. Boot immutable Debian, establish volatile runtime directories and start udev, NetworkManager and libvirt, generate a fresh locked root password in RAM, and display launcher status. Verify KVM capability and available CPU/RAM; provide a useful failure message rather than silently falling back to slow emulation.
2. Give wired networking up to 12 seconds to establish a default route. If the host has a Wi-Fi adapter and still lacks an IPv4 or IPv6 default route, show wireless setup on the local console. Wait for a routed connection or the operator's explicit offline choice before starting discovery. A host with no detected wireless adapter continues offline. Apply this sequence once per normal boot, including when an appliance drive is attached during setup.
3. Enumerate USB storage using `lsblk`, `udevadm`, sysfs and stable filesystem identifiers. Follow partition ancestry to identify USB-attached physical devices, including USB SSDs reporting `RM=0`. Determine eligibility per partition. Exclude boot and EFI filesystems, live-root backing storage, swap and all internal storage; do not exclude eligible partitions solely by parent-device identity.
4. Mount eligible candidate partitions read-only at the private mount point `/run/appliance-launcher/<filesystem-uuid>/volume`. Use `nodev,nosuid,noexec` and filesystem-appropriate options: `ro,noload` for ext4 and `ro,norecover` for NTFS-3G during discovery. Only clean, writable NTFS volumes may host a running appliance. Never repair or format automatically. Check only the single reserved pathname at the mounted filesystem root; no recursive directory traversal.
5. Check for the exact case-sensitive root entry `portable-appliance-launcher.xml`. Require a regular file, not a symlink; ignore all other filenames and nested copies. Unmount nonmatching candidate filesystems. Inspect the definition and report candidates to the console/journal. No disk is executed merely because it contains a VMDK. Normal boot and USB attachment automatically start the first eligible appliance that fits the host. Stop scanning for launches while its session is active. Physical attachment authorizes launch. Each guest needs distinct filesystem and domain identifiers, name and MAC address.
6. Serialize discovery and lifecycle changes and record each guest's mounts and session independently. Revalidate device identity and paths. Only then mount the selected volume read-write and provide the confined QEMU service the necessary access. Ensure selected files and references have not changed between validation and use; production requires robust handling of media/path races.
7. Ensure the host-defined NAT network is active, create the transient domain and record its runtime state. Use `virsh` for status, console and shutdown. A network outage should not terminate a running guest; allow offline launch or a deliberate network-ready policy.
8. Monitor guest and storage lifecycle. On orderly stop, request guest shutdown, wait until it is inactive, release locks, flush/unmount selected storage and indicate safe removal. Host shutdown must stop the guest before unmounting. Unexpected unplug is a fault; report it, stop unsafe I/O and require explicit recovery. Do not silently restart a damaged disk or treat an unplug as graceful shutdown.

**Hot-plug:** a udev rule matches appropriate USB block-device events and requests a systemd service; the service performs the scan/mount logic outside the udev worker [5]. An initial scan covers devices already present. Use idempotent rescans, `flock` serialization, and a manual rescan command; a periodic systemd timer may be a fallback if hot-plug races or missed events are observed. Deduplicate by stable filesystem/device identity plus the fixed root path, not `/dev/sdX` alone. Support partition appearance after the parent device event and wait for filesystem metadata with a bounded retry. Do not perform long-running work or mounting directly in a udev `RUN` command.

```text
BOOT -> READY / WAIT FOR MEDIA -> DISCOVERED -> VALIDATED
        ^                           |              |
        |                           v              v
        +--- SAFE REMOVAL <- STOPPED/FAULT <- RUNNING
```

Normal boot displays status until an appliance starts. A fullscreen local viewer then displays the guest VGA output and forwards keyboard input. It connects through a host-owned Unix socket. When the guest stops, the monitor returns to launcher status. The explicit `appliance.maintenance` boot option enables a local password-protected Debian console for diagnostics, networking and manual launch. Maintenance requires someone at the boot menu and disables automatic guest launch for that boot.

## 5. Networking and recovery

Debian owns physical interfaces. The guest sees virtual Ethernet (VirtIO where supported), independent of whether the host uses wired Ethernet or Wi-Fi. Use NetworkManager with its normal Debian tools. Default guest networking is a host-controlled libvirt NAT network; no inbound forwarding, bridging or host management listeners by default. Choose a NAT subnet that does not overlap the physical network. The guest can initiate outbound connections through NAT. Wired bridging, static profiles, VLANs and explicit forwarding may be added later under host policy.

**Boot network policy**

1. Discover current managed physical interfaces. Start with a clean RAM configuration, independent of the previous machine. Identify adapters dynamically, not as `eth0` or `wlan0`.
2. Try wired Ethernet with carrier and DHCP (IPv4 and IPv6 as appropriate). Use a bounded timeout and validate address/default route as appropriate to the network. A local-only network may be useful; do not make an external internet probe a universal prerequisite.
3. If no usable wired connection is available, activate an approved Wi-Fi profile compatible with the current hardware. Otherwise use `nmtui` from the local console to choose the SSID and enter credentials. Wi-Fi support must include appropriate firmware and regulatory settings for supported adapters.
4. If a saved profile fails or hardware changes, discard the stale runtime settings, stop automatic retries for that failed profile during this boot, and re-evaluate Ethernet then Wi-Fi. Offer `nmtui` again. Do not wipe unrelated saved profiles on the appliance drive. Recovery must work when no external drive is attached.
5. Prefer Ethernet if it becomes available later. Use explicit interface activation policy and route metrics; NetworkManager's `autoconnect-priority` only chooses among profiles for a single device [6]. Test transitions, DNS and default-route behavior. Let the guest reconnect naturally after upstream changes; do not promise uninterrupted TCP sessions.

A link being up is not sufficient evidence of connectivity. Distinguish carrier, IP configuration, routing, DNS and optional internet reachability. If a wired network has DHCP but lacks the required connectivity, give the operator a Wi-Fi fallback/reset path. Avoid sending identifying connectivity probes by default; external reachability checks, if needed, must be explicit and bounded. The launcher should not continuously toggle between networks.

**Optional persistence:** By default all network settings disappear on reboot. If the operator opts in, store only approved host-owned network records in `host-state/network/` on an eligible appliance volume, not inside a guest disk or in the host boot filesystem. The host can boot and configure networking before the SSD arrives. On later attachment, use saved profiles only if needed and compatible; do not replace an already working network automatically. Compare the saved hardware association against currently present adapter identities; a mismatch starts clean. Network profiles may include a Wi-Fi passphrase. Protect them with an explicitly chosen storage/credential mechanism, owner-only permissions and atomic writes. Do not assume permissions on a portable volume protect against physical access. Do not copy arbitrary untrusted NetworkManager keyfiles or shell scripts into privileged host locations. Restore narrowly allowed properties via `nmcli`; reject unsupported profile types or options. If secure storage is unavailable, ask again each boot rather than persist secrets by default.

**Standard commands for troubleshooting:** `nmcli device status`, `nmcli connection show --active`, `nmcli device wifi list`, `nmtui`, `ip route`, `journalctl -u NetworkManager`. Keep an explicit local reset operation to discard restored runtime profiles and retry from clean settings without altering the immutable image.

## 6. Security model and limits

| Boundary | Required control |
|---|---|
| Host image | Read-only lower filesystem, volatile overlay, no disk persistence, signed/verifiable production releases |
| Host runtime | Minimal packages/services; no SSH or remote libvirt by default; authenticated local administration, no unattended root shell |
| Host vs. guest | KVM/QEMU confinement, AppArmor or equivalent mandatory access controls, non-root QEMU, no privileged passthrough by default |
| External storage | Read-only discovery, physical attachment authorizes launch, restricted mount scope and exclusive disk use |
| Guest definition | Strict allowlisted native XML subset, schema validation, bounded resources and host-controlled network/firmware |
| Guest data | Appliance-specific encryption/integrity; no assumption that a writable VMDK remains signed |

Treat every newly attached drive, disk image and XML document as untrusted. A valid libvirt XML document can still request sensitive host resources. Reject host-device passthrough, arbitrary host filesystem sharing, block devices, arbitrary firmware or emulator paths, custom QEMU command-line arguments, external URLs, unapproved namespaces/hooks and unrestricted resource allocation. Parse XML without DTDs or external entities. Resolve paths under the selected filesystem root; reject traversal, symlinks and unexpected file types. Allow only reviewed elements/attributes and values. Reconstruct a sanitized native definition where useful, rather than accepting unknown input. A shell wrapper plus XML-aware tooling is preferred; a small audited helper is acceptable when shell cannot implement a trust boundary safely.

Disk descriptors may reference backing files or external extents even if the XML disk path looks safe. The MVP must use known-good standalone images. Production must reject unapproved chains/extents and inspect potentially hostile disk images using explicitly selected formats and restricted privileges/filesystem access; do not probe untrusted images as root with unrestricted host access. The default launcher runs eligible appliances supplied by someone with physical access to its USB ports. The XML and disk checks enforce host restrictions. Appliance publisher verification, if required by a deployment, needs a separate trusted key.

No persistent host swap, hibernation or core dumps. Logs are volatile by default; export deliberately if needed for support. Maintain security updates by replacing the boot image with a verified release rather than modifying the installed host. Preserve appliance volumes; full-device image writes are destructive provisioning operations, not routine updates. A volatile overlay is writable during a session: it limits persistence, but does not prevent runtime compromise. A compromised host could observe guest memory or alter guest data while it runs. Verified reboot cannot undo persistent malicious changes to appliance storage or firmware. This design assumes trusted physical hardware/firmware, a trustworthy boot chain and appropriately protected appliance data. Physical theft, malicious firmware, DMA attacks and hostile hypervisors are outside what a read-only image alone can solve.

Each appliance manages its own authentication, encryption and software updates. If an appliance requires an administrator to unlock protected data, that requirement must still hold after the launcher boots the guest. Preserve the guest's state and identity independently of the launcher's image. Use disposable test data until the production security acceptance criteria are met.

## 7. Implementation approach and first build

Use Debian 13 stable packages and upstream tools wherever possible. Pin the release and capture the package manifest/build inputs. Prefer Debian's `live-build` configuration, hooks and includes instead of building a distribution or writing a daemon from scratch [1]. Run the build inside a disposable Debian build VM or CI worker. No Node.js, TypeScript, custom UI, long-running bespoke service or separate API is required for the initial scope.

| Component | Standard tooling |
|---|---|
| Image creation | `live-build`, `live-boot`, `live-config`, SquashFS, hybrid ISO |
| Hardware/network | `linux-image-amd64`, NetworkManager, `nmcli`, `nmtui`, `iproute2`, `rfkill`, firmware packages |
| Virtualization | `qemu-system-x86`, `qemu-utils`, `libvirt-daemon-system`, `libvirt-clients`, `ovmf` |
| Discovery/mounts | systemd, udev, util-linux (`lsblk`, `findmnt`, `flock`), `mount`, `blkid` |
| XML/validation | `xmlstarlet` or equivalent XML-aware tool, `virt-xml-validate` (availability to verify) |
| Security/testing | AppArmor, `shellcheck`, `bats` or shell tests, cryptographic verification tools |

Include suitable Intel, Realtek, Atheros/Qualcomm and Broadcom Wi-Fi firmware from Debian's `non-free-firmware` component; actual supported adapters must be tested. Use `libvirt-daemon-config-network` or the Debian equivalent if required for the default NAT network. Confirm installed package names, daemon/socket units, QEMU user and libvirt security defaults during the build. Use ext4 or NTFS-3G for appliance storage. For NTFS, the launcher selects the QEMU account and mount permissions on the host. exFAT remains a future compatibility option. USB-C SSDs are supported when presented as USB mass storage/UAS; external Thunderbolt/USB4 PCIe-tunneled NVMe is a separate compatibility case not included in the initial automatic discovery policy.

Proposed repository (names may change):

```text
portable-appliance-launcher/
  README.md
  docs/design.md
  build.sh                        # Single automated image build entry point
  config/                         # Debian live-build tree
    package-lists/host.list.chroot
    includes.chroot/
      usr/local/sbin/appliance-*  # Small shell utilities
      etc/systemd/system/         # Boot, discovery, shutdown units
      etc/udev/rules.d/            # Hot-plug trigger
      etc/NetworkManager/conf.d/  # Host network defaults
    hooks/live/                   # Build-time setup only as needed
  examples/portable-appliance-launcher.xml
  tests/                          # Shell and integration tests
```

**Shell modules:** `appliance-scan` (enumerate and safely discover), `appliance-start` (validate, lock, mount and create), `appliance-stop` (shutdown and release), `appliance-net` (network preference and reset). Use Bash or POSIX shell as appropriate, quote expansions, avoid `eval` or `source` on external files, use stable structured command output, check exit codes, and implement cleanup traps. Use shellcheck. Prefer systemd's native supervision, mount dependencies and shutdown ordering over custom process supervisors. Do not implement XML parsing with `grep` or `sed`.

### 7.1. Automated image build (required)

`./build.sh` is the single public build entry point. It checks prerequisites, initializes the version-controlled live-build configuration, builds the bootable hybrid image, validates the expected artifacts, and exits nonzero on failure. Use shell, upstream live-build hooks and configuration instead of duplicating the build machinery. A fresh supported Debian build environment may require an explicit, documented one-time dependency installation or privileged build invocation; no undocumented manual assembly steps are permitted. Build in a dedicated workspace, not on a target USB device. Repeat builds must use the selected Debian release, pinned repository/package inputs where practical, and capture the source revision and resolved package manifest. Bit-for-bit reproducibility is a separate goal, not a claim about an untested build.

Release outputs: bootable USB image (hybrid ISO initially), SHA-256 checksum, package/build manifest, and authenticated release signature once signing is implemented. Failed builds must not publish partial artifacts as successful releases. Signing keys stay outside the source tree and image. The generic script creates artifacts only: it does not discover, partition, format or write physical devices. Test the image in a VM and on representative physical hardware before publication.

### 7.2. First working build: 1 December 2026

1. On a Debian 13 build VM install `live-build`. Implement `build.sh` around the normal `lb config` / `lb build` workflow. Configure amd64, trixie, hybrid ISO and `main non-free-firmware`; add the package list. Confirm the exact options in the installed version's man pages. Run the build through this single entry point.
2. Boot the generated ISO in a test VM with nested virtualization if available, then on a real compatible PC using a dedicated expendable USB. Confirm immutable lower root, volatile overlay, no swap and no unexpected internal disk mounts. Verify Ethernet and Wi-Fi using `nmcli`/`nmtui`.
3. Prepare a disposable external USB SSD containing a known-good, standalone writable VMDK and root-level `portable-appliance-launcher.xml`. Manually mount it, generate resolved XML, start the libvirt NAT network and run `virsh create`. Test console, networking, graceful shutdown and preservation of a guest-written marker. Use disposable test credentials.
4. Add the smallest boot-time discovery shell script, then udev/systemd hot-plug triggering. Test with the SSD present, absent at boot and attached later. Confirm external SSD detection independent of its removable flag and no internal disk access.
5. Add Ethernet-first preference, Wi-Fi fallback and reset on failure/hardware change. Keep persistence disabled initially; implement optional profile restoration only after the clean-boot flow works. Test the same USB on a second physical system.
6. Boot a test appliance with its expected disks and firmware. Verify that the guest can initiate outbound connections through NAT and that its state and identity survive an orderly restart. Record all manual actions and compatibility limitations in the README.
7. Harden trust policy, XML/disk handling, host access and verified boot before production auto-launch. Build and test signed release images. The prototype remains a development-only image until these gates pass.

Illustrative commands underlying the automated build script (not yet executed):

```sh
sudo apt-get install live-build
lb config --distribution trixie --architectures amd64 \
  --binary-images iso-hybrid --archive-areas "main non-free-firmware"
# Populate config/package-lists and config/includes.chroot.
sudo lb build
# Boot the resulting ISO on a test VM before writing to USB.
```

Standard runtime commands (use only with a validated test definition):

```sh
nmcli device status
nmtui
virsh -c qemu:///system net-list --all
virsh -c qemu:///system net-start default  # If not already active
virsh -c qemu:///system create --validate /run/appliance-launcher/domain.xml
virsh -c qemu:///system list
virsh -c qemu:///system console example-appliance   # Guest serial console required
virsh -c qemu:///system shutdown example-appliance
```

The scripts must handle the network already being active, guest name/UUID collisions, missing network definitions and failure exit codes. The command path is illustrative; the actual per-appliance runtime path should be used.

### 7.3. Provisioning a combined boot and appliance drive

An appliance distributor can provide a separate provisioning script that combines a verified launcher release and a verified appliance image on one drive. The operator selects an external USB flash drive or SSD. The script allocates the required boot area and uses the remainder for the appliance filesystem. The logical layout is boot plus data; the exact partition table may require an additional EFI partition or other boot metadata. Preserve the immutable host boot design and the existing root-level discovery contract. Do not introduce a special discovery mode or advertise this as a separate generic launcher feature.

- Preflight the destination with standard Debian tools; identify the actual device by stable identity and display size/model. Refuse the running system disk, mounted/in-use devices, or insufficient capacity. Default to a non-writing plan and require explicit confirmation before erasing the selected device. Recheck identity immediately before writes. Verify release integrity before destructive operations.
- Create the boot layout from the verified release, preserve alignment and boot metadata, and format the remaining space as the appliance filesystem (ext4 initially). The exact mechanism for extending or partitioning the hybrid image must be tested on UEFI and, where supported, legacy BIOS. Routine launcher upgrades must never re-run this destructive provisioning operation.
- Copy the appliance files and size the growable VMDK against usable appliance-filesystem capacity measured in bytes after formatting. For example, a distributor might allocate 80% of that space to virtual disks. Reserve space for image metadata, any other appliance files, firmware variables, host state, filesystem overhead and operational headroom. If there are multiple VMDKs, apply the budget to their aggregate maximum footprint. Reduce the target if needed to ensure the fully allocated images plus other required files fit; fail if the source guest cannot fit. Do not promise exactly 80% of the raw device or rely on thin provisioning overcommit.
- Use a standalone writable sparse VMDK so its physical file grows as the guest writes, up to its fixed virtual capacity. Set capacity during offline provisioning, not by resizing at every boot. Verify the chosen VMDK subformat and toolchain; do not assume in-place `qemu-img resize` is supported. If necessary, create a larger target image and copy the source into it using a tested offline process, or create a dedicated data VMDK. Extend the guest partition/filesystem using a provisioning or first-boot mechanism supported by the guest operating system; virtual disk capacity alone does not expand guest filesystems [8]. Preserve bootability and verify the resulting image and guest-visible space. Never modify a live VM disk.
- Generate unique per-appliance identity where appropriate for a fresh deployment, install the validated `portable-appliance-launcher.xml` at the root, then flush, unmount and verify boot and data layout. Test the provisioned drive against the same XML and image checks used at unattended startup.

Test the provisioning script on representative hardware. Verify that the drive boots, the appliance filesystem uses the remaining space, and the sparse VMDK can grow to its configured capacity within that filesystem. Check the initial allocation on the host and the usable space inside the guest. Verify that provisioning stops safely on insufficient space and that erasing a drive requires operator confirmation. Guest data must survive reboot and launcher updates.

## 8. Acceptance criteria and open decisions

| Test | Pass condition |
|---|---|
| Automated build | One documented `./build.sh` invocation from a prepared build environment produces a bootable artifact, checksum and manifest without writing to physical devices; failures are reported. |
| Boot portability | Same USB boots two different x86-64 KVM-capable machines without changing the image or retaining machine configuration. |
| No appliance | The ready message appears without keyboard input. Hot-plug discovery remains active. |
| Cold and hot discovery | USB flash and USB SSD detected at boot and after boot; duplicate events do not start duplicate VMs. Only the exact root-level marker is accepted; nested, renamed and symlink markers are ignored. |
| Internal storage | No internal storage, boot filesystems, EFI or live-root backing storage used for appliance discovery. Eligibility is evaluated per partition. |
| Wired preference | Usable Ethernet selected before Wi-Fi; unplug/failure permits Wi-Fi; returning Ethernet takes preference without restart. |
| Wi-Fi and reset | Configure via `nmtui`; changed NIC or bad credentials triggers clean runtime reset and recovery; no endless retry. |
| Host immutability | Host changes and logs disappear on reboot; boot filesystem unchanged; no persistent root overlay. |
| Guest portability | Same disk and guest identity boot on a second host; a guest-written marker survives shutdown and movement. |
| Safe lifecycle | Graceful stop precedes unmount, host shutdown and safe-removal message; surprise removal reports fault and never auto-restarts blindly. |
| Bad input | Invalid XML, out-of-tree paths, unsafe elements and unsupported disks are rejected independently for each candidate. |
| Production trust | Tampered boot root/config fails verification; guest definitions and disk paths remain confined during unattended startup; QEMU confinement and local auth tested. |
| Appliance integration | A test guest establishes an outbound connection through NAT. After an orderly restart, its data persists and its configured administrator unlock still protects that data. |

**Open decisions before production:** final project name; tested hardware and firmware list; fixed guest machine/CPU baseline and UEFI variable handling; portable trust enrollment and signing-key distribution; secure optional network-profile storage; exact filesystem/mount and power-loss recovery strategy; handling encrypted external media; production verified-boot implementation (including key enrollment and Secure Boot compatibility); release/update and rollback process; optional additional disk formats and external non-USB transport support.

**Definition of first milestone:** an automated `./build.sh` produces the image for a single bootable Debian USB running a known test VMDK directly from an external SSD, with a standard Debian console, Ethernet-first networking, working Wi-Fi fallback and successful cold/hot discovery. The image is read-only at its base and resets at reboot. It is not yet a hardened security appliance. Treat each acceptance test as unverified until executed and recorded.

## 9. Upstream implementation references

These are primary technical references consulted for the design. The specification above contains proposed project policy as well as documented tool behavior.

[1] Debian Live Manual — build configuration, packages, includes, hooks and live-boot overlay: https://live-team.pages.debian.net/live-manual/html/live-manual.en.html

[2] Debian trixie live-boot(7) — persistence options: https://manpages.debian.org/trixie/live-boot-doc/live-boot.7.en.html

[3] Libvirt virsh manual — `create`, `--validate`, transient domains and lifecycle: https://www.libvirt.org/manpages/virsh.html ; domain XML reference: https://libvirt.org/formatdomain.html

[4] QEMU disk images — VMDK and supported subformats: https://www.qemu.org/docs/master/system/images.html

[5] systemd udev — event rules and services via SYSTEMD_WANTS: https://www.freedesktop.org/software/systemd/man/latest/udev.html

[6] NetworkManager settings — activation, retries, route metrics and priorities: https://networkmanager.pages.freedesktop.org/NetworkManager/NetworkManager/nm-settings-nmcli.html

[7] Linux kernel dm-verity — verified block integrity and authenticated root hash: https://docs.kernel.org/admin-guide/device-mapper/verity.html

[8] QEMU disk image utility — offline creation, conversion, capacity, and guest filesystem expansion: https://www.qemu.org/docs/master/tools/qemu-img.html

# Portable Virtual Appliance Launcher
**Design and development specification**  
Architecture baseline of 1 December 2026, updated 3 December 2026. For installation and operation see the [launcher guide](../README.md). The [validation record](validation.md) identifies which builds and environments exercised each feature. Section 8 lists production acceptance criteria.

## 1. Purpose and design decisions

The UnoLock Federated Node uses a replaceable Debian boot USB so a host kernel or hypervisor fix can ship independently of the node application. The same host runs other compatible virtual appliances directly from external storage. The launcher can boot different appliances from the same host image. Each appliance carries its guest operating system, applications and persistent state on its own volume.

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

The current launcher runs one x86-64 guest under KVM on Debian 13, with its console on the local monitor, a host-controlled NAT network and writable standalone VMDKs on ext4 or NTFS USB storage. The boot image supports UEFI and legacy BIOS. Physical hardware qualification remains open.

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
| Appliance volume | Guest disks, definition, optional UEFI variables and temporary growth checkpoints | Portable appliance identity and state |
| Internal drives | Untouched | Not used for mounts, swap, hibernation or appliance discovery |

Use Debian Live's compressed read-only SquashFS lower layer and its RAM-backed writable overlay in the first release [1]. Do not enable live-boot's disk-backed `persistence` mechanism [2]. Ordinary runtime changes to `/etc`, `/var` and other paths may occur in RAM; none should survive reboot. Wi-Fi profiles and host settings are held in the RAM overlay. The launcher stores a temporary checkpoint on the appliance filesystem when needed to finish proportional growth after interruption. NetworkManager and libvirt must work using normal Debian paths rather than unnecessary custom replacements.

A read-only filesystem is not automatically tamper-proof. Production must cryptographically authenticate the bootloader, kernel, initramfs, root filesystem and applicable boot policy. Prefer a signed boot chain with dm-verity and an authenticated root hash [7]. Secure Boot by itself does not verify every byte in a custom live root. Legacy BIOS may be useful for compatibility, but it is not equivalent to verified UEFI boot. The exact signing and trust-enrollment approach remains open.

## 3. Portable appliance contract

On-disk convention (one discoverable VM definition per eligible filesystem):

```text
APPLIANCE-DATA/                        # Filesystem root
  portable-appliance-launcher.xml      # Native domain XML
  system.vmdk                          # Existing writable boot disk
  data.vmdk                            # Optional additional disk
  firmware-vars.fd                     # Persistent guest UEFI, if needed
```

`/portable-appliance-launcher.xml` is the fixed, case-sensitive discovery path and the sole VM definition on an eligible filesystem. The filename is reserved for this launcher; do not accept aliases, glob patterns, nested copies or symbolic links. The launcher validates each candidate before starting it. Physical attachment authorizes automatic launch in normal mode. Maintenance mode requires the operator to select the filesystem and XML digest. The launcher resolves relative disk paths under the mounted volume and preserves the source XML. Keep the guest UUID, MAC address, disk order, machine type, firmware mode and any UEFI variables together when changing hosts.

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

The guest UUID and MAC identify this appliance across moves. On startup, the launcher resolves the portable paths, adds host-selected devices and writes the generated XML to `/run/appliance-launcher/<filesystem-uuid>/domain.xml`. It runs `virt-xml-validate` and creates a transient domain with libvirt's `create --validate` operation [3]. The generated XML and domain registration last for the session.

The parser requires a single-file `monolithicSparse` VMDK with no backing chain for the initial writable disk format [4]. A distribution VMDK may be stream-optimized or otherwise unsuitable for direct writes; prepare a compatible runtime disk once during appliance provisioning, never silently convert on boot. Disk image access must be exclusive. Never share one writable VMDK between concurrently running hypervisors. OVF/OVA, VMware VMX and VirtualBox definitions can be generated separately if desired, but are not required by the launcher.

### Offline disk growth

A standalone writable sparse VMDK allocates storage as the guest writes. The optional `size` attribute on each disk supplies a fixed minimum in binary units or opts it into automatic growth. The launcher consumes this attribute before validating the runtime XML with libvirt. The launcher grows fixed disks first. It subtracts fixed and unsized virtual capacities from 90% of the filesystem total, then assigns the remaining sectors to the auto disks in proportion to their starting virtual capacities. A bounded recovery record preserves those starting sizes across an interrupted multi-disk update. Discovery checks the definition read-only. Before launch, the host grows undersized disks offline using a same-filesystem temporary VMDK, an explicitly typed QEMU conversion and a guest-content comparison [8]. It verifies the target capacity and replaces the original filename before binding it into the domain. The guest handles partition and filesystem expansion. [Per-disk XML and recovery instructions](../README.md#grow-a-vmdk-automatically)

## 4. Discovery, hot-plug and VM lifecycle

**Boot sequence**

1. Boot immutable Debian, establish volatile runtime directories and start udev, NetworkManager and libvirt, generate a fresh locked root password in RAM, and display launcher status. The host checks KVM access and available CPU and RAM when starting a selected guest.
2. Give wired networking up to 12 seconds to establish a default route. If the host has a Wi-Fi adapter and still lacks an IPv4 or IPv6 default route, show wireless setup on the local console. Wait for a routed connection or the operator's explicit offline choice before starting discovery. A host with no detected wireless adapter continues offline. Apply this sequence once per normal boot, including when an appliance drive is attached during setup.
3. Enumerate USB partitions in sysfs and read filesystem properties with `udevadm`. Follow partition ancestry to identify USB-attached physical devices, including USB SSDs reporting `RM=0`. Determine eligibility per partition. Exclude boot and EFI filesystems, live-root backing storage, swap and all internal storage; do not exclude eligible partitions solely by parent-device identity.
4. Mount eligible candidate partitions read-only at the private mount point `/run/appliance-launcher/<filesystem-uuid>/volume`. Use `nodev,nosuid,noexec` with `ro,noload` for ext4 and `ro,norecover` for NTFS-3G. Look for the single reserved pathname at the filesystem root. Discovery never repairs a candidate. At launch, a selected NTFS 3.x volume with only its dirty flag set undergoes a read-only allocation and boot-sector check. After a normal NTFS writable open with journal recovery disabled, the launcher may restore an all-zero backup boot sector from a verified primary copy, then clear and recheck the dirty flag. Hibernation, an unclean journal, conflicting boot copies or a failed check stops the launch. [Operator recovery instructions](../README.md#prepare-the-appliance-drive)
5. Check for the exact case-sensitive root entry `portable-appliance-launcher.xml`. Require a regular file, not a symlink; ignore all other filenames and nested copies. Unmount nonmatching candidate filesystems. Inspect the definition and report candidates to the console/journal. No disk is executed merely because it contains a VMDK. Normal boot and USB attachment automatically start the first eligible appliance that fits the host. Stop scanning for launches while its session is active. Physical attachment authorizes launch. Each guest needs distinct filesystem and domain identifiers, name and MAC address.
6. Serialize discovery and lifecycle changes and record each guest's mounts and session independently. Revalidate device identity and paths. Only then mount the selected volume read-write and provide the confined QEMU service the necessary access. Ensure selected files and references have not changed between validation and use; production requires robust handling of media/path races.
7. Start the host-defined NAT network, validate the generated domain XML, apply any requested disk growth, bind the selected files and create the transient domain. Operators use `appliance status` and `appliance stop` for lifecycle management and `virsh console` for the guest serial console.
8. Monitor guest and storage lifecycle. On orderly stop, request guest shutdown, wait until it is inactive, release locks, flush/unmount selected storage and indicate safe removal. Host shutdown must stop the guest before unmounting. Unexpected unplug is a fault; report it, stop unsafe I/O and require explicit recovery. Do not silently restart a damaged disk or treat an unplug as graceful shutdown.

**Hot-plug and shutdown.** A udev partition add/change event asks systemd to reload the lifecycle service [5]. Discovery and launch use a shared file lock. The launcher records the attachment's kernel disk sequence number so releasing a guest does not immediately restart it. The maintenance timer reconciles stopped or disconnected sessions and retries a pending rescan. An operator can also run `appliance scan` for read-only discovery.

An orderly guest shutdown ends with **Safe to remove** after the volume is unmounted. If the USB disappears during a session, the launcher records a fault and stops the affected domain. The operator inspects the disk offline before acknowledging that fault. A shutdown timeout leaves the volume mounted.

Normal boot displays status until an appliance starts. A fullscreen local viewer then displays the guest VGA output and forwards keyboard input. It connects through a host-owned Unix socket. When the guest stops, the monitor returns to launcher status. The explicit `appliance.maintenance` boot option enables a local password-protected Debian console for diagnostics, networking and manual launch. Maintenance requires someone at the boot menu and disables automatic guest launch for that boot.

## 5. Networking and recovery

Debian owns physical interfaces. The guest sees virtual Ethernet (VirtIO where supported), independent of whether the host uses wired Ethernet or Wi-Fi. Use NetworkManager with its normal Debian tools. Default guest networking is a host-controlled libvirt NAT network; no inbound forwarding, bridging or host management listeners by default. Choose a NAT subnet that does not overlap the physical network. The guest can initiate outbound connections through NAT. Wired bridging, static profiles, VLANs and explicit forwarding may be added later under host policy.

**Boot network policy**

1. Discover current managed physical interfaces. Start with a clean RAM configuration, independent of the previous machine. Identify adapters dynamically, not as `eth0` or `wlan0`.
2. Try wired Ethernet with carrier and DHCP (IPv4 and IPv6 as appropriate). Use a bounded timeout and validate address/default route as appropriate to the network. A local-only network may be useful; do not make an external internet probe a universal prerequisite.
3. If the host detects Wi-Fi and has no default route after the wait, offer `nmtui-connect` on the local console. The operator can connect and leave the picker, retry, or explicitly choose offline startup. Maintenance mode skips this boot prompt.
4. For a bad password or changed hardware, `appliance-net reset` deletes the running Wi-Fi profiles and cycles NetworkManager networking. The operator can then select the network again with `appliance-net wifi`.
5. Ethernet has route metric 100 and Wi-Fi 600. Both profiles can stay connected. NetworkManager uses route metrics to prefer Ethernet [6].

A link being up is not sufficient evidence of connectivity. Distinguish carrier, IP configuration, routing, DNS and optional internet reachability. If a wired network has DHCP but lacks the required connectivity, give the operator a Wi-Fi fallback/reset path. Avoid sending identifying connectivity probes by default; external reachability checks, if needed, must be explicit and bounded. The launcher should not continuously toggle between networks.

**Network settings.** The current image starts each boot with fresh host network settings. Persisting credentials on an appliance drive is a future design option and would require protected storage and explicit consent.

For local diagnostics use `appliance-net status`, `nmcli connection show --active` and `journalctl -b -u NetworkManager`. [Operator networking instructions](../README.md#networking)

## 6. Security model and limits

| Boundary | Required control |
|---|---|
| Host image | Read-only lower filesystem, volatile overlay, no disk persistence, signed/verifiable production releases |
| Host runtime | Minimal packages/services; no SSH or remote libvirt by default; authenticated local administration, no unattended root shell |
| Host vs. guest | KVM/QEMU confinement, AppArmor or equivalent mandatory access controls, non-root QEMU, no privileged passthrough by default |
| External storage | Read-only discovery, physical attachment authorizes launch, restricted mount scope and exclusive disk use |
| Guest definition | Strict allowlisted native XML subset, schema validation, bounded resources and host-controlled network/firmware |
| Guest data | Appliance-specific encryption/integrity; no assumption that a writable VMDK remains signed |

Treat every newly attached drive, disk image and XML document as untrusted. A valid libvirt XML document can still request sensitive host resources. Reject host-device passthrough, arbitrary host filesystem sharing, block devices, arbitrary firmware or emulator paths, custom QEMU command-line arguments, external URLs, unapproved namespaces/hooks and unrestricted resource allocation. Parse XML without DTDs or external entities. Resolve paths under the selected filesystem root; reject traversal, symlinks and unexpected file types. Allow only reviewed elements/attributes and values. Reconstruct a sanitized native definition where useful, rather than accepting unknown input. The Python validator uses defusedxml to parse the portable definition and builds the domain XML passed to libvirt.

Disk descriptors may reference backing files or external extents even if the XML disk path looks safe. The MVP must use known-good standalone images. Production must reject unapproved chains/extents and inspect potentially hostile disk images using explicitly selected formats and restricted privileges/filesystem access; do not probe untrusted images as root with unrestricted host access. The default launcher runs eligible appliances supplied by someone with physical access to its USB ports. The XML and disk checks enforce host restrictions. Appliance publisher verification, if required by a deployment, needs a separate trusted key.

No persistent host swap, hibernation or core dumps. Logs are volatile by default; export deliberately if needed for support. Maintain security updates by replacing the boot image with a verified release rather than modifying the installed host. Preserve appliance volumes; full-device image writes are destructive provisioning operations, not routine updates. A volatile overlay is writable during a session: it limits persistence, but does not prevent runtime compromise. A compromised host could observe guest memory or alter guest data while it runs. Verified reboot cannot undo persistent malicious changes to appliance storage or firmware. This design assumes trusted physical hardware/firmware, a trustworthy boot chain and appropriately protected appliance data. Physical theft, malicious firmware, DMA attacks and hostile hypervisors are outside what a read-only image alone can solve.

Each appliance manages its own authentication, encryption and software updates. If an appliance requires an administrator to unlock protected data, that requirement must still hold after the launcher boots the guest. Preserve the guest's state and identity independently of the launcher's image. Use disposable test data until the production security acceptance criteria are met.

## 7. Implementation and build

| Component | Implementation |
| --- | --- |
| Boot image | [build.sh](../build.sh) configures Debian live-build for amd64. The initramfs looks for the ISO9660 volume labelled `PAL_LIVE` on USB or optical media. |
| Discovery and lifecycle | [launcher.py](../config/includes.chroot/usr/local/lib/appliance_launcher/launcher.py) implements `appliance scan`, `start`, `status`, `stop` and fault recovery. udev and systemd handle startup, media events and shutdown. |
| Guest definition and growth | [definition.py](../config/includes.chroot/usr/local/lib/appliance_launcher/definition.py) validates the XML, disk descriptors and capacity plan. [growth.py](../config/includes.chroot/usr/local/lib/appliance_launcher/growth.py) runs QEMU image operations under Bubblewrap before attaching the disks. |
| Network and display | [appliance-net](../config/includes.chroot/usr/local/sbin/appliance-net) configures the physical uplink. Libvirt provides the guest NAT network. A fullscreen viewer connects to the guest over a local SPICE socket. |
| Packages | The [host package list](../config/package-lists/host.list.chroot) selects the kernel, firmware and runtime tools. Each ISO build records its resolved package versions in `packages.txt`. |

### Automated image build

The build runs in a new workspace on Debian 13 amd64 and checks the BIOS and UEFI boot entries and compressed root filesystem. The artifact directory contains the hybrid ISO, SHA-256 manifest, source revision and package list. The build records local source modifications in `build.txt`; package inputs can change between builds. A maintainer can sign a tested artifact immediately or on a separate signing machine. [Build instructions](../README.md#build-from-source) · [Signing and release verification](releases.md)

The integration tests boot the built image with disposable USB storage. Use the launcher's maintenance commands to test guest creation, shutdown and safe removal through the same validation and mount handling used in normal operation. [Runtime commands](../README.md#maintenance-console) · [Test commands](../README.md#test-the-launcher)

### Distributor option for a combined boot and appliance drive

The launcher ships a two-drive workflow. A distributor may separately implement provisioning that combines a verified launcher release and a verified appliance image on one drive. The operator selects an external USB flash drive or SSD. The script allocates the required boot area and uses the remainder for the appliance filesystem. The logical layout is boot plus data; the exact partition table may require an additional EFI partition or other boot metadata. Preserve the immutable host boot design and the existing root-level discovery contract. Do not introduce a special discovery mode or advertise this as a separate generic launcher feature.

- Preflight the destination with standard Debian tools; identify the actual device by stable identity and display size/model. Refuse the running system disk, mounted/in-use devices, or insufficient capacity. Default to a non-writing plan and require explicit confirmation before erasing the selected device. Recheck identity immediately before writes. Verify release integrity before destructive operations.
- Create the boot layout from the verified release, preserve alignment and boot metadata, and format the remaining space as the appliance filesystem (ext4 initially). The exact mechanism for extending or partitioning the hybrid image must be tested on UEFI and, where supported, legacy BIOS. Routine launcher upgrades must never re-run this destructive provisioning operation.
- Size the appliance filesystem after creating the boot partitions. Its measured capacity is the input to the launcher's 90% automatic growth budget. Allow for actual host filesystem use, other files and temporary copy space.
- Generate unique per-appliance identity where appropriate for a fresh deployment, install the validated `portable-appliance-launcher.xml` at the root, then flush, unmount and verify boot and data layout. Test the provisioned drive against the same XML and image checks used at unattended startup.

Test the provisioning script on representative hardware. Verify that the drive boots, the appliance filesystem uses the remaining space, and the sparse VMDK can grow to its configured capacity within that filesystem. Check the initial allocation on the host and the usable space inside the guest. Verify that provisioning stops safely on insufficient space and that erasing a drive requires operator confirmation. Guest data must survive reboot and launcher updates.

## 8. Acceptance criteria and open decisions

| Test | Pass condition |
|---|---|
| Automated build | One documented `./build.sh` invocation from a prepared build environment produces a bootable artifact, checksum and manifest without writing to physical devices; failures are reported. |
| Boot portability | Same USB boots two different x86-64 KVM-capable machines without changing the image or retaining machine configuration. |
| No appliance | After the network step, the local screen shows the search and asks the operator to connect the appliance drive. |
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

**Open decisions before production:** final project name; tested hardware and firmware list; broader guest CPU/firmware compatibility testing; portable trust enrollment and signing-key distribution; secure optional network-profile storage; exact filesystem/mount and power-loss recovery strategy; handling encrypted external media; production verified-boot implementation (including key enrollment and Secure Boot compatibility); release/update and rollback process; optional additional disk formats and external non-USB transport support.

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

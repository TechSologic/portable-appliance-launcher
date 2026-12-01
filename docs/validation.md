# Development image validation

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

The README includes the commands for the hardware-accelerated VM tests. The live image and package manifest identify the exact build under test. Physical PC boot coverage, physical wireless adapter coverage and production verification of the complete boot chain remain open. The operator approves each appliance launch at the local console.

# Development image validation

These trials used disposable virtual machines and disk images on 1 December 2026. The same Debian 13 generic cloud image supplied the guest for the BIOS and UEFI trials. The test appliance builder converted its system disk to a standalone writable VMDK and added a second VMDK with the initial guest configuration.

| Check | Observation |
|---|---|
| Boot and console | The hybrid ISO booted from virtual USB under BIOS and UEFI. UEFI reached the local VGA password prompt with the default boot entry. The launcher ran with an OverlayFS root, ISO9660 boot medium, AppArmor active and no swap. |
| Storage discovery | Both cold attachment and hot-plug passed for emulated removable flash and fixed USB SSDs. A second USB volume with alternate, nested and symlinked definitions was ignored. An internal control disk with a valid appliance remained byte-for-byte identical after shutdown. |
| Guest disk format | Nine parser and lifecycle tests passed, including both firmware layouts, libvirt schema validation, and reopening a VMDK after QEMU wrote a short content ID. |
| Network selection | Two simulated Wi-Fi radios established WPA2. Cable removal moved the preferred route to Wi-Fi, where DNS and ICMP succeeded. Restoring the cable returned the route to Ethernet. The reset command cleared the Wi-Fi profile. |
| Guest firmware | A KVM guest using OVMF booted twice with its writable variable store. Both boots returned the same guest UUID and disk marker through an authenticated serial login. |
| Removal fault | Disconnecting the emulated USB while the domain was paused caused the launcher to record a fault, stop the domain and release its mounts. Acknowledgement was required before another start. |
| Release signature | A disposable signing key verified the original checksum manifest. Changing the manifest caused verification to fail. |

The README includes the commands for the hardware-accelerated VM tests. The live image and package manifest identify the exact build under test. Physical PC boot coverage, physical wireless adapter coverage and production verification of the complete boot chain remain open. The operator approves each appliance launch at the local console.

# Portable Virtual Appliance Launcher

Portable Virtual Appliance Launcher is a project to run an existing virtual appliance directly from USB storage. The planned launcher boots Debian Live on a compatible x86-64 computer and uses KVM/QEMU and libvirt to run the guest. After an orderly shutdown, the same boot USB and appliance storage can move to another compatible computer with the guest's state intact.

The project is in the design stage. The first milestone is to boot one writable VMDK from an external SSD. The [design specification](docs/design.md) describes the appliance format, hardware assumptions and acceptance tests.

## License

This project is licensed under the [GNU Affero General Public License v3.0 only](LICENSE) (`AGPL-3.0-only`).

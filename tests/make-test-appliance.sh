#!/bin/bash
# Create normal files for a disposable two-disk appliance from a trusted Debian cloud image.
set -euo pipefail
if [[ $# != 2 || ! -f $1 || ! -f $2 ]]; then
    echo "Usage: $0 VERIFIED_DEBIAN_GENERICCLOUD.qcow2 TEST_PASSWORD_FILE" >&2
    exit 2
fi
source_image=$(realpath -- "$1")
password_file=$(realpath -- "$2")
example=$(cd -- "$(dirname -- "$0")/../examples" && pwd)/portable-appliance-launcher.xml
for tool in genisoimage openssl python3 qemu-img; do
    command -v "$tool" >/dev/null || { echo "Missing $tool" >&2; exit 1; }
done
umask 077
work=$(mktemp -d)
out=$(mktemp -d "$PWD/portable-test-appliance.XXXXXXXX")
trap 'result=$?; rm -rf -- "$work"; if ((result != 0)); then rm -rf -- "$out"; fi' EXIT
if ! awk 'NR > 1 || !length($0) { invalid=1 } END { exit (NR != 1 || invalid) }' "$password_file"; then
    echo "The password file must contain one nonempty line." >&2
    exit 2
fi
password_hash=$(openssl passwd -6 -stdin < "$password_file")
instance=$(python3 -c 'import uuid; print(uuid.uuid4())')
printf 'instance-id: %s\nlocal-hostname: test-appliance\n' "$instance" > "$work/meta-data"
cat > "$work/user-data" <<EOF
#cloud-config
users:
  - name: operator
    primary_group: users
    shell: /bin/bash
    lock_passwd: false
    passwd: '$password_hash'
    sudo: ALL=(ALL) NOPASSWD:ALL
ssh_pwauth: false
EOF
cat >> "$work/user-data" <<'EOF'
write_files:
  - path: /usr/local/sbin/test-appliance-marker
    permissions: '0755'
    content: |
      #!/bin/sh
      set -eu
      file=/var/lib/portable-test-marker
      if [ ! -s "$file" ]; then
          cat /proc/sys/kernel/random/uuid > "$file"
      fi
      printf 'Guest disk marker: '
      cat "$file"
      ip -4 route show default
  - path: /etc/systemd/system/test-appliance-marker.service
    content: |
      [Unit]
      Description=Read the persistent test appliance marker
      After=network-online.target
      Wants=network-online.target
      [Service]
      Type=oneshot
      ExecStart=/usr/local/sbin/test-appliance-marker
      StandardOutput=journal+console
      [Install]
      WantedBy=multi-user.target
runcmd:
  - [systemctl, daemon-reload]
  - [systemctl, enable, --now, test-appliance-marker.service]
EOF
genisoimage -quiet -output "$work/seed.iso" -volid cidata -joliet -rock "$work/user-data" "$work/meta-data"
qemu-img convert -f qcow2 -O vmdk -o subformat=monolithicSparse "$source_image" "$out/system.vmdk"
qemu-img convert -f raw -O vmdk -o subformat=monolithicSparse "$work/seed.iso" "$out/seed.vmdk"
python3 - "$example" "$out" "$instance" <<'PY'
from copy import deepcopy
from pathlib import Path
import secrets
import sys
from xml.etree import ElementTree as ET

source, destination, identity = sys.argv[1:]
domain = ET.parse(source)
domain.find("uuid").text = identity
domain.find("memory").text = "1024"
domain.find("vcpu").text = "1"
domain.find("devices/interface/mac").set("address", "52:54:00:" + secrets.token_bytes(3).hex(":"))
devices = domain.find("devices")
seed = deepcopy(devices.find("disk"))
seed.find("source").set("file", "seed.vmdk")
seed.find("target").set("dev", "vdb")
devices.insert(1, seed)
ET.indent(domain)
domain.write(Path(destination) / Path(source).name, encoding="utf-8", xml_declaration=True)
PY
echo "Test appliance: $out"

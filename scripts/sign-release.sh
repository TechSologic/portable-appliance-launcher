#!/bin/bash
set -euo pipefail

if [[ $# != 2 ]]; then
    echo "Usage: $0 BUILD_DIRECTORY NEW_SIGNED_DIRECTORY" >&2
    exit 2
fi
script_dir=$(cd -- "$(dirname -- "$0")" && pwd -P)
source_dir=$(realpath -e -- "$1")
destination=$(realpath -m -- "$2")
if [[ -e $destination || -L $2 ]]; then
    echo "Output directory already exists: $2" >&2
    exit 1
fi
stage=$(mktemp -d -- "$(dirname -- "$destination")/.pending-signature.XXXXXXXX")
trap 'rm -rf -- "$stage"' EXIT
iso=portable-appliance-launcher-amd64.hybrid.iso
cd "$stage"
for asset in "$iso" packages.txt build.txt SHA256SUMS; do
    cp --reflink=auto -- "$source_dir/$asset" .
done
# Sign the same bytes we checked, including every expected manifest entry.
sha256sum "$iso" packages.txt build.txt | cmp - SHA256SUMS

if [[ -n ${SIGNING_KEY:-} ]]; then
    gpg --batch --armor --export-options export-minimal --export "$SIGNING_KEY" >release-key.asc
else
    cp -- "$script_dir/../keys/release-key.asc" release-key.asc
fi
fingerprint=$(gpg --batch --with-colons --show-keys release-key.asc |
    awk -F: '$1 == "pub" { primary = 1; count++ } primary && $1 == "fpr" { print $10; primary = 0 } END { if (count != 1) exit 1 }')
gpg --batch --output verify.gpg --dearmor release-key.asc
for asset in "$iso" SHA256SUMS; do
    gpg --batch --armor --detach-sign --local-user "${SIGNING_KEY:-$fingerprint}" "$asset"
    gpgv --keyring "$stage/verify.gpg" "$asset.asc" "$asset"
done
rm -- verify.gpg
chmod 755 "$stage"
chmod 644 -- "$iso" "$iso.asc" SHA256SUMS SHA256SUMS.asc packages.txt build.txt release-key.asc
mv -T -- "$stage" "$destination"
trap - EXIT
echo "Signed release: $destination"

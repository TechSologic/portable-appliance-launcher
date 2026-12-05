# Signing and publishing a prebuilt ISO

Use the artifact directory printed by `./build.sh`. Its `build.txt` records the source commit, and `SHA256SUMS` covers the ISO, package list and build information. A build marked `(working tree modified)` can include behavior absent from the recorded commit. For a tagged release, build and test the committed source that users will receive. Identify development images with their ISO hashes. [Build instructions](../README.md#build-from-source) · [Tested disk-sizing builds](validation.md#disk-sizing-compatibility)

On the signing machine, use GnuPG, GNU coreutils and the signing subkey for the project's public key. From the repository root, set `build_dir` to the tested artifact directory and choose a new output directory. Replace the capitalized placeholders with your paths.

```sh
build_dir=dist/BUILD_DIRECTORY
signed_dir=dist/SIGNED_DIRECTORY
./scripts/sign-release.sh "$build_dir" "$signed_dir"
```

The script checks the hashes of all three files, signs the ISO and checksum manifest, verifies both signatures, and puts the complete set in the new directory. The default signer is the project key. Use `SIGNING_KEY` to select a different key for a personal build.

Verify the release from the repository root. Check the fingerprint of the trusted project key using the [download verification instructions](../README.md#download-and-verify-the-signed-iso). The commands below compare the packaged key, create a temporary verification keyring and check the ISO, signed manifest and all three recorded files.

```sh
(
  set -e
  cmp keys/release-key.asc "$signed_dir/release-key.asc"
  check_dir=$(mktemp -d)
  trap 'rm -f -- "$check_dir/launcher-release.gpg"; rmdir -- "$check_dir"' EXIT
  gpg --dearmor --output "$check_dir/launcher-release.gpg" keys/release-key.asc
  cd "$signed_dir"
  iso=portable-appliance-launcher-amd64.hybrid.iso
  gpgv --keyring "$check_dir/launcher-release.gpg" "$iso.asc" "$iso"
  gpgv --keyring "$check_dir/launcher-release.gpg" SHA256SUMS.asc SHA256SUMS
  sha256sum -c SHA256SUMS
)
```

Tag the source commit recorded in `build.txt` and push the tag to the public repository. On GitHub, create a draft release for that tag. Attach the ISO, its `.iso.asc` signature, `release-key.asc`, `SHA256SUMS`, `SHA256SUMS.asc`, `build.txt` and `packages.txt`. Mark development images as pre-releases. Publish once all seven assets have uploaded and verify the downloaded ISO with the project key. [GitHub release instructions](https://docs.github.com/en/repositories/releasing-projects-on-github/managing-releases-in-a-repository)

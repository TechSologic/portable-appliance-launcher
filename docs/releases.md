# Signing and publishing a prebuilt ISO

Use the artifact directory from a tested build. Its `build.txt` records the source commit and its `SHA256SUMS` records the ISO, package manifest and build manifest. The release signer needs GnuPG, GNU coreutils and access to the signing subkey for the project's [public key](../keys/release-key.asc).

From the repository root, set `build_dir` to the tested artifact directory and choose a new output directory. For example, the first development build used these paths.

```sh
build_dir=dist/4a4ec7f
signed_dir=dist/4a4ec7f-signed
./scripts/sign-release.sh "$build_dir" "$signed_dir"
```

The script checks the hashes of all three files, signs the ISO and checksum manifest, verifies both signatures, and puts the complete set in the new directory. The default signer is the project key. Use `SIGNING_KEY` to select a different key for a personal build.

For a public release, compare the exported public key with the project's copy, then follow the [download verification steps](../README.md#download-and-verify-the-signed-iso). Verify the signed manifest with the same keyring from inside the signed directory.

```sh
cmp keys/release-key.asc "$signed_dir/release-key.asc"
(cd "$signed_dir" && gpgv --keyring ./launcher-release.gpg SHA256SUMS.asc SHA256SUMS && sha256sum -c SHA256SUMS)
```

Tag the source commit recorded in `build.txt` and push the tag to the public repository. On GitHub, create a draft release for that tag. Attach the ISO, its `.iso.asc` signature, `release-key.asc`, `SHA256SUMS`, `SHA256SUMS.asc`, `build.txt` and `packages.txt`. Mark development images as pre-releases. Publish once all seven assets have uploaded and verify the downloaded ISO with the project key. [GitHub release instructions](https://docs.github.com/en/repositories/releasing-projects-on-github/managing-releases-in-a-repository)

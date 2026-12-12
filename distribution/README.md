# Distribution

How someone else installs the engine, and what builds the packages.

The engine is two programs — `amd-engine-server` and `amd-engine` (plus `bench-endpoint`, the
benchmark runner) — and they need nothing but glibc, `libgcc_s` and `libm`: the Vulkan loader is
`dlopen`ed at run time (`ash`), so no library is bundled and every package below is a few binaries
and a manifest. What a package must have is a **Vulkan ICD and loader** (Mesa's RADV for the card this
runs on) and the **model files**, which are 32 GB and never part of a package.

## What is built where

| format | built by | where it lands |
| --- | --- | --- |
| `tar.xz` + `SHA256SUMS` | CI, on every `v*` tag (`../.github/workflows/ci.yml`, job `release`) | the GitHub release |
| Arch `.pkg.tar.zst` | CI, on a tag and on demand (`distribution/arch/build.sh`) | uploaded to the release |
| Debian / Ubuntu `.deb` | CI, on a tag and on demand (`distribution/debian/build.sh`) | uploaded to the release |
| Fedora / RHEL `.rpm` | CI, on a tag and on demand (`distribution/fedora/build.sh`) | uploaded to the release |
| Alpine `.apk` | CI, on a tag and on demand (`distribution/alpine/build.sh`) | uploaded to the release |
| AppImage | CI, on a tag and on demand (`distribution/appimage/build.sh`) | uploaded to the release |
| AUR package (`amd-engine-bin`) | **you**: `pacman -U` the tarball above, or push `distribution/arch/PKGBUILD` to the AUR | AUR |
| Nix flake | **you**: `nix run`/`nix profile install` builds it from source, or takes the release tarball | `flake.nix` |

Every `build.sh` takes a version and an output directory, runs in the container of that distribution
(nothing is installed on the machine building it), and verifies what it produced. CI runs them for the
tag; `distribution/build-all.sh` runs them all locally for the version you name, so a package can be
checked before it is published.

## Why not Snap

`snapcraft` needs a LXD or Multipass instance inside the runner, community support is a flag that has
broken across runner images, and the store login is a secret that has to be rotated by hand. The
formats above cover Ubuntu (`.deb`) and Fedora (`.rpm`) natively, which is what Snap would have added.
Say the word and it goes in anyway, behind a manual trigger.

Flatpak is the one left out for a different reason: it works, but every build pulls the freedesktop
runtime (about 1 GiB) and the manifest has to carry the Vulkan ICD as an extension rather than bundle
it. It is a later step, not a missing one — see `distribution/flatpak/` when it lands.

## Versions

The package version is the release version, `workspace.package.version` in `Cargo.toml`, and the
tarball's name carries it (`amd-engine-vX.Y.Z-x86_64-linux.tar.xz`). A package is cut from a **tag**,
never from a branch: `distribution/build-all.sh` refuses a version whose release does not exist, so a
package cannot be built from code nobody can download.

## Adding a distribution

`build.sh VERSION OUTDIR` in its own directory, printing the artifact's path last, and a row in the
table above. The CI job (`distribution.yml`) calls the scripts; it does not know what they do.
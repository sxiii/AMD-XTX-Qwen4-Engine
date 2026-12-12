# Distribution

How someone else installs the engine, and what builds the packages.

The engine is two programs — `amd-engine-server` and `amd-engine` (plus `bench-endpoint`, the
benchmark runner) — and they need nothing but glibc, `libgcc_s` and `libm`: the Vulkan loader is
`dlopen`ed at run time (`ash`), so no library is bundled and every package below is a few binaries
and a manifest. What a package must have is a **Vulkan ICD and loader** (Mesa's RADV for the card this
runs on) and the **model files**, which are 32 GB and never part of a package.

### What the binaries actually need (measured, not assumed)

`objdump -T` over the `v0.2.0` binaries:

| program | newest glibc symbol it references | from |
| --- | --- | --- |
| `amd-engine`, `amd-engine-server` | **2.34** | Debian 12, Ubuntu 22.04 |
| `bench-endpoint` | **2.39** | `pidfd_spawnp` / `pidfd_getpid`, which glibc 2.39 added |

**A package manager cannot see a `dlopen`ed dependency.** rpm derived the glibc requirements from the
ELFs on its own (it found `libc.so.6(GLIBC_2.34)` and everything below it) and found nothing for Vulkan,
because nothing links `libvulkan.so.1`. Every package below therefore names the loader by hand —
`libvulkan1` on Debian, `vulkan-loader` on Fedora — and a package that forgot it installs cleanly and
fails at run time with "no Vulkan device". The same holds for the ICD: `mesa-vulkan-drivers` is a
recommend, not a requirement, so a card without it is a runtime problem, not an install one.

So the OS packages ship the server and the CLI and depend on `libc6 (>= 2.34)`; `bench-endpoint` is in
the release tarball and the build-from-source instructions, and **not** in a package, because one
benchmark tool would otherwise raise the floor for everyone who only wants the engine. The Arch
package is the exception and does install it: Arch is a rolling release, where the floor is not a
question, and it is the distribution the repository's own benchmarks run on.

## What is built where

| format | built by | where it lands |
| --- | --- | --- |
| `tar.xz` + `SHA256SUMS` | CI, on every `v*` tag (`../.github/workflows/ci.yml`, job `release`) | the GitHub release |
| `tar.xz` (musl, static) + `SHA256SUMS` | CI, same job, same tag | the GitHub release |
| Arch `.pkg.tar.zst` | CI, on a tag and on demand (`distribution/arch/build.sh`) | uploaded to the release |
| Debian / Ubuntu `.deb` | CI, on a tag and on demand (`distribution/debian/build.sh`) | uploaded to the release |
| Fedora / RHEL `.rpm` | CI, on a tag and on demand (`distribution/fedora/build.sh`) | uploaded to the release |
| Alpine `.apk` | CI, on a tag and on demand (`distribution/alpine/build.sh`) | uploaded to the release |
| AppImage | CI, on a tag and on demand (`distribution/appimage/build.sh`) | uploaded to the release |
| Docker image | CI, on a tag and on demand (`distribution/docker/build.sh`) | `ghcr.io/sxiii/mad-engine`, and optionally a saved tarball |
| AUR package (`amd-engine-bin`) | **you**: `pacman -U` the tarball above, or push `distribution/arch/PKGBUILD` to the AUR | AUR |
| Nix flake | **whoever runs it**: `nix run`/`nix profile install github:sxiii/MAD-Engine` builds from source | `../flake.nix` |

Every `build.sh` takes a version and an output directory, runs in the container of that distribution
(nothing is installed on the machine building it), and verifies what it produced. CI runs them for the
tag; `distribution/build-all.sh` runs them all locally for the version you name, so a package can be
checked before it is published.

### The AppImage's two entry points

One AppImage, two programs: the runtime exports `ARGV0` (the name the file was invoked as), so a copy
named `amd-engine-server.AppImage` runs the server and the canonical `amd-engine-x86_64.AppImage`
runs the CLI. It bundles no libraries — glibc, `libgcc_s` and `libm` come from the host, and the
Vulkan loader is `dlopen`ed at run time regardless. At run time it needs FUSE 2 or the
`--appimage-extract-and-run` flag, which is also how the build script verifies it (containers have
no FUSE).

### Why the Alpine package is not compiled in an Alpine container

The workspace has no C dependencies — the only native-ish one is the `libc` crate, which is bindings,
not code — so the `x86_64-unknown-linux-musl` target cross-compiles on the Ubuntu runner, and CI
publishes a second archive (`amd-engine-vX.Y.Z-x86_64-musl.tar.xz`) whose binaries are static-pie:
they link no libc at all, so on Alpine there is no runtime to match and no glibc floor to state. The
Alpine container's job is only `abuild`: turning those binaries into a signed `.apk` with the right
metadata. Compiling inside `alpine:latest` would mean a Rust toolchain in the image and a full
workspace build per package run, to produce the same ELF.

### Why the packages have different sizes

They are not the same binaries. The repository keeps symbols in its release binaries (a GPU hang is
debugged from a coredump), and the Arch, Debian, Alpine and AppImage packages install them as they
are: 13–24 MB. The Fedora package is 3 MB because **rpmbuild strips the binaries by itself** —
`find-debuginfo` removes `.debug_info` during `%install` (measured: the 62 MB server installs as
9.5 MB with its symbol table kept), and with prebuilt binaries it does not emit a `-debuginfo`
subpackage to put them back. That is Fedora's normal; the other distros' packaging tools simply do
not do it unless asked. If a coredump from a Fedora machine ever needs the symbols, they are in the
release tarball, which is where the repository's own debug workflow takes them from.

## Source builds for the rest

Gentoo, Solus and Void package from source the way the Arch package does, and nothing about the
build is distribution-specific — one recipe covers all of them, and anything else with a Rust
toolchain:

1. a Rust toolchain (`rust-toolchain.toml` says which: 1.99.1) and cargo;
2. a glslang that knows `GL_EXT_integer_dot_product` on PATH as `glslangValidator` — `build.rs`
   compiles every `kernels/*.comp` at build time, and 15.1 (what current distro packages carry) is
   known not to. CI uses 16.6.0 from Khronos' releases;
3. `cargo build --release --locked -p server -p cli -p benchrun` — the binaries need nothing else
   at build time (no C dependencies anywhere in the workspace);
4. `./check.sh` to gate it: lints, fmt, clippy, the tests that need neither card nor model.

At run time the binaries need glibc ≥ 2.34, a Vulkan loader and an ICD (Mesa RADV), exactly as the
packages above state.

What is *not* here and why: **Homebrew** would build for macOS, where the Vulkan stack the kernels
need does not exist (Homebrew-on-Linux is a niche for a product that wants a discrete RDNA3 card);
**FreeBSD** has a Rust target but Vulkan/RADV support there is weak and its CI would need a VM, not
a container; **Windows** would compile the same Rust but the whole runtime stack is Linux. Say the
word and any of them gets revisited.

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
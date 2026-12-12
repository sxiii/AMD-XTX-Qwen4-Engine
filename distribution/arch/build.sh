#!/bin/sh
# Build the Arch package (.pkg.tar.zst) from a published release, in an Arch container.
#
# The container is the point: the runner is Ubuntu, and `makepkg` needs Arch's pacman, its toolchain
# and its makepkg.conf. Nothing is installed on the machine running this.
#
#   distribution/arch/build.sh 0.2.0 out/          one package
#   VERSION and OUT default to the release the tree is tagged at, and to `dist`.
#
# The package installs the binaries of the release tarball; it is built, not compiled. What it needs at
# run time is a Vulkan loader and an ICD, which `depends` names.
set -e
cd "$(dirname "$0")"
VERSION="${1:-$(git describe --tags --abbrev=0 2>/dev/null | sed 's/^v//')}"
OUT="${2:-../../dist}"
[ -n "$VERSION" ] || {
    echo "usage: distribution/arch/build.sh VERSION [OUTDIR]" >&2
    exit 2
}
RUNNER="${ARCH_RUNNER:-docker}"
command -v "$RUNNER" >/dev/null || {
    echo "no container runtime: install docker or podman, or set ARCH_RUNNER" >&2
    exit 1
}
mkdir -p "$OUT"
TAG="archlinux:base-devel"
# makepkg refuses to run as root, and the image is root by default: an unprivileged user does it
"$RUNNER" run --rm -v "$PWD":/src:ro -v "$OUT":/out -e VERSION="$VERSION" "$TAG" bash -euc '
    useradd -m builder
    cp -r /src /build && chown -R builder /build
    cd /build
    # the release tarball carries the checksum the PKGBUILD pins; a version whose release does not
    # exist fails here, not on someone else'"'"'s machine
    url="https://github.com/sxiii/MAD-Engine/releases/download/v${VERSION}/amd-engine-v${VERSION}-x86_64-linux.tar.xz"
    curl -fsSLO "$url" || { echo "no release v$VERSION" >&2; exit 1; }
    su builder -c "cd /build && makepkg --noconfirm --nodeps"
    pkg=$(ls -1 amd-engine-bin-*.pkg.tar.zst)
    cp "$pkg" /out/
    echo "built /out/$pkg"
'
ls -1 "$OUT"/amd-engine-bin-"$VERSION"-*.pkg.tar.zst >/dev/null || {
    echo "the package is not in $OUT" >&2
    exit 1
}
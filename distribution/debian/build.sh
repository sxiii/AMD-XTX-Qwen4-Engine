#!/bin/sh
# Build the Debian / Ubuntu package (.deb) from a published release, in a Debian container.
#
# The container is the point: the runner is Ubuntu, and building a .deb wants dpkg-deb and Debian's
# idea of a filesystem layout. Nothing is installed on the machine running this.
#
#   distribution/debian/build.sh 0.2.0 out/
#
# VERSION defaults to the release the tree is tagged at. The script downloads the release tarball, so
# a version whose release does not exist fails here rather than on someone else's machine.
#
# What is in it, and why:
#   amd-engine, amd-engine-server   what someone installing the engine runs
#   LICENSE, THIRD-PARTY-NOTICES.md  the licence has to ship with the binaries
# Not in it: bench-endpoint. It references pidfd_spawnp and pidfd_getpid, which glibc 2.39 added, so
# shipping it would raise the package's floor from 2.34 (Debian 12, Ubuntu 22.04) to 2.39 for everyone
# who only wants the engine. It stays in the release tarball; the README builds it from source.
set -e
cd "$(dirname "$0")"
VERSION="${1:-$(git describe --tags --abbrev=0 2>/dev/null | sed 's/^v//')}"
OUT="${2:-../../dist}"
[ -n "$VERSION" ] || {
    echo "usage: distribution/debian/build.sh VERSION [OUTDIR]" >&2
    exit 2
}
RUNNER="${DEB_RUNNER:-docker}"
command -v "$RUNNER" >/dev/null || {
    echo "no container runtime: install docker or podman, or set DEB_RUNNER" >&2
    exit 1
}
mkdir -p "$OUT"
"$RUNNER" run --rm -v "$PWD":/src:ro -v "$OUT":/out -e VERSION="$VERSION" debian:bookworm bash -euc '
    apt-get update -qq && apt-get install -y -qq --no-install-recommends curl ca-certificates xz-utils >/dev/null
    url="https://github.com/sxiii/MAD-Engine/releases/download/v${VERSION}/amd-engine-v${VERSION}-x86_64-linux.tar.xz"
    curl -fsSLo /tmp/rel.tar.xz "$url" || { echo "no release v$VERSION" >&2; exit 1; }
    mkdir -p /tmp/x && tar -xJf /tmp/rel.tar.xz -C /tmp/x

    pkg=/tmp/amd-engine
    install -Dm755 /tmp/x/amd-engine "$pkg"/usr/bin/amd-engine
    install -Dm755 /tmp/x/amd-engine-server "$pkg"/usr/bin/amd-engine-server
    install -Dm644 /tmp/x/LICENSE "$pkg"/usr/share/doc/amd-engine/copyright
    install -Dm644 /tmp/x/THIRD-PARTY-NOTICES.md "$pkg"/usr/share/doc/amd-engine/THIRD-PARTY-NOTICES.md
    mkdir -p "$pkg"/DEBIAN
    # libc6 2.34 is what the two binaries reference (objdump -T), not the 2.39 of the build host;
    # libvulkan1 is the loader the engine dlopens, mesa-vulkan-drivers the RADV it runs on
    cat > "$pkg"/DEBIAN/control <<EOF
Package: amd-engine
Version: ${VERSION}-1
Architecture: amd64
Maintainer: MAD-Engine contributors <https://github.com/sxiii/MAD-Engine/issues>
Depends: libc6 (>= 2.34), libvulkan1
Recommends: mesa-vulkan-drivers
Section: science
Priority: optional
Homepage: https://github.com/sxiii/MAD-Engine
Description: Qwen4-35B-A3B inference engine for Radeon RDNA3
 The engine runs Qwen4-35B-A3B (UD-IQ4_XS) on a Radeon RX 7900 XTX and its Pro siblings through
 Mesa RADV and Vulkan compute: an OpenAI-compatible server with Anthropic'"'"'s Messages API,
 speculative decoding with the model'"'"'s own MTP block, and context windows to 1,048,576 tokens.
 .
 The model files are 32 GB and are not part of this package; "amd-engine info" names the file it
 is missing. The benchmark runner is not packaged either (it needs a newer glibc than the engine
 does); the README builds it from source.
EOF
    (cd "$pkg" && find . -type f ! -path "./DEBIAN/*" -print0 | sort -z \
        | xargs -0 md5sum > DEBIAN/md5sums)
    dpkg-deb --build --root-owner-group "$pkg" "/out/amd-engine_${VERSION}-1_amd64.deb"
    echo "--- info ---"
    dpkg-deb --info "/out/amd-engine_${VERSION}-1_amd64.deb"
    echo "--- contents ---"
    dpkg-deb --contents "/out/amd-engine_${VERSION}-1_amd64.deb"
'
ls -1 "$OUT"/amd-engine_"$VERSION"-1_amd64.deb >/dev/null || {
    echo "the package is not in $OUT" >&2
    exit 1
}
#!/bin/sh
# Build the Docker image from a published release, run it, and optionally save it.
#
#   distribution/docker/build.sh 0.2.0            build + verify, image in the local store
#   distribution/docker/build.sh 0.2.0 out/       ... and save out/amd-engine-0.2.0-x86_64-docker.tar.gz
#
# VERSION defaults to the release the tree is tagged at. The script downloads the release tarball,
# so a version whose release does not exist fails here rather than on someone else's machine.
#
# Unlike the other formats the artifact is not a file: the image lives in the container store, and
# CI pushes it to ghcr.io. The optional saved tarball is for machines that cannot pull.
set -e
cd "$(dirname "$0")"
VERSION="${1:-$(git describe --tags --abbrev=0 2>/dev/null | sed 's/^v//')}"
OUT="${2:-}"
[ -n "$VERSION" ] || {
    echo "usage: distribution/docker/build.sh VERSION [OUTDIR]" >&2
    exit 2
}
RUNNER="${DOCKER_RUNNER:-docker}"
command -v "$RUNNER" >/dev/null || {
    echo "no container runtime: install docker or podman, or set DOCKER_RUNNER" >&2
    exit 1
}
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
url="https://github.com/sxiii/MAD-Engine/releases/download/v${VERSION}/amd-engine-v${VERSION}-x86_64-linux.tar.xz"
curl -fsSLo "$work/rel.tar.xz" "$url" || {
    echo "no release v$VERSION" >&2
    exit 1
}
mkdir -p "$work/x"
tar -xJf "$work/rel.tar.xz" -C "$work/x"
cp "$work"/x/amd-engine "$work"/x/amd-engine-server \
   "$work"/x/LICENSE "$work"/x/THIRD-PARTY-NOTICES.md "$work"/
cp Dockerfile "$work/"
"$RUNNER" build -t "amd-engine:$VERSION" "$work" >/dev/null
# the image is not done when it builds, it is done when it starts
"$RUNNER" run --rm "amd-engine:$VERSION" amd-engine --version
"$RUNNER" run --rm --entrypoint sh "amd-engine:$VERSION" -c \
    'ls /usr/share/vulkan/icd.d/ >/dev/null && echo "the ICD directory: ok"'
if [ -n "$OUT" ]; then
    mkdir -p "$OUT"
    "$RUNNER" save "amd-engine:$VERSION" | gzip >"$OUT/amd-engine-$VERSION-x86_64-docker.tar.gz"
    ls -lh "$OUT/amd-engine-$VERSION-x86_64-docker.tar.gz"
fi
echo "image amd-engine:$VERSION built and run"
#!/bin/sh
# Run every distribution build for one version, into one directory.
#
#   distribution/build-all.sh 0.2.0 [OUTDIR]
#
# VERSION defaults to the release the tree is tagged at; OUTDIR defaults to ../dist relative to
# this file (the repository's `dist`, which is gitignored).
#
# The version must have a published release: every build.sh packages from the release tarball, so
# this refuses a version nobody can download rather than failing six times on someone else's
# machine. CI (.github/workflows/distribution.yml) runs the same script for the tag; this is the
# local path, so a package can be checked before it is published.
set -e
caller_pwd=$(pwd)
cd "$(dirname "$0")"
VERSION="${1:-$(git describe --tags --abbrev=0 2>/dev/null | sed 's/^v//')}"
[ -n "$VERSION" ] || {
    echo "usage: distribution/build-all.sh VERSION [OUTDIR]" >&2
    exit 2
}
# no OUTDIR: the repository's dist (relative to this script). An explicit relative OUTDIR means
# the caller's directory, not this script's: `./distribution/build-all.sh 0.2.0 dist` from the
# repository root lands in the repository's dist
if [ -n "$2" ]; then
    OUT="$2"
    case "$OUT" in
        /*) ;;
        *) OUT="$caller_pwd/$OUT" ;;
    esac
else
    OUT="../dist"
fi
mkdir -p "$OUT"
OUT=$(cd "$OUT" && pwd)
url="https://github.com/sxiii/MAD-Engine/releases/download/v${VERSION}/amd-engine-v${VERSION}-x86_64-linux.tar.xz"
curl -fsIL -o /dev/null "$url" || {
    echo "no release v$VERSION: $url" >&2
    exit 1
}
for d in arch debian fedora alpine appimage docker; do
    echo "== $d"
    (cd "$d" && ./build.sh "$VERSION" "$OUT")
done
echo
echo "built into $OUT:"
ls -1sh "$OUT" | tail -n +2
#!/bin/sh
# Build the AppImage from a published release, in an Ubuntu container.
#
#   distribution/appimage/build.sh 0.2.0 out/
#
# VERSION defaults to the release the tree is tagged at; OUT defaults to `dist`.
#
# The AppImage carries the server and the CLI (not bench-endpoint, whose glibc 2.39 floor the engine
# does not have). It bundles no libraries: the binaries need glibc >= 2.34, libgcc_s and libm, which
# every system that can run an AppImage has, and the Vulkan loader is dlopened at run time anyway —
# a machine without Mesa RADV cannot run the engine however the binaries arrived.
#
# Two binaries, one AppRun: the AppImage runtime exports $ARGV0 (the file name it was invoked as), so
# a copy named amd-engine-server.AppImage runs the server and anything else runs the CLI.
set -e
cd "$(dirname "$0")"
VERSION="${1:-$(git describe --tags --abbrev=0 2>/dev/null | sed 's/^v//')}"
OUT="${2:-../../dist}"
[ -n "$VERSION" ] || {
    echo "usage: distribution/appimage/build.sh VERSION [OUTDIR]" >&2
    exit 2
}
RUNNER="${APPIMAGE_RUNNER:-docker}"
command -v "$RUNNER" >/dev/null || {
    echo "no container runtime: install docker or podman, or set APPIMAGE_RUNNER" >&2
    exit 1
}
mkdir -p "$OUT"
# the build runs on Ubuntu 24.04 because linuxdeploy and appimagetool ship as AppImages themselves,
# and an AppImage without FUSE (containers have none) runs with --appimage-extract-and-run
"$RUNNER" run --rm -v "$PWD":/src:ro -v "$OUT":/out -e VERSION="$VERSION" ubuntu:24.04 bash -euc '
    apt-get update -qq && apt-get install -y -qq --no-install-recommends \
        curl ca-certificates xz-utils file >/dev/null
    url="https://github.com/sxiii/MAD-Engine/releases/download/v${VERSION}/amd-engine-v${VERSION}-x86_64-linux.tar.xz"
    curl -fsSLo /tmp/rel.tar.xz "$url" || { echo "no release v$VERSION" >&2; exit 1; }
    mkdir -p /tmp/x && tar -xJf /tmp/rel.tar.xz -C /tmp/x

    curl -fsSLo /tmp/linuxdeploy.AppImage \
        https://github.com/linuxdeploy/linuxdeploy/releases/download/continuous/linuxdeploy-x86_64.AppImage
    curl -fsSLo /tmp/appimagetool.AppImage \
        https://github.com/AppImage/appimagetool/releases/download/continuous/appimagetool-x86_64.AppImage
    chmod +x /tmp/linuxdeploy.AppImage /tmp/appimagetool.AppImage

    appdir=/tmp/AppDir
    mkdir -p "$appdir"/usr/bin "$appdir"/usr/share/doc/amd-engine
    install -m755 /tmp/x/amd-engine "$appdir"/usr/bin/
    install -m755 /tmp/x/amd-engine-server "$appdir"/usr/bin/
    install -m644 /tmp/x/LICENSE /tmp/x/THIRD-PARTY-NOTICES.md "$appdir"/usr/share/doc/amd-engine/

    # the escaped delimiter (not quoted, the container body is single-quoted on the host): nothing
    # here expands at generation time, AppRun resolves its own paths
    cat > "$appdir"/AppRun <<\RUNNER
#!/bin/sh
here=$(dirname "$(readlink -f "$0")")
# the runtime exports ARGV0, the name the AppImage was invoked as: a copy named
# amd-engine-server.AppImage runs the server, anything else the CLI
name=${ARGV0:-}
name=${name%.AppImage}
if [ -n "$name" ] && [ -x "$here/usr/bin/$name" ]; then
    exec "$here/usr/bin/$name" "$@"
fi
exec "$here/usr/bin/amd-engine" "$@"
RUNNER
    chmod +x "$appdir"/AppRun

    cat > "$appdir"/amd-engine.desktop <<DESKTOP
[Desktop Entry]
Type=Application
Name=AMD Engine
Comment=Qwen4-35B-A3B inference on Radeon RDNA3
Exec=amd-engine
Icon=amd-engine
Categories=Science;
DESKTOP

    # the repository ships no icon; a dark chip with the arch name is enough to satisfy the spec and
    # to be recognisable in a menu
    cat > "$appdir"/amd-engine.svg <<SVG
<svg xmlns="http://www.w3.org/2000/svg" width="64" height="64" viewBox="0 0 64 64">
  <rect width="64" height="64" rx="12" fill="#1a1a2e"/>
  <rect x="14" y="14" width="36" height="36" rx="4" fill="none" stroke="#e94560" stroke-width="3"/>
  <rect x="24" y="24" width="16" height="16" fill="#e94560"/>
  <g stroke="#e94560" stroke-width="2">
    <line x1="20" y1="8" x2="20" y2="14"/><line x1="32" y1="8" x2="32" y2="14"/><line x1="44" y1="8" x2="44" y2="14"/>
    <line x1="20" y1="50" x2="20" y2="56"/><line x1="32" y1="50" x2="32" y2="56"/><line x1="44" y1="50" x2="44" y2="56"/>
  </g>
</svg>
SVG

    export ARCH=x86_64
    /tmp/linuxdeploy.AppImage --appimage-extract-and-run --appdir "$appdir" \
        --desktop-file "$appdir"/amd-engine.desktop --icon-file "$appdir"/amd-engine.svg
    /tmp/appimagetool.AppImage --appimage-extract-and-run "$appdir" \
        "/out/amd-engine-$VERSION-x86_64.AppImage"

    # verify: run it. Containers have no FUSE, hence --appimage-extract-and-run (the same flag a
    # user on a fuse2-less system needs)
    chmod +x "/out/amd-engine-$VERSION-x86_64.AppImage"
    "/out/amd-engine-$VERSION-x86_64.AppImage" --appimage-extract-and-run --version
    cp "/out/amd-engine-$VERSION-x86_64.AppImage" /tmp/amd-engine-server.AppImage
    /tmp/amd-engine-server.AppImage --appimage-extract-and-run --help >/dev/null \
        && echo "the server entry point: ok"
'
ls -1 "$OUT"/amd-engine-"$VERSION"-x86_64.AppImage >/dev/null || {
    echo "the AppImage is not in $OUT" >&2
    exit 1
}
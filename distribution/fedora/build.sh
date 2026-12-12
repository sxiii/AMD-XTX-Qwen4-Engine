#!/bin/sh
# Build the Fedora / RHEL package (.rpm) from a published release, in a Fedora container.
#
# The container is the point: the runner is Ubuntu, and rpmbuild wants Fedora's rpm, its macros and
# its filesystem conventions. Nothing is installed on the machine running this.
#
#   distribution/fedora/build.sh 0.2.0 out/
#
# VERSION defaults to the release the tree is tagged at; the release tarball is downloaded, so a
# version whose release does not exist fails here rather than on someone else's machine.
#
# The same contents as the .deb, for the same reason: the server and the CLI. bench-endpoint references
# glibc 2.39's pidfd_spawnp and is left out (see ../README.md); Fedora's own glibc is newer than that,
# so this is about not shipping a tool nobody asked for, not about the floor.
set -e
cd "$(dirname "$0")"
VERSION="${1:-$(git describe --tags --abbrev=0 2>/dev/null | sed 's/^v//')}"
OUT="${2:-../../dist}"
[ -n "$VERSION" ] || {
    echo "usage: distribution/fedora/build.sh VERSION [OUTDIR]" >&2
    exit 2
}
RUNNER="${RPM_RUNNER:-docker}"
command -v "$RUNNER" >/dev/null || {
    echo "no container runtime: install docker or podman, or set RPM_RUNNER" >&2
    exit 1
}
mkdir -p "$OUT"
"$RUNNER" run --rm -v "$PWD":/src:ro -v "$OUT":/out -e VERSION="$VERSION" fedora:41 bash -euc '
    dnf -y -q install rpm-build curl tar xz >/dev/null 2>&1
    url="https://github.com/sxiii/MAD-Engine/releases/download/v${VERSION}/amd-engine-v${VERSION}-x86_64-linux.tar.xz"
    curl -fsSLo /root/rpmbuild/SOURCES/a.tar.xz "$url" 2>/dev/null \
      || { mkdir -p /root/rpmbuild/{BUILD,RPMS,SOURCES,SPECS,SRPMS}
           curl -fsSLo /root/rpmbuild/SOURCES/a.tar.xz "$url"; }
    cp /root/rpmbuild/SOURCES/a.tar.xz "/root/rpmbuild/SOURCES/amd-engine-${VERSION}-src.tar.xz"

    # rpm takes the date of a package from its changelog; an empty one warns and is bad policy
    entry="* $(date "+%a %b %d %Y") MAD-Engine contributors - ${VERSION}-1
- Release ${VERSION}."
    cat > "/root/rpmbuild/SPECS/amd-engine.spec" <<EOF
# Prebuilt: the release tarball is installed, nothing is compiled here.
Name:           amd-engine
Version:        ${VERSION}
Release:        1%{?dist}
Summary:        Qwen4-35B-A3B inference engine for Radeon RDNA3
License:        MIT
URL:            https://github.com/sxiii/MAD-Engine
Source0:        amd-engine-%{version}-src.tar.xz
# glibc 2.34 is the newest symbol the two binaries reference (objdump -T), not the version they were
# built against; vulkan-loader is what the engine dlopens, and mesa-vulkan-drivers the RADV it runs on
Requires:       glibc >= 2.34
Requires:       vulkan-loader
Suggests:       mesa-vulkan-drivers
BuildArch:      x86_64

%description
The engine runs Qwen4-35B-A3B (UD-IQ4_XS) on a Radeon RX 7900 XTX and its Pro siblings through Mesa
RADV and Vulkan compute: an OpenAI-compatible server with Anthropic'"'"'s Messages API, speculative
decoding with the model'"'"'s own MTP block, and context windows to 1,048,576 tokens.

The model files are 32 GB and are not part of this package; "amd-engine info" names the file it is
missing. The benchmark runner is not packaged either; the README builds it from source.

%prep
tar -xJf %{_sourcedir}/%{name}-%{version}-src.tar.xz -C %{_builddir}

%install
install -Dm755 %{_builddir}/amd-engine %{buildroot}%{_bindir}/amd-engine
install -Dm755 %{_builddir}/amd-engine-server %{buildroot}%{_bindir}/amd-engine-server
install -Dm644 %{_builddir}/LICENSE %{buildroot}%{_defaultlicensedir}/%{name}/LICENSE
install -Dm644 %{_builddir}/THIRD-PARTY-NOTICES.md \
    %{buildroot}%{_docdir}/%{name}/THIRD-PARTY-NOTICES.md

%files
%{_bindir}/amd-engine
%{_bindir}/amd-engine-server
%license %{_defaultlicensedir}/%{name}/LICENSE
%doc %{_docdir}/%{name}/THIRD-PARTY-NOTICES.md

%changelog
$entry
EOF
    rpmbuild -bb "/root/rpmbuild/SPECS/amd-engine.spec" 2>&1 | tail -25
    find /root/rpmbuild/RPMS -name "amd-engine-*.rpm" -exec cp {} /out/ \;
'
ls -1 "$OUT"/amd-engine-"$VERSION"-1*.x86_64.rpm >/dev/null || {
    echo "the package is not in $OUT" >&2
    exit 1
}
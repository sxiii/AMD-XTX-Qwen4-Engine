# The MAD-Engine runtime image: the release binaries plus the Vulkan stack they need.
# Built by distribution/docker/build.sh from a published release tarball — never from a branch.
#
# Run it with the card visible:
#   docker run --rm --device /dev/dri --group-add render amd-engine:0.2.0            # the server
#   docker run --rm --device /dev/dri --group-add render amd-engine:0.2.0 amd-engine info
#
# The model files (32 GB) are not in the image and never will be; mount them:
#   -v /path/to/models:/models and point the server at them (see the README, Get the model).
FROM debian:bookworm-slim

# libvulkan1 is the loader the engine dlopens, mesa-vulkan-drivers carries RADV for RDNA3. A
# package manager cannot see the dlopen and neither can a Dockerfile: both names are deliberate,
# and without them the image installs and then fails at run time with "no Vulkan device".
# glibc here is 2.36, above the 2.34 floor the binaries reference.
RUN apt-get update \
    && apt-get install -y --no-install-recommends libvulkan1 mesa-vulkan-drivers \
    && rm -rf /var/lib/apt/lists/*

COPY amd-engine amd-engine-server /usr/local/bin/
COPY LICENSE THIRD-PARTY-NOTICES.md /usr/share/doc/amd-engine/

# no ENTRYPOINT: the image holds two programs, so the command is the program. The default is the
# server — that is what someone runs a container of this for
CMD ["amd-engine-server"]
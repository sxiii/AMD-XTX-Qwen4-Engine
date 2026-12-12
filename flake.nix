# MAD-Engine builds from source here; nothing is fetched from a release.
#
#   nix run        github:sxiii/MAD-Engine          the server
#   nix run        github:sxiii/MAD-Engine#cli     the CLI
#   nix profile install github:sxiii/MAD-Engine    both onto the profile
#
# flake.lock is committed: nixpkgs is pinned to the revision this was verified against, in a
# nixos/nix container (the repo machine has no nix), with `nix build` and the binaries run.
#
# The model files (32 GB) are not part of the package and never will be: "amd-engine info" names
# the file it is missing. What the built binaries need at run time is a Vulkan loader and an ICD
# (Mesa RADV for RDNA3), which a package manager cannot see because ash dlopens libvulkan.so.1.
{
  description = "Qwen4-35B-A3B inference engine for Radeon RDNA3 (Vulkan compute)";

  inputs.nixpkgs.url = "github:NixOS/nixpkgs/nixos-unstable";

  outputs =
    { self, nixpkgs }:
    let
      # the engine is RDNA3-only and the release binaries are x86_64; no point pretending otherwise
      system = "x86_64-linux";
      pkgs = nixpkgs.legacyPackages.${system};
      version = (builtins.fromTOML (builtins.readFile ./Cargo.toml)).workspace.package.version;
    in
    {
      packages.${system}.default = pkgs.rustPlatform.buildRustPackage {
        pname = "amd-engine";
        inherit version;

        # a flake src is already the git-tracked tree; kernels/ is part of it, which build.rs needs
        src = self;

        # every dependency is a crates.io release with a checksum in Cargo.lock, so the lock file
        # is the hash; there are no git dependencies to pin separately
        cargoLock.lockFile = ./Cargo.lock;

        # build.rs runs glslangValidator over every kernels/*.comp. The kernels use
        # GL_EXT_integer_dot_product, which glslang 15.1 does not know (CI builds with 16.6), so
        # this is nixpkgs glslang on PATH and nothing older may shadow it
        nativeBuildInputs = [ pkgs.glslang ];

        # the tests need the 32 GB model or the card; the ones that need neither run in CI
        doCheck = false;

        postInstall = ''
          install -Dm644 LICENSE $out/share/doc/amd-engine/LICENSE
          install -Dm644 THIRD-PARTY-NOTICES.md $out/share/doc/amd-engine/THIRD-PARTY-NOTICES.md
        '';

        meta = with pkgs.lib;
          {
            description = "Qwen4-35B-A3B inference engine for Radeon RDNA3";
            homepage = "https://github.com/sxiii/MAD-Engine";
            license = licenses.mit;
            platforms = [ "x86_64-linux" ];
            mainProgram = "amd-engine";
          };
      };

      apps.${system} = {
        default = {
          type = "app";
          program = "${self.packages.${system}.default}/bin/amd-engine-server";
        };
        cli = {
          type = "app";
          program = "${self.packages.${system}.default}/bin/amd-engine";
        };
      };

      devShells.${system}.default = pkgs.mkShell {
        packages = [
          pkgs.glslang
          pkgs.cargo
          pkgs.rustc
        ];
        # rust-toolchain.toml (1.99.1) is rustup's business; nixpkgs rustc may differ, and
        # ./check.sh is the gate either way
      };
    };
}
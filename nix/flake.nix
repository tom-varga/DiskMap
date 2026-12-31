{
  description = "DiskMap: an optional dev shell (see docs/DEVELOPER_GUIDE.md)";

  inputs.nixpkgs.url = "github:NixOS/nixpkgs/nixpkgs-unstable";

  outputs =
    { self, nixpkgs }:
    let
      # DiskMap only runs on macOS, and nixpkgs no longer supports Intel Macs.
      system = "aarch64-darwin";
      pkgs = nixpkgs.legacyPackages.${system};
    in
    {
      # Python isn't here on purpose: uv installs the one .python-version names, as it does
      # without Nix. `make app` bundles that Python, and one from Nix may not run on other Macs.
      devShells.${system}.default = pkgs.mkShellNoCC {
        packages = [
          pkgs.git
          pkgs.gnumake
          pkgs.uv
          # PyInstaller (`make app`) runs macOS's `arch`; the GNU one in a Nix shell hides it.
          (pkgs.runCommandLocal "macos-arch" { } ''
            mkdir -p $out/bin
            ln -s /usr/bin/arch $out/bin/arch
          '')
        ];

        # Nix sets this to 1980, which would end up in `diskmap --version`.
        shellHook = "unset SOURCE_DATE_EPOCH";
      };
    };
}

{
  description = "Development environment for repository skill tools";

  inputs.nixpkgs.url = "https://channels.nixos.org/nixpkgs-unstable/nixexprs.tar.zst";

  outputs =
    { nixpkgs, ... }:
    {
      devShells = builtins.mapAttrs (system: pkgs: {
        default = pkgs.mkShell {
          packages = [
            pkgs.python3
            pkgs.git
            pkgs.ghc
          ];
          PYTHONDONTWRITEBYTECODE = "1";
        };
      }) nixpkgs.legacyPackages;

      formatter = builtins.mapAttrs (system: pkgs: pkgs.nixfmt-tree) nixpkgs.legacyPackages;
    };
}

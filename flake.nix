{
  description = "ComPallete setup wizard for Linux";
  inputs.nixpkgs.url = "github:NixOS/nixpkgs/nixos-26.05";

  outputs = { self, nixpkgs }: let
    system = "x86_64-linux";
    pkgs = import nixpkgs { inherit system; };
    setupWizard = pkgs.callPackage ./tools/setup_wizard/linux/package.nix { source = ./.; };
  in {
    packages.${system} = { setup-wizard = setupWizard; default = setupWizard; };
    apps.${system}.setup-wizard = {
      type = "app";
      program = "${setupWizard}/bin/compallette-setup";
    };
    nixosModules.setup-wizard = import ./tools/setup_wizard/linux/nixos.nix self;
  };
}

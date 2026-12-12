flake: { config, lib, pkgs, ... }:
let cfg = config.programs.compallette-setup;
in {
  options.programs.compallette-setup = {
    enable = lib.mkEnableOption "the ComPallete setup wizard and local Docker Engine";
    operator = lib.mkOption {
      type = lib.types.str;
      description = "Existing desktop user who may use serial ports and the rootful Docker daemon.";
    };
  };
  config = lib.mkIf cfg.enable {
    virtualisation.docker.enable = true;
    users.users.${cfg.operator}.extraGroups = [ "dialout" "docker" ];
    environment.systemPackages = [ flake.packages.${pkgs.stdenv.hostPlatform.system}.setup-wizard ];
  };
}

{ pkgs ? import <nixpkgs> {} }:

pkgs.mkShell {
  packages = [
    pkgs.python3
    pkgs.python3Packages.paho-mqtt
  ];

  shellHook = ''
    echo "ComPallette Simulator shell ready (Python $(python3 --version))."
    echo "Run: python3 -m simulator bootstrap && python3 -m simulator run --autostart"
  '';
}

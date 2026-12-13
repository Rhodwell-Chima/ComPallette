{ lib, stdenv, stdenvNoCC, python312, python312Packages, makeWrapper, makeDesktopItem,
  autoPatchelfHook, fetchurl, mosquitto, docker, docker-compose, source }:

let
  python = python312.withPackages (ps: [ ps.tkinter ps.pyserial ps.qrcode ]);
  esptool = python312Packages.buildPythonApplication {
    pname = "esptool";
    version = "5.3.1";
    pyproject = true;
    src = fetchurl {
      url = "https://files.pythonhosted.org/packages/76/ac/d2016cf6b3709d0e0166f45f84bc6e2d717757b5f59020ccb34de08d1b9b/esptool-5.3.1.tar.gz";
      hash = "sha256-EleB825qLQjEhFJKRfNAaUZ1Note7q2dDLIbIDSpHZg=";
    };
    build-system = with python312Packages; [ setuptools ];
    dependencies = with python312Packages; [ bitstring cryptography pyserial reedsolo pyyaml intelhex rich-click click ];
    pythonImportsCheck = [ "esptool" "espefuse" ];
    # The deprecated esptool.py entry point shadows the import when invoked from bin.
    postInstall = ''rm -f "$out/bin/"*.py'';
  };
  mklittlefs = stdenvNoCC.mkDerivation {
    pname = "compallette-mklittlefs";
    version = "4.0.2";
    src = fetchurl {
      url = "https://github.com/earlephilhower/mklittlefs/releases/download/4.0.2/x86_64-linux-gnu-mklittlefs-db0513a.tar.gz";
      hash = "sha256-enBCi3CJvxydSBsOBw6ZzYpDDTfhl7fT22TyS6iJFQg=";
    };
    nativeBuildInputs = [ autoPatchelfHook ];
    buildInputs = [ stdenv.cc.cc.lib ];
    dontBuild = true;
    installPhase = ''install -Dm755 mklittlefs "$out/bin/mklittlefs"'';
  };
  desktop = makeDesktopItem {
    name = "io.compallette.Setup";
    desktopName = "ComPallete Setup";
    exec = "compallette-setup";
    categories = [ "Utility" ];
  };
in stdenvNoCC.mkDerivation {
  pname = "compallette-setup";
  version = "1.0";
  src = lib.fileset.toSource {
    root = source;
    fileset = lib.fileset.unions [
      (source + "/tools/__init__.py")
      (source + "/tools/compallette_setup.py")
      (source + "/tools/install_gateway_broker_password.py")
      (source + "/tools/softap_qr_viewer.py")
      (lib.fileset.fileFilter (file: file.hasExt "py") (source + "/tools/setup_wizard"))
    ];
  };
  nativeBuildInputs = [ makeWrapper ];
  dontBuild = true;
  installPhase = ''
    runHook preInstall
    mkdir -p "$out/lib/compallette" "$out/bin" "$out/share/applications"
    cp -r tools "$out/lib/compallette/"
    cp ${desktop}/share/applications/* "$out/share/applications/"
    makeWrapper ${python}/bin/python "$out/bin/compallette-setup" \
      --set PYTHONPATH "$out/lib/compallette" \
      --prefix PATH : ${lib.makeBinPath [ esptool mklittlefs mosquitto docker docker-compose ]} \
      --add-flags "-P -s -m tools.compallette_setup --native-tools"
    makeWrapper ${python}/bin/python "$out/bin/compallette-softap-qr" \
      --set PYTHONPATH "$out/lib/compallette" \
      --add-flags "-P -s -m tools.softap_qr_viewer"
    "$out/bin/compallette-setup" --help >/dev/null
    "$out/bin/compallette-softap-qr" --help >/dev/null
    ${python}/bin/python -P -s -c "import tkinter, serial.tools.list_ports, qrcode"
    ${esptool}/bin/esptool version | grep -F 5.3.1 >/dev/null
    ${esptool}/bin/espefuse --help >/dev/null
    ${mklittlefs}/bin/mklittlefs --version | grep -F 4.0.2 >/dev/null
    runHook postInstall
  '';
  meta = { description = "ComPallete desktop setup wizard"; mainProgram = "compallette-setup"; platforms = [ "x86_64-linux" ]; };
}

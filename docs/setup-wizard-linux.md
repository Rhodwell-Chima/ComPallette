# ComPallete Setup on Linux

The Linux kit targets x86-64 desktops with X11 or XWayland, a local rootful Docker Engine, and Docker Compose 2.24.4 or newer. It uses the release's Docker image archive, the same site profile as Windows, and the same generic 4 MB ESP32 and ESP32-S3 firmware. [Manual setup](../SETUP.md) covers other board layouts and existing installations.

## Prepare the site

1. On NixOS, import `nixosModules.setup-wizard` from the repository flake and set `programs.compallette-setup.enable = true` and `programs.compallette-setup.operator = "your-login"`. Rebuild the system and sign out and back in. The module installs the native application and grants the named user `dialout` and `docker` access. For an existing equivalent NixOS configuration, run `nix run path:/path/to/extracted-kit/nix#setup-wizard -- --kit /path/to/extracted-kit`. The `nix` subfolder contains the locked, native package source. Keep site files outside that subfolder and the Nix store.
2. On other distributions, extract the Linux archive on a filesystem that permits execution. Launch `compallette-setup` from the extracted folder. Optionally run `./install-desktop-entry` to add the app to your menu. The desktop launcher helper requires Python 3. The portable archive needs the system XCB library (`libxcb.so.1`) for Tk and the OpenSSL 3 runtime (`libcrypto.so.3`) for `mosquitto_passwd`. On Arch, install `openssl-3` during kit preparation. The operator needs read/write access to the connected serial device, commonly through `dialout` or `uucp`. Close Serial Monitor before starting.
3. An administrator starts Docker Engine and authorizes the operator to use its local Unix socket. Docker group membership has root-equivalent privileges. Load the matching archive once with `docker image load -i compallette-images.tar`. The initial release uses a local daemon without rootless or user-namespace remapping.
4. Copy `deploy/setup-wizard.example.json` from the kit to a private directory as `site.json` and supply the site details and certificate files. The hostname must resolve to an IPv4 LAN address on this machine. Arrange reachability for TCP 80, 443, and 8883 and the configured local NTP server. Install the site HTTPS CA in the operator's browser trust store. Keep the gateway and mesh on the same 2.4 GHz channel.

## Run the wizard

Connect a wired blank board. Use the native USB connector on an ESP32-S3. Choose the extracted kit and the site profile, then click **Check device**. Confirm the chip ID, enter the administrator and Wi-Fi credentials, and click **Start setup**. **Ready** requires authenticated data from that boot. Use **Add device** for each wearable or anchor.

If the serial port is busy, close other serial tools and refresh. If the device was unplugged or changes its path, reconnect the same board and recheck it. For permission errors use the device's group or site-managed udev access. Avoid running the wizard with `sudo`. Setup writes checkpoints to `$XDG_STATE_HOME/compallette-setup` (default `~/.local/state/compallette-setup`). Device keys and service-owned credentials use local Docker named volumes. Keep both when taking an installation backup.

## Build a portable release

Run `python -m tools.build_setup_kit --platform linux` on x86-64 Linux. Supply the two compiled firmware directories, Espressif 5.3.1 executables, Arduino-compatible `mklittlefs`, and a compatible `mosquitto_passwd` with the same flags as the Windows builder. `tools/setup_wizard/linux/Dockerfile` defines the Ubuntu 22.04 build environment. Use `--image-manifest /path/to/matching/release.json` to reuse the Windows release's verified image identifiers without regenerating or loading Docker images on the packaging host. Archive the output directory with `tar` to retain executable bits.

For source launches use Python 3.10 or newer with Tk and pyserial 3.5. With the matching tools on `PATH`, run `python -m tools.compallette_setup --native-tools --kit /path/to/extracted-kit`. Use the native Nix launcher on NixOS so its tools and Python runtime resolve through the Nix store.

Export the shared image archive from a build host using Docker's containerd image store. The exported release manifest records both that store's image IDs and the config IDs reported by the classic Docker image store.

## Release acceptance

Exercise a clean NixOS desktop and the portable build on Debian, Ubuntu, Fedora with SELinux enforcing, and Arch. Run the real server smoke test and the physical gateway, wearable, and anchor flows. Measure from **Start setup** to **Ready** after preparation, with five fresh trials per supported board profile for each packaging path. Record preparation and form-entry times separately. Advertise the two-minute target only after eligible physical runs pass.

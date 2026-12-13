"""Package the setup application and prepared release inputs on the target OS."""

import argparse
import hashlib
import json
import platform
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tarfile
from tempfile import TemporaryDirectory

if __name__ == '__main__' and not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tools.setup_wizard.kit import flash_parts, sha256_file
from tools.setup_wizard.platforms import current


ROOT = Path(__file__).resolve().parents[1]
SHARED_FILES = (
    'SETUP.md', 'README.md', 'docs/setup-wizard-kit.md', 'docs/platform-implementation.md',
    'docs/setup-wizard-linux.md',
    'docs/pilot-goal-d-bench-checks.md', 'docs/pilot-cutover-package.md', 'docker-compose.yml', 'docker-compose.mqtt.yml',
    'deploy/setup-wizard.compose.yml', 'deploy/setup-wizard.example.json',
    'deploy/mosquitto/mosquitto.conf', 'deploy/mosquitto/acl.example',
)
FIRMWARE = {'bootloader.bin': 'ComPallete.ino.bootloader.bin', 'partitions.bin': 'ComPallete.ino.partitions.bin',
            'boot_app0.bin': 'boot_app0.bin', 'application.bin': 'ComPallete.ino.bin'}


def copy(source, destination):
    destination.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(source, destination)


def nix_sources():
    """Stage only the flake and the sources needed by its two launchers."""
    sources = [ROOT / name for name in (
        'flake.nix', 'flake.lock', 'tools/__init__.py', 'tools/compallette_setup.py',
        'tools/install_gateway_broker_password.py', 'tools/softap_qr_viewer.py',
    )]
    sources.extend(path for path in (ROOT / 'tools/setup_wizard').rglob('*')
                   if path.is_file() and path.suffix in ('.py', '.nix'))
    return {f'nix/{path.relative_to(ROOT).as_posix()}': path for path in sources}


def exported_image_config_ids(image_archive, tags):
    # Engines with the classic image store report config digests as local image IDs.
    with tarfile.open(image_archive) as archive:
        result = {}
        for entry in json.load(archive.extractfile('manifest.json')):
            matching = set(entry.get('RepoTags') or ()) & set(tags)
            if matching:
                with archive.extractfile(entry['Config']) as config:
                    digest = 'sha256:' + hashlib.sha256(config.read()).hexdigest()
                result.update(dict.fromkeys(matching, digest))
    if set(result) != set(tags):
        raise ValueError('The Docker archive does not contain all release images.')
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    try:
        host = current()
    except ValueError as error:
        parser.error(str(error))
    parser.add_argument('--platform', choices=['windows', 'linux'], default=host.NAME)
    parser.add_argument('--revision', required=True, help='Git source revision used for the staged images and firmware')
    parser.add_argument('--esp32-build', type=Path, required=True)
    parser.add_argument('--s3-build', type=Path, required=True)
    parser.add_argument('--esptool-dir', type=Path, required=True)
    parser.add_argument('--mklittlefs', type=Path, required=True)
    parser.add_argument('--mosquitto-passwd', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--export-images', action='store_true')
    parser.add_argument('--image-manifest', type=Path, help='Reuse image IDs verified by the matching platform kit.')
    args = parser.parse_args()
    if args.platform != host.NAME or platform.machine().lower() not in ('x86_64', 'amd64'):
        parser.error('Build on the matching x86-64 target operating system.')
    if not re.fullmatch(r'[0-9a-f]{12,64}', args.revision):
        parser.error('Supply a hexadecimal source revision.')
    if args.image_manifest and args.export_images:
        parser.error('Export Docker images on the host that built and inspected them.')
    target = args.output.resolve()
    if target.exists():
        parser.error('Choose a new output directory.')

    staged = {}
    for chip, firmware in [('esp32', args.esp32_build), ('esp32s3', args.s3_build)]:
        flash_parts((firmware / FIRMWARE['partitions.bin']).read_bytes())
        application = (firmware / FIRMWARE['application.bin']).read_bytes()
        if b'setup-info-v1' not in application or b'setup-config-v1 ' not in application:
            parser.error(f'{chip} firmware does not include the USB setup protocol.')
        expected_boot = '0x1000' if chip == 'esp32' else '0x0'
        flash_args = (firmware / 'flash_args').read_text(encoding='utf-8').splitlines()
        expected = [(expected_boot, FIRMWARE['bootloader.bin']), ('0x8000', FIRMWARE['partitions.bin']),
                    ('0xe000', FIRMWARE['boot_app0.bin']), ('0x10000', FIRMWARE['application.bin'])]
        if [(address, Path(filename).name) for address, filename in
                (line.strip().split(maxsplit=1) for line in flash_args[1:] if line.strip())] != expected:
            parser.error(f'{chip} has unexpected Arduino flash metadata.')
        for name, source in FIRMWARE.items():
            staged[f'firmware/{chip}/{name}'] = firmware / source
    staged.update({name: ROOT / name for name in SHARED_FILES})
    suffix = host.TOOL_SUFFIX
    staged.update({f'bin/esptool{suffix}': args.esptool_dir / f'esptool{suffix}',
                   f'bin/espefuse{suffix}': args.esptool_dir / f'espefuse{suffix}',
                   f'bin/mklittlefs{suffix}': args.mklittlefs, f'bin/mosquitto_passwd{suffix}': args.mosquitto_passwd})
    staged.update(host.release_dependencies(args.mosquitto_passwd))
    if host.OVERLAY:
        staged[host.OVERLAY] = ROOT / host.OVERLAY
        staged['install-desktop-entry'] = ROOT / 'tools/setup_wizard/linux/install-desktop-entry'
        staged.update(nix_sources())
    if not all(path.is_file() for path in staged.values()):
        parser.error('A prepared firmware, tool, or input file is missing.')

    tags = [f'compallette-{name}:{args.revision}' for name in ('django', 'cockpit', 'setup-postgres', 'setup-mosquitto')]
    config_ids = {}
    if args.image_manifest:
        source = json.loads(args.image_manifest.read_text(encoding='utf-8'))
        images = source['images']
        if source['revision'] != args.revision or set(images) != set(tags) or not all(
                re.fullmatch(r'sha256:[0-9a-f]{64}', value) for value in images.values()):
            parser.error('The image manifest does not match the selected release.')
        config_ids = source.get('image_config_ids', {})
        if config_ids and (set(config_ids) != set(tags) or not all(
                re.fullmatch(r'sha256:[0-9a-f]{64}', value) for value in config_ids.values())):
            parser.error('The image manifest contains invalid image config IDs.')
    else:
        docker = host.docker_command()
        for name, alias in zip(('docker-compose.yml', 'docker-compose.mqtt.yml'), tags[2:]):
            upstream = re.findall(r'^\s*image:\s*(\S+@sha256:[0-9a-f]{64})\s*$', (ROOT / name).read_text(encoding='utf-8'), re.M)
            if len(upstream) != 1:
                parser.error(f'Could not find the pinned upstream image in {name}.')
            subprocess.run([*docker, 'image', 'tag', upstream[0], alias], check=True)
        images = {tag: subprocess.check_output([*docker, 'image', 'inspect', '--format', '{{.Id}}', tag],
                                              text=True).strip() for tag in tags}

    target.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=target.parent) as intermediate:
        work = Path(intermediate)
        subprocess.run([sys.executable, '-m', 'PyInstaller', '--onedir', *host.PYINSTALLER_OPTIONS,
                        '--name', host.APP_NAME, '--paths', str(ROOT), '--distpath', str(work / 'dist'),
                        '--workpath', str(work / 'work'), '--specpath', str(work),
                        str(ROOT / 'tools' / 'compallette_setup.py')], cwd=ROOT, check=True)
        (work / 'dist' / host.APP_NAME).rename(target)
    for name, source in staged.items():
        copy(source, target / name)
        if host.NAME == 'linux' and (name == 'install-desktop-entry' or name.startswith('bin/')):
            (target / name).chmod(0o755)
    manifest = {'schema': 1 if host.NAME == 'windows' else 2, 'revision': args.revision,
                'platform': host.NAME, 'architecture': 'x86_64', 'images': images,
                'files': {name: sha256_file(target / name) for name in staged}}
    if args.export_images:
        archive = target.parent / 'compallette-images.tar'
        subprocess.run([*docker, 'image', 'save', '-o', str(archive), *tags], check=True)
        config_ids = exported_image_config_ids(archive, tags)
    if config_ids:
        manifest['image_config_ids'] = config_ids
    (target / 'release.json').write_text(json.dumps(manifest, indent=2) + '\n', encoding='utf-8')
    print(f'Prepared application kit at {target}')


if __name__ == '__main__':
    main()

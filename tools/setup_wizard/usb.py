"""USB inspection and writes for verified blank or wizard-owned ESP32 boards."""

import json
import os
from pathlib import Path
import re
import shutil
import subprocess
from tempfile import TemporaryDirectory
from time import monotonic, sleep

from .kit import FLASH_BYTES, FS_BYTES, FS_OFFSET, SetupError, require


def execute(arguments, message, *, timeout=35, input_data=None, directory=None, env=None):
    try:
        result = subprocess.run([str(part) for part in arguments], input=input_data, cwd=directory,
                                capture_output=True, text=True, encoding='utf-8', errors='replace',
                                timeout=timeout, env=env, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    except (OSError, subprocess.TimeoutExpired) as error:
        raise SetupError(message) from error
    if result.returncode:
        raise SetupError(message)
    return result.stdout


def allowed_fuses(chip, fields):
    names = ('ABS_DONE_0', 'ABS_DONE_1', 'FLASH_CRYPT_CNT') if chip == 'esp32' else (
        'SECURE_BOOT_EN', 'SPI_BOOT_CRYPT_CNT', 'ENABLE_SECURITY_DOWNLOAD')
    for name in names:
        field = fields.get(name, {})
        value = field.get('raw_value', field.get('value'))
        zero = value is False or (type(value) is int and value == 0) or (
            isinstance(value, str) and re.fullmatch(r'(?:0x)?0+', value) is not None)
        if field.get('readable') is not True or not zero:
            return False
    return True


def build_image(kit, staging, role):
    image = staging / 'littlefs.bin'
    pending = staging / 'littlefs.pending'
    with TemporaryDirectory(dir=staging) as folder:
        pack = Path(folder)
        names = ['device-trust.json']
        if role == 'gateway':
            names.append('gateway-credentials.json')
            shutil.copyfile(kit.certs['mqtt_ca'], pack / 'mqtt-ca.pem')
        for name in names:
            shutil.copyfile(staging / name, pack / name)
        execute([kit.tools['mklittlefs'], '-c', pack, '-b', '4096', '-p', '256', '-s', FS_BYTES, pending],
                'Could not build the device enrollment filesystem.')
    require(pending.stat().st_size == FS_BYTES, 'The enrollment filesystem has an invalid size.')
    pending.replace(image)
    return image


def serial_ports():
    from serial.tools.list_ports import comports

    return {port.device: port for port in comports() if port.vid is not None}


class USB:
    def __init__(self, kit, port, chip, hardware):
        self.kit, self.port, self.chip, self.hardware = kit, port, chip, hardware
        device = serial_ports().get(port)
        self.location = device.location if device else None
        self.serial_number = device.serial_number if device else None

    @staticmethod
    def identify(kit, port):
        device = serial_ports().get(port)
        require(device is not None, 'Reconnect the selected USB device and choose its serial port.')
        path = kit.host.device_path(device)
        if kit.host.NAME == 'linux':
            require(os.access(path, os.R_OK | os.W_OK),
                    'Serial access denied. Ask your administrator to grant access to the device group.')
        output = execute([kit.tools['esptool'], '--port', path, 'read-mac'],
                         'Could not identify the device. Close Serial Monitor and check the USB cable.', timeout=12)
        chip = re.search(r'(?:Chip type:\s*|Connected to\s+)(ESP32(?:-[A-Z0-9]+)?)(?:\s|$)', output)
        mac = re.search(r'\bMAC:\s*((?:[0-9a-fA-F]{2}:){5}[0-9a-fA-F]{2})', output, re.I)
        require(chip and mac and chip[1] in ('ESP32', 'ESP32-S3') and 'Feather' not in output,
                'This device is outside the supported generic ESP32 and ESP32-S3 profiles.')
        return chip[1].lower().replace('-', ''), mac[1].replace(':', '').upper()[-6:]

    def _flash_tool(self, *args, timeout=35):
        device = self._current_port()
        require(device is not None, 'Reconnect the original USB device before accessing its flash.')
        return execute([self.kit.tools['esptool'], '--chip', self.chip,
                        '--port', self.kit.host.device_path(device), '--baud', '921600', *args],
                       'The USB flash operation failed. Reconnect the same device and retry.', timeout=timeout)

    def inspect_blank(self, staging):
        names = ('ABS_DONE_0', 'ABS_DONE_1', 'FLASH_CRYPT_CNT') if self.chip == 'esp32' else (
            'SECURE_BOOT_EN', 'SPI_BOOT_CRYPT_CNT', 'ENABLE_SECURITY_DOWNLOAD')
        fuse_file = staging / 'fuses.json'
        fuse_file.unlink(missing_ok=True)
        if self.kit.host.NAME == 'linux':
            device = self._current_port()
            require(device is not None, 'Reconnect the original USB device before checking flash protection.')
            port = self.kit.host.device_path(device)
        else:
            port = self.port
        execute([self.kit.tools['espefuse'], '--chip', self.chip, '--port', port, 'summary',
                 '--format', 'json', '--file', fuse_file, *names], 'Could not read device flash protection.')
        require(allowed_fuses(self.chip, json.loads(fuse_file.read_text(encoding='utf-8'))),
                'Protected or unrecognized flash requires manual setup.')
        fuse_file.unlink()
        flash_id = self._flash_tool('flash-id')
        require(re.search(r'Detected flash size:\s*4MB\b', flash_id, re.I), 'This flash size requires manual setup.')
        # Do not keep a dump from a board that turns out to be in service.
        table = staging / 'board-table.bin'
        dump = staging / 'blank-check.bin'
        try:
            self._flash_tool('read-flash', '0x8000', '0x1000', table)
            require(table.read_bytes() == b'\xff' * 4096,
                    'This board has a partition table. Use manual setup to preserve its data.')
            self._flash_tool('read-flash', '0', FLASH_BYTES, dump, timeout=85)
            require(dump.read_bytes() == b'\xff' * FLASH_BYTES,
                    'This device contains existing data. Use manual setup.')
        finally:
            table.unlink(missing_ok=True)
            dump.unlink(missing_ok=True)

    def flash(self, image, *, verify_only=False):
        device = self._current_port()
        require(device is not None and self.identify(self.kit, device.device) == (self.chip, self.hardware),
                'A different device is connected. Reconnect the original board.')
        spans = [*self.kit.firmware[self.chip], (FS_OFFSET, image)]
        arguments = [value for offset, path in spans for value in (hex(offset), path)]
        if verify_only:
            self._flash_tool('verify-flash', *arguments, timeout=55)
        else:
            # Keep the manifest's exact header bytes so verification can resume an interrupted operation.
            self._flash_tool('write-flash', '--flash-mode', 'keep', '--flash-size', 'keep', '--flash-freq', 'keep',
                             *arguments, timeout=65)

    def _current_port(self):
        ports = serial_ports()
        matching = [item for item in ports.values() if
                    (self.serial_number and item.serial_number == self.serial_number) or
                    (self.location and item.location == self.location)]
        if len(matching) == 1:
            return matching[0]
        if self.kit.host.NAME == 'linux' and (self.serial_number or self.location):
            return None
        return ports.get(self.port) if not matching else None

    def serial_request(self, command, *, timeout=8):
        import serial

        deadline = monotonic() + timeout
        while monotonic() < deadline:
            device = self._current_port()
            if device is not None:
                try:
                    with serial.Serial(baudrate=115200, timeout=0.2, write_timeout=0.5,
                                       **self.kit.host.serial_options()) as connection:
                        connection.port = self.kit.host.device_path(device)
                        connection.dtr = connection.rts = (device.vid == 0x303A)
                        connection.open()
                        connection.reset_input_buffer()
                        # Include a delimiter so an interrupted partial request can't join this one.
                        connection.write(b'\n' + command + b'\n')
                        until = min(deadline, monotonic() + 1.2)
                        while monotonic() < until:
                            line = connection.read_until(b'\n', 2048)
                            if line.startswith(b'SETUP1 '):
                                return json.loads(line[7:])
                except (OSError, serial.SerialException, ValueError) as error:
                    if message := self.kit.host.serial_error(error):
                        raise SetupError(message) from error
            sleep(0.25)
        raise SetupError('The device did not reply over USB. Reconnect the same device and retry.')

    def status(self, installation):
        status = self.serial_request(b'setup-info-v1')
        require(status.get('hardware') == self.hardware and status.get('enrolled') is True
                and status.get('installation') == installation, 'Device identity or LittleFS enrollment does not match.')
        require(re.fullmatch(r'[0-9A-Fa-f]{32}', status.get('nonce', '')), 'The device boot identity is unavailable.')
        return status

    def configure(self, installation, fields):
        payload = json.dumps(dict(fields, version=1, hardware=self.hardware, installation=installation),
                             ensure_ascii=False, separators=(',', ':')).encode('utf-8')
        require(len(payload) <= 1000, 'The setup settings exceed the device limit.')
        result = self.serial_request(b'setup-config-v1 ' + payload)
        require(result.get('status') in ('saved', 'unchanged'),
                'The device refused the new settings. Check network values or use manual setup.')
        deadline = monotonic() + 15
        while monotonic() < deadline:
            status = self.status(installation)
            if status.get('mesh') is True:
                return status
            sleep(0.3)
        raise SetupError('The device has not started its mesh. Reconnect the same device and retry.')

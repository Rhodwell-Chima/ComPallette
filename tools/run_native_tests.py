"""Compile and execute the real portable firmware modules; no device access.

Requires g++, gcc, OpenSSL development headers/libcrypto, and real ArduinoJson
headers for command, enrollment and node configuration tests.
Run: python tools/run_native_tests.py --arduinojson-include /path/to/ArduinoJson/src
Without that option, searches ARDUINOJSON_INCLUDE, Arduino IDE user libraries,
and /usr/local/include or /usr/include. Missing headers fail before compilation;
the CommandHandler suite is never skipped. No package is installed by this tool.
"""
import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--compiler', default='g++')
    parser.add_argument('--c-compiler', default='gcc')
    parser.add_argument('--arduinojson-include', type=Path,
                        help='ArduinoJson src directory (6 or 7) for the firmware tests')
    args = parser.parse_args()
    candidates = [args.arduinojson_include] if args.arduinojson_include else [
        Path(os.environ['ARDUINOJSON_INCLUDE']) if os.environ.get('ARDUINOJSON_INCLUDE') else None,
        Path.home() / 'Documents/Arduino/libraries/ArduinoJson/src',
        Path.home() / 'Arduino/libraries/ArduinoJson/src',
        *([Path('/usr/local/include'), Path('/usr/include')] if os.name == 'posix' else []),
    ]
    arduinojson_include = next((path for path in candidates if path is not None
                               and (path / 'ArduinoJson.h').is_file()
                               and (path / 'ArduinoJson.hpp').is_file()), None)
    if arduinojson_include is None:
        parser.error('CommandHandler requires real ArduinoJson headers. Install ArduinoJson '
                     'and pass --arduinojson-include /path/to/ArduinoJson/src '
                     '(containing ArduinoJson.h and ArduinoJson.hpp), or set ARDUINOJSON_INCLUDE. '
                     'No tests were run or skipped.')
    root = Path(__file__).resolve().parent.parent
    sources = sorted((root / 'tests/native').glob('test_*.cpp'))
    if not sources:
        parser.error('Run tools/run_native_tests.py from a checkout containing tests/native and ComPallete.')
    for compiler in (args.compiler, args.c_compiler):
        if not shutil.which(compiler):
            parser.error(f'Cannot find {compiler}. Install GCC/G++ or set --compiler and --c-compiler.')
    results = []
    with tempfile.TemporaryDirectory(prefix='compallete-native-') as temporary:
        for source in sources:
            executable = Path(temporary) / (source.stem + ('.exe' if os.name == 'nt' else ''))
            command = [args.compiler, '-std=c++17', '-Wall', '-Wextra', '-Werror',
                       '-I' + str(root / 'tests/native'), str(source)]
            if source.stem in {'test_command_handler', 'test_enrollment_store', 'test_node_configuration'}:
                command[1:1] = ['-I' + str(root / 'tests/native/command_stubs')]
                command[1:1] = ['-I' + str(arduinojson_include)]
                # Production uses the v6 compatibility API, deprecated in v7.
                command.append('-Wno-deprecated-declarations')
            if source.stem == 'test_node_configuration':
                command.append(str(root / 'ComPallete/NodeConfigManager.cpp'))
            if source.stem == 'test_enrollment_store':
                command += [str(root / 'ComPallete/EnrollmentStore.cpp')]
                if os.name == 'posix':
                    command += [str(root / 'ComPallete/TrustFiles.cpp'), str(root / 'ComPallete/WireAuthentication.cpp'),
                                '-I' + str(root / 'tests/native/runtime_stubs'), '-lcrypto']
            if source.stem == 'test_zone_tracker':
                command.append(str(root / 'ComPallete/ZoneTracker.cpp'))
            if source.stem in {'test_priority_store', 'test_priority_store_crypto'}:
                command.append(str(root / 'ComPallete/PriorityStore.cpp'))
            if source.stem == 'test_routine_store':
                command.append(str(root / 'ComPallete/RoutineStore.cpp'))
            if source.stem == 'test_priority_replay':
                command += [str(root / 'ComPallete/PriorityReplay.cpp'), str(root / 'ComPallete/PriorityStore.cpp')]
            if source.stem in {'test_sensor_runtime', 'test_sensor_hal_native', 'test_local_alarm_store', 'test_sensor_watchdog'}:
                command.insert(1, '-I' + str(root / 'tests/native/runtime_stubs'))
            if source.stem == 'test_sensor_runtime':
                command.append(str(root / 'ComPallete/SensorRuntime.cpp'))
            if source.stem in {'test_sensor_runtime', 'test_sensor_watchdog'}:
                command.append(str(root / 'ComPallete/SensorWatchdog.cpp'))
            if source.stem == 'test_sensor_hal_native':
                command.append(str(root / 'ComPallete/SensorHAL.cpp'))
            if source.stem == 'test_local_alarm_store':
                command.append(str(root / 'ComPallete/LocalAlarmStore.cpp'))
            if source.stem in {'test_wire_authentication', 'test_priority_store_crypto'}:
                command.insert(1, '-I' + str(root / 'tests/native/runtime_stubs'))
                command += [str(root / 'ComPallete/WireAuthentication.cpp'), '-lcrypto']
            vendor = None
            if source.stem in {'test_sensor_hal_native', 'test_bme68x_vendor'}:
                vendor_object = Path(temporary) / 'bme68x.o'
                vendor = subprocess.run([args.c_compiler, '-std=c99', '-Wall', '-Wextra', '-Werror',
                                         '-c', str(root / 'ComPallete/src/vendor/bme68x/bme68x.c'),
                                         '-o', str(vendor_object)], capture_output=True, text=True, errors='replace')
                command.append(str(vendor_object))
            command += ['-o', str(executable)]
            compiled = vendor if vendor is not None and vendor.returncode else subprocess.run(
                command, capture_output=True, text=True, errors='replace')
            ran = None
            if compiled.returncode == 0:
                run_command = [str(executable)]
                if source.stem == 'test_enrollment_store':
                    run_command.append(temporary)
                if source.stem == 'test_wire_authentication':
                    fixture = json.loads((root / 'tests/fixtures/operational-v3.json').read_text(encoding='utf-8'))
                    assert fixture['fixture_only_key'] == bytes(range(32)).hex()
                    body_file = Path(temporary) / 'signed-body.utf8'
                    body_file.write_bytes(fixture['signed_body'].encode('utf-8'))
                    run_command += [str(body_file), fixture['mac'], fixture['body_digest']]
                ran = subprocess.run(run_command, capture_output=True, text=True, errors='replace')
            passed = compiled.returncode == 0 and ran is not None and ran.returncode == 0
            results.append({'suite': source.name, 'status': 'PASS' if passed else 'FAIL',
                            'compile_exit': compiled.returncode,
                            'run_exit': ran.returncode if ran else None,
                            'output': compiled.stdout + compiled.stderr +
                                      (ran.stdout + ran.stderr if ran else '')})
    print(json.dumps({'type': 'native C++', 'results': results}, indent=2))
    return 0 if results and all(row['status'] == 'PASS' for row in results) else 1


if __name__ == '__main__':
    raise SystemExit(main())

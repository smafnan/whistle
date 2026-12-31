# One-folder build for Windows, Linux and (as an .app) macOS. The models are added afterwards, by
# scripts/Build.ps1 on Windows and scripts/build_unix.py elsewhere.
import sys
import tomllib
from pathlib import Path
from PyInstaller.utils.hooks import collect_all, collect_data_files, collect_submodules

project = Path(SPECPATH)
all_binaries = []
mac, linux = sys.platform == 'darwin', sys.platform.startswith('linux')
all_datas = collect_data_files('_sounddevice_data')
all_datas.append((str(project / 'src' / 'whistle' / 'assets'), 'whistle/assets'))  # a typeface and its licence
all_hiddenimports = ['needle.agent.whistle', 'needle.agent.fetch', 'soxr', 'sounddevice', '_cffi_backend']
if linux:
    import ctypes.util
    import os

    all_hiddenimports += collect_submodules('Xlib')
    portaudio = ctypes.util.find_library('portaudio')  # its Python package brings none for Linux
    folders = ('/usr/lib/x86_64-linux-gnu', '/usr/lib64', '/usr/lib')
    all_binaries.append((next(os.path.join(folder, portaudio) for folder in folders
                              if os.path.exists(os.path.join(folder, portaudio))), '.'))
if mac:
    all_hiddenimports += ['AppKit', 'ApplicationServices', 'Quartz', 'whistle.mac']
# The Urdu recognizer, made by scripts/build_tinyasr.py. A build without it would say so only to
# somebody who ticks Urdu, so it stops here instead.
urdu = project / 'build' / 'native' / ('tinyasr.dll' if sys.platform == 'win32' else 'libtinyasr.dylib' if mac else 'libtinyasr.so')
if not urdu.is_file():
    raise SystemExit(f'{urdu} is missing. Build it with: python scripts/build_tinyasr.py')
all_binaries.append((str(urdu), 'native'))
openvino = () if mac else ('openvino', 'openvino_genai', 'openvino_tokenizers')  # Intel graphics only
for package in ('faster_whisper', 'ctranslate2', 'tokenizers', 'av', 'onnxruntime', 'onnx_asr',
                *openvino, 'transcribe_cpp', 'transcribe_cpp_native'):
    package_datas, package_binaries, package_hiddenimports = collect_all(package)
    all_datas.extend(package_datas)
    all_binaries.extend(package_binaries)
    all_hiddenimports.extend(package_hiddenimports)

analysis = Analysis(
    [str(project / 'launcher.py')],
    pathex=[str(project / 'src')],
    binaries=all_binaries,
    datas=all_datas,
    hiddenimports=all_hiddenimports,
    hookspath=[], hooksconfig={}, runtime_hooks=[],
    # openvino_telemetry is never imported: ovwhisper.py blocks it before loading OpenVINO.
    excludes=['jax', 'jaxlib', 'torch', 'tensorflow', 'matplotlib', 'needle.model', 'pytest', 'pygments',
              'openvino_telemetry', *(('openvino',) if mac else ())],
    noarchive=False,
)
archive = PYZ(analysis.pure)
executable = EXE(archive, analysis.scripts, [], exclude_binaries=True,
                 name='Whistle', debug=False, bootloader_ignore_signals=False,
                 strip=False, upx=False, console=False, disable_windowed_traceback=False,
                 icon=str(project / 'build' / 'package' / 'Whistle.icns') if mac
                 else str(project / 'assets' / 'whistle.ico'))
collection = COLLECT(executable, analysis.binaries, analysis.datas,
                     strip=False, upx=False, name='Whistle')
if mac:
    version = tomllib.loads((project / 'pyproject.toml').read_text(encoding='utf-8'))['project']['version']
    app = BUNDLE(collection, name='Whistle.app', icon=str(project / 'build' / 'package' / 'Whistle.icns'),
                 bundle_identifier='app.whistle.dictation', version=version,
                 info_plist={
                     'LSMinimumSystemVersion': '14.0',
                     'NSHighResolutionCapable': True,
                     'NSMicrophoneUsageDescription':
                         'Whistle listens while you hold the dictation key and writes what you say. '
                         'The recording stays on this Mac.',
                 })

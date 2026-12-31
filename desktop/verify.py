"""Independent architecture, dependency and privacy audit of the three staged products."""
from __future__ import annotations

import argparse
from collections import Counter
import hashlib
from pathlib import Path
import plistlib
import re
import subprocess
import zipfile

import pefile

from package import APP_FILES, BUILD, DIST, ROOT, TARGETS, VERSION

SYSTEM = set('''advapi32 avicap32 avrt bcrypt crypt32 dbghelp gdi32 iphlpapi kernel32 msimg32
              ncrypt normaliz ole32 oleaut32 propsys rpcrt4 shell32 shlwapi user32 userenv
              version winmm ws2_32'''.split())


def check_pe(base):
    binaries = [f for f in base.rglob('*') if f.suffix.lower() in ('.exe', '.dll', '.pyd')]
    available = {f.name.lower() for f in binaries}
    imports = set()
    for path in binaries:
        with pefile.PE(str(path), fast_load=True) as pe:
            assert pe.FILE_HEADER.Machine == 0x8664, path
            pe.parse_data_directories(directories=[pefile.DIRECTORY_ENTRY['IMAGE_DIRECTORY_ENTRY_IMPORT']])
            imports.update(entry.dll.decode().lower() for entry in getattr(pe, 'DIRECTORY_ENTRY_IMPORT', ()))
            if path.name == 'Shiying.exe':
                assert pe.OPTIONAL_HEADER.Subsystem == 2
                pe.parse_data_directories(directories=[pefile.DIRECTORY_ENTRY['IMAGE_DIRECTORY_ENTRY_RESOURCE']])
                assert {3, 14, 16, 24}.issubset({r.id for r in pe.DIRECTORY_ENTRY_RESOURCE.entries})
                assert '拾影'.encode('utf-16-le') in path.read_bytes()
    missing = [n for n in imports if n not in available and not n.startswith('api-ms-win-') and n[:-4] not in SYSTEM]
    assert not missing, missing
    assert {'python.exe', 'python314.dll', 'python3.dll', 'node.exe', 'shiying.exe', 'webview2loader.dll'} <= available
    py = base / 'app/python'
    assert (py / 'python314._pth').read_text().splitlines() == ['python314.zip', '.', 'site-packages', '..']
    with zipfile.ZipFile(py / 'python314.zip') as z:
        assert not z.testzip()
    assert (py / 'site-packages/yt_dlp_ejs/yt/solver/core.min.js').is_file()
    assert (base / 'SelfCheck.cmd').is_file()
    print('Windows x64:', len(binaries), 'PE files, loader, dependencies and resources OK')


def check_macos(base, arch):
    subprocess.run(['codesign', '--verify', '--deep', '--strict', str(base)], check=True)
    plist = plistlib.loads((base / 'Contents/Info.plist').read_bytes())
    assert plist['CFBundleShortVersionString'] == VERSION
    candidates = [p for p in base.rglob('*') if p.is_file() and
                  (p.name in ('Shiying', 'python3.12', 'node') or p.name.startswith('ffmpeg-macos-')
                   or p.suffix in ('.so', '.dylib'))]
    assert len(candidates) > 10
    minimum = set()
    for path in candidates:
        subprocess.run(['lipo', '-verify_arch', arch, str(path)], check=True)
        native = subprocess.check_output(['otool', '-arch', arch, '-L', str(path)], text=True)
        for line in native.splitlines()[1:]:
            if line.startswith('\t'):
                assert line.strip().startswith(('/usr/lib/', '/System/Library/', '@loader_path/', '@rpath/')), line
        load = subprocess.check_output(['otool', '-arch', arch, '-l', str(path)], text=True)
        for ver in re.findall(r'(?:minos |LC_VERSION_MIN_MACOSX\s+cmdsize \d+\s+version )(\d+)\.(\d+)', load):
            minimum.add(tuple(map(int, ver)))
    required = tuple(map(int, plist['LSMinimumSystemVersion'].split('.')))
    assert max(minimum) <= required, (arch, max(minimum))
    print('macOS', arch, len(candidates), 'Mach-O files, OS minimum', max(minimum), 'ad hoc signature and dependencies OK')


def privacy(base):
    # Match private, local markers, not legitimate general strings in extractor code.
    patterns = [str(Path.home()).encode(), str(ROOT).encode(), b'check_xhs.py', b'build/compat/guest-input']
    names = Counter()
    for p in base.rglob('*'):
        assert not p.is_symlink(), p
        if not p.is_file():
            continue
        names[str(p.relative_to(base)).casefold()] += 1
        assert p.name not in {'cookies.txt', '.DS_Store', 'history.json', 'settings.json', '.env'}, p
        assert not set(p.relative_to(base).parts) & {'__pycache__', '.git', 'data', 'guest-input'}, p
        assert p.suffix.lower() not in {'.log', '.mp4', '.mp3', '.webm', '.part', '.pyc', '.mov', '.ranges'}, p
        with p.open('rb') as f:
            carry = b''
            while block := f.read(1024 * 1024):
                chunk = carry + block
                if any(marker in chunk for marker in patterns):
                    raise ValueError('Local marker in ' + str(p.relative_to(base)))
                carry = chunk[-512:]
    assert names.most_common(1)[0][1] == 1, 'case-insensitive filename conflict'
    print('Privacy and uniqueness:', len(names), 'entries OK')


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--stage-root', default='stage')
    parser.add_argument('--archives', action='store_true')
    args = parser.parse_args()
    for target in TARGETS:
        windows = target.startswith('Windows')
        stage = BUILD / args.stage_root / target
        base = stage / ('Shiying' if windows else '拾影.app')
        app = base / ('app' if windows else 'Contents/Resources/app')
        for name in APP_FILES:
            assert (app / name).read_bytes() == (ROOT / name).read_bytes(), name
        privacy(base)
        if windows:
            check_pe(base)
        else:
            check_macos(base, target.split('-')[-1])
        if args.archives:
            archive = DIST / f'Shiying-{VERSION}-{target}.{"zip" if windows else "dmg"}'
            if windows:
                with zipfile.ZipFile(archive) as z:
                    assert not z.testzip()
                    files = {f.relative_to(stage).as_posix(): f for f in base.rglob('*') if f.is_file()}
                    assert set(z.namelist()) == set(files)
                    for name, path in files.items():
                        assert hashlib.sha256(z.read(name)).digest() == hashlib.sha256(path.read_bytes()).digest(), name
            else:
                subprocess.run(['hdiutil', 'verify', str(archive)], check=True, stdout=subprocess.DEVNULL)
            print(archive.name, 'archive OK')


if __name__ == '__main__':
    main()

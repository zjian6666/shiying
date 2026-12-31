"""Build isolated desktop bundles from locally prepared, architecture-specific dependencies.

This script always starts with an explicit source list. It never recursively copies
the working directory, user profiles, caches or local download history.
"""
from __future__ import annotations

import argparse
import hashlib
import os
from pathlib import Path
import plistlib
import re
import shutil
import subprocess
import tarfile
import zipfile

ROOT = Path(__file__).resolve().parents[1]
BUILD, DIST = ROOT / 'build', ROOT / 'dist'
CACHE = BUILD / 'cache'
DEPS = BUILD / 'deps'
NATIVE = BUILD / 'native'
SITE = BUILD / 'venv/lib/python3.12/site-packages'
VERSION = re.search(r"^VERSION = '([^']+)'", (ROOT / 'server.py').read_text('utf-8'), re.M)[1]
APP_FILES = ('server.py', 'sources.py', 'transfer.py', 'web/index.html', 'web/app.js', 'web/style.css',
             'web/assets/mark.svg', 'web/assets/Manrope.ttf', 'web/assets/FONT-LICENSE.txt')
TARGETS = ('macOS-arm64', 'macOS-x86_64', 'Windows-x64')
HASHES = {
    'GPL-3.0.txt': '3972dc9744f6499f0f9b2dbf76696f2ae7ad8af9b23dde66d6af86c9dfb36986',
    'python-3.14.11-embed-amd64.zip': '52b9775fe08eb7344068fb2ea161482cd78fdccbbe921603271cd60aaaec5964',
    'webview2.zip': 'a570cb0767db31c525040c4f889aa32cedbd71ff92d5fc2e0e98b85f9530d44b',
    'node-v24.24.0-darwin-arm64.tar.gz': 'a729e07b7a04780eaf657544ab0a6d6c25a64a06f835cbc4caf50d9fe4126e14',
    'node-v24.24.0-darwin-x64.tar.gz': '584e8ea7a28ae61bd74d550c23883026b6febf7c0def35588a0ff62128875272',
    'node-v24.24.0-win-x64.zip': '97cde0e6f2bfc44422cdb37ea507ca06f257b8bd70852ee532d44684e46561fc',
}


def artifact(name):
    path = CACHE / name
    with path.open('rb') as f:
        if hashlib.file_digest(f, 'sha256').hexdigest() != HASHES[name]:
            raise ValueError(f'Unexpected SHA-256 for {name}')
    return path


def copy(src, dst):
    dst.parent.mkdir(parents=True, exist_ok=True)
    if src.is_symlink():
        raise ValueError(f'Unexpected symlink {src}')
    shutil.copyfile(src, dst)
    dst.chmod(0o755 if os.access(src, os.X_OK) else 0o644)


def filtered_tree(src, dest):
    for path in src.rglob('*'):
        rel = path.relative_to(src)
        if set(rel.parts) & {'__pycache__', 'SelfTest', 'tests', 'test', 'idlelib', 'tkinter', 'ensurepip',
                            'config-3.12-darwin', 'site-packages', '.git'}:
            continue
        if path.name in ('.DS_Store', 'direct_url.json', 'REQUESTED') or path.name.startswith('_tkinter.'):
            continue
        if path.is_file() and path.suffix not in {'.pyc', '.pyo', '.log', '.pth', '.a', '.o', '.part'}:
            copy(path, dest / rel)


def packages(src, dest):
    for p in src.iterdir():
        if p.name in ('__pycache__', 'pip', 'bin', 'share') or p.name.startswith(('.', 'pip-')):
            continue
        if p.is_dir():
            filtered_tree(p, dest / p.name)
        elif p.suffix in ('.py', '.pyd', '.so', '.dll'):
            copy(p, dest / p.name)
    if not (dest / 'socks.py').exists():
        for module in ('socks.py', 'sockshandler.py'):
            copy(SITE / module, dest / module)
        license_dir = next(SITE.glob('PySocks-*.dist-info'))
        filtered_tree(license_dir, dest / license_dir.name)


def network_packages(src, dest):
    for p in src.iterdir():
        if p.name.startswith(('cffi', '_cffi_backend', 'curl_cffi', 'pycparser')):
            if p.is_dir():
                filtered_tree(p, dest / p.name)
            else:
                copy(p, dest / p.name)


def app_files(app):
    for path in APP_FILES:
        copy(ROOT / path, app / path)
    for path in ('selfcheck.py', 'ThirdParty.txt'):
        copy(ROOT / 'desktop' / path, app / path)
    copy(next(SITE.glob('mutagen-*/licenses/COPYING')), app / 'licenses/GPL-2.0.txt')
    gpl = artifact('GPL-3.0.txt')
    if b'Version 3, 29 June 2007' not in gpl.read_bytes():
        raise ValueError('Invalid GNU GPL text')
    copy(gpl, app / 'licenses/GPL-3.0.txt')


def stage_mac(stage, arch):
    bundle = stage / '拾影.app'
    contents = bundle / 'Contents'
    resources = contents / 'Resources'
    app = resources / 'app'
    py = app / 'runtime/python'
    node = app / 'runtime/node'
    intel = arch == 'x86_64'
    source = ROOT / ('runtime-Intel备份' if intel else 'runtime') / 'python'
    if not py.exists():
        copy(source / 'bin/python3.12', py / 'bin/python3.12')
        # The standalone programs embed libpython. Their only dynamic dependencies
        # are the OS libraries, verified as part of the Mach-O inspection.
        filtered_tree(source / 'lib/python3.12', py / 'lib/python3.12')
        packages(DEPS / 'intel' if intel else SITE, py / 'lib/python3.12/site-packages')
    if intel and (DEPS / 'http-intel').exists():
        network_packages(DEPS / 'http-intel', py / 'lib/python3.12/site-packages')
    elif not intel:
        network_packages(SITE, py / 'lib/python3.12/site-packages')
    if not (node / 'bin/node').exists():
        basename = 'node-v24.24.0-darwin-' + ('x64' if intel else 'arm64')
        with tarfile.open(artifact(basename + '.tar.gz'), 'r:gz') as tar:
            for name in ('bin/node', 'LICENSE'):
                target = node / name
                target.parent.mkdir(parents=True, exist_ok=True)
                with tar.extractfile(basename + '/' + name) as f:
                    target.write_bytes(f.read())
        (node / 'bin/node').chmod(0o755)
    app_files(app)
    copy(NATIVE / 'Shiying.icns', resources / 'Shiying.icns')
    copy(NATIVE / ('Shiying-' + arch), contents / 'MacOS/Shiying')
    properties = dict(CFBundleName='拾影', CFBundleDisplayName='拾影', CFBundleExecutable='Shiying',
                      CFBundleShortVersionString=VERSION, CFBundleVersion=VERSION, CFBundleDevelopmentRegion='zh_CN',
                      CFBundleIdentifier='io.github.zjian6666.shiying', CFBundlePackageType='APPL',
                      CFBundleIconFile='Shiying.icns', NSHighResolutionCapable=True, LSMinimumSystemVersion='13.5',
                      LSApplicationCategoryType='public.app-category.utilities',
                      NSAppTransportSecurity={'NSAllowsLocalNetworking': True},
                      NSDownloadsFolderUsageDescription='将选中的视频和音频保存到下载目录。',
                      NSDocumentsFolderUsageDescription='将选中的视频和音频保存到你选择的目录。',
                      NSDesktopFolderUsageDescription='将选中的视频和音频保存到你选择的目录。')
    with (contents / 'Info.plist').open('wb') as out:
        plistlib.dump(properties, out)
    for p in (py / 'bin/python3.12', node / 'bin/node',
              next(py.glob('lib/python3.12/site-packages/imageio_ffmpeg/binaries/ffmpeg-*'))):
        p.chmod(0o755)
        if subprocess.run(['codesign', '--verify', str(p)], stderr=subprocess.DEVNULL).returncode:
            subprocess.run(['codesign', '--force', '--sign', '-', str(p)], check=True)
    subprocess.run(['codesign', '--force', '--deep', '--sign', '-', str(bundle)], check=True)
    subprocess.run(['codesign', '--verify', '--deep', '--strict', str(bundle)], check=True)
    applications = stage / 'Applications'
    if not applications.is_symlink():
        applications.symlink_to('/Applications', target_is_directory=True)
    return bundle


def stage_windows(stage):
    base = stage / 'Shiying'
    app = base / 'app'
    py = app / 'python'
    if not py.exists():
        with zipfile.ZipFile(artifact('python-3.14.11-embed-amd64.zip')) as z:
            for f in z.namelist():
                if '/' in f or '\\' in f or f == 'python314._pth':
                    continue
                if f.endswith(('.dll', '.pyd', '.zip', '.txt')) or f == 'python.exe':
                    z.extract(f, py)
        (py / 'python314._pth').write_bytes(b'python314.zip\r\n.\r\nsite-packages\r\n..\r\n')
        packages(DEPS / 'win', py / 'site-packages')
    if (DEPS / 'http-win').exists():
        network_packages(DEPS / 'http-win', py / 'site-packages')
    node = app / 'runtime/node'
    if not (node / 'bin/node.exe').exists():
        (node / 'bin').mkdir(exist_ok=True, parents=True)
        with zipfile.ZipFile(artifact('node-v24.24.0-win-x64.zip')) as z:
            for name, dest in [('node.exe', 'bin/node.exe'), ('LICENSE', 'LICENSE')]:
                (node / dest).write_bytes(z.read('node-v24.24.0-win-x64/' + name))
    app_files(app)
    with zipfile.ZipFile(artifact('webview2.zip')) as z:
        for src, dest in [('build/native/x64/WebView2Loader.dll', base / 'WebView2Loader.dll'),
                          ('LICENSE.txt', app / 'licenses/WebView2-LICENSE.txt'),
                          ('NOTICE.txt', app / 'licenses/WebView2-NOTICE.txt')]:
            dest.write_bytes(z.read(src))
    copy(NATIVE / 'Shiying.exe', base / 'Shiying.exe')
    (base / 'SelfCheck.cmd').write_bytes((ROOT / 'desktop/SelfCheck.cmd').read_text('utf-8').replace('\n', '\r\n').encode('utf-8'))
    (base / 'README.txt').write_text(
        '拾影 Shiying ' + VERSION + ' · Windows 10/11 x64\n\n'
        '请先完整解压到本机文件夹，双击 Shiying.exe。无需另装 Python、Node 或 FFmpeg。\n'
        '请保留 app 文件夹和 WebView2Loader.dll。未安装 WebView2 时会使用本机浏览器。\n'
        '如启动失败，双击 SelfCheck.cmd 运行离线自检。请勿把 Cookie 或原始分享参数发送给他人。\n'
        '下载默认保存在系统下载文件夹中的「拾影」。请仅下载你有权保存的内容。\n\n'
        'Extract the entire folder before launching Shiying.exe. Keep app and WebView2Loader.dll together.\n'
        'SelfCheck.cmd runs an offline diagnostic. Your files go to Downloads by default.\n'
        'Only download content you own or have permission to save.\n', encoding='utf-8-sig', newline='\r\n')
    return base


def validate_files(base):
    count = 0
    private = {'data', 'cookies.txt', 'settings.json', 'history.json', '.env', '__pycache__', '.git', '.DS_Store'}
    for p in base.rglob('*'):
        if p.is_symlink() or p.name in private or p.suffix in ('.part', '.log', '.mp4', '.mp3', '.mov', '.pyc'):
            raise ValueError(f'Unexpected package entry {p}')
        if not p.is_file():
            continue
        count += 1
        if p.stat().st_size <= 4 * 1024 * 1024 and str(Path.home()).encode() in p.read_bytes():
            raise ValueError(f'Local user path found in {p}')
    print(base.name, count, 'files inspected', flush=True)


def package(target, base):
    output = DIST / ('Shiying-' + VERSION + '-' + target)
    DIST.mkdir(exist_ok=True)
    if target.startswith('macOS'):
        subprocess.run(['hdiutil', 'create', '-ov', '-fs', 'HFS+', '-format', 'UDZO',
                        '-volname', '拾影 ' + VERSION, '-srcfolder', str(base.parent), str(output) + '.dmg'], check=True)
        subprocess.run(['hdiutil', 'verify', str(output) + '.dmg'], check=True)
    else:
        path = Path(str(output) + '.zip')
        with zipfile.ZipFile(path, 'w', zipfile.ZIP_DEFLATED, compresslevel=6) as z:
            for p in sorted(base.rglob('*')):
                if p.is_file():
                    z.write(p, p.relative_to(base.parent).as_posix())
        with zipfile.ZipFile(path) as z:
            if z.testzip():
                raise RuntimeError('Bad ZIP CRC')
        print(path, 'CRC OK')


if __name__ == '__main__':
    cli = argparse.ArgumentParser()
    cli.add_argument('targets', nargs='+', choices=TARGETS)
    cli.add_argument('--package', action='store_true', help='Also write final releases to dist/')
    cli.add_argument('--stage-root', default='stage')
    args = cli.parse_args()
    for target in args.targets:
        stage = BUILD / args.stage_root / target
        if not stage.resolve().is_relative_to(BUILD):
            raise ValueError('Staging must stay inside build/')
        base = stage_windows(stage) if target.startswith('Windows') else stage_mac(stage, target.split('-')[-1])
        validate_files(base)
        if args.package:
            package(target, base)

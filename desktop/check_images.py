"""Mount our own release images read-only, compare all files, and start the native host."""
import hashlib
from pathlib import Path
import platform
import subprocess
import tempfile

from package import BUILD, DIST, VERSION


def digest(f):
    with f.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').digest()


def check(arch):
    target = 'macOS-' + arch
    image = DIST / f'Shiying-{VERSION}-{target}.dmg'
    staged = BUILD / 'stage' / target / '拾影.app'
    with tempfile.TemporaryDirectory(dir=BUILD, prefix='image-') as tmp:
        mount = Path(tmp) / 'mount'
        mount.mkdir()
        subprocess.run(['hdiutil', 'attach', '-readonly', '-nobrowse', '-noautoopen',
                        '-mountpoint', str(mount), str(image)], check=True, stdout=subprocess.DEVNULL)
        try:
            app = mount / '拾影.app'
            assert (mount / 'Applications').readlink() == Path('/Applications')
            subprocess.run(['codesign', '--verify', '--deep', '--strict', str(app)], check=True)
            files = sorted(p.relative_to(app) for p in app.rglob('*') if p.is_file())
            assert files == sorted(p.relative_to(staged) for p in staged.rglob('*') if p.is_file())
            for relative in files:
                a, b = staged / relative, app / relative
                assert digest(a) == digest(b), relative
                assert a.stat().st_mode & 0o111 == b.stat().st_mode & 0o111, relative
            print(target, 'verified', len(files), 'mounted files and executable modes', flush=True)
            if arch == platform.machine():
                resources = app / 'Contents/Resources/app'
                subprocess.run([resources / 'runtime/python/bin/python3.12', '-E', '-s', '-B', '-X', 'utf8',
                                resources / 'selfcheck.py'], check=True, timeout=80)
                result = subprocess.run([app / 'Contents/MacOS/Shiying', '--smoke-test', str(Path(tmp) / 'local')],
                                        check=True, timeout=60, stdout=subprocess.PIPE, text=True)
                print(result.stdout.strip())
                assert 'WKWebView OK' in result.stdout
        finally:
            subprocess.run(['hdiutil', 'detach', str(mount)], check=True)


if __name__ == '__main__':
    for arch in ('arm64', 'x86_64'):
        check(arch)

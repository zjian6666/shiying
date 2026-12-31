"""Assemble the portable source tree and checksums from explicit file lists."""
from __future__ import annotations

from pathlib import Path
import hashlib
import zipfile

from package import APP_FILES, DIST, ROOT, TARGETS, VERSION

FILES = (
    '.gitignore', 'README.md', 'README.en.md', 'requirements.txt', 'launcher.py',
    '使用说明.txt', '验证记录.txt', '启动拾影.command', '更新下载引擎.command',
    'docs/shiying.png', 'docs/RELEASE-2.0.0.md',
    *APP_FILES,
    'desktop/BUILD.md', 'desktop/EventToken.h', 'desktop/SelfCheck.cmd', 'desktop/ThirdParty.txt',
    'desktop/build_native.py', 'desktop/check_images.py', 'desktop/icons.cjs', 'desktop/mac.m',
    'desktop/package.py', 'desktop/packages.lock', 'desktop/prepare.py', 'desktop/release.py',
    'desktop/selfcheck.py', 'desktop/verify.py', 'desktop/windows.c', 'desktop/windows.manifest',
    'desktop/windows.rc',
    'tests/check_public.py', 'tests/run_packaged.py', 'tests/test_core.py', 'tests/test_transfer.py', 'tests/ui.cjs',
)


def sha256(file):
    with file.open('rb') as f:
        return hashlib.file_digest(f, 'sha256').hexdigest()


def main():
    DIST.mkdir(exist_ok=True)
    artifacts = []
    for target in TARGETS:
        ext = 'zip' if target.startswith('Windows') else 'dmg'
        artifact = DIST / f'Shiying-{VERSION}-{target}.{ext}'
        if not artifact.is_file():
            raise FileNotFoundError(artifact)
        artifacts.append(artifact)
    source = DIST / f'Shiying-{VERSION}-Source.zip'
    prefix = f'shiying-{VERSION}/'
    with zipfile.ZipFile(source, 'w', zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        for name in FILES:
            path = ROOT / name
            if not path.is_file() or path.is_symlink():
                raise ValueError(name)
            data = path.read_bytes()
            if any(v in data for v in (str(ROOT).encode(), str(Path.home()).encode())):
                raise ValueError(f'Private path in {name}')
            item = zipfile.ZipInfo.from_file(path, prefix + name, strict_timestamps=False)
            item.create_system = 3
            item.external_attr = (0o100755 if name.endswith('.command') else 0o100644) << 16
            z.writestr(item, data, compress_type=zipfile.ZIP_DEFLATED, compresslevel=9)
    with zipfile.ZipFile(source) as z:
        assert not z.testzip()
        assert len(z.namelist()) == len(set(FILES))
        for name in FILES:
            assert z.read(prefix + name) == (ROOT / name).read_bytes()
    artifacts.append(source)
    for origin, copy in [('使用说明.txt', '安装与使用说明.txt'), ('验证记录.txt', '验证记录.txt')]:
        target = DIST / copy
        target.write_text((ROOT / origin).read_text(encoding='utf-8'), encoding='utf-8-sig')
        artifacts.append(target)
    sums = ''.join(f'{sha256(path)}  {path.name}\n' for path in artifacts)
    (DIST / 'SHA256SUMS.txt').write_text(sums, encoding='utf-8')
    print('Verified source archive with', len(FILES), 'files. Wrote checksums for', len(artifacts), 'deliverables.')


if __name__ == '__main__':
    main()

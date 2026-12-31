"""Compile the small native hosts on an Apple Silicon build machine."""
from __future__ import annotations

import os
from pathlib import Path
import subprocess

from package import BUILD, DEPS, NATIVE, ROOT

env = dict(os.environ)
env.update(CLANG_MODULE_CACHE_PATH=str(BUILD / 'clang'), ZIG_GLOBAL_CACHE_DIR=str(BUILD / 'zig-global'),
           ZIG_LOCAL_CACHE_DIR=str(BUILD / 'zig-local'))
env['SDKROOT'] = subprocess.check_output(['xcrun', '--show-sdk-path'], text=True).strip()
zig = DEPS / 'tools/ziglang/zig'


def run(*cmd, **kwargs):
    return subprocess.run(cmd, env=env, cwd=ROOT, check=True, **kwargs)


def win_resources():
    obj = NATIVE / 'Shiying.obj'
    args = ['/fo', 'build/native/Shiying.obj', '/:target', 'x86_64', 'desktop/windows.rc']
    # On recent macOS SDKs, Zig's native resource compiler can fail to
    # link libSystem. Link the same cached object against the native SDK.
    local = NATIVE / 'resinator'
    if not local.exists():
        first = subprocess.run([zig, 'rc', *args], env=env, cwd=ROOT, stderr=subprocess.PIPE, text=True)
        if not first.returncode:
            return obj
        if 'undefined symbol' not in first.stderr:
            raise RuntimeError(first.stderr)
        objects = BUILD / 'zig-global/o'
        def cached(name):
            return max(objects.glob('*/' + name), key=lambda f: f.stat().st_mtime)
        run('clang', cached('resinator.o'), cached('libcompiler_rt.a'), '-o', local)
    run(local, zig.parent / 'lib', *args)
    return obj


def main():
    NATIVE.mkdir(exist_ok=True, parents=True)
    run('node', 'desktop/icons.cjs')
    run('iconutil', '--convert', 'icns', 'build/native/Shiying.iconset', '--output', 'build/native/Shiying.icns')
    for arch in ('arm64', 'x86_64'):
        run('clang', '-fobjc-arc', '-Oz', '-arch', arch, '-mmacosx-version-min=13.5',
            '-framework', 'Cocoa', '-framework', 'WebKit', 'desktop/mac.m', '-o', NATIVE / ('Shiying-' + arch))
    obj = win_resources()
    run(zig, 'cc', '-target', 'x86_64-windows-gnu', '-Os', '-s', f'-ffile-prefix-map={ROOT}=.',
        '-Wall', '-Wno-unknown-pragmas', '-Wno-macro-redefined', '-municode', '-Wl,--subsystem,windows',
        '-I', 'desktop', '-I', 'build/deps/webview/build/native/include', 'desktop/windows.c',
        obj.relative_to(ROOT), '-lole32', '-luser32', '-lgdi32', '-lshell32', '-luuid', '-o', NATIVE / 'Shiying.exe')


if __name__ == '__main__':
    main()

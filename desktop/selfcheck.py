"""Offline diagnostic, run with the bundled interpreter. No existing profiles used."""
from __future__ import annotations

import json
from pathlib import Path
import platform
import queue
import re
import subprocess
import sys
import tempfile
import threading
from urllib.request import build_opener, ProxyHandler

import brotli
import certifi
import curl_cffi
import imageio_ffmpeg
import requests
import socks
import yt_dlp
import yt_dlp_ejs
from Cryptodome.Cipher import AES
from server import Manager, VERSION, EXTRACTORS

ROOT = Path(__file__).resolve().parent
FLAGS = getattr(subprocess, 'CREATE_NO_WINDOW', 0)


def run(*cmd):
    try:
        return subprocess.check_output(cmd, stderr=subprocess.STDOUT, timeout=25, creationflags=FLAGS)
    except subprocess.CalledProcessError as exc:
        print(exc.output.decode('utf-8', 'replace')[-1800:], file=sys.stderr)
        raise


def check_api(tmp):
    flags = ['-I'] if sys.platform == 'win32' else ['-E', '-s']
    with subprocess.Popen([sys.executable, *flags, '-B', '-u', '-X', 'utf8', str(ROOT / 'server.py'),
                           '--desktop', '--data-dir', str(tmp / 'test-data'), '--downloads', str(tmp / '测试下载')],
                          cwd=ROOT, stdin=subprocess.PIPE, stdout=subprocess.PIPE, creationflags=FLAGS) as proc:
        try:
            answer = queue.Queue()
            threading.Thread(target=lambda: answer.put(proc.stdout.readline()), daemon=True).start()
            url = answer.get(timeout=45).decode('ascii').strip()
            if not re.fullmatch(r'http://127\.0\.0\.1:\d+', url):
                raise RuntimeError('Could not start the local server')
            client = build_opener(ProxyHandler({}))

            def get(path):
                with client.open(url + path, timeout=10) as r:
                    return r.read()

            status = json.loads(get('/api/status'))
            if status['version'] != VERSION or not all(status[k] for k in ('desktop', 'node', 'ffmpeg')):
                raise RuntimeError('Local engine initialization failed')
            if status['concurrency'] != 50 or status['max_connections'] != 16 or json.loads(get('/api/jobs'))['jobs']:
                raise RuntimeError('Unexpected test queue configuration')
            if b'__SESSION_TOKEN__' in get('/') or b'engine-state' not in get('/app.js') or b'.composer' not in get('/style.css'):
                raise RuntimeError('UI assets not found')
            print('Local service, preferences, UI assets and empty queue    OK')
        finally:
            proc.stdin.close()
            try:
                proc.wait(timeout=8)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()
        if proc.returncode:
            raise RuntimeError('Local service did not shut down correctly')


def main():
    print('Shiying', VERSION, '| Python', platform.python_version(), platform.system(), platform.machine())
    print('yt-dlp', yt_dlp.version.__version__, '|', EXTRACTORS, 'extractors')
    if not all([Path(certifi.where()).exists(), AES, brotli, requests, socks, yt_dlp_ejs, curl_cffi]):
        raise RuntimeError('Missing Python packages')
    with tempfile.TemporaryDirectory(prefix='shiying-check-') as tmp:
        temp = Path(tmp)
        manager = Manager(temp / 'private', desktop=True)
        try:
            print('Node', run(manager.node, '--version').decode().strip())
            print(run(manager.ffmpeg, '-version').splitlines()[0].decode('utf-8', 'replace')[:105])
            with yt_dlp.YoutubeDL({'quiet': True, 'cachedir': False, 'js_runtimes': {'node': {'path': manager.node}}}) as dl:
                for key in ('Youtube', 'Douyin', 'BiliBili', 'Twitter', 'XiaoHongShu'):
                    if not dl.get_info_extractor(key):
                        raise RuntimeError('Missing extractor ' + key)
            check_api(temp)
            clip = temp / '自检样片.mp4'
            run(manager.ffmpeg, '-nostdin', '-loglevel', 'error', '-f', 'lavfi', '-i',
                'color=red:s=160x96:r=10', '-t', '0.5', '-c:v', 'libx264', '-y', clip)
            run(manager.ffmpeg, '-nostdin', '-xerror', '-loglevel', 'error', '-i', clip, '-f', 'null', '-')
            print('Offline test clip encoding and decoding                OK')
        finally:
            manager.close()
    print('All offline checks passed.')


if __name__ == '__main__':
    main()

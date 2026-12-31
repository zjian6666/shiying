"""Local integration tests, using synthetic pictures and a 440 Hz test tone.

No public site, credentials or real user media are used. Only this temporary
fixture's exact loopback origin is made available to the test process.
"""
from __future__ import annotations

from collections import Counter
from contextlib import ExitStack
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
import threading
import time
import unittest
from unittest.mock import patch
from urllib.parse import urlsplit

import imageio_ffmpeg
import requests
import yt_dlp
import server
import sources
import transfer
from server import Manager, Handler, TOKEN, ACTIVE
from transfer import MIB
from test_core import wait_for, add_cleanup

FFMPEG = imageio_ffmpeg.get_ffmpeg_exe()


def ffmpeg(*args, cwd=None):
    cmd = [FFMPEG, '-hide_banner', '-nostdin', '-loglevel', 'error', '-y', *map(str, args)]
    result = subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, cwd=cwd, timeout=60)
    if result.returncode:
        raise AssertionError(result.stderr.decode('utf-8', 'replace')[-1400:] or f'FFmpeg exited with {result.returncode}')
    return result


class Origin(ThreadingHTTPServer):
    request_queue_size = 180
    daemon_threads = True

    def __init__(self, files):
        self.files = files
        super().__init__(('127.0.0.1', 0), Serve)
        self.url = 'http://127.0.0.1:' + str(self.server_port)
        self.lock = threading.Lock()
        self.reset()

    def reset(self):
        with self.lock:
            self.requests = Counter()
            self.starts = []
            self.active = self.peak = self.bytes_sent = 0
            self.release = threading.Event()
            self.version = 'v1'

    def handle_error(self, request, client_address):
        import sys
        if not issubclass(sys.exc_info()[0], (ConnectionError, BrokenPipeError)):
            super().handle_error(request, client_address)


class Serve(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        self.serve(False)

    def do_HEAD(self):
        self.serve(True)

    def serve(self, head):
        path = urlsplit(self.path).path.lstrip('/')
        origin = self.server
        index = path.rsplit('/', 1)[-1]
        if index not in origin.files:
            self.send_error(404)
            return
        data = origin.files[index]
        kind = {'m3u8': 'application/vnd.apple.mpegurl', 'ts': 'video/mp2t', 'm4s': 'video/iso.segment',
                'mpd': 'application/dash+xml', 'html': 'text/html; charset=utf-8',
                'flv': 'video/x-flv', 'webm': 'video/webm'}.get(index.split('.')[-1], 'video/mp4')
        start, end = 0, len(data) - 1
        range_ = re.fullmatch(r'bytes=(\d+)-(\d*)', self.headers.get('Range', ''))
        is_partial = range_ is not None and not path.startswith('ignore/')
        if is_partial:
            start, end = int(range_[1]), min(end, int(range_[2] or end))
        if start > end:
            self.send_error(416)
            return
        with origin.lock:
            origin.requests[path] += 1
            if is_partial and end > start:
                origin.starts.append(start)
        if path.startswith('reject/') and is_partial:
            self.send_error(416)
            return
        if path.startswith('limited/') and is_partial:
            self.send_error(429)
            return
        self.send_response(206 if is_partial else 200)
        self.send_header('Content-Type', kind)
        self.send_header('Content-Length', str(end - start + 1))
        self.send_header('Accept-Ranges', 'bytes')
        version = origin.version
        if path.startswith('change/') and is_partial and end > start:
            version = 'v2'
        self.send_header('ETag', '"' + version + '"')
        if is_partial:
            delta = int(path.startswith('wrong/') and end > start)
            self.send_header('Content-Range', f'bytes {start+delta}-{end}/{len(data)}')
        self.end_headers()
        if head:
            return
        # The first GenericIE request reads only the start of each media file.
        # Wait for the real Range requests, then hold all 50 jobs in-flight.
        hold = path.startswith('batch/') and is_partial and end > start
        with origin.lock:
            origin.active += 1
            origin.peak = max(origin.active, origin.peak)
        try:
            if hold:
                origin.release.wait(40)
            for offset in range(start, end+1, 65536):
                chunk = data[offset:min(offset + 65536, end+1)]
                if path.startswith(('paced/', 'interrupt/')):
                    time.sleep(.008 if path.startswith('paced/') else .018)
                self.wfile.write(chunk)
                with origin.lock:
                    origin.bytes_sent += len(chunk)
        except (ConnectionError, BrokenPipeError):
            pass
        finally:
            with origin.lock:
                origin.active -= 1


class LocalMedia(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.resources = ExitStack()
        cls.addClassCleanup(cls.resources.close)
        root = Path(cls.resources.enter_context(tempfile.TemporaryDirectory()))
        sample = root / 'sample.mp4'
        ffmpeg('-f', 'lavfi', '-i', 'testsrc2=size=320x180:rate=24',
               '-f', 'lavfi', '-i', 'sine=frequency=440:sample_rate=44100', '-t', 6,
               '-c:v', 'libx264', '-preset', 'ultrafast', '-g', 24, '-crf', 16,
               '-c:a', 'aac', '-movflags', '+faststart', sample)
        ffmpeg('-i', sample, '-c', 'copy', '-hls_time', 1, '-hls_list_size', 0,
               '-hls_segment_filename', 'part%02d.ts', 'playlist.m3u8', cwd=root)
        ffmpeg('-i', sample, '-c', 'copy', '-seg_duration', 1, '-use_template', 1,
               '-use_timeline', 1, '-f', 'dash', 'split.mpd', cwd=root)
        ffmpeg('-i', sample, '-t', 1, '-c:v', 'libvpx-vp9', '-deadline', 'realtime', '-cpu-used', 8,
               '-c:a', 'libopus', root / 'movie.webm')
        ffmpeg('-i', sample, '-t', 1, '-c:v', 'flv', '-an', root / 'legacy.flv')
        files = {f.name: f.read_bytes() for f in root.iterdir()}
        # A deterministic non-repeating payload detects missing or reordered blocks.
        files['large.mp4'] = b''.join(i.to_bytes(4, 'little') * 16384 for i in range(256)) + b'end'
        files['batch.mp4'] = files['large.mp4'][:2 * MIB + 1001]
        files['embed.html'] = b'<html><title>Embedded</title><body><video data-src="/sample.mp4"></video></body></html>'
        files['master.m3u8'] = (b'#EXTM3U\n#EXT-X-STREAM-INF:BANDWIDTH=1000000,RESOLUTION=640x360\nplaylist.m3u8\n'
                                b'#EXT-X-STREAM-INF:BANDWIDTH=3600000,RESOLUTION=3840x2160\nexcluded.m3u8\n')
        files['embedded-hls.html'] = b'<title>Adaptive</title><video data-hls="/master.m3u8"></video>'
        files['embedded-dash.html'] = (b'<title>Adaptive</title><video><source data-lazy-src="/split.mpd" '
                                       b'type="application/dash+xml"></video>')
        files['embedded-ref.html'] = (b'<script type="application/ld+json">{"@type":"VideoObject",'
                                      b'"embedUrl":"/embed.html"}</script>')
        files['dead-manifest.html'] = b'<title>Expired</title><video data-dash="/missing.mpd"></video>'
        cls.origin = Origin(files)
        cls.url = cls.origin.url
        thread = threading.Thread(target=cls.origin.serve_forever, daemon=True)
        thread.start()
        cls.resources.callback(cls.origin.server_close)
        cls.resources.callback(cls.origin.shutdown)
        cls.resources.enter_context(patch.dict(os.environ, {'NO_PROXY': '127.0.0.1,localhost', 'no_proxy': '127.0.0.1,localhost'}))
        original = sources.validate_url

        def validate(value, resolve=False):
            if isinstance(value, str) and value.startswith(cls.url + '/'):
                return value
            return original(value, resolve)
        for mod in (server, transfer, sources):
            cls.resources.enter_context(patch.object(mod, 'validate_url', validate))

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.m = Manager(self.tmp.name, ffmpeg=FFMPEG)
        add_cleanup(self, self.m)
        self.addCleanup(lambda: self.origin.release.set())
        wait_for(lambda: not self.origin.active)
        self.origin.reset()

    def submit(self, path, *, lanes=16, parse=False, mode='video', container='original'):
        result = self.m.add([self.url + '/' + path], dict(mode=mode, connections=lanes, container=container), parse)
        self.assertTrue(result['ids'])
        return result['ids'][0]

    def finish(self, jid, expected='completed', timeout=45):
        wait_for(lambda: self.m.jobs[jid]['status'] not in ACTIVE and jid not in self.m.running, timeout)
        job = self.m.jobs[jid]
        self.assertEqual(job['status'], expected, f"{job['error']} / {job['detail']}")
        if expected == 'completed':
            self.assertIsNotNone(self.m.file_for(jid))
        return job

    def verify(self, jid, expected='large.mp4'):
        actual = self.m.file_for(jid).read_bytes()
        self.assertEqual(len(actual), len(self.origin.files[expected]))
        self.assertEqual(hashlib.sha256(actual).digest(), hashlib.sha256(self.origin.files[expected]).digest())

    def test_range_speed_and_hash(self):
        results = []
        for lanes in (1, 16):
            self.origin.reset()
            start = time.perf_counter()
            jid = self.submit('paced/large.mp4', lanes=lanes)
            job = self.finish(jid)
            elapsed = time.perf_counter() - start
            self.verify(jid)
            results.append(elapsed)
            print(f'  {lanes} lanes, 16 MiB, {elapsed:.3f} s, {16/elapsed:.2f} MiB/s, '
                  f'peak {self.origin.peak} responses, {job["transport"]}, hash OK', flush=True)
            self.assertEqual(job['lanes'], lanes)
        self.assertLess(results[1], results[0])

    def test_range_grows_as_competing_tasks_finish(self):
        with patch.object(self.m, 'contenders', return_value=50) as competing:
            jid = self.submit('interrupt/large.mp4', lanes=16)
            wait_for(lambda: self.m.jobs[jid]['lanes'] == 3)
            competing.return_value = 1
            job = self.finish(jid)
            self.assertEqual(job['lanes'], 16)
            self.verify(jid)
            self.assertEqual(self.m.budget._free, transfer.EXTRA_LANES)

    def test_invalid_ranges_fall_back_to_one_stream(self):
        for route in ('ignore', 'wrong', 'change', 'reject'):
            with self.subTest(route=route):
                jid = self.submit(f'{route}/large.mp4')
                job = self.finish(jid)
                self.assertEqual(job['transport'], 'HTTP')
                self.assertEqual(job['lanes'], 1)
                self.verify(jid)
                self.assertFalse(any(self.m.file_for(jid).parent.glob('*.ranges*')))

    def test_rate_limit_does_not_trigger_another_download(self):
        jid = self.submit('limited/large.mp4')
        job = self.finish(jid, 'failed')
        self.assertIn('限制请求频率', job['error'])
        # Generic extraction and one Range probe only, with no fallback GET.
        self.assertEqual(self.origin.requests['limited/large.mp4'], 2)
        self.assertIsNone(self.m.file_for(jid))

    def test_pause_and_checkpoint(self):
        self.m.settings({'connections': 4}, 50)
        jid = self.submit('interrupt/large.mp4', lanes=4)
        wait_for(lambda: self.m.jobs[jid]['downloaded'] >= 8 * MIB)
        self.m.action(jid, 'pause')
        self.finish(jid, 'paused')
        resume = next((self.m.downloads / jid).glob('*.ranges.json'))
        complete = set(json.loads(resume.read_text())['finished'])
        self.assertTrue(complete)
        wait_for(lambda: not self.origin.active)
        self.origin.reset()
        self.m.action(jid, 'resume')
        self.finish(jid)
        self.verify(jid)
        self.assertFalse(resume.exists())
        self.assertLess(self.origin.bytes_sent, len(self.origin.files['large.mp4']))
        print('  checkpoints retained', len(complete), 'blocks, remaining bytes served', self.origin.bytes_sent, flush=True)

    def test_checkpoint_version_change(self):
        self.m.settings({'connections': 4}, 50)
        jid = self.submit('interrupt/large.mp4', lanes=4)
        wait_for(lambda: self.m.jobs[jid]['downloaded'] >= 6 * MIB)
        self.m.action(jid, 'pause')
        self.finish(jid, 'paused')
        wait_for(lambda: not self.origin.active)
        self.origin.reset()
        self.origin.version = 'changed'
        self.m.action(jid, 'resume')
        self.finish(jid)
        self.verify(jid)
        self.assertGreaterEqual(self.origin.bytes_sent, len(self.origin.files['large.mp4']))

    def test_50_simultaneous_transfers(self):
        urls = [self.url + '/batch/' + str(i) + '/batch.mp4' for i in range(50)]
        ids = self.m.add(urls, {'container': 'original', 'connections': 4})['ids']
        def all_transferring():
            return all(self.m.jobs[j]['status'] == 'downloading' for j in ids) or any(
                self.m.jobs[j]['status'] == 'failed' for j in ids)
        try:
            wait_for(all_transferring, 35)
            running = sum(self.m.jobs[j]['status'] == 'downloading' for j in ids)
            self.assertEqual(running, 50, str(next((self.m.jobs[j]['detail'] for j in ids
                                                    if self.m.jobs[j]['status'] == 'failed'), '')))
            wait_for(lambda: self.origin.active >= 50, 10)
            print('  actual downloading jobs', running, 'simultaneous responses', self.origin.active, flush=True)
        finally:
            self.origin.release.set()
        for jid in ids:
            self.finish(jid)
            self.verify(jid, 'batch.mp4')
        print('  all 50 payloads passed SHA-256 verification', flush=True)

    def test_hls_and_dash_mux(self):
        for route, kind in [('playlist.m3u8', 'HLS'), ('split.mpd', 'DASH')]:
            with self.subTest(manifest=route):
                jid = self.submit(route, container='mp4')
                job = self.finish(jid)
                result = self.m.file_for(jid)
                self.assertEqual(result.suffix, '.mp4')
                self.assertEqual(job['transport'], kind)
                ffmpeg('-xerror', '-i', result, '-map', '0:v:0', '-map', '0:a:0', '-f', 'null', '-')

    def test_advertised_manifests_and_player_urls(self):
        # Exercise the supplemental reader even when the primary yt-dlp
        # extractor learns one of these HTML patterns in a future release.
        primary = transfer.MediaEngine.extract_info

        def without_inline_reader(engine, url, *args, **kwargs):
            if url.endswith(('embedded-hls.html', 'embedded-dash.html', 'embedded-ref.html', 'dead-manifest.html')):
                raise yt_dlp.utils.DownloadError('Unsupported URL')
            return primary(engine, url, *args, **kwargs)

        with patch.object(transfer.MediaEngine, 'extract_info', without_inline_reader):
            for route, kind in [('embedded-hls.html', 'HLS'), ('embedded-dash.html', 'DASH'),
                                ('embedded-ref.html', 'HTTP')]:
                with self.subTest(route=route):
                    jid = self.submit(route, container='mp4', parse=True)
                    info = self.finish(jid, 'ready')
                    if kind == 'HLS':
                        self.assertEqual(info['resolution'], '640 × 360')
                    self.m.action(jid, 'download')
                    job = self.finish(jid)
                    if kind != 'HTTP':
                        self.assertEqual(job['transport'], kind)
                    result = self.m.file_for(jid)
                    self.assertEqual(result.suffix, '.mp4')
                    ffmpeg('-xerror', '-i', result, '-map', '0:v:0', '-map', '0:a:0', '-f', 'null', '-')
            self.assertEqual(self.origin.requests['excluded.m3u8'], 0)
            jid = self.submit('dead-manifest.html')
            self.finish(jid, 'failed')
            self.assertIsNone(self.m.file_for(jid))

    def test_mp3_and_remux(self):
        for route, mode, extension in [('sample.mp4', 'audio', '.mp3'), ('movie.webm', 'video', '.mp4')]:
            with self.subTest(mode=mode):
                jid = self.submit(route, mode=mode, container='mp4')
                self.finish(jid)
                file = self.m.file_for(jid)
                self.assertEqual(file.suffix, extension)
                ffmpeg('-xerror', '-i', file, '-map', '0:a', '-f', 'null', '-')
                if mode == 'video':
                    ffmpeg('-xerror', '-i', file, '-map', '0:v', '-f', 'null', '-')

    def test_mp4_compatibility_and_recovery(self):
        for name, container in [('legacy.flv', 'mp4'), ('movie.webm', 'compatible'), ('sample.mp4', 'compatible')]:
            with self.subTest(name=name):
                jid = self.submit(name, container=container)
                job = self.finish(jid)
                self.assertTrue(job.get('transcoded'))
                file = self.m.file_for(jid)
                self.assertEqual(file.suffix, '.mp4')
                ffmpeg('-xerror', '-c:v', 'h264', '-i', file, '-map', '0:v', '-f', 'null', '-')
                if name != 'legacy.flv':
                    ffmpeg('-xerror', '-i', file, '-map', '0:a', '-f', 'null', '-')
        with patch.object(self.m, 'run_process', side_effect=RuntimeError('Disk full')):
            jid = self.submit('sample.mp4', container='compatible')
            self.finish(jid, 'failed')
            self.assertEqual(next((self.m.downloads / jid).glob('*.mp4')).read_bytes(),
                             self.origin.files['sample.mp4'])
        self.m.action(jid, 'retry')
        self.finish(jid)
        self.assertTrue(self.m.file_for(jid).stat().st_size)

    def test_select_output_after_preview(self):
        jid = self.submit('master.m3u8', parse=True)
        job = self.finish(jid, 'ready')
        self.assertEqual(job['qualities'], [2160, 360])
        for output in ({'quality': '721'}, {'proxy': ''}, {'container': 'other'}):
            with self.assertRaises(server.UserError):
                self.m.action(jid, 'download', output=output)
        self.assertEqual(job['status'], 'ready')
        self.m.action(jid, 'download', output={'quality': '360', 'container': 'compatible'})
        job = self.finish(jid)
        self.assertEqual(job['resolution'], '640 × 360')
        self.assertEqual(job['options']['quality'], '360')
        self.assertTrue(job['transcoded'])
        self.assertEqual(self.m.preferences['quality'], '1080')
        restored = Manager(self.tmp.name, ffmpeg=FFMPEG)
        add_cleanup(self, restored)
        self.assertIsNotNone(restored.file_for(jid))
        jid = self.submit('sample.mp4', parse=True)
        self.finish(jid, 'ready')
        self.m.action(jid, 'download', output={'mode': 'audio'})
        self.finish(jid)
        self.assertEqual(self.m.file_for(jid).suffix, '.mp3')

    def test_parse_then_download_and_file_access(self):
        jid = self.submit('embed.html', parse=True)
        self.finish(jid, 'ready')
        self.assertIsNone(self.m.file_for(jid))
        self.assertFalse((self.m.downloads / jid).exists())
        self.m.action(jid, 'download')
        self.finish(jid)
        self.verify(jid, 'sample.mp4')
        file = self.m.file_for(jid)
        self.m.change_directory(self.tmp.name)
        self.assertEqual(file, self.m.file_for(jid))
        self.m.clear()
        self.assertIsNone(self.m.file_for(jid))
        self.assertTrue(file.is_file())

    def test_local_api(self):
        with ThreadingHTTPServer(('127.0.0.1', 0), Handler) as httpd, requests.Session() as client:
            httpd.manager = self.m
            client.trust_env = False
            home = f'http://127.0.0.1:{httpd.server_port}'
            headers = {'X-Shiying-Token': TOKEN}
            thread = threading.Thread(target=httpd.serve_forever, daemon=True)
            thread.start()
            try:
                self.assertIn(TOKEN, client.get(home + '/', timeout=3).text)
                self.assertEqual(client.get(home + '/', headers={'Host': 'foreign.example'}, timeout=3).status_code, 403)
                self.assertEqual(client.post(home + '/api/clear', json={}, timeout=3).status_code, 403)
                self.assertEqual(client.post(home + '/api/clear', json={}, timeout=3,
                    headers={**headers, 'Origin': 'https://foreign.example'}).status_code, 403)
                result = client.post(home + '/api/batch', json={'text': self.url + '/sample.mp4'},
                                     headers=headers, timeout=3).json()
                jid = result['ids'][0]
                self.finish(jid)
                self.assertEqual(client.get(home + '/files/' + jid, timeout=5).content, self.origin.files['sample.mp4'])
                media = home + '/media/' + jid
                head = client.head(media, timeout=3)
                self.assertEqual(head.headers['Content-Type'], 'video/mp4')
                self.assertEqual(head.headers['Accept-Ranges'], 'bytes')
                for interval, section in [('bytes=0-1', slice(0, 2)), ('bytes=200-', slice(200, None)),
                                          ('bytes=-33', slice(-33, None))]:
                    res = client.get(media, headers={'Range': interval}, timeout=4)
                    self.assertEqual(res.status_code, 206)
                    self.assertEqual(res.content, self.origin.files['sample.mp4'][section])
                for wrong in ('bytes=99-1', 'bytes=-0', 'bytes=9999999999-', 'bytes=0-1,5-10'):
                    self.assertEqual(client.get(media, headers={'Range': wrong}, timeout=3).status_code, 416)
                self.assertNotIn(self.url, client.get(home + '/api/jobs', timeout=3).text)
            finally:
                httpd.shutdown()
                thread.join()


if __name__ == '__main__':
    unittest.main()

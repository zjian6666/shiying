"""Tests without network access. No user profiles or media are read."""
from __future__ import annotations

import json
from pathlib import Path
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

import yt_dlp

from server import Manager, ACTIVE, UserError, options_for, readable_error
from sources import (extract_links, validate_url, public_formats, cookies_from_text,
                     install_cookies, site_for)
from transfer import MAX_PARALLEL, EXTRA_LANES, TransferBudget, MediaEngine


def wait_for(predicate, timeout=15):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if predicate():
            return
        time.sleep(.025)
    raise AssertionError('timed out waiting for test condition')


def add_cleanup(case, manager):
    def stop():
        manager.close()
        manager.pool.shutdown(wait=True)
    case.addCleanup(stop)


class SourceTests(unittest.TestCase):
    def test_full_share_and_normalization(self):
        key = 'https://www.xiaohongshu.com/discovery/item/1234567890abcdef?source=webshare&xsec_token=example%2F%2B=&xsec_source=pc_share'
        text = ('43【3D 模型】 😆 test 😆 ' + key + '。 ' +
                'v.douyin.com/abcdef/，b23.tv/test_23，xhslink.com/a/test\n' +
                '(https://example.org/path(1).webm) https://m.bilibili.com/video/BV123/?p=3\n' +
                'https://x.com/example/status/12345/video/2?s=12&t=test\n' +
                'https://mobile.twitter.com/example/status/12345/video/2 ' +
                'https://www.iesdouyin.com/share/video/12345678/ ' +
                'https://www.douyin.com/discover?modal_id=12345678 ' +
                'cdn.example.org/stream/master.m3u8')
        links, skipped = extract_links(text)
        self.assertEqual(len(links), 9)
        self.assertEqual(skipped, 2)
        self.assertEqual(links[0], key)
        self.assertEqual(links[4], 'https://example.org/path(1).webm')
        self.assertEqual(links[5], 'https://www.bilibili.com/video/BV123?p=3')
        self.assertIn('https://x.com/example/status/12345/video/2', links)
        self.assertIn('https://www.douyin.com/video/12345678', links)
        self.assertIn('https://cdn.example.org/stream/master.m3u8', links)
        self.assertEqual(site_for('https://notx.com/path'), 'notx.com')
        self.assertEqual(site_for('https://m.youtube.com/shorts/12345'), 'YouTube')

    def test_urls_and_limits(self):
        bad = ['file:///tmp/film.mp4', 'http://localhost/film', 'http://127.1/1',
               'http://127.0.0.1:8800/video', 'http://[::1]/', 'http://10.0.0.1/1',
               'http://192.168.1.254/', 'https://example.org:5000/', 'https://a:b@example.org/',
               'https://example.local/', 'http://example.org\\@localhost/', 'javascript:void(0)']
        for v in bad:
            with self.subTest(v=v), self.assertRaises(UserError):
                validate_url(v)
        urls = ['https://example.net/' + str(i) for i in range(51)]
        self.assertEqual(len(extract_links(urls[:-1])[0]), 50)
        for value in (urls, 'no video here', None, 12, [None]):
            with self.assertRaises(UserError):
                extract_links(value)

    def test_public_html_sources(self):
        html = '''<html><head><title>Example</title>
        <meta property="og:video:secure_url" content="https://cdn.example.org/movie.mp4">
        <script type="application/ld+json">{"@graph":[{"mainEntity":{"video":{
        "@type":"VideoObject","name":"星空","contentUrl":"/movie.webm","duration":"PT2M5S",
        "width":1920,"height":1080,"thumbnailUrl":"/cover.jpeg"}}}]}</script></head>
        <video><source data-src="/movie.m3u8"><source src="file:///home/localfile"></video>
        <script>window.user = {"url":"https://example.org/tracker.js"}</script></html>'''
        data = public_formats(html, 'https://example.org/page?xsec_token=NOT_FOR_CDN', 'test')
        self.assertEqual(len(data['formats']), 3)
        self.assertEqual(data['title'], '星空')
        self.assertEqual(data['duration'], 125)
        self.assertEqual(data['thumbnail'], 'https://example.org/cover.jpeg')
        for fmt in data['formats']:
            self.assertEqual(fmt['http_headers']['Referer'], 'https://example.org/page')
        self.assertIn('m3u8_native', [f.get('protocol') for f in data['formats']])
        self.assertIsNone(public_formats('<img src="img.jpg">', 'https://www.example.org/', 'none'))

    def test_public_share_data(self):
        packet = {'loaderData': {'video': {'videoInfoRes': {'item_list': [
            {'aweme_id': '012345', 'desc': '测试', 'video': {'duration': 2300, 'width': 1080, 'height': 1920,
             'play_addr': {'url_list': ['https://cdn.example.com/test.mp4']}}}]}}}}
        result = public_formats('<script>window._ROUTER_DATA = ' + json.dumps(packet) + ';</script>',
                                'https://www.iesdouyin.com/share/video/012345/', '012345')
        self.assertEqual(result['duration'], 2.3)
        self.assertEqual(result['formats'][0]['width'], 1080)
        note = {'noteData': {'data': {'noteData': {'noteId': 'abcdef', 'title': 'A',
                 'video': {'media': {'stream': {'h264': [{'masterUrl': 'https://example.org/xhs.mp4'}]}}}}}}}
        xhs = public_formats('<script>window.__INITIAL_STATE__=' + json.dumps(note) + '</script>',
                             'https://www.xiaohongshu.com/explore/abcdef', 'abcdef')
        self.assertEqual(xhs['formats'][0]['url'], 'https://example.org/xhs.mp4')

    def test_embedded_players_and_manifests(self):
        page = 'https://example.org/article/42?token=not-for-cdn'
        markup = '''<base href="https://cdn.example.org/clips/">
            <video data-lazy-src="movie.mp4?x=1&amp;not=literal&amp;source=page"
              data-hls="master?version=2" data-dash="/movie.mpd"></video>
            <script type="application/ld+json; charset=utf-8">
                {"@type":"https://schema.org/VideoObject","width":{"value":"1280"},"height":"720px",
                "contentUrl":"movie.mp4?x=1&not=literal&source=page","embedUrl":"https://example.com/embed/42"}
            </script>'''
        data = public_formats(markup, page, 'test')
        self.assertEqual(len(data['formats']), 3)
        mp4, hls, dash = data['formats']
        self.assertEqual(mp4['url'], 'https://cdn.example.org/clips/movie.mp4?x=1&not=literal&source=page')
        self.assertEqual((mp4['width'], mp4['height']), (1280, 720))
        self.assertEqual(hls['manifest_url'], 'https://cdn.example.org/clips/master?version=2')
        self.assertEqual(dash['manifest_url'], 'https://cdn.example.org/movie.mpd')
        self.assertEqual(hls['http_headers']['Referer'], 'https://example.org/article/42')
        for tag in ('<iframe data-lazy-src="//www.youtube.com/embed/example"></iframe>',
                    '<meta name="twitter:player" content="https://www.youtube.com/embed/example">',
                    '<script type="application/ld+json">{"@type":"VideoObject",'
                    '"embedUrl":"https://www.youtube.com/embed/example"}</script>'):
            data = public_formats('<iframe src="https://example.org/ads"></iframe>' + tag, page, 'test')
            self.assertEqual(data, {'_type': 'url', 'url': 'https://www.youtube.com/embed/example'})
        bad = '''<iframe src="https://example.org/tracker"></iframe><video src="blob:test">
            <source src="http://localhost/video.mp4"></video><meta name="twitter:player" content="#top">'''
        self.assertIsNone(public_formats(bad, page, 'blocked'))
        with self.assertRaises(UserError):
            public_formats('<iframe src="https://player.vimeo.com/video/12345"></iframe>'
                           '<iframe src="https://www.youtube.com/embed/example"></iframe>', page, 'multi')

    def test_settings_validation(self):
        for val in ({'proxy': 'http://name:password@example.net:20'}, {'proxy': 'file:///etc/hosts'},
                    {'proxy': 'https://example.net'}, {'mode': 'exe'}, {'container': 'mkv'},
                    {'quality': 500}, {'connections': 0}, {'connections': True}, {'connections': 17}):
            with self.assertRaises(UserError):
                options_for(val)
        self.assertEqual(options_for({'proxy': ' socks5h://127.0.0.1:8888 '})['proxy'], 'socks5h://127.0.0.1:8888')
        self.assertIn('限制', readable_error(Exception('HTTP Error 429'))[0])
        self.assertNotIn('限制', readable_error(Exception('[BiliBili] BV42911 media missing'))[0])
        self.assertNotIn('secret', readable_error(Exception('403 https://example.org/path?xsec_token=secret'))[1])

    def test_cookies_scope_and_memory(self):
        text = ('# Netscape HTTP Cookie File\n'
                '#HttpOnly_.youtube.com\tTRUE\t/\tFALSE\t0\tid\tEXAMPLE_ONLY\n'
                '.example.net\tTRUE\t/\tTRUE\t0\tbad\tnotused\n'
                '.bilibili.com\tTRUE\t/\tTRUE\t1\texpired\tunused\n'
                '.x.com\tTRUE\t/\tTRUE\t0\tx_cookie\tsample\n')
        cookies = cookies_from_text(text)
        self.assertEqual(len(cookies), 2)
        self.assertTrue(all(c.secure for c in cookies))
        with yt_dlp.YoutubeDL({'quiet': True, 'cachedir': False}, auto_init=False) as engine:
            install_cookies(engine, cookies, 'https://youtu.be/abc')
            self.assertEqual([c.name for c in engine.cookiejar], ['id'])
        with tempfile.TemporaryDirectory() as tmp:
            m = Manager(tmp, ffmpeg='unused')
            try:
                self.assertIn('YouTube', m.set_session(text)['session_sites'])
                self.assertNotIn('EXAMPLE_ONLY', str(m.status()))
                m.settings({}, 5)
                self.assertEqual(m.set_session('')['session_sites'], [])
                for bad in (None, 'no data', 'x' * 1048577):
                    with self.assertRaises(UserError):
                        m.set_session(bad)
            finally:
                m.close()
            self.assertFalse(any(b'EXAMPLE_ONLY' in p.read_bytes() for p in Path(tmp).glob('*.json')))

    def test_portrait_resolution_and_live_content(self):
        params = {'quiet': True, 'cachedir': False, 'shiying_cap': 1080}
        engine = MediaEngine(params, check=lambda: None, metadata=lambda item: None,
                             transport=lambda *a: None, budget=TransferBudget(), contenders=lambda: 1)
        with engine, patch.object(yt_dlp.YoutubeDL, 'process_video_result', side_effect=lambda item, dl: item):
            formats = [dict(width=1080, height=1920), dict(width=1920, height=1080),
                       dict(width=1440, height=2560), dict(vcodec='none')]
            selected = engine.process_video_result({'formats': formats}, False)
            self.assertEqual(selected['formats'], [formats[0], formats[1], formats[3]])
            for item in ({'is_live': True}, {'has_drm': True}, {'entries': [{}, {}]}):
                with self.assertRaises(UserError):
                    engine.process_ie_result(item, False)


class QueueTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.m = Manager(self.tmp.name, ffmpeg='unused')
        add_cleanup(self, self.m)
        self.gate = threading.Event()
        self.addCleanup(self.gate.set)
        self.entered = set()
        self.peak = 0
        self.m.run = self.worker

    def worker(self, jid):
        with self.m.lock:
            self.entered.add(jid)
            self.peak = max(self.peak, len(self.entered))
        try:
            while not self.gate.wait(.01):
                self.m.check_cancel(jid)
            self.m.check_cancel(jid)
            self.m.update(jid, status='ready' if self.m.jobs[jid]['parse_only'] else 'completed')
        finally:
            with self.m.lock:
                self.entered.remove(jid)

    def add(self, count, parse=False):
        return self.m.add([f'https://example.org/file-{i}.mp4' for i in range(count)], {}, parse)['ids']

    def test_all_50_workers_execute_simultaneously(self):
        ids = self.add(MAX_PARALLEL)
        wait_for(lambda: len(self.entered) == 50)
        self.assertEqual(self.peak, 50)
        self.assertEqual(self.add(50), [])
        self.assertEqual(self.m.bulk('pause')['count'], 50)
        wait_for(lambda: not self.m.running)
        self.assertEqual({j['status'] for j in self.m.jobs.values()}, {'paused'})
        self.assertEqual(self.m.bulk('resume')['count'], 50)
        wait_for(lambda: len(self.entered) == 50)
        self.gate.set()
        wait_for(lambda: not self.m.running)
        self.assertEqual(len(ids), self.m.clear()['removed'])

    def test_limit_adjustment_cancellation_retry(self):
        self.m.settings({}, 1)
        ids = self.add(10)
        wait_for(lambda: len(self.entered) == 1)
        self.assertEqual(len(self.m.pending), 9)
        self.m.action(ids[-1], 'pause')
        self.m.action(ids[-2], 'cancel')
        self.assertEqual(len(self.m.pending), 7)
        self.m.settings({}, 6)
        wait_for(lambda: len(self.entered) == 6)
        self.m.settings({}, 2)
        self.assertEqual(len(self.entered), 6)
        self.assertEqual(self.m.bulk('cancel')['count'], 9)
        wait_for(lambda: not self.m.running)
        self.assertEqual({j['status'] for j in self.m.jobs.values()}, {'cancelled'})
        self.m.action(ids[0], 'retry')
        self.gate.set()
        wait_for(lambda: not self.m.running)
        self.assertEqual(self.m.jobs[ids[0]]['status'], 'completed')

    def test_preview_and_directories(self):
        self.gate.set()
        ids = self.add(3, parse=True)
        wait_for(lambda: not self.m.running)
        self.assertEqual(self.m.clear()['removed'], 0)
        self.m.action(ids[-1], 'remove')
        new = Path(self.tmp.name, '新目录')
        new.mkdir()
        for invalid in ('relative', str(new / 'nonexistent'), None):
            with self.assertRaises(UserError):
                self.m.change_directory(invalid)
        self.m.change_directory(str(new))
        self.assertEqual(self.m.bulk('download')['count'], 2)
        wait_for(lambda: not self.m.running)
        self.assertEqual(self.m.jobs[ids[0]]['directory'], str(new.resolve()))
        self.m.settings({'quality': '720'}, 16)
        m2 = Manager(self.tmp.name, ffmpeg='unused')
        add_cleanup(self, m2)
        self.assertEqual(m2.downloads, new.resolve())
        self.assertEqual(m2.parallelism, 16)
        self.assertEqual(m2.preferences['quality'], '720')
        self.assertNotIn('url', m2.snapshot()[0])
        self.assertEqual(m2.change_directory('')['download_dir'], str(self.m.default_downloads))

    def test_connection_budget_released(self):
        b = TransferBudget()
        import contextlib
        with contextlib.ExitStack() as stack:
            requests = [stack.enter_context(b.allocate(16, 50)).lanes for _ in range(50)]
            self.assertEqual(sorted(requests), [2] * 22 + [3] * 28)
            self.assertEqual(sum(requests), 50 + EXTRA_LANES)
            self.assertGreaterEqual(min(requests), 2)
        with b.allocate(16, 50) as grant:
            self.assertEqual(grant.lanes, 3)
            self.assertEqual(grant.grow(1), 16)
            grant.single()
            self.assertEqual(b._free, EXTRA_LANES)


if __name__ == '__main__':
    unittest.main()

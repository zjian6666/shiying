#!/usr/bin/env python3
"""拾影 · local batch media downloader, shared by desktop and browser clients."""
from __future__ import annotations

import argparse
from collections import deque
import concurrent.futures
import copy
import json
import mimetypes
import os
from pathlib import Path
import re
import secrets
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import quote, urlsplit, unquote
from urllib.request import getproxies

import requests
import yt_dlp
from yt_dlp.extractor import gen_extractor_classes

from sources import (
    FAMILIES, SHORT, MAX_BATCH, Cancelled, UserError, cookies_from_text, extract_links,
    install_cookies, public_fallback, public_page, site_for, validate_url,
)
from transfer import MAX_PARALLEL, MAX_LANES, MAX_SIZE, TRANSFER_OPTIONS, MediaEngine, TransferBudget

ROOT = Path(__file__).resolve().parent
VERSION = '2.0.0'
TOKEN = secrets.token_urlsafe(32)
ACTIVE = {'queued', 'analyzing', 'downloading', 'processing'}
FINISHED = {'completed', 'failed', 'cancelled'}
MAX_QUEUE = 500
DEFAULTS = dict(mode='video', quality='1080', container='mp4', proxy='', connections=MAX_LANES)
EXTRACTOR_NAMES = sorted({cls.IE_NAME or cls.ie_key() for cls in gen_extractor_classes()
                          if cls.IE_DESC is not False}, key=str.casefold)
EXTRACTORS = len(list(gen_extractor_classes()))
NO_WINDOW = getattr(subprocess, 'CREATE_NO_WINDOW', 0)
MASK = re.compile(r'(?i)(?:https?://[^\s<>"\']+|(?:cookie|authorization|xsec_token|signature|token)\s*[:=]\s*\S+)')


def readable_error(exc, site=''):
    raw = re.sub(r'\x1b\[[0-9;]*m', '', str(exc)).replace('ERROR: ', '')
    low = raw.lower()
    if 'drm' in low:
        msg = '视频受 DRM 保护，无法下载。'
    elif 'phantomjs not found' in low:
        msg = '该站点的解析器依赖当前客户端未提供的组件。请使用公开媒体直链，或换用其他来源。'
    elif '已限制播放' in low or '播放受限' in low or 'account suspended' in low:
        msg = '平台已限制这条作品的播放，请在原站查看作品状态与访问权限。'
    elif 'tls fingerprint' in low or 'request has been blocked' in low:
        msg = '站点拒绝了当前网络请求。请在浏览器确认原链接可用，稍后再试。'
    elif re.search(r'\b429\b|too many requests|rate limit', low):
        msg = '站点暂时限制请求频率。请降低并发数，稍后再试。'
    elif any(w in low for w in ('private', 'sign in', 'login', 'cookie', 'bot', '验证', '登录', 'captcha')):
        msg = '平台需要登录或验证。请在原站确认有权访问，可在网络设置中临时导入自己的站点 Cookie。'
    elif any(w in low for w in ('geo restricted', 'geo-restricted', 'not available in your country')):
        msg = '该视频在当前地区不可用。'
    elif any(w in low for w in ('timed out', 'connection', 'resolve', 'network', 'ssl', 'proxy', 'timeout')):
        msg = '无法连接视频网站。请确认原视频能在本机播放，并检查网络或代理。'
    elif 'requested format' in low:
        msg = '视频没有符合所选清晰度的格式，请用「最佳可用」重新添加。'
    elif re.search(r'\b403\b|forbidden', low):
        msg = '站点拒绝了请求。请核对访问权限，复制新的分享链接重试。'
    elif re.search(r'\b404\b|not found|does not exist|deleted|unavailable|no longer available', low):
        msg = '作品已失效、不可见或暂不可用，请检查原链接。'
    elif site == '小红书':
        msg = '未读取到笔记视频。请从小红书重新复制完整分享链接，保留所有参数，并确认是视频笔记。'
    elif 'unsupported url' in low or 'no video' in low or "can't find any video" in low:
        msg = '没有找到可下载的视频，请使用单个视频的详情页或公开媒体直链。'
    elif 'space' in low and 'disk' in low or 'no space left' in low:
        msg = '磁盘空间不足，请清理空间后重试。'
    else:
        msg = '解析或下载失败。请查看详情后重试。'
    return msg, MASK.sub('[已隐藏]', raw)[-1200:]


def options_for(raw, *, available=()):
    if not isinstance(raw, dict):
        raise UserError('下载选项格式不正确。')
    opt = {k: raw.get(k, v) for k, v in DEFAULTS.items()}
    opt['quality'] = str(opt['quality'])
    caps = {'best', '2160', '1440', '1080', '720', '480'}
    caps.update(str(n) for n in available if type(n) is int and 0 < n <= 65536)
    if (opt['mode'] not in ('video', 'audio') or opt['container'] not in ('mp4', 'compatible', 'original')
            or opt['quality'] not in caps):
        raise UserError('下载格式或清晰度选项无效。')
    if type(opt['connections']) is not int or not 1 <= opt['connections'] <= MAX_LANES:
        raise UserError(f'每个任务的连接数必须在 1–{MAX_LANES} 之间。')
    proxy = opt['proxy']
    if not isinstance(proxy, str) or len(proxy) > 300:
        raise UserError('代理地址格式不正确。')
    opt['proxy'] = proxy.strip()
    if opt['proxy']:
        try:
            p = urlsplit(opt['proxy'])
            if (p.scheme not in ('http', 'https', 'socks5', 'socks5h') or not p.hostname or not p.port
                    or p.username is not None or p.password is not None or p.path not in ('', '/')
                    or p.query or p.fragment or re.search(r'[\s\\]', opt['proxy'])):
                raise ValueError()
        except ValueError:
            raise UserError('请填写代理协议、地址和端口，不支持带账号密码的地址。') from None
    return opt


def check_limit(value):
    if type(value) is not int or not 1 <= value <= MAX_PARALLEL:
        raise UserError(f'同时任务数必须在 1–{MAX_PARALLEL} 之间。')
    return value


def format_rule(opt, ffmpeg):
    if opt['mode'] == 'audio':
        return 'bestaudio/best'
    if not ffmpeg:
        return 'best[vcodec!=none][acodec!=none]/best'
    return 'bestvideo+bestaudio/best'


def save_json(dest, data):
    handle = tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', delete=False, dir=dest.parent)
    tmp = Path(handle.name)
    try:
        with handle:
            handle.write(json.dumps(data, ensure_ascii=False))
        tmp.replace(dest)
    finally:
        tmp.unlink(missing_ok=True)


def open_location(path, reveal=False):
    if sys.platform == 'darwin':
        cmd = ['open', *(['-R'] if reveal else []), str(path)]
    elif os.name == 'nt':
        cmd = ['explorer.exe', *(['/select,'] if reveal else []), str(path)]
    else:
        cmd = ['xdg-open', str(path.parent if reveal else path)]
    subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=NO_WINDOW)


class QuietLogger:
    def debug(self, message):
        pass

    warning = error = debug


class Manager:
    def __init__(self, data_dir, ffmpeg=None, *, downloads=None, desktop=False):
        self.data_dir = Path(data_dir).resolve()
        self.downloads = Path(downloads).resolve() if downloads else self.data_dir / 'downloads'
        self.default_downloads = self.downloads
        self.location_warning = None
        self.data_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.downloads.mkdir(parents=True, exist_ok=True)
        self.desktop = desktop
        self.lock = threading.RLock()
        self.jobs, self.events, self.processes = {}, {}, {}
        self.cookies = ()
        self.preferences = DEFAULTS.copy()
        self.parallelism = MAX_PARALLEL
        self.pending = deque()
        self.running = set()
        self.closing = False
        self.budget = TransferBudget()
        self.pool = concurrent.futures.ThreadPoolExecutor(max_workers=MAX_PARALLEL, thread_name_prefix='media')
        self.transcoders = threading.BoundedSemaphore(min(6, max(2, (os.cpu_count() or 4) // 2)))
        self.ffmpeg = ffmpeg
        if not self.ffmpeg and not desktop:
            self.ffmpeg = shutil.which('ffmpeg')
        if not self.ffmpeg:
            try:
                import imageio_ffmpeg
                self.ffmpeg = imageio_ffmpeg.get_ffmpeg_exe()
            except (ImportError, RuntimeError):
                self.ffmpeg = shutil.which('ffmpeg')
        node_path = ROOT / 'runtime/node/bin' / ('node.exe' if os.name == 'nt' else 'node')
        self.node = str(node_path) if node_path.is_file() else shutil.which('node')
        self._load()

    def _load(self):
        try:
            settings = json.loads((self.data_dir / 'settings.json').read_text(encoding='utf-8'))
            self.preferences = options_for(settings['options'])
            self.parallelism = check_limit(settings['parallelism'])
            if settings.get('downloads'):
                saved = Path(settings['downloads'])
                if saved.is_absolute() and saved.is_dir():
                    self.downloads = saved.resolve()
                else:
                    self.location_warning = '上次选择的目录不可用，已恢复默认下载目录。'
        except (OSError, ValueError, TypeError, KeyError, UserError):
            pass
        try:
            stored = json.loads((self.data_dir / 'history.json').read_text(encoding='utf-8'))
        except (OSError, ValueError):
            return
        if not isinstance(stored, list):
            return
        for job in stored:
            try:
                jid = job['id']
                if not isinstance(jid, str) or not re.fullmatch('[0-9a-f]{16}', jid):
                    continue
                validate_url(job['url'])
                job.setdefault('directory', str(self.default_downloads))
                job['options'] = options_for(job.get('options', {}), available=job.get('qualities') or ())
                if job['status'] in ACTIVE:
                    job.update(status='paused', error=None, speed=0, cancelling=False, pausing=False)
                self.jobs[jid] = job
                self.events[jid] = threading.Event()
            except (TypeError, ValueError, KeyError, UserError):
                continue

    def _save(self):
        with self.lock:
            save_json(self.data_dir / 'history.json', list(self.jobs.values()))

    def settings(self, options, parallelism):
        settings = options_for(options)
        limit = check_limit(parallelism)
        with self.lock:
            save_json(self.data_dir / 'settings.json', dict(options=settings, parallelism=limit, downloads=str(self.downloads)))
            self.preferences, self.parallelism = settings, limit
            self._pump()
        return self.status()

    def change_directory(self, directory):
        if not isinstance(directory, str) or '\0' in directory or len(directory) > 4096:
            raise UserError('请输入有效的本机文件夹路径。')
        try:
            dest = Path(directory.strip()).expanduser() if directory.strip() else self.default_downloads
            if not dest.is_absolute() or not dest.is_dir():
                raise UserError('请选择已经存在的文件夹，并使用绝对路径。')
            dest = dest.resolve()
            with tempfile.NamedTemporaryFile(dir=dest):
                pass
        except (OSError, ValueError, RuntimeError):
            raise UserError('无法写入该目录。请检查磁盘权限或选择其他目录。') from None
        with self.lock:
            save_json(self.data_dir / 'settings.json', dict(options=self.preferences, parallelism=self.parallelism,
                                                           downloads=str(dest)))
            self.downloads = dest
            self.location_warning = None
            return self.status()

    def set_session(self, contents):
        new = cookies_from_text(contents) if contents != '' else ()
        with self.lock:
            self.cookies = new
        return {'session_sites': self.session_sites()}

    def session_sites(self):
        return sorted({site_for('https://' + c.domain.lstrip('.')) for c in self.cookies})

    def status(self):
        with self.lock:
            return dict(app='shiying', version=VERSION, engine=yt_dlp.version.__version__, extractors=EXTRACTORS,
                        ffmpeg=bool(self.ffmpeg), node=bool(self.node), concurrency=self.parallelism,
                        max_concurrency=MAX_PARALLEL, max_connections=MAX_LANES, max_batch=MAX_BATCH,
                        download_dir=str(self.downloads), default_dir=str(self.default_downloads),
                        location_warning=self.location_warning, desktop=self.desktop, options=self.preferences.copy(),
                        session_sites=self.session_sites())

    def update(self, jid, persist=False, **values):
        with self.lock:
            self.jobs[jid].update(values)
            self.jobs[jid]['updated_at'] = time.time()
            if persist:
                self._save()

    def file_for(self, jid):
        with self.lock:
            job = self.jobs.get(jid, {})
            path = job.get('filepath')
            if not isinstance(path, str) or job.get('status') != 'completed':
                return None
        try:
            file = Path(path).resolve()
            directory = Path(job.get('directory') or self.default_downloads)
            if directory.is_absolute() and file.is_relative_to(directory / jid) and file.is_file():
                return file
        except (OSError, ValueError):
            pass
        return None

    def snapshot(self):
        with self.lock:
            result = [{k: v for k, v in job.items() if k not in ('url', 'filepath', 'directory')} for job in self.jobs.values()]
        for job in result:
            job['file_available'] = self.file_for(job['id']) is not None
            job['file_url'] = f'/files/{job["id"]}' if job['file_available'] else None
        return result

    def contenders(self):
        with self.lock:
            return len(self.running)

    def _pump(self):
        """Called under lock. Lowering the limit never interrupts a live transfer."""
        while self.pending and len(self.running) < self.parallelism and not self.closing:
            jid = self.pending.popleft()
            if self.jobs.get(jid, {}).get('status') != 'queued':
                continue
            self.running.add(jid)
            self.jobs[jid]['status'] = 'analyzing'
            self.pool.submit(self._worker, jid)

    def _worker(self, jid):
        try:
            self.run(jid)
        except Exception as exc:
            with self.lock:
                if jid not in self.jobs:
                    return
                if isinstance(exc, Cancelled) or self.events[jid].is_set():
                    job = self.jobs[jid]
                    paused = job.get('pausing') or (self.closing and not job.get('cancelling'))
                    self.update(jid, persist=True, status='paused' if paused else 'cancelled',
                                speed=0, eta=None, pausing=False, cancelling=False, error=None)
                else:
                    if isinstance(exc, UserError):
                        message, detail = str(exc), None
                    else:
                        message, detail = readable_error(exc, site_for(self.jobs[jid]['url']))
                    self.update(jid, persist=True, status='failed', speed=0, cancelling=False, error=message, detail=detail)
        finally:
            with self.lock:
                self.running.discard(jid)
                self._pump()

    def add(self, urls, options, parse_only=False):
        clean, skipped = extract_links(urls)
        opt = options_for(options)
        if not self.ffmpeg and (opt['mode'] == 'audio' or opt['container'] != 'original'):
            raise UserError('未检测到 FFmpeg，请安装音视频处理组件或选择原始封装。')
        with self.lock:
            if self.closing:
                raise UserError('服务正在退出。')
            active = [j for j in self.jobs.values() if j['status'] in ACTIVE]
            existing = {j['url'] for j in active}
            new = [url for url in clean if url not in existing]
            if len(active) + len(new) > MAX_QUEUE:
                raise UserError('队列已满，请等待部分下载完成后再添加。')
            ids = []
            for url in new:
                jid = secrets.token_hex(8)
                source = site_for(url)
                self.jobs[jid] = dict(id=jid, url=url, title=source, status='queued', progress=0, speed=0,
                                      eta=None, downloaded=0, total=0, thumbnail=None, duration=None,
                                      uploader=None, source=source, options=opt.copy(), parse_only=bool(parse_only),
                                      created_at=time.time(), updated_at=time.time(), error=None, detail=None,
                                      filename=None, filepath=None, transport=None, lanes=0, directory=str(self.downloads))
                self.events[jid] = threading.Event()
                ids.append(jid)
            self._save()
            self.pending.extend(ids)
            self._pump()
            return {'ids': ids, 'skipped': skipped + len(clean) - len(new)}

    def action(self, jid, action, *, persist=True, output=None):
        with self.lock:
            if jid not in self.jobs:
                raise UserError('任务不存在。')
            j = self.jobs[jid]
            if action == 'remove' and j['status'] in FINISHED | {'ready'} and jid not in self.running:
                self.jobs.pop(jid)
                self.events.pop(jid, None)
                self._save()
                return
            if action in ('cancel', 'pause'):
                pause = action == 'pause'
                if j['status'] == 'queued' or (j['status'] == 'paused' and not pause):
                    if j['status'] == 'queued':
                        self.pending.remove(jid)
                    self.update(jid, persist=persist, status='paused' if pause else 'cancelled', cancelling=False, pausing=False)
                elif j['status'] in ACTIVE:
                    self.events[jid].set()
                    process = self.processes.get(jid)
                    if process and process.poll() is None:
                        process.terminate()
                    self.update(jid, persist=persist, cancelling=not pause, pausing=pause)
                return
            if action in ('retry', 'download', 'resume'):
                allowed = {'retry': ('failed', 'cancelled'), 'download': ('ready',), 'resume': ('paused',)}
                if j['status'] not in allowed[action] or jid in self.running:
                    raise UserError('该任务当前无法重试。')
                if len(self.pending) + len(self.running) >= MAX_QUEUE:
                    raise UserError('队列已满，请稍后重试。')
                if any(job['url'] == j['url'] and job['status'] in ACTIVE for job in self.jobs.values()):
                    raise UserError('相同链接已在下载队列中。')
                opt = {**j['options'], 'proxy': self.preferences['proxy'], 'connections': self.preferences['connections']}
                if action == 'download' and output is not None:
                    if not isinstance(output, dict) or set(output) - {'mode', 'container', 'quality'}:
                        raise UserError('请选择有效的保存格式。')
                    opt = options_for({**opt, **output}, available=j.get('qualities') or ())
                if not self.ffmpeg and (opt['mode'] == 'audio' or opt['container'] != 'original'):
                    raise UserError('未检测到 FFmpeg，请选择原始封装。')
                self.events[jid] = threading.Event()
                self.update(jid, persist=persist, status='queued', progress=0, speed=0, eta=None, downloaded=0, total=0,
                            lanes=0, transport=None, error=None, detail=None, pausing=False, cancelling=False,
                            options=opt, transcoded=False, resolution=None, estimate=None,
                            directory=str(self.downloads) if action == 'download' else j['directory'],
                            parse_only=action != 'download' and j.get('parse_only', False))
                self.pending.append(jid)
                self._pump()
                return
            raise UserError('未知的任务操作。')

    def bulk(self, action):
        states = {'cancel': ACTIVE | {'paused'}, 'pause': ACTIVE, 'resume': {'paused'},
                  'download': {'ready'}, 'retry': {'failed'}}.get(action)
        if not states:
            raise UserError('未知的批量操作。')
        with self.lock:
            ids = [j['id'] for j in self.jobs.values() if j['status'] in states]
            changed = 0
            for jid in ids:
                try:
                    self.action(jid, action, persist=False)
                    changed += 1
                except UserError:
                    pass
            if changed:
                self._save()
            return {'count': changed, 'skipped': len(ids) - changed}

    def clear(self):
        with self.lock:
            remove = [jid for jid, j in self.jobs.items() if j['status'] in FINISHED and jid not in self.running]
            for jid in remove:
                self.jobs.pop(jid)
                self.events.pop(jid, None)
            self._save()
            return {'removed': len(remove)}

    def check_cancel(self, jid):
        if self.events[jid].is_set():
            raise Cancelled()

    def run_process(self, jid, args):
        while not self.transcoders.acquire(timeout=.15):
            self.check_cancel(jid)
        error_file = self.data_dir / f'ffmpeg-{jid}.log'
        try:
            self.check_cancel(jid)
            with error_file.open('w+b') as log:
                proc = subprocess.Popen(args, stdout=subprocess.DEVNULL, stderr=log, creationflags=NO_WINDOW)
                with self.lock:
                    self.processes[jid] = proc
                while proc.poll() is None:
                    if self.events[jid].wait(.12):
                        proc.terminate()
                        try:
                            proc.wait(4)
                        except subprocess.TimeoutExpired:
                            proc.kill()
                            proc.wait()
                        raise Cancelled()
                self.check_cancel(jid)
                if proc.returncode:
                    log.seek(max(0, log.tell() - 1200))
                    raise RuntimeError(log.read().decode('utf-8', errors='replace'))
        finally:
            with self.lock:
                self.processes.pop(jid, None)
            self.transcoders.release()
            error_file.unlink(missing_ok=True)

    def _finish(self, jid, source, opt):
        transcode = opt['mode'] == 'video' and opt['container'] == 'compatible'
        if opt['mode'] == 'audio':
            final = source.with_suffix('.mp3')
            args = ['-vn', '-c:a', 'libmp3lame', '-b:a', '192k']
        elif opt['container'] in ('mp4', 'compatible'):
            final = source.with_suffix('.mp4')
            args = ['-map', '0:v:0', '-map', '0:a:0?', '-c:v', 'copy', '-c:a', 'aac', '-movflags', '+faststart']
        else:
            return source
        if final == source and not transcode:
            return source
        temp = final.with_suffix('.converting' + final.suffix)
        cmd = [self.ffmpeg, '-nostdin', '-y', '-loglevel', 'error', '-i', str(source)]
        try:
            if not transcode:
                try:
                    self.run_process(jid, [*cmd, *args, str(temp)])
                except RuntimeError as exc:
                    # Older codecs such as Theora cannot be copied into MP4.
                    # Never mask a network, disk or corrupt-input failure as a codec error.
                    if opt['mode'] != 'video' or not re.search(
                            r'could not find tag for codec|codec .*not .*supported in container|'
                            r'not compatible with output codec|codec .* not supported in mp4', str(exc), re.I):
                        raise
                    transcode = True
            if transcode:
                self.check_cancel(jid)
                self.update(jid, transcoded=True, status='processing')
                self.run_process(jid, [*cmd, '-map', '0:v:0', '-map', '0:a:0?', '-c:v', 'libx264',
                                       '-preset', 'veryfast', '-crf', '18', '-threads', '2',
                                       '-vf', 'pad=ceil(iw/2)*2:ceil(ih/2)*2', '-pix_fmt', 'yuv420p',
                                       '-c:a', 'aac', '-b:a', '192k', '-movflags', '+faststart', str(temp)])
            self.check_cancel(jid)
            if not temp.is_file() or not temp.stat().st_size:
                raise UserError('转换未生成有效文件，请检查原视频。')
            temp.replace(final)
        finally:
            temp.unlink(missing_ok=True)
        if source != final:
            source.unlink(missing_ok=True)
        return final

    def run(self, jid):
        check = lambda: self.check_cancel(jid)
        check()
        with self.lock:
            job = copy.deepcopy(self.jobs[jid])
            cookies = self.cookies
        opt = job['options']
        url = job['url']
        resolve = not bool(opt['proxy'] or getproxies())
        validate_url(url, resolve=resolve)
        if urlsplit(url).hostname in SHORT:
            try:
                url, _ = public_page(url, proxy=opt['proxy'], cancel=check, expand_only=True, resolve=resolve)
            except requests.RequestException:
                # Some short links are handled by a dedicated extractor.
                pass
        check()
        site = site_for(url)
        directory = Path(job['directory'])
        folder = directory / jid
        if not job['parse_only']:
            if not directory.is_absolute() or not directory.is_dir():
                raise UserError('下载目录不可用。请重新连接磁盘，或更换目录后重新添加链接。')
            folder.mkdir(exist_ok=True)
            if not folder.resolve().is_relative_to(directory) or folder.is_symlink():
                raise UserError('下载目录无效。')
        length = max(12, min(90, 218 - len(str(folder)))) if os.name == 'nt' else 140
        base = dict(quiet=True, no_warnings=True, logger=QuietLogger(), noplaylist=True,
                    **TRANSFER_OPTIONS, cachedir=False, restrictfilenames=False, windowsfilenames=True,
                    outtmpl=str(folder / ('%(title).' + str(length) + 'B.%(ext)s')),
                    continuedl=True, overwrites=False, max_filesize=MAX_SIZE,
                    format=format_rule(opt, self.ffmpeg), merge_output_format='mkv',
                    shiying_cap=None if opt['mode'] == 'audio' or opt['quality'] == 'best' else int(opt['quality']),
                    format_sort=['res', 'vcodec:h264', 'acodec:aac'] if opt['container'] != 'original' else [],
                    extractor_retries=2, noprogress=True)
        base['concurrent_fragment_downloads'] = opt['connections']
        if self.node:
            base['js_runtimes'] = {'node': {'path': self.node}}
        if opt['proxy']:
            base['proxy'] = opt['proxy']
        if self.ffmpeg:
            base['ffmpeg_location'] = self.ffmpeg

        def metadata(info):
            check()
            thumb = info.get('thumbnail')
            if not thumb and info.get('thumbnails'):
                thumb = info['thumbnails'][-1].get('url')
            try:
                thumb = validate_url(thumb)
            except UserError:
                thumb = None
            self.update(jid, title=info.get('title') or info.get('id') or site,
                        thumbnail=thumb, duration=info.get('duration'), uploader=info.get('uploader'),
                        source=site if site != urlsplit(url).hostname or info.get('extractor_key') == 'Generic'
                        else info.get('extractor_key') or site)

        def transport(mode, lanes):
            check()
            self.update(jid, status='downloading', transport=mode, lanes=lanes, speed=0, eta=None)

        last_at = 0.0

        def progress(d):
            nonlocal last_at
            check()
            if d.get('status') == 'downloading':
                total = d.get('total_bytes') or d.get('total_bytes_estimate') or 0
                done = d.get('downloaded_bytes') or 0
                if done > MAX_SIZE:
                    raise UserError("单个媒体流超过 10 GB，已停止下载。")
                now = time.monotonic()
                if now - last_at < .10:
                    return
                last_at = now
                self.update(jid, status='downloading', progress=min(97, done / total * 97) if total else 0,
                            downloaded=done, total=total, speed=d.get('speed') or 0, eta=d.get('eta'))
            elif d.get('status') == 'finished':
                self.update(jid, status='processing', progress=98, speed=0, eta=None)

        def post_hook(d):
            check()
            self.update(jid, status='processing', speed=0)

        base.update(progress_hooks=[progress], postprocessor_hooks=[post_hook])
        with MediaEngine(base, check=check, metadata=metadata, transport=transport,
                         budget=self.budget, contenders=self.contenders) as engine:
            install_cookies(engine, cookies, url)
            try:
                info = engine.extract_info(url, download=not job['parse_only'])
            except yt_dlp.utils.DownloadError as exc:
                check()
                reason = str(exc).lower()
                if engine.started_transfer or re.search(r'drm|\b429\b|rate limit|too many requests', reason):
                    raise
                try:
                    generic = any(text in reason for text in ('unsupported url', 'no video', "can't find any video",
                                                               'unable to extract', 'no suitable'))
                    fallback = public_fallback(url, opt['proxy'], check, generic=generic)
                except requests.RequestException:
                    fallback = None
                if not fallback:
                    raise
                info = engine.process_public(fallback, download=not job['parse_only'], resolve=resolve)
        check()
        if not info:
            raise UserError('没有找到可下载的视频。')
        metadata(info)
        chosen = info.get('requested_formats') or [info]
        width = next((f['width'] for f in chosen if f.get('width')), None)
        height = next((f['height'] for f in chosen if f.get('height')), None)
        estimate = sum(f.get('filesize') or f.get('filesize_approx') or 0 for f in chosen)
        self.update(jid, resolution=f'{width} × {height}' if width and height else None, estimate=estimate,
                    qualities=sorted(engine.qualities.union(job.get('qualities') or ()), reverse=True))
        if job['parse_only']:
            self.update(jid, persist=True, status='ready')
            return
        paths = [Path(info.get('filepath') or '')]
        paths.extend(Path(d['filepath']) for d in info.get('requested_downloads', []) if d.get('filepath'))
        paths.extend(p for p in folder.iterdir() if p.suffix.lower() in {
            '.mp4', '.mkv', '.webm', '.m4a', '.mp3', '.opus', '.ogg', '.ogv', '.mov', '.flv', '.aac', '.wav', '.ts'})
        source = next((p for p in paths if p.is_file() and p.stat().st_size and '.converting.' not in p.name
                       and p.resolve().is_relative_to(folder)), None)
        if not source:
            raise UserError('未找到完整媒体文件，请检查视频大小和格式后重试。')
        self.update(jid, status='processing', progress=98, speed=0)
        final = self._finish(jid, source, opt)
        size = final.stat().st_size
        self.update(jid, persist=True, status='completed', progress=100, filename=final.name,
                    filepath=str(final.resolve()), total=size, downloaded=size, speed=0, eta=None, cancelling=False)

    def close(self):
        with self.lock:
            self.closing = True
            self.cookies = ()
            for jid, event in self.events.items():
                if self.jobs[jid]['status'] in ACTIVE:
                    event.set()
            self._save()
        self.pool.shutdown(wait=False, cancel_futures=True)


MEDIA_TYPES = {
    '.mp4': 'video/mp4', '.m4v': 'video/mp4', '.mkv': 'video/x-matroska', '.mov': 'video/quicktime',
    '.webm': 'video/webm', '.mp3': 'audio/mpeg', '.aac': 'audio/aac', '.m4a': 'audio/mp4',
    '.wav': 'audio/wav', '.ogg': 'audio/ogg', '.ogv': 'video/ogg', '.opus': 'audio/ogg', '.flac': 'audio/flac',
}


def byte_interval(value, size):
    """Return an inclusive, single file range, or None for a 416 response."""
    if size < 1:
        return None
    if value is None:
        return 0, size - 1
    match = re.fullmatch(r'bytes=(\d{0,18})-(\d{0,18})', value.strip(), re.I)
    if not match or not any(match.groups()):
        return None
    if match[1]:
        start = int(match[1])
        end = min(size - 1, int(match[2])) if match[2] else size - 1
    else:
        start, end = max(0, size - int(match[2])), size - 1
    return (start, end) if 0 <= start <= end < size else None


class Handler(BaseHTTPRequestHandler):
    server_version = 'Shiying/' + VERSION
    timeout = 20

    def log_message(self, fmt, *args):
        pass

    @property
    def manager(self):
        return self.server.manager

    def security(self):
        port = self.server.server_port
        allowed = {f'127.0.0.1:{port}', f'localhost:{port}'}
        if self.headers.get('Host') not in allowed:
            self.reply(403, {'error': '仅允许本机访问。'})
            return False
        origin = self.headers.get('Origin')
        if origin and origin not in {f'http://{h}' for h in allowed}:
            self.reply(403, {'error': '不允许来自其他网页的请求。'})
            return False
        return True

    def reply(self, status, body, mime='application/json; charset=utf-8'):
        payload = json.dumps(body, ensure_ascii=False).encode() if isinstance(body, (dict, list)) else body
        self.send_response(status)
        self.send_header('Content-Type', mime)
        self.send_header('Content-Length', str(len(payload)))
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('Referrer-Policy', 'no-referrer')
        self.send_header('Cache-Control', 'no-store')
        self.send_header('Cross-Origin-Resource-Policy', 'same-origin')
        self.send_header('Content-Security-Policy', "default-src 'self'; img-src 'self' https: http:; style-src 'self'; script-src 'self'; object-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'")
        self.end_headers()
        if self.command == 'HEAD':
            return
        try:
            self.wfile.write(payload)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def do_HEAD(self):
        self.do_GET()

    def send_media(self, path):
        preview = path.startswith('/media/')
        file = self.manager.file_for(path.split('/', 2)[2])
        if not file:
            return self.reply(404, {'error': '文件不存在，请检查是否已被移走。'})
        mime = MEDIA_TYPES.get(file.suffix.lower())
        if preview and not mime:
            return self.reply(415, {'error': '该格式不支持在窗口内预览。'})
        try:
            stream = file.open('rb')
        except OSError:
            return self.reply(404, {'error': '无法读取该文件。'})
        with stream:
            size = os.fstat(stream.fileno()).st_size
            requested = self.headers.get('Range')
            interval = byte_interval(requested, size)
            if interval is None:
                self.send_response(416)
                self.send_header('Content-Range', f'bytes */{size}')
                self.send_header('Content-Length', '0')
                self.end_headers()
                return
            start, end = interval
            left = end - start + 1
            self.send_response(206 if requested else 200)
            self.send_header('Content-Type', mime if preview else 'application/octet-stream')
            self.send_header('Content-Length', str(left))
            self.send_header('Accept-Ranges', 'bytes')
            if requested:
                self.send_header('Content-Range', f'bytes {start}-{end}/{size}')
            if not preview:
                self.send_header('Content-Disposition', f"attachment; filename=\"video\"; filename*=UTF-8''{quote(file.name)}")
            self.send_header('X-Content-Type-Options', 'nosniff')
            self.send_header('Cross-Origin-Resource-Policy', 'same-origin')
            self.send_header('Cache-Control', 'private, no-store')
            self.end_headers()
            if self.command == 'HEAD':
                return
            try:
                stream.seek(start)
                while left:
                    block = stream.read(min(512 * 1024, left))
                    if not block:
                        break
                    self.wfile.write(block)
                    left -= len(block)
            except (OSError, ConnectionError):
                return

    def do_GET(self):
        if not self.security():
            return
        path = urlsplit(self.path).path
        if path == '/api/status':
            return self.reply(200, self.manager.status())
        if path == '/api/sites':
            return self.reply(200, {'names': EXTRACTOR_NAMES, 'families': FAMILIES})
        if path == '/api/jobs':
            return self.reply(200, {'jobs': self.manager.snapshot(), 'concurrency': self.manager.parallelism})
        if path.startswith(('/media/', '/files/')):
            return self.send_media(path)
        target = ROOT / 'web' / ('index.html' if path == '/' else unquote(path).lstrip('/'))
        try:
            if not target.resolve().is_relative_to((ROOT / 'web').resolve()) or not target.is_file():
                raise FileNotFoundError
            data = target.read_bytes()
        except (OSError, ValueError):
            return self.reply(404, {'error': '页面不存在。'})
        if target.name == 'index.html':
            data = data.replace(b'__SESSION_TOKEN__', TOKEN.encode())
        mime = {'.js': 'text/javascript', '.css': 'text/css', '.html': 'text/html', '.svg': 'image/svg+xml',
                '.ttf': 'font/ttf'}.get(target.suffix) or mimetypes.guess_type(target.name)[0] or 'application/octet-stream'
        self.reply(200, data, mime + ('; charset=utf-8' if target.suffix in {'.html', '.css', '.js', '.svg'} else ''))

    def do_POST(self):
        # Consume bounded request bodies before sending errors. Closing a socket
        # with unread bytes can drop the 403 response on Winsock.
        try:
            length = int(self.headers.get('Content-Length', 0))
            raw = self.rfile.read(length) if 0 < length <= 2_097_152 else b''
        except (OSError, ValueError):
            return self.reply(400, {'error': '请求长度不正确。'})
        if not self.security():
            return
        if not secrets.compare_digest(self.headers.get('X-Shiying-Token', '').encode(), TOKEN.encode()):
            return self.reply(403, {'error': '页面已过期，请刷新后再试。'})
        try:
            if not raw or len(raw) != length or self.headers.get_content_type() != 'application/json':
                raise UserError('请求格式不正确。')
            data = json.loads(raw)
            if not isinstance(data, dict):
                raise UserError('请求格式不正确。')
            path = urlsplit(self.path).path
            m = self.manager
            if path == '/api/batch':
                return self.reply(200, m.add(data.get('text', data.get('urls')), data.get('options', {}), data.get('parse_only', False)))
            if path == '/api/settings':
                return self.reply(200, m.settings(data.get('options'), data.get('parallelism')))
            if path == '/api/directory':
                return self.reply(200, m.change_directory(data.get('directory')))
            if path == '/api/session':
                return self.reply(200, m.set_session(data.get('contents')))
            if path == '/api/action':
                m.action(data.get('id'), data.get('action'), output=data.get('output'))
                return self.reply(200, {'ok': True})
            if path == '/api/bulk':
                return self.reply(200, m.bulk(data.get('action')))
            if path == '/api/clear':
                return self.reply(200, m.clear())
            if path == '/api/open-folder':
                target = m.file_for(data['id']) if 'id' in data else m.downloads
                if not target:
                    raise UserError('文件已移动或删除。')
                open_location(target, 'id' in data)
                return self.reply(200, {'path': str(target)})
            self.reply(404, {'error': '接口不存在。'})
        except (UserError, ValueError, TypeError) as exc:
            self.reply(400, {'error': str(exc)})
        except Exception:
            self.reply(500, {'error': '操作未完成，请检查本机目录和可用空间。'})


def desktop_dirs():
    home = Path.home()
    if os.name == 'nt':
        root = Path(os.environ.get('LOCALAPPDATA') or home / 'AppData/Local')
        downloads = home / 'Downloads'
        try:
            import winreg
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r'Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders') as key:
                downloads = Path(os.path.expandvars(winreg.QueryValueEx(key, '{374DE290-123F-4565-9164-39C4925E467B}')[0]))
        except OSError:
            pass
    else:
        root = home / 'Library/Application Support'
        downloads = home / 'Downloads'
    return root / 'Shiying', downloads / '拾影'


def main():
    if os.name == 'posix':
        # Finder-launched processes can inherit a small soft descriptor limit.
        # Keep this local to the service and never raise the OS hard limit.
        import resource
        try:
            soft, hard = resource.getrlimit(resource.RLIMIT_NOFILE)
            target = 2048 if hard == resource.RLIM_INFINITY else min(2048, hard)
            if soft != resource.RLIM_INFINITY and soft < target:
                resource.setrlimit(resource.RLIMIT_NOFILE, (target, hard))
        except (OSError, ValueError):
            pass
    parser = argparse.ArgumentParser(description='拾影本机视频下载工具')
    parser.add_argument('--port', type=int, default=None)
    parser.add_argument('--data-dir')
    parser.add_argument('--downloads')
    parser.add_argument('--desktop', action='store_true')
    args = parser.parse_args()
    data_dir, downloads = desktop_dirs() if args.desktop else (ROOT / 'data', None)
    port = args.port if args.port is not None else (0 if args.desktop else 8765)
    server = ThreadingHTTPServer(('127.0.0.1', port), Handler)
    server.daemon_threads = True
    server.manager = Manager(args.data_dir or data_dir, downloads=args.downloads or downloads, desktop=args.desktop)
    url = f'http://127.0.0.1:{server.server_port}'

    def stop(*_):
        threading.Thread(target=server.shutdown, daemon=True).start()

    signal.signal(signal.SIGINT, stop)
    signal.signal(signal.SIGTERM, stop)
    if args.desktop:
        # The native shell owns this pipe. Its EOF also closes an orphaned service.
        print(url, flush=True)

        def watch_parent():
            try:
                sys.stdin.buffer.read(1)
            finally:
                stop()
        threading.Thread(target=watch_parent, daemon=True).start()
    else:
        print(f'拾影已启动：{url}', flush=True)
        print(f'下载文件保存在：{server.manager.downloads}', flush=True)
    try:
        server.serve_forever(poll_interval=.15)
    finally:
        server.manager.close()
        server.server_close()


if __name__ == '__main__':
    main()

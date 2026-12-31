"""Shared transfer budget, validated HTTP ranges, and yt-dlp integration."""
from __future__ import annotations

import concurrent.futures
import contextlib
import hashlib
import json
import math
from pathlib import Path
import re
import shutil
import threading
import time
from urllib.parse import urlsplit

import yt_dlp
from yt_dlp.downloader import get_suitable_downloader
from yt_dlp.downloader.http import HttpFD
from yt_dlp.networking import Request
from yt_dlp.utils.networking import HTTPHeaderDict

from sources import Cancelled, UserError, validate_url

KIB = 1024
MIB = 1024 * KIB
MAX_SIZE = 10 * 1024 ** 3
MAX_PARALLEL = 50
MAX_LANES = 16
EXTRA_LANES = 78  # Up to 128 nominal transfer slots incl. one per active job.
TRANSFER_OPTIONS = {
    "concurrent_fragment_downloads": MAX_LANES,
    "http_chunk_size": 8 * MIB,
    "buffersize": 256 * KIB,
    "socket_timeout": 18,
    "retries": 4,
    "fragment_retries": 4,
    "skip_unavailable_fragments": False,
    "hls_prefer_native": True,
}


class TransferBudget:
    """Reserve a base connection per job, then share the remaining slots."""
    def __init__(self):
        self._lock = threading.Lock()
        self._free = EXTRA_LANES
        self._active = 0

    @contextlib.contextmanager
    def allocate(self, requested, contenders, *, defer=False):
        grant = LaneGrant(self, min(MAX_LANES, max(1, requested)))
        with self._lock:
            self._active += 1
        try:
            if not defer:
                grant.grow(contenders)
            yield grant
        finally:
            with self._lock:
                self._active -= 1
                self._free += grant.lanes - 1


class LaneGrant:
    """A transfer can claim unused slots as its neighbours finish, within the shared budget."""
    def __init__(self, budget, limit):
        self.budget = budget
        self.limit = limit
        self.lanes = 1

    def grow(self, contenders, remaining=MAX_LANES):
        b = self.budget
        with b._lock:
            total = max(1, contenders)
            # Leave one extra for each pending peer before distributing the remainder.
            available = max(0, b._free - max(0, total - b._active))
            target = min(self.limit, remaining, 1 + math.ceil(EXTRA_LANES / total))
            diff = min(available, max(0, target - self.lanes))
            b._free -= diff
            self.lanes += diff
            return self.lanes

    def single(self):
        with self.budget._lock:
            self.budget._free += self.lanes - 1
            self.lanes = 1


class NoRanges(Exception):
    """The server cannot provide a consistent set of partial responses."""


def check_rate_limit(exc):
    # A 429 is a request to slow down, not an invitation to try another
    # download mode against the same endpoint.
    if getattr(exc, 'status', None) == 429 or getattr(exc, 'code', None) == 429:
        raise UserError('站点暂时限制请求频率。请降低并发数，稍后再试。') from exc


def header_range(response):
    raw = response.headers.get('Content-Range', '')
    match = re.fullmatch(r'bytes\s+(\d+)-(\d+)/(\d+)', raw.strip(), re.I)
    if (response.status != 206 or not match
            or response.headers.get('Content-Encoding', 'identity').lower() != 'identity'):
        raise NoRanges()
    return tuple(map(int, match.groups()))


def response_validator(response):
    etag = response.headers.get('ETag')
    if etag and not etag.startswith('W/'):
        return etag
    return response.headers.get('Last-Modified', '')


class RangeFD(HttpFD):
    """Accelerate only ordinary HTTP media GETs. Leave manifests to yt-dlp."""
    def real_download(self, filename, info_dict):
        self.check = self.ydl.check
        self.lanes = self.grant.limit
        self.target = Path(filename)
        self.partial = Path(filename + '.ranges')
        self.resume = Path(filename + '.ranges.json')
        self.url = info_dict['url']
        self.headers = HTTPHeaderDict(info_dict.get('http_headers') or {})
        self.headers['Accept-Encoding'] = 'identity'
        size = info_dict.get('filesize') or info_dict.get('filesize_approx')
        if (self.lanes > 1 and not self.headers.get('Range')
                and not Path(self.temp_name(filename)).exists()
                and not (size and size < 2 * MIB)):
            try:
                return self._parallel(filename, info_dict)
            except NoRanges:
                # Never feed a sparse or unverified range file to the linear downloader.
                self.partial.unlink(missing_ok=True)
                self.resume.unlink(missing_ok=True)
        self.check()
        self.grant.single()
        self.ydl.report_transport('HTTP', 1)
        # A server that ignores or misreports Range should get a regular GET.
        self.params = {**self.params, 'http_chunk_size': 0}
        return super().real_download(filename, info_dict)

    def _get(self, start, end, validator=''):
        self.check()
        headers = self.headers.copy()
        headers['Range'] = f'bytes={start}-{end}'
        if validator:
            headers['If-Range'] = validator
        return self.ydl.urlopen(Request(self.url, headers=headers))

    def _parallel(self, filename, info):
        try:
            with self._get(0, 0) as probe:
                first, last, total = header_range(probe)
                if (first, last) != (0, 0) or total < 2 * MIB or len(probe.read(2)) != 1:
                    raise NoRanges()
                validator = response_validator(probe)
        except (Cancelled, UserError):
            raise
        except Exception as exc:
            check_rate_limit(exc)
            raise NoRanges() from exc
        if total > self.params.get('max_filesize', MAX_SIZE):
            raise UserError("单个媒体流超过 10 GB，已停止下载。")
        block = min(8 * MIB, max(512 * KIB, math.ceil(total / (self.lanes * 2 * KIB)) * KIB))
        count = math.ceil(total / block)
        identity = hashlib.sha256(f'{self.url}\0{total}\0{validator}\0{block}'.encode()).hexdigest()
        finished = set()
        if validator and self.resume.exists() and self.partial.is_file() and self.partial.stat().st_size == total:
            try:
                saved = json.loads(self.resume.read_text(encoding='utf-8'))
                if saved['identity'] == identity:
                    finished = {i for i in saved['finished'] if type(i) is int and 0 <= i < count}
            except (OSError, ValueError, KeyError, TypeError):
                pass
        if not finished:
            self.resume.unlink(missing_ok=True)
            if total > shutil.disk_usage(self.partial.parent).free:
                raise UserError("磁盘空间不足，无法保存完整视频。请腾出空间后重试。")
            with self.partial.open('wb') as f:
                f.truncate(total)
        pending = iter(i for i in range(count) if i not in finished)
        capacity = min(count, self.lanes)
        lanes = self.grant.grow(self.ydl.contenders(), count - len(finished))
        self.ydl.report_transport('HTTP Range', lanes)
        stop = threading.Event()
        lock = threading.Lock()
        written = [min(block, total - i * block) if i in finished else 0 for i in range(count)]
        initial = sum(written)
        started = time.monotonic()
        last_report = last_save = 0.0

        def checkpoint(force=False):
            nonlocal last_save
            now = time.monotonic()
            if validator and (force or now - last_save >= 0.8):
                tmp = self.resume.with_suffix('.tmp')
                tmp.write_text(json.dumps({'identity': identity, 'finished': sorted(finished)}), encoding='ascii')
                tmp.replace(self.resume)
                last_save = now

        def report():
            nonlocal last_report
            now = time.monotonic()
            if now - last_report < .12:
                return
            elapsed = now - started
            done = sum(written)
            speed = max(0, done - initial) / max(.01, elapsed)
            self._hook_progress({'status': 'downloading', 'downloaded_bytes': done, 'total_bytes': total,
                                 'filename': filename, 'tmpfilename': str(self.partial), 'elapsed': elapsed,
                                 'speed': speed, 'eta': int((total - done) / speed) if speed else None}, info)
            last_report = now

        def get_block(stream, i):
            start, end = i * block, min(total, (i + 1) * block) - 1
            tries = 0
            while not stop.is_set():
                self.check()
                offset = start + written[i]
                if offset > end:
                    return
                try:
                    with self._get(offset, end, validator) as response:
                        if header_range(response) != (offset, end, total) or response_validator(response) != validator:
                            raise NoRanges()
                        size = response.headers.get('Content-Length')
                        if size and int(size) != end - offset + 1:
                            raise NoRanges()
                        stream.seek(offset)
                        while offset <= end and not stop.is_set():
                            self.check()
                            buf = response.read(min(256 * KIB, end + 1 - offset))
                            if not buf:
                                raise EOFError('incomplete range')
                            if stream.write(buf) != len(buf):
                                raise UserError("写入文件失败，请检查磁盘空间。")
                            offset += len(buf)
                            with lock:
                                written[i] += len(buf)
                                report()
                    return
                except (UserError, Cancelled, NoRanges):
                    raise
                except Exception as exc:
                    check_rate_limit(exc)
                    status = getattr(exc, 'status', None)
                    if status in (400, 403, 405, 412, 416) or tries >= 2:
                        raise NoRanges() from exc
                    tries += 1
                    stop.wait(0.3 * tries)

        def worker():
            try:
                # Individual handles prevent file-position races, including on Windows.
                with self.partial.open('r+b', buffering=0) as stream:
                    while not stop.is_set():
                        with lock:
                            i = next(pending, None)
                        if i is None:
                            return
                        get_block(stream, i)
                        if stop.is_set():
                            return
                        with lock:
                            finished.add(i)
                            checkpoint()
            except BaseException:
                stop.set()
                raise

        try:
            with concurrent.futures.ThreadPoolExecutor(max_workers=capacity, thread_name_prefix='range') as pool:
                results = {pool.submit(worker) for _ in range(lanes)}
                while results:
                    done, results = concurrent.futures.wait(
                        results, timeout=.35, return_when=concurrent.futures.FIRST_COMPLETED)
                    for future in done:
                        future.result()
                    if not results or stop.is_set() or lanes >= capacity:
                        continue
                    with lock:
                        remaining = count - len(finished)
                    if remaining > lanes:
                        increased = self.grant.grow(self.ydl.contenders(), remaining)
                        if increased > lanes:
                            self.ydl.report_transport('HTTP Range', increased)
                            results.update(pool.submit(worker) for _ in range(increased - lanes))
                            lanes = increased
            self.check()
            if len(finished) != count or sum(written) != total or self.partial.stat().st_size != total:
                raise NoRanges()
        except BaseException:
            checkpoint(force=True)
            raise
        self.partial.replace(self.target)
        self.resume.unlink(missing_ok=True)
        self._hook_progress({'status': 'finished', 'downloaded_bytes': total, 'total_bytes': total,
                             'filename': filename, 'elapsed': time.monotonic() - started}, info)
        return True


class MediaEngine(yt_dlp.YoutubeDL):
    """A job-scoped downloader. No global replacements of yt-dlp classes."""
    def __init__(self, params, *, check, metadata, transport, budget, contenders):
        self.check = check
        self.metadata = metadata
        self.report_transport = transport
        self.budget = budget
        self.contenders = contenders
        self.started_transfer = False
        self.qualities = set()
        super().__init__(params)

    def urlopen(self, req):
        self.check()
        url = req if isinstance(req, str) else req.url
        if urlsplit(url).scheme in ('http', 'https'):
            validate_url(url)
        return super().urlopen(req)

    def process_public(self, item, *, download, resolve):
        """Resolve player references and advertised master manifests before format selection."""
        if item.get('_type') == 'url':
            self.check()
            validate_url(item['url'], resolve=resolve)
            return self.extract_info(item['url'], download=download)
        usable = []
        manifests = 0
        blocked = False
        for candidate in item['formats']:
            self.check()
            try:
                url = validate_url(candidate['url'], resolve=resolve)
            except UserError:
                continue
            if not candidate.get('manifest_url'):
                usable.append(candidate)
                continue
            # A master playlist may list many variants or separate audio tracks.
            # Let the native extractor select the renditions, never store the
            # manifest text itself as a completed video.
            if manifests >= 6:
                continue
            manifests += 1
            ie = self.get_info_extractor('Generic')
            key = candidate['format_id']
            headers = candidate['http_headers']
            if candidate['protocol'] == 'm3u8_native':
                variants = ie._extract_m3u8_formats(url, item['id'], ext='mp4',
                                                    m3u8_id=key, fatal=False, headers=headers)
            else:
                variants = ie._extract_mpd_formats(url, item['id'], mpd_id=key, fatal=False, headers=headers)
            for fmt in variants:
                if fmt.get('has_drm') or fmt.get('is_live'):
                    blocked = True
                    continue
                try:
                    validate_url(fmt.get('url'))
                except UserError:
                    continue
                fmt['http_headers'] = {**headers, **(fmt.get('http_headers') or {})}
                if len(variants) == 1:
                    for dimension in ('height', 'width'):
                        if candidate.get(dimension) and not fmt.get(dimension):
                            fmt[dimension] = candidate[dimension]
                usable.append(fmt)
        if not usable:
            if blocked:
                raise UserError('此播放器仅提供直播或 DRM 保护的内容，暂不支持。')
            raise UserError('未能读取网页中的公开媒体，请检查播放地址是否仍然有效。')
        return self.process_ie_result({**item, 'formats': usable}, download=download)

    def process_ie_result(self, ie_result, download=True, extra_info=None):
        self.check()
        if ie_result.get('_type') in ('multi_video', 'playlist', 'compat_list') or ie_result.get('entries') is not None:
            entries = ie_result.get('entries')
            if isinstance(entries, (list, tuple)) and len(entries) == 1 and isinstance(entries[0], dict):
                return self.process_ie_result(entries[0], download, extra_info)
            raise UserError("此链接包含多个作品，请粘贴单个视频的详情页。X 多视频帖子可使用 /video/1 等单条链接。")
        if ie_result.get('is_live') or ie_result.get('live_status') in ('is_live', 'is_upcoming'):
            raise UserError("直播和未开播的视频暂不支持，请使用已发布的点播视频。")
        if ie_result.get('has_drm') is True:
            raise UserError("受 DRM 保护的视频无法下载。")
        return super().process_ie_result(ie_result, download, extra_info)

    def process_video_result(self, info_dict, download=True):
        self.check()
        self.metadata(info_dict)
        for fmt in info_dict.get('formats') or [info_dict]:
            if fmt.get('vcodec') == 'none' or fmt.get('has_drm'):
                continue
            w, h = fmt.get('width'), fmt.get('height')
            if all(isinstance(v, (int, float)) and 0 < v <= 65536 for v in (w, h)):
                self.qualities.add(int(min(w, h)))
        cap = self.params.get('shiying_cap')
        if cap and info_dict.get('formats'):
            # A portrait 1080 × 1920 video belongs in the 1080p tier too.
            def within_limit(fmt):
                sizes = [s for s in (fmt.get('width'), fmt.get('height')) if isinstance(s, (float, int)) and s > 0]
                return fmt.get('vcodec') == 'none' or not sizes or min(sizes) <= cap
            formats = [fmt for fmt in info_dict['formats'] if within_limit(fmt)]
            if not formats:
                raise UserError("该视频没有符合清晰度上限的版本，请选择「最佳可用」重新添加。")
            info_dict['formats'] = formats
        return super().process_video_result(info_dict, download)

    def dl(self, name, info, subtitle=False, test=False):
        self.check()
        if test or subtitle or name == '-' or not info.get('url'):
            return super().dl(name, info, subtitle, test)
        self.started_transfer = True
        fd = get_suitable_downloader(info, self.params)
        protocol = str(info.get('protocol') or '')
        streaming = protocol.startswith(('m3u8', 'http_dash_segments'))
        direct = (fd is HttpFD and protocol in ('http', 'https') and not info.get('request_data')
                  and not info.get('impersonate') and not info.get('is_live') and isinstance(name, str))
        requested = self.params['concurrent_fragment_downloads']
        with self.budget.allocate(requested, self.contenders(), defer=direct) as grant:
            lanes = grant.lanes
            self.params['concurrent_fragment_downloads'] = lanes
            try:
                if direct:
                    downloader = RangeFD(self, self.params)
                    downloader.grant = grant
                    for hook in self._progress_hooks:
                        downloader.add_progress_hook(hook)
                    media = self._copy_infodict(info)
                    if media.get('http_headers') is None:
                        media['http_headers'] = self._calc_headers(media)
                    return downloader.download(name, media, subtitle)
                self.report_transport('HLS' if protocol.startswith('m3u8') else 'DASH' if streaming else '原生',
                                      lanes if streaming else 1)
                return super().dl(name, info, subtitle, test)
            finally:
                self.params['concurrent_fragment_downloads'] = requested

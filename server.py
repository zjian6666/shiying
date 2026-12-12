#!/usr/bin/env python3
"""拾影 — a loopback-only batch media downloader powered by yt-dlp."""
from __future__ import annotations

import argparse
import concurrent.futures
import copy
import ipaddress
import json
import mimetypes
import os
from pathlib import Path
import re
import secrets
import shutil
import signal
import socket
import subprocess
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import quote, urlparse, unquote
from urllib.request import getproxies

import yt_dlp

ROOT = Path(__file__).resolve().parent
TERMINAL = {"completed", "failed", "cancelled", "ready"}
ACTIVE = {"queued", "analyzing", "downloading", "processing"}
TOKEN = secrets.token_urlsafe(32)

# Bound parallelism within each video; the batch queue still runs two videos.
# Native DASH/HLS uses fragment threads. HTTP uses sequential range requests
# below YouTube's documented large-request throttling boundary, with the native
# downloader retaining its fallback for servers that ignore Range headers.
TRANSFER_OPTIONS = {
    "concurrent_fragment_downloads": 8,
    "http_chunk_size": 8 * 1024 * 1024,
    "buffersize": 64 * 1024,
    "socket_timeout": 20,
    "retries": 5,
    "fragment_retries": 5,
}


class UserError(Exception):
    pass


class Cancelled(Exception):
    pass


def validate_url(value, resolve=False):
    if not isinstance(value, str) or len(value) > 4096:
        raise UserError("链接过长或格式不正确。")
    value = value.strip()
    try:
        p = urlparse(value)
        if p.scheme not in {"http", "https"} or not p.hostname or p.username or p.password:
            raise ValueError()
        if p.port not in (None, 80, 443):
            raise ValueError()
        host = p.hostname.lower().rstrip(".")
        if host == "localhost" or host.endswith((".localhost", ".local", ".internal")):
            raise ValueError()
        try:
            address = ipaddress.ip_address(host)
        except ValueError:
            address = None
        if address is not None and not address.is_global:
            raise ValueError()
        if resolve:
            addresses = socket.getaddrinfo(host, p.port or (443 if p.scheme == "https" else 80), type=socket.SOCK_STREAM)
            if not addresses or any(not ipaddress.ip_address(a[4][0]).is_global for a in addresses):
                raise UserError("当前网络无法访问这个视频网站。请确认可以在浏览器中播放原视频，再重试。")
    except ValueError:
        raise UserError("请使用可访问的公开视频网页链接，不支持本机或局域网地址。") from None
    except OSError:
        raise UserError("无法找到视频网站，请检查本机网络后重试。") from None
    return value


def readable_error(exc):
    raw = re.sub(r"\x1b\[[0-9;]*m", "", str(exc)).replace("ERROR: ", "")
    low = raw.lower()
    if "private" in low or "sign in" in low or "login" in low or "cookies" in low or "bot" in low:
        message = "网站要求登录或验证身份。请换用无需登录的公开视频。"
    elif "unsupported url" in low:
        message = "暂不支持这个链接。请粘贴视频详情页，或公开的 MP4 / WebM 直链。"
    elif "drm" in low:
        message = "该视频受 DRM 保护，无法下载。"
    elif any(w in low for w in ("timed out", "connection", "resolve", "network", "ssl")):
        message = "无法连接视频网站。请检查网络是否能访问原视频，再重试。"
    elif "requested format" in low:
        message = "该视频没有可用的所选格式。请尝试“最佳可用”或原始封装。"
    else:
        message = "解析或下载未完成。查看详情后可重试。"
    return message, raw[-1800:]


class QuietLogger:
    def debug(self, message):
        pass

    def warning(self, message):
        pass

    def error(self, message):
        pass


class Manager:
    def __init__(self, data_dir, ffmpeg=None):
        self.data_dir = Path(data_dir).resolve()
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.downloads = self.data_dir / "downloads"
        self.downloads.mkdir(exist_ok=True)
        self.lock = threading.RLock()
        self.jobs = {}
        self.events = {}
        self.processes = {}
        self.ffmpeg = ffmpeg or shutil.which("ffmpeg")
        if not self.ffmpeg:
            try:
                import imageio_ffmpeg
                self.ffmpeg = imageio_ffmpeg.get_ffmpeg_exe()
            except (ImportError, RuntimeError):
                pass
        self.node = shutil.which("node")
        local_node = ROOT / "runtime" / "node" / "bin" / "node"
        if local_node.is_file():
            self.node = str(local_node)
        self.pool = concurrent.futures.ThreadPoolExecutor(max_workers=2, thread_name_prefix="download")
        self._load()

    def _load(self):
        try:
            stored = json.loads((self.data_dir / "history.json").read_text())
            for job in stored:
                if job["status"] in ACTIVE:
                    job.update(status="failed", error="上次运行已结束，点击重试继续下载。", speed=0)
                job["file_available"] = bool(job.get("filepath") and Path(job["filepath"]).is_file())
                self.jobs[job["id"]] = job
                self.events[job["id"]] = threading.Event()
        except (OSError, ValueError, KeyError, TypeError):
            pass

    def _save(self):
        with self.lock:
            tmp = self.data_dir / "history.tmp"
            tmp.write_text(json.dumps(list(self.jobs.values()), ensure_ascii=False), encoding="utf-8")
            tmp.replace(self.data_dir / "history.json")

    def update(self, jid, persist=False, **values):
        with self.lock:
            self.jobs[jid].update(values)
            self.jobs[jid]["updated_at"] = time.time()
            if persist:
                self._save()

    def snapshot(self):
        with self.lock:
            result = []
            for j in self.jobs.values():
                public = {k: v for k, v in j.items() if k != "filepath"}
                public["file_available"] = bool(j.get("filepath") and Path(j["filepath"]).is_file())
                public["file_url"] = f'/files/{j["id"]}' if public["file_available"] else None
                result.append(public)
            return result

    def add(self, urls, options, parse_only=False):
        if not isinstance(urls, list) or not 1 <= len(urls) <= 50:
            raise UserError("每批请添加 1–50 条链接。")
        if not isinstance(options, dict):
            raise UserError("下载选项格式不正确。")
        mode = options.get("mode", "video")
        quality = str(options.get("quality", "1080"))
        container = options.get("container", "mp4")
        connections = options.get("connections", TRANSFER_OPTIONS["concurrent_fragment_downloads"])
        if type(connections) is not int or connections not in {1, 4, 8}:
            raise UserError("分片连接数请选择 1、4 或 8。")
        proxy = options.get("proxy", "")
        if not isinstance(proxy, str) or len(proxy) > 300:
            raise UserError("代理地址格式不正确。")
        proxy = proxy.strip()
        if proxy:
            try:
                p = urlparse(proxy)
                if p.scheme not in {"http", "https", "socks5", "socks5h"} or not p.hostname or not p.port or p.username or p.password or p.path not in {"", "/"} or p.query or p.fragment:
                    raise ValueError()
            except ValueError:
                raise UserError("请填写代理地址和端口，例如 http://127.0.0.1:7890；不支持带账号密码的地址。") from None
        if mode not in {"video", "audio"} or quality not in {"best", "2160", "1440", "1080", "720", "480"} or container not in {"mp4", "original"}:
            raise UserError("下载格式或清晰度选项无效。")
        if not self.ffmpeg and (mode == "audio" or container == "mp4"):
            raise UserError("音视频处理组件尚未就绪，请重新运行启动程序安装。")
        clean = list(dict.fromkeys(validate_url(u) for u in urls))
        ids, skipped = [], 0
        with self.lock:
            if sum(j["status"] in ACTIVE for j in self.jobs.values()) + len(clean) > 100:
                raise UserError("队列已满，请等待部分下载完成后再添加。")
            for url in clean:
                if any(j["url"] == url and j["status"] in ACTIVE for j in self.jobs.values()):
                    skipped += 1
                    continue
                jid = secrets.token_hex(8)
                self.jobs[jid] = dict(id=jid, url=url, title=urlparse(url).hostname,
                    status="queued", progress=0, speed=0, eta=None, downloaded=0,
                    total=0, thumbnail=None, duration=None, uploader=None, source=urlparse(url).hostname,
                    options=dict(mode=mode, quality=quality, container=container, proxy=proxy,
                                 connections=connections), parse_only=bool(parse_only),
                    created_at=time.time(), updated_at=time.time(), error=None, detail=None, filename=None,
                    filepath=None, file_available=False)
                self.events[jid] = threading.Event()
                ids.append(jid)
            self._save()
        for jid in ids:
            self.pool.submit(self.run, jid)
        return {"ids": ids, "skipped": skipped + len(urls) - len(clean)}

    def action(self, jid, action):
        with self.lock:
            if jid not in self.jobs:
                raise UserError("任务不存在。")
            j = self.jobs[jid]
            if action == "cancel":
                if j["status"] in ACTIVE:
                    self.events[jid].set()
                    process = self.processes.get(jid)
                    if process and process.poll() is None:
                        process.terminate()
                    # Active workers acknowledge cancellation themselves, before retry is enabled.
                    self.update(jid, persist=True, cancelling=True)
                return
            if action in {"retry", "download"}:
                if j["status"] not in {"failed", "cancelled", "ready"}:
                    raise UserError("该任务当前无法重试。")
                self.events[jid] = threading.Event()
                self.update(jid, persist=True, status="queued", progress=0, speed=0, error=None,
                            detail=None, parse_only=False, cancelling=False)
                self.pool.submit(self.run, jid)
                return
            raise UserError("未知的任务操作。")

    def check_cancel(self, jid):
        if self.events[jid].is_set():
            raise Cancelled()

    def run_process(self, jid, args):
        self.check_cancel(jid)
        error_file = self.data_dir / f"ffmpeg-{jid}.log"
        try:
            with error_file.open("w+b") as log:
                proc = subprocess.Popen(args, stdout=subprocess.DEVNULL, stderr=log)
                with self.lock:
                    self.processes[jid] = proc
                while proc.poll() is None:
                    if self.events[jid].wait(.15):
                        proc.terminate()
                        try:
                            proc.wait(5)
                        except subprocess.TimeoutExpired:
                            proc.kill()
                            proc.wait()
                        raise Cancelled()
                if proc.returncode:
                    log.seek(max(0, log.tell() - 1800))
                    raise RuntimeError(log.read().decode("utf-8", errors="replace"))
                self.check_cancel(jid)
        finally:
            with self.lock:
                self.processes.pop(jid, None)
            error_file.unlink(missing_ok=True)

    def run(self, jid):
        try:
            self.check_cancel(jid)
            self.update(jid, status="analyzing", cancelling=False)
            with self.lock:
                j = copy.deepcopy(self.jobs[jid])
            # Proxies may resolve public hostnames remotely even when local DNS is unavailable.
            validate_url(j["url"], resolve=not bool(j["options"].get("proxy") or getproxies()))
            folder = self.downloads / jid
            folder.mkdir(exist_ok=True)
            base = dict(quiet=True, no_warnings=True, logger=QuietLogger(), noplaylist=True,
                        **TRANSFER_OPTIONS, cachedir=False,
                        restrictfilenames=False, windowsfilenames=True, trim_file_name=160,
                        outtmpl=str(folder / "%(title).140B.%(ext)s"),
                        continuedl=True, overwrites=False, max_filesize=10 * 1024**3)
            base["concurrent_fragment_downloads"] = j["options"].get(
                "connections", TRANSFER_OPTIONS["concurrent_fragment_downloads"])
            if self.node:
                base["js_runtimes"] = {"node": {"path": self.node}}
            if j["options"].get("proxy"):
                base["proxy"] = j["options"]["proxy"]
            if self.ffmpeg:
                base["ffmpeg_location"] = self.ffmpeg
            with yt_dlp.YoutubeDL(base) as ydl:
                info = ydl.extract_info(j["url"], download=False)
            self.check_cancel(jid)
            if not info or info.get("_type") in {"playlist", "multi_video"} or info.get("entries") is not None:
                raise UserError("请添加单个视频的链接；批量下载可每行粘贴一个视频链接。")
            if info.get("is_live"):
                raise UserError("当前版本支持已发布的视频，请等待直播结束后再下载。")
            thumb = info.get("thumbnail")
            if thumb and urlparse(thumb).scheme not in {"http", "https"}:
                thumb = None
            self.update(jid, persist=True, title=info.get("title") or info.get("id") or j["url"],
                        thumbnail=thumb, duration=info.get("duration"), uploader=info.get("uploader"),
                        source=info.get("extractor_key") or urlparse(j["url"]).hostname)
            if j["parse_only"]:
                self.update(jid, persist=True, status="ready")
                return
            self.check_cancel(jid)
            opt = j["options"]
            # Generic direct media links often have no height metadata; allow that case.
            cap = "" if opt["quality"] == "best" else f'[height<=?{opt["quality"]}]'
            if opt["mode"] == "audio":
                base["format"] = "bestaudio/best"
            elif self.ffmpeg:
                if opt["container"] == "mp4":
                    base["format"] = f"bestvideo{cap}[ext=mp4]+bestaudio[ext=m4a]/best{cap}[ext=mp4]/bestvideo{cap}+bestaudio/best{cap}"
                else:
                    base["format"] = f"bestvideo{cap}+bestaudio/best{cap}"
                base["merge_output_format"] = "mkv"  # Download merger is container-neutral; MP4 is finalized below.
            else:
                base["format"] = f"best{cap}[vcodec!=none][acodec!=none]/best{cap}"
            def progress(d):
                self.check_cancel(jid)
                if d.get("status") == "downloading":
                    total = d.get("total_bytes") or d.get("total_bytes_estimate") or 0
                    done = d.get("downloaded_bytes") or 0
                    self.update(jid, status="downloading", progress=min(97, done / total * 97) if total else 0,
                                downloaded=done, total=total, speed=d.get("speed") or 0, eta=d.get("eta"))
                elif d.get("status") == "finished":
                    self.update(jid, status="processing", progress=98, speed=0, eta=None)
            def post_hook(d):
                self.check_cancel(jid)
                self.update(jid, status="processing", speed=0)
            base.update(progress_hooks=[progress], postprocessor_hooks=[post_hook])
            self.update(jid, status="downloading")
            with yt_dlp.YoutubeDL(base) as ydl:
                # Re-select requested formats from the metadata without a second extraction.
                info = ydl.process_ie_result(info, download=True)
            self.check_cancel(jid)
            paths = [Path(info.get("filepath", ""))]
            paths.extend(Path(d["filepath"]) for d in info.get("requested_downloads", []) if d.get("filepath"))
            paths.extend(p for p in folder.iterdir() if p.suffix.lower() in {".mp4", ".mkv", ".webm", ".m4a", ".mp3", ".opus", ".ogg", ".mov", ".flv", ".aac", ".wav", ".ts"})
            source = next((p for p in paths if p.is_file() and p.resolve().is_relative_to(folder.resolve())), None)
            if not source:
                raise RuntimeError("下载结束但未找到媒体文件。")
            self.update(jid, status="processing", progress=98, speed=0)
            final = source
            if opt["mode"] == "audio":
                final = source.with_suffix(".mp3")
                if source != final:
                    self.run_process(jid, [self.ffmpeg, "-nostdin", "-y", "-i", str(source), "-vn", "-c:a", "libmp3lame", "-b:a", "192k", str(final)])
            elif opt["container"] == "mp4" and source.suffix != ".mp4":
                final = source.with_suffix(".mp4")
                self.run_process(jid, [self.ffmpeg, "-nostdin", "-y", "-i", str(source), "-map", "0:v:0", "-map", "0:a:0?", "-c:v", "copy", "-c:a", "aac", "-movflags", "+faststart", str(final)])
            self.check_cancel(jid)
            if source != final:
                source.unlink(missing_ok=True)
            self.update(jid, persist=True, status="completed", progress=100, filename=final.name,
                        filepath=str(final.resolve()), total=final.stat().st_size, downloaded=final.stat().st_size,
                        file_available=True, speed=0, eta=None, cancelling=False)
        except Exception as exc:
            if isinstance(exc, Cancelled) or self.events[jid].is_set():
                self.update(jid, persist=True, status="cancelled", speed=0, cancelling=False, error=None)
            else:
                message, detail = (str(exc), None) if isinstance(exc, UserError) else readable_error(exc)
                self.update(jid, persist=True, status="failed", speed=0, cancelling=False, error=message, detail=detail)

    def close(self):
        for jid, event in self.events.items():
            if self.jobs[jid]["status"] in ACTIVE:
                event.set()
        self._save()
        self.pool.shutdown(wait=False, cancel_futures=True)


class Handler(BaseHTTPRequestHandler):
    server_version = "Shiying/1.0"

    def log_message(self, fmt, *args):
        if args and "500" in str(args):
            super().log_message(fmt, *args)

    @property
    def manager(self):
        return self.server.manager

    def security(self):
        port = self.server.server_port
        allowed = {f"127.0.0.1:{port}", f"localhost:{port}"}
        if self.headers.get("Host") not in allowed:
            self.reply(403, {"error": "仅允许本机访问。"})
            return False
        origin = self.headers.get("Origin")
        if origin and origin not in {f"http://{h}" for h in allowed}:
            self.reply(403, {"error": "不允许来自其他网页的请求。"})
            return False
        return True

    def reply(self, status, body, mime="application/json; charset=utf-8"):
        payload = json.dumps(body, ensure_ascii=False).encode() if isinstance(body, (dict, list)) else body
        self.send_response(status)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(payload)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Security-Policy", "default-src 'self'; img-src 'self' https: http:; style-src 'self'; script-src 'self'; object-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'")
        self.end_headers()
        try:
            self.wfile.write(payload)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def do_GET(self):
        if not self.security():
            return
        path = urlparse(self.path).path
        if path == "/api/status":
            return self.reply(200, dict(app="shiying", engine=yt_dlp.version.__version__, ffmpeg=bool(self.manager.ffmpeg),
                node=bool(self.manager.node), concurrency=2, max_batch=50, download_dir=str(self.manager.downloads)))
        if path == "/api/jobs":
            return self.reply(200, {"jobs": self.manager.snapshot()})
        if path.startswith("/files/"):
            jid = path.removeprefix("/files/")
            with self.manager.lock:
                job = self.manager.jobs.get(jid, {})
                f = Path(job["filepath"]) if job.get("filepath") else None
            if not f or not f.is_file() or not f.resolve().is_relative_to(self.manager.downloads):
                return self.reply(404, {"error": "文件不存在，请重新下载。"})
            self.send_response(200)
            self.send_header("Content-Type", mimetypes.guess_type(f.name)[0] or "application/octet-stream")
            self.send_header("Content-Length", str(f.stat().st_size))
            self.send_header("Content-Disposition", f"attachment; filename=\"video{f.suffix}\"; filename*=UTF-8''{quote(f.name)}")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            try:
                with f.open("rb") as src:
                    shutil.copyfileobj(src, self.wfile, 1024 * 1024)
            except (BrokenPipeError, ConnectionResetError):
                pass
            return
        target = ROOT / "web" / ("index.html" if path == "/" else unquote(path).lstrip("/"))
        if not target.resolve().is_relative_to((ROOT / "web").resolve()) or not target.is_file():
            return self.reply(404, {"error": "页面不存在。"})
        data = target.read_bytes()
        if target.name == "index.html":
            data = data.replace(b"__SESSION_TOKEN__", TOKEN.encode())
        self.reply(200, data, (mimetypes.guess_type(target.name)[0] or "application/octet-stream") + ("; charset=utf-8" if target.suffix in {".html", ".css", ".js", ".svg"} else ""))

    def do_POST(self):
        if not self.security():
            return
        if not secrets.compare_digest(self.headers.get("X-Shiying-Token", ""), TOKEN):
            return self.reply(403, {"error": "页面已过期，请刷新后再试。"})
        try:
            length = int(self.headers.get("Content-Length", 0))
            if not 0 < length <= 262144 or self.headers.get_content_type() != "application/json":
                raise UserError("请求格式不正确。")
            data = json.loads(self.rfile.read(length))
            if not isinstance(data, dict):
                raise UserError("请求格式不正确。")
            path = urlparse(self.path).path
            if path == "/api/batch":
                return self.reply(200, self.manager.add(data.get("urls"), data.get("options", {}), data.get("parse_only", False)))
            if path == "/api/action":
                self.manager.action(data.get("id"), data.get("action"))
                return self.reply(200, {"ok": True})
            if path == "/api/clear":
                with self.manager.lock:
                    remove = [jid for jid, j in self.manager.jobs.items() if j["status"] in TERMINAL and j["status"] != "ready"]
                    for jid in remove:
                        del self.manager.jobs[jid]
                        self.manager.events.pop(jid, None)
                    self.manager._save()
                return self.reply(200, {"ok": True, "removed": len(remove)})
            if path == "/api/open-folder":
                if os.name == "posix" and shutil.which("open"):
                    subprocess.Popen(["open", str(self.manager.downloads)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                return self.reply(200, {"path": str(self.manager.downloads)})
            self.reply(404, {"error": "接口不存在。"})
        except (UserError, ValueError, TypeError) as exc:
            self.reply(400, {"error": str(exc)})
        except Exception:
            self.reply(500, {"error": "操作未完成，请稍后重试。"})


def main():
    parser = argparse.ArgumentParser(description="拾影本机视频下载工具")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--data-dir", default=str(ROOT / "data"))
    args = parser.parse_args()
    server = ThreadingHTTPServer(("127.0.0.1", args.port), Handler)
    server.daemon_threads = True
    server.manager = Manager(args.data_dir)
    print(f"拾影已启动：http://127.0.0.1:{server.server_port}", flush=True)
    print(f"下载文件保存在：{server.manager.downloads}", flush=True)
    def stop(*_):
        threading.Thread(target=server.shutdown, daemon=True).start()
    signal.signal(signal.SIGINT, stop)
    signal.signal(signal.SIGTERM, stop)
    try:
        server.serve_forever(poll_interval=.2)
    finally:
        server.manager.close()
        server.server_close()


if __name__ == "__main__":
    main()

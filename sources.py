"""Handle links copied from sharing sheets. Never read a browser profile."""
from __future__ import annotations

import copy
import hashlib
import io
import ipaddress
import json
import re
import socket
from html.parser import HTMLParser
from urllib.parse import parse_qs, urljoin, urlsplit, urlunsplit

import requests
from yt_dlp.cookies import YoutubeDLCookieJar
from yt_dlp.utils import js_to_json, parse_duration


class UserError(Exception):
    pass


class Cancelled(Exception):
    pass


FAMILIES = {
    "抖音": ("douyin.com", "iesdouyin.com"),
    "小红书": ("xiaohongshu.com", "xhslink.com", "rednote.com"),
    "哔哩哔哩": ("bilibili.com", "b23.tv", "bili2233.cn", "bilibili.tv"),
    "YouTube": ("youtube.com", "youtu.be", "youtube-nocookie.com"),
    "X": ("x.com", "twitter.com", "t.co"),
    "快手": ("kuaishou.com", "gifshow.com"),
    "TikTok": ("tiktok.com",),
    "Vimeo": ("vimeo.com",),
    "微博": ("weibo.com", "weibo.cn"),
    "Instagram": ("instagram.com",),
    "Facebook": ("facebook.com", "fb.watch"),
    "Twitch": ("twitch.tv",),
    "西瓜视频": ("ixigua.com",),
    "Dailymotion": ("dailymotion.com", "dai.ly"),
    "Reddit": ("reddit.com", "redd.it"),
    "Niconico": ("nicovideo.jp", "nico.ms"),
    "优酷": ("youku.com",),
    "AcFun": ("acfun.cn",),
    "腾讯视频": ("v.qq.com",),
    "爱奇艺": ("iqiyi.com",),
    "好看视频": ("haokan.baidu.com",),
    "今日头条": ("toutiao.com",),
    "VK": ("vk.com", "vkvideo.ru"),
    "Rumble": ("rumble.com",),
    "TED": ("ted.com",),
    "Internet Archive": ("archive.org",),
    "知乎": ("zhihu.com",),
    "央视网": ("cctv.com", "cntv.cn"),
    "新浪视频": ("video.sina.com.cn",),
    "芒果 TV": ("mgtv.com",),
    "斗鱼": ("douyu.com",),
    "梨视频": ("pearvideo.com",),
    "美拍": ("meipai.com",),
    "新片场": ("xinpianchang.com",),
    "搜狐视频": ("tv.sohu.com",),
    "Pinterest": ("pinterest.com", "pin.it"),
    "Tumblr": ("tumblr.com",),
    "LinkedIn": ("linkedin.com",),
    "Wistia": ("wistia.com", "wistia.net"),
    "Imgur": ("imgur.com",),
    "Bluesky": ("bsky.app",),
    "Loom": ("loom.com",),
    "Streamable": ("streamable.com",),
    "Kick": ("kick.com",),
    "Coub": ("coub.com",),
    "Rutube": ("rutube.ru",),
    "OK.ru": ("ok.ru",),
    "NOWNESS": ("nowness.com",),
    "9GAG": ("9gag.com",),
}
SHORT = {"v.douyin.com", "b23.tv", "bili2233.cn", "xhslink.com", "www.xhslink.com",
         "t.co", "v.kuaishou.com", "v.ixigua.com", "vm.tiktok.com", "vt.tiktok.com", "dai.ly", "nico.ms", "pin.it"}
SHARE_LINK = re.compile(
    r'''(?:https?://|(?<![a-zA-Z0-9._@/-])(?=(?:(?:www|m|v|vm|vt)\.)?(?:'''
    + '|'.join(re.escape(domain) for domains in FAMILIES.values() for domain in domains)
    + r''')/|(?:[a-z0-9-]+\.)+[a-z]{2,24}/))[^\s<>"“”‘’【】《》「」。，、！？；：\u200b]+''', re.I)
MAX_BATCH = 50
TRAILING = ".,;!，。！、》】）'…"


def domain_in(host, base):
    return host == base or host.endswith('.' + base)


def site_for(url):
    host = (urlsplit(url).hostname or '').lower().rstrip('.')
    return next((name for name, domains in FAMILIES.items()
                 if any(domain_in(host, domain) for domain in domains)), host)


def validate_url(value, resolve=False):
    if not isinstance(value, str) or not 1 <= len(value) <= 8192:
        raise UserError("链接过长或格式不正确。")
    value = value.strip()
    try:
        p = urlsplit(value)
        host = (p.hostname or "").lower().rstrip(".")
        if (p.scheme not in {"http", "https"} or not host or p.username is not None
                or p.password is not None or p.port not in (None, 80, 443)
                or re.search(r"[\s\\\x00-\x1f\x7f]", value) or "%" in host):
            raise ValueError()
        if host == "localhost" or host.endswith((".localhost", ".local", ".internal", ".home.arpa")):
            raise ValueError()
        try:
            address = ipaddress.ip_address(host)
        except ValueError:
            address = None
            # Reject alternate representations of numeric local addresses.
            if "." not in host or re.fullmatch(r"(?:0x[0-9a-f]+|\d+)(?:\.(?:0x[0-9a-f]+|\d+))*", host):
                raise ValueError()
        if address is not None and (not address.is_global or address.is_multicast):
            raise ValueError()
        if resolve:
            addresses = socket.getaddrinfo(host, p.port or (443 if p.scheme == "https" else 80), type=socket.SOCK_STREAM)
            if not addresses or any(not ipaddress.ip_address(a[4][0]).is_global for a in addresses):
                raise UserError("这个地址没有解析到公网。请检查网络或代理设置。")
    except (ValueError, UnicodeError):
        raise UserError("请使用公开的 HTTP 或 HTTPS 视频链接，不支持本机或局域网地址。") from None
    except OSError:
        raise UserError("无法找到视频网站，请检查网络或代理设置。") from None
    return value


def normalize(url):
    """Keep signed query strings intact. Only canonicalize well-known share forms."""
    url = validate_url(url)
    p = urlsplit(url)
    host = (p.hostname or '').rstrip('.').lower()
    if host in ('douyin.com', 'www.douyin.com', 'm.douyin.com', 'iesdouyin.com', 'www.iesdouyin.com'):
        match = re.match(r'^/(?:share/)?(?:video|note)/(\d+)(?:/|$)', p.path)
        vid = match[1] if match else parse_qs(p.query).get('modal_id', [''])[0]
        if re.fullmatch(r'\d{5,25}', vid):
            return f'https://www.douyin.com/video/{vid}'
    elif host in ('xiaohongshu.com', 'm.xiaohongshu.com', 'www.xiaohongshu.com', 'www.rednote.com'):
        match = re.match(r'^/(?:explore|discovery/item|user/profile/[0-9a-f]+)/([0-9a-f]{12,})(?:/|$)', p.path, re.I)
        if match:
            path = p.path if p.path.startswith(('/discovery/item/', '/explore/')) else '/explore/' + match[1]
            return urlunsplit(('https', 'www.xiaohongshu.com', path, p.query, ''))
    elif host in ('m.bilibili.com', 'www.bilibili.com', 'bilibili.com') and p.path.startswith('/video/'):
        return urlunsplit(('https', 'www.bilibili.com', p.path.rstrip('/'), p.query, p.fragment))
    elif host in ('x.com', 'www.x.com', 'twitter.com', 'mobile.twitter.com', 'www.twitter.com'):
        match = re.match(r'^/(?:i/web|[^/]+)/status/(\d+)(/video/\d+)?(?:/|$)', p.path)
        if match:
            return 'https://x.com' + p.path.rstrip('/')
    return url


def extract_links(values):
    if isinstance(values, str):
        values = [values]
    if not isinstance(values, list) or not all(isinstance(item, str) for item in values):
        raise UserError("请粘贴视频链接或导入 TXT 文件。")
    seen, total = {}, 0
    for entry in values:
        for match in SHARE_LINK.finditer(entry):
            url = match[0].rstrip(TRAILING)
            for left, right in (('(', ')'), ('[', ']')):
                while url.endswith(right) and url.count(right) > url.count(left):
                    url = url[:-1]
            if not re.match(r'https?://', url, re.I):
                url = 'https://' + url
            url = normalize(url.replace('&amp;', '&'))
            seen[url] = None
            total += 1
            if len(seen) > MAX_BATCH:
                raise UserError(f"每批最多添加 {MAX_BATCH} 个不同的链接，请分批提交。")
    if not seen:
        raise UserError("没有找到有效链接。请复制含有网址的分享文案，或粘贴视频详情页地址。")
    return list(seen), total - len(seen)


def cookies_from_text(text):
    """Parse user-selected Netscape cookies in memory; drop unrelated site data."""
    if not isinstance(text, str) or len(text.encode('utf-8')) > 1_048_576:
        raise UserError("请选择不超过 1 MB 的 Netscape 格式 Cookie 文件。")
    lines = ['# Netscape HTTP Cookie File']
    for line in text.lstrip('\ufeff').splitlines():
        line = line.removeprefix('#HttpOnly_')
        if not line or line.startswith('#'):
            continue
        fields = line.split('\t')
        if len(fields) != 7:
            continue
        domain, subs, path, secure, expires, name, value = fields
        domain = domain.lower()
        if (subs not in ('TRUE', 'FALSE') or secure not in ('TRUE', 'FALSE')
                or not name or not path.startswith('/') or not re.fullmatch(r'\d{0,12}', expires)
                or not re.fullmatch(r'\.?[a-z0-9.-]+', domain)
                or any(ord(c) < 32 for c in name + value)):
            continue
        if not any(domain_in(domain.lstrip('.'), d) for domains in FAMILIES.values() for d in domains):
            continue
        fields[0] = ('.' if subs == 'TRUE' else '') + domain.lstrip('.')
        # Account cookies are restricted to encrypted connections.
        fields[3] = 'TRUE'
        lines.append('\t'.join(fields))
    jar = YoutubeDLCookieJar()
    try:
        jar.load(io.StringIO('\n'.join(lines) + '\n'))
    except Exception:
        raise UserError("无法读取该文件，请检查是否为 Netscape Cookie 格式。") from None
    selected = tuple(c for c in jar if not c.is_expired())
    if not selected:
        raise UserError("没有找到适用于支持平台的有效 Cookie，请检查文件格式与有效期。")
    return selected


def install_cookies(ydl, cookies, url):
    domains = FAMILIES.get(site_for(url), ())
    for cookie in cookies:
        if any(domain_in(cookie.domain.lstrip('.'), d) for d in domains):
            ydl.cookiejar.set_cookie(copy.copy(cookie))


def public_page(url, *, proxy='', cancel=lambda: None, expand_only=False, resolve=True):
    """Follow public share redirects without propagating account credentials."""
    with requests.Session() as client:
        client.trust_env = False
        client.proxies.update({'http': proxy, 'https': proxy} if proxy else requests.utils.get_environ_proxies(url))
        # Mobile share pages can redirect desktop browsers to a JS-only landing page.
        client.headers['User-Agent'] = ('Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) '
                                        'AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.0 '
                                        'Mobile/15E148 Safari/604.1')
        for _ in range(7):
            cancel()
            url = validate_url(url, resolve=resolve and not client.proxies)
            if expand_only and urlsplit(url).hostname not in SHORT:
                return normalize(url), ''
            with client.get(url, stream=True, allow_redirects=False, timeout=(8, 12)) as response:
                if response.is_redirect:
                    url = urljoin(url, response.headers['Location'])
                    continue
                response.raise_for_status()
                if expand_only:
                    return normalize(response.url), ''
                if not any(t in response.headers.get('Content-Type', '') for t in ('html','text/plain')):
                    return url, ''
                buf = bytearray()
                for part in response.iter_content(65536):
                    cancel()
                    buf.extend(part)
                    if len(buf) >= 5 * 1024 * 1024:
                        break
                return response.url, buf.decode('utf-8', 'replace')
    raise UserError("分享链接跳转次数过多，请使用原视频详情页链接。")


class MediaHTML(HTMLParser):
    """Extract the site's own video tags and structured data, without executing page scripts."""
    def __init__(self):
        super().__init__()
        self.videos, self.scripts, self.meta = [], [], {}
        self.frames = []
        self.base = None
        self._script = None
        self._video = self._title = False
        self.title = ''

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == 'base' and not self.base:
            self.base = attrs.get('href')
        if tag == 'title':
            self._title = True
        if tag == 'meta' and attrs.get('content'):
            self.meta[(attrs.get('property') or attrs.get('name') or '').lower()] = attrs['content']
        if tag == 'iframe':
            self.frames.append(attrs.get('data-src') or attrs.get('data-lazy-src') or attrs.get('src'))
        if tag == 'video':
            self._video = True
            if attrs.get('poster'):
                self.meta.setdefault('og:image', attrs['poster'])
        if tag == 'video' or (tag == 'source' and self._video):
            for key in ('src', 'data-src', 'data-lazy-src', 'data-video-src', 'data-hls', 'data-dash', 'data-mp4'):
                if attrs.get(key):
                    kind = {'data-hls': 'application/vnd.apple.mpegurl',
                            'data-dash': 'application/dash+xml'}.get(key, attrs.get('type'))
                    self.videos.append((attrs[key], kind))
        if tag == 'link' and attrs.get('as') == 'video' and attrs.get('href'):
            self.videos.append((attrs['href'], attrs.get('type')))
        if tag == 'script':
            self._script = [attrs, '']

    def handle_data(self, data):
        if self._title:
            self.title += data
        if self._script is not None:
            self._script[1] += data

    def handle_endtag(self, tag):
        if tag == 'title':
            self._title = False
        if tag == 'video':
            self._video = False
        if tag == 'script' and self._script is not None:
            self.scripts.append(self._script)
            self._script = None


def video_objects(data, depth=0):
    """Find a VideoObject in schema.org JSON-LD, including article graphs."""
    if depth > 8:
        return
    if isinstance(data, list):
        for item in data[:100]:
            yield from video_objects(item, depth + 1)
    if isinstance(data, dict):
        kind = data.get('@type') or ''
        if any(isinstance(s, str) and s.rsplit('/', 1)[-1].lower() == 'videoobject'
               for s in (kind if isinstance(kind, list) else [kind])):
            yield data
        for key in ('@graph', 'mainEntity', 'mainEntityOfPage', 'subjectOf', 'video', 'associatedMedia',
                    'hasPart', 'itemListElement', 'item'):
            if key in data:
                yield from video_objects(data[key], depth + 1)


def public_formats(page, url, video_id):
    """Read media advertised on the public share page when the primary extractor has no result."""
    parser = MediaHTML()
    parser.feed(page)
    metadata = parser.meta
    title = metadata.get('og:title')
    thumbnail = metadata.get('og:image')
    duration = parse_duration(metadata.get('video:duration'))
    streams = {}
    embeds = []
    parts = urlsplit(url)
    referer = urlunsplit((parts.scheme, parts.netloc, parts.path, '', ''))
    base = url
    if parser.base:
        try:
            base = validate_url(urljoin(url, parser.base))
        except (UserError, ValueError):
            pass

    def absolute(src):
        # HTMLParser has already unescaped tag attributes. A second HTML
        # unescape can corrupt signed query parameters such as "&not=...".
        if not isinstance(src, str) or not src.strip() or src.lstrip().startswith(('#', 'data:', 'blob:')):
            return None
        try:
            value = validate_url(urljoin(base, src.strip().replace('&amp;', '&')))
            if urlsplit(value)._replace(fragment='') != parts._replace(fragment=''):
                return value
        except (UserError, ValueError):
            pass
        return None

    def dimension(value):
        if isinstance(value, dict):
            value = value.get('value')
        if isinstance(value, int) and value > 0:
            return value
        if isinstance(value, str) and re.fullmatch(r'[1-9]\d{0,4}(?:px)?', value):
            return int(value.removesuffix('px'))
        return None

    def add_stream(src, height=None, width=None, kind=None):
        if isinstance(src, list):
            for item in src[:16]:
                if isinstance(item, str):
                    add_stream(item, height, width, kind)
            return
        src = absolute(src)
        if not src or len(streams) >= 48:
            return
        path = urlsplit(src).path.lower()
        if re.search(r'\.(?:html?|jpg|jpeg|webp|png|js|css|svg|vtt|srt|gif|avif)$', path):
            return
        # Do not forward signed page query parameters to another origin.
        f = streams.setdefault(src, dict(url=src, ext='mp4', format_id=f'page-{len(streams)}',
                                       http_headers={'Referer': referer, 'Accept-Encoding': 'identity'}))
        for name, value in [('height', height), ('width', width)]:
            if size := dimension(value):
                f[name] = size
        mime = kind.partition(';')[0].strip().lower() if isinstance(kind, str) else ''
        if path.endswith('.m3u8') or mime in ('application/vnd.apple.mpegurl', 'application/x-mpegurl',
                                               'audio/mpegurl', 'audio/x-mpegurl'):
            f.update(protocol='m3u8_native', manifest_url=src)
        elif path.endswith('.mpd') or mime == 'application/dash+xml':
            f.update(protocol='http_dash_segments', manifest_url=src)
        elif mime == 'video/webm':
            f['ext'] = 'webm'
        for ext in ('webm', 'mov', 'm4v', 'mkv', 'flv', 'ogv'):
            if path.endswith('.' + ext):
                f['ext'] = ext

    def add_embed(src, *, declared=False):
        value = absolute(src)
        if not value:
            return
        if re.search(r'\.(?:mp4|webm|m3u8|mpd|m4v|mov)$', urlsplit(value).path, re.I):
            add_stream(value)
        # Restrict plain iframe discovery to known players. Avoid unrelated
        # login, advertising and analytics frames on the same page.
        elif declared or site_for(value) in {
                'YouTube', 'Vimeo', '哔哩哔哩', 'Wistia', 'Dailymotion', 'TikTok',
                'Loom', 'Streamable', 'Rutube', 'TED', 'Rumble', 'Twitch'}:
            embeds.append(value)

    for src, kind in parser.videos:
        add_stream(src, kind=kind)
    for key in ('og:video:secure_url', 'og:video:url', 'og:video', 'twitter:player:stream'):
        src = metadata.get(key)
        mime = metadata.get('twitter:player:stream:content_type' if key.startswith('twitter:') else 'og:video:type', '')
        if src and (re.search(r'\.(?:mp4|webm|m3u8|mpd|mov|m4v)(?:$|[?#])', src, re.I)
                    or mime.startswith('video/') or 'mpegurl' in mime.lower() or 'dash+xml' in mime.lower()):
            add_stream(src, metadata.get('og:video:height'), metadata.get('og:video:width'), mime)
        elif src:
            add_embed(src, declared=mime == 'text/html')

    for attrs, data in parser.scripts:
        try:
            if (attrs.get('type') or '').partition(';')[0].strip().lower() == 'application/ld+json':
                structured = json.loads(data)
                for obj in video_objects(structured):
                    title = title or obj.get('name')
                    duration = duration or parse_duration(obj.get('duration'))
                    cover = obj.get('thumbnailUrl')
                    if isinstance(cover, list) and cover:
                        cover = cover[0]
                    if isinstance(cover, str):
                        thumbnail = thumbnail or cover
                    add_stream(obj.get('contentUrl'), obj.get('height'), obj.get('width'), obj.get('encodingFormat'))
                    add_embed(obj.get('embedUrl'), declared=True)
                continue
            script = re.search(r'(?:window\.)?(_{1,2}ROUTER_DATA_?|__INITIAL_STATE__|__APOLLO_STATE__)\s*=\s*', data)
            if not script:
                continue
            raw = data[script.end():].lstrip()
            try:
                state = json.JSONDecoder().raw_decode(raw)[0]
            except ValueError:
                state = json.JSONDecoder().raw_decode(js_to_json(raw))[0]
            if not isinstance(state, dict):
                continue
            if site_for(url) == '抖音':
                for block in state.get('loaderData', {}).values():
                    if not isinstance(block, dict):
                        continue
                    for item in (block.get('videoInfoRes') or {}).get('item_list') or []:
                        if str(item.get('aweme_id')) != video_id:
                            continue
                        title = item.get('desc') or title
                        video = item.get('video') or {}
                        millis = video.get('duration') or item.get('duration')
                        if isinstance(millis, (int, float)):
                            duration = millis / 1000
                        covers = (video.get('cover') or {}).get('url_list')
                        if covers:
                            thumbnail = thumbnail or covers[0]
                        for src in (video.get('play_addr') or {}).get('url_list', []):
                            add_stream(src, video.get('height'), video.get('width'))
                        for bitrate in video.get('bit_rate') or []:
                            play = bitrate.get('play_addr') or {}
                            for src in play.get('url_list') or []:
                                add_stream(src, play.get('height'), play.get('width'))
            elif site_for(url) == '小红书':
                note = state.get('note', {}).get('noteDetailMap', {}).get(video_id, {}).get('note') or {}
                if not note:
                    mobile = state.get('noteData', {}).get('data', {}).get('noteData') or {}
                    if str(mobile.get('noteId') or mobile.get('id')) == video_id:
                        note = mobile
                title = note.get('title') or note.get('desc') or title
                for group in note.get('video', {}).get('media', {}).get('stream', {}).values():
                    for f in group or []:
                        add_stream(f.get('masterUrl'), f.get('height'), f.get('width'))
            elif site_for(url) == '快手':
                for item in state.get('defaultClient', {}).values():
                    if not isinstance(item, dict) or str(item.get('id')) != video_id:
                        continue
                    title = item.get('caption') or title
                    add_stream(item.get('photoUrl'), item.get('height'), item.get('width'))
        except (ValueError, AttributeError, TypeError, RecursionError):
            continue
    if not streams:
        add_embed(metadata.get('twitter:player'), declared=True)
        for frame in parser.frames[:24]:
            add_embed(frame)
    if not streams and embeds:
        if len(set(embeds)) > 1:
            raise UserError('网页中有多个播放器，请复制目标视频的独立链接。')
        return {'_type': 'url', 'url': embeds[0]}
    if not streams:
        return None
    return dict(id=video_id, title=str(title or parser.title.strip() or video_id)[:200], duration=duration,
                webpage_url=url, thumbnail=absolute(thumbnail),
                extractor=site_for(url), extractor_key=site_for(url), formats=list(streams.values()))


def public_fallback(url, proxy, cancel, *, generic=False):
    site = site_for(url)
    known = site in ('抖音', '小红书', '快手')
    if not known and not generic:
        return None
    vid = urlsplit(url).path.rstrip('/').rsplit('/', 1)[-1]
    if not re.fullmatch('[0-9a-zA-Z_-]{5,80}', vid):
        if known:
            return None
        vid = hashlib.sha256(url.encode('utf-8')).hexdigest()[:16]
    share = f'https://www.iesdouyin.com/share/video/{vid}/' if site == '抖音' else url
    final, page = public_page(share, proxy=proxy, cancel=cancel)
    if known and site_for(final) != site:
        return None
    if re.match(r'^/404(?:/|$)', urlsplit(final).path):
        raise UserError(f'{site}未找到这条作品，请从原应用复制新的完整分享链接，确认内容可见。')
    return public_formats(page, final, vid)

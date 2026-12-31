"""Opt-in, non-deterministic network checks. No cookies, browser profile or user history."""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from urllib.parse import urlsplit

# Run against the source tree, or an explicit packaged app directory.
parser = argparse.ArgumentParser()
parser.add_argument('--app', type=Path, default=Path(__file__).resolve().parents[1])
parser.add_argument('--more', action='store_true', help='Also try additional public metadata samples')
parser.add_argument('--alternate', action='store_true', help='Check alternate links and additional platforms only')
parser.add_argument('--extended', action='store_true', help='Try another set of international and Chinese video sites')
parser.add_argument('--matrix', action='store_true', help='Check all public sample groups in a single run')
parser.add_argument('--open-media', action='store_true', help='Download and decode only the two open silent clips')
parser.add_argument('--include-expired', action='store_true', help='Exercise the known expired public note')
args = parser.parse_args()
sys.path.insert(0, str(args.app.resolve()))

from server import Manager, ACTIVE, VERSION

# Public metadata examples from the yt-dlp extractor suite. Availability varies.
# Regular runs download only the CC0 flower clip. The opt-in open media
# check adds the public-domain 1888 silent film to test Theora to H.264.
SAMPLES = [
    'https://www.douyin.com/video/6961737553342991651',
    'https://www.bilibili.com/video/BV1vL411G7N7/',
    'https://www.youtube.com/watch?v=YE7VzlLtp-4',
    'https://x.com/SpaceX/status/2077785645645209727',
]
ADDITIONAL = [
    'https://player.vimeo.com/video/54469442',
    'https://www.dailymotion.com/video/x5kesuj',
    'https://www.reddit.com/r/aww/comments/90bu6w/heat_index_was_110_degrees_so_we_offered_him_a/',
    'https://www.instagram.com/reel/Chunk8-jurw/',
    'https://www.tiktok.com/@patroxofficial/video/6742501081818877190',
    'https://www.facebook.com/cnn/videos/10155529876156509/',
    'https://weibo.com/7827771738/N4xlMvjhI',
    'https://www.acfun.cn/v/ac35457073',
    'https://vk.com/video205387401_165548505',
    'https://www.twitch.tv/videos/635475444',
    'https://rumble.com/vdmum1-moose-the-dog-helps-girls-dig-a-snow-fort.html',
    'https://archive.org/details/Cops1922',
    'https://www.nicovideo.jp/watch/sm8628149',
    'https://www.ixigua.com/6996881461559165471',
    'https://v.youku.com/v_show/id_XNTA2NTA0MjA1Mg==.html',
    'https://www.iqiyi.com/v_19rrojlavg.html',
]
EXPIRED = 'https://www.xiaohongshu.com/explore/6411cf99000000001300b6d9'
FLOWER = 'https://interactive-examples.mdn.mozilla.net/media/cc0-videos/flower.mp4'
SILENT = 'https://commons.wikimedia.org/wiki/File:Roundhay_Garden_Scene.ogv'
ALTERNATE = [
    'https://vimeo.com/68375962',
    'https://clips.twitch.tv/FaintLightGullWholeWheat',
    'https://www.reddit.com/r/videos/comments/6rrwyj/that_small_heart_attack/',
    'https://v.youku.com/v_show/id_XOTUxMzg4NDMy.html',
    'https://www.pinterest.com/pin/664281013778109217/',
    'https://imgur.com/A61SaA1',
    'https://www.linkedin.com/posts/the-mathworks_2_what-is-mathworks-cloud-center-activity-7151241570371948544-4Gu7',
    'https://maskofthedragon.tumblr.com/post/626907179849564160/mona-talking-in-english',
    'https://fast.wistia.net/embed/iframe/a6ndpko1wg',
]
EXTENDED = [
    'https://www.twitch.tv/xqc/clip/CulturedAmazingKuduDatSheffy-TiZ_-ixAGYR3y2Uy',
    'https://www.toutiao.com/video/7505382061495176511/',
    'https://tv.cctv.com/2016/02/05/VIDEUS7apq3lKrHG9Dncm03B160205.shtml',
    'https://www.zhihu.com/zvideo/1342930761977176064',
    'https://www.pearvideo.com/video_1076290',
    'https://www.xinpianchang.com/a11766551',
    'https://www.meipai.com/media/531697625',
    'https://www.mgtv.com/v/1/290525/f/3116640.html',
    'https://video.sina.com.cn/view/250587748.html',
    'https://my.tv.sohu.com/us/232799889/78693464.shtml',
    'https://v.douyu.com/show/mPyq7oVNe5Yv1gLY',
    'https://www.ted.com/talks/candace_parker_how_to_break_down_barriers_and_not_accept_limits',
    'https://bsky.app/profile/bsky.app/post/3l3vgf77uco2g',
    'https://www.loom.com/share/43d05f362f734614a2e81b4694a3a523',
    'https://streamable.com/dnd1',
    'https://framatube.org/videos/watch/9c9de5e8-0a1e-484a-b099-e80766180a6d',
    'https://9gag.com/gag/ae5Ag7B',
    'https://coub.com/view/5u5n1',
    'https://kick.com/spreen/clips/clip_01J8RGZRKHXHXXKJEHGRM932A5',
    'https://ok.ru/video/1484130554189',
    'https://rutube.ru/video/3eac3b4561676c17df9132a9a1e62e3e/',
    'https://www.nowness.com/story/candor-the-art-of-gesticulation',
]


def main():
    if args.matrix:
        urls = list(dict.fromkeys(SAMPLES + ADDITIONAL + ALTERNATE + EXTENDED))
    elif args.extended:
        urls = EXTENDED.copy()
    elif args.alternate:
        urls = ALTERNATE.copy()
    else:
        urls = SAMPLES + (ADDITIONAL if args.more else [])
    if args.include_expired:
        urls = urls + [EXPIRED]
    with tempfile.TemporaryDirectory() as directory:
        manager = Manager(directory, desktop=args.app.resolve() != Path(__file__).resolve().parents[1])
        try:
            print(VERSION, manager.status()['engine'], manager.status()['extractors'], flush=True)
            if args.open_media:
                manager.settings({'connections': 1}, 1)
                failed = False
                for url in (FLOWER, SILENT):
                    jid = manager.add([url], {'connections': 1})['ids'][0]
                    start = time.monotonic()
                    while manager.jobs[jid]['status'] in ACTIVE and time.monotonic() - start < 120:
                        time.sleep(.2)
                    job = manager.jobs[jid]
                    file = manager.file_for(jid)
                    if not file:
                        print(urlsplit(url).hostname, 'failed', job.get('error') or 'timeout', flush=True)
                        failed = True
                        continue
                    subprocess.run([manager.ffmpeg, '-hide_banner', '-loglevel', 'error', '-nostdin', '-xerror',
                                    '-i', str(file), '-map', '0:v:0', '-f', 'null', '-'], check=True, timeout=60)
                    print(urlsplit(url).hostname, file.suffix, job['total'], 'bytes',
                          'H.264 transcode' if job.get('transcoded') else 'direct', 'decode OK', flush=True)
                if failed:
                    raise SystemExit(1)
                return
            manager.settings({}, 8)
            ids = []
            for first in range(0, len(urls), 50):
                ids += manager.add(urls[first:first+50], {}, True)['ids']
            ids += manager.add([FLOWER], {})['ids']
            hosts = dict(zip(ids, [urlsplit(u).hostname for u in [*urls, FLOWER]]))
            done = set()
            start = time.monotonic()
            while time.monotonic() - start < 180:
                for job in manager.snapshot():
                    if job['status'] in ACTIVE or job['id'] in done:
                        continue
                    done.add(job['id'])
                    summary = {k: job.get(k) for k in ['source', 'status', 'error', 'detail', 'total', 'transport',
                                                       'duration', 'resolution'] if job.get(k)}
                    summary['host'] = hosts[job['id']]
                    if 'detail' in summary:
                        summary['detail'] = summary['detail'][:145]
                    print(json.dumps(summary, ensure_ascii=False), flush=True)
                if len(done) == len(urls) + 1:
                    break
                time.sleep(.3)
            print('finished', len(done), 'in', round(time.monotonic() - start, 2), flush=True)
        finally:
            manager.close()
            manager.pool.shutdown(wait=True)


if __name__ == '__main__':
    main()

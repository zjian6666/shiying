# Shiying · 拾影

[简体中文](README.md) · **English**

Shiying is a desktop batch video downloader. Paste share messages from Douyin, Xiaohongshu (RedNote), Bilibili, YouTube, X and other platforms into one box. Review titles, resolutions and durations, then download the clips you want. The app can pause and resume jobs, merge audio and video, extract MP3 audio and play finished files locally.

## Download Shiying 2.0.0

| System | Download | How to launch |
| --- | --- | --- |
| Apple Silicon Mac running macOS 13.5 or later | **[Download ARM64 DMG](https://github.com/zjian6666/shiying/releases/download/v2.0.0/Shiying-2.0.0-macOS-arm64.dmg)** · 86.5 MiB | Open the disk image and drag 拾影 into Applications |
| Intel Mac running macOS 13.5 or later | **[Download Intel DMG](https://github.com/zjian6666/shiying/releases/download/v2.0.0/Shiying-2.0.0-macOS-x86_64.dmg)** · 94.6 MiB | Drag 拾影 to Applications |
| Windows 10 / 11 x64 | **[Download Windows x64 ZIP](https://github.com/zjian6666/shiying/releases/download/v2.0.0/Shiying-2.0.0-Windows-x64.zip)** · 90.6 MiB | Extract the whole folder and run `Shiying.exe` |

[Release assets](https://github.com/zjian6666/shiying/releases/tag/v2.0.0) · [What changed](docs/RELEASE-2.0.0.md#english) · [SHA-256 checksums](https://github.com/zjian6666/shiying/releases/download/v2.0.0/SHA256SUMS.txt) · [Source ZIP](https://github.com/zjian6666/shiying/releases/download/v2.0.0/Shiying-2.0.0-Source.zip)

**Upgrading from the browser version?** The desktop app includes its runtime and saves new files in `Downloads/拾影` by default. Files in the old `data/downloads/` folder stay in place. History does not migrate automatically.

Version 2.0 raises the limit from 2 to **50 simultaneous jobs**, with up to **16 connections** per job. Preview a batch first, then choose the quality, H.264 compatibility or audio-only output for each item.

The desktop packages include Python, Node.js, yt-dlp and FFmpeg. The Mac app uses WebKit. Windows uses [Microsoft Edge WebView2](https://developer.microsoft.com/microsoft-edge/webview2/) when available and can open the local interface in your default browser. Keep the Windows folder intact. Run `SelfCheck.cmd` for offline diagnostics.

The Mac builds carry ad hoc signatures and have not been notarized by Apple. The Windows build is unsigned. Your OS may display a warning. Check the source and compare the package with the accompanying SHA-256 manifest. The source archive excludes bundled runtimes.

![The Shiying desktop app with a share-text editor, output quality and parallel download controls](docs/shiying.png)

## Using the app

The interface is in Simplified Chinese. The button names below match the app.

1. **Add links.** Paste multiple links or full share messages. Use **导入 TXT** or drag in a UTF-8 text file. Keep the full query string, especially for Xiaohongshu. Submit up to 50 distinct links per batch and add more batches as needed. The queue accepts up to 500 running and waiting jobs combined.
2. **Choose an output.** The default is MP4 with a 1080p cap. Other options include 480p, 720p, 1440p, 2160p and **最佳可用** for the best available quality. The cap uses the shorter side when both dimensions are available. The app does not upscale video. Standard MP4 copies the video stream when possible and converts incompatible legacy codecs to H.264. Choose **兼容 MP4** to re-encode video as H.264 for broader player compatibility. This takes longer. **原始封装** skips the final MP4 conversion. **仅音频** extracts MP3 audio with a 192 kbps encoding target.
3. **Preview or download.** Select **仅解析** to review metadata. Use **选格式** to pick a resolution cap and output format for an individual clip. **下载全部已解析** queues all previews using their original settings. Use **开始批量下载** or `⌘/Ctrl + Enter` to download immediately.
4. **Manage the queue.** Pause, resume, cancel or retry individual jobs or groups. Select **播放** to play a finished file locally or **定位文件** to reveal it. In **下载记录**, search by title, uploader, site or filename.
5. **Find your files.** The desktop app uses a separate subfolder per job under the system Downloads folder in `拾影`. Use **更改** to choose a new location. Existing transfers and finished files stay in their previous folders.

## Throughput and resuming

**全速模式** enables up to 50 simultaneous jobs with up to 16 connections each. Adjust both limits in the main window. Reducing concurrency changes scheduling for queued jobs without interrupting existing transfers.

Shiying checks HTTP range responses, lengths and available validators before assembling a file. Jobs share a connection budget. Large range transfers can acquire more connections as other jobs finish. The engine falls back to a single stream if range responses are unsuitable. HLS and DASH use the native fragment downloaders.

Range checkpoints can be reused when the URL, file version and block layout still match. If a signed URL expires or the content changes, the transfer may restart. Resume support for other protocols varies by site.

Speed depends on the server, network, storage and available fragments. If requests are throttled, try 4–8 jobs with four connections each. An individual media stream is currently limited to 10 GiB.

## Site coverage

Shiying combines [yt-dlp](https://github.com/yt-dlp/yt-dlp) extractors with share-link handling and additional support for HTML video tags, lazy-loaded players, structured metadata and adaptive manifests on public pages. Direct MP4, WebM and some on-demand HLS and DASH links work too. Search **更多平台** to see the local extractor list. Several extractors can belong to one site.

Use individual, public HTTP(S) video links. Availability depends on account access, region, link expiry, network conditions and site changes. Playlist expansion, live recording, image-only posts and DRM-protected content are unsupported. **Only download material you own or have permission to save.** See the [test notes and known limitations](验证记录.txt) in Chinese.

## Privacy and network settings

- The server binds to `127.0.0.1` only. The desktop app chooses a local port at launch. Extracting, fetching thumbnails and downloading contact the corresponding sites.
- Settings and history live in `~/Library/Application Support/Shiying/` on macOS, `%LOCALAPPDATA%\Shiying\` on Windows and `data/` in a source checkout. History includes original share URLs, titles and local paths. Clearing history leaves files on disk, including partial files.
- **网络设置** supports HTTP, HTTPS, SOCKS5 and SOCKS5H proxies. Leave it blank for system settings. You may select your own Netscape-format cookie file for supported sites. Imported cookies stay in memory for the current run. Shiying does not read your browser profile. Keep cookies, signed URLs and personal history private.

## Run from source

Use Python 3.11 or later. Python 3.12 is recommended. Some sites also need Node.js on `PATH`. The desktop builds use Node.js 24. Source mode looks for system FFmpeg first and otherwise uses the copy from `imageio-ffmpeg`.

From an extracted source folder on macOS or Linux, run the following commands.

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python server.py
```

On Windows, use PowerShell.

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe server.py
```

Visit [the local app](http://127.0.0.1:8765). Keep the terminal open and press `Ctrl+C` to stop. Change the port with `--port 8766`. Choose custom directories with `--data-dir` and `--downloads`. On macOS, run `chmod +x 启动拾影.command 更新下载引擎.command` once, then double-click the launch script. If the project contains `runtime/`, the script prefers its interpreter.

## Development and checks

```bash
python -B -m unittest discover -s tests -v
```

The offline suite uses temporary folders, a local HTTP fixture, synthetic video and a test tone. It covers 50 simultaneous transfers, range validation, fallback, resuming, HLS / DASH, audio conversion and the local API. The optional `python tests/check_public.py --more` command checks public sites over the network.

- [Release notes](docs/RELEASE-2.0.0.md) · [Chinese user guide](使用说明.txt) · [Test notes](验证记录.txt) · [Desktop build notes](desktop/BUILD.md)
- [Queue and server](server.py) · [URL and HTML parsing](sources.py) · [Transfers](transfer.py) · [Interface](web/)
- [Third-party notices](desktop/ThirdParty.txt) · [Manrope license](web/assets/FONT-LICENSE.txt)

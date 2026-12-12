# Shiying · 拾影

[简体中文](README.md) · **English**

Shiying is a local web app for downloading videos in batches. Paste a list of links, preview the titles, thumbnails, and durations, then choose which videos to keep or extract the audio as MP3. Downloads and conversions run on your computer. No API key is required.

![Shiying’s batch download screen with a link editor on the left and quality, format, and download controls on the right](docs/shiying.png)

## From links to local files

The interface is in Simplified Chinese. The labels below match the buttons in the app.

1. **Add links.** Paste one public video page or direct media URL per line, or select **导入 TXT** to import a text file. Each batch accepts up to 50 links. Duplicate URLs are merged.
2. **Choose an output.** The default is MP4 with a 1080p resolution cap. Choose a cap from 480p to 2160p (4K), **最佳可用** for the best available quality, **原始封装** to skip the final MP4 conversion, or **仅音频** for MP3 audio encoded at 192 kbps. Shiying never upscales video.
3. **Preview or download.** Select **仅解析** to inspect the videos, then start individual downloads or choose **下载全部已解析** to download all previews. To skip the preview, select **开始批量下载**. Two jobs run at a time. You can cancel a job or retry failed jobs together.
4. **Find your files.** Each job gets its own folder under `data/downloads/`. Select **打开** to open the folder in Finder on macOS. **保存文件** saves an additional copy through your browser.

## Run from source

Use **Python 3.11 or newer** (3.12 recommended). Some sites also require **Node.js 22+** on your `PATH`. Shiying looks for FFmpeg on your system first, then tries the executable provided by `imageio-ffmpeg`.

On macOS or Linux, run the following commands. If you downloaded a ZIP, open the extracted folder in a terminal and start at line three.

```bash
git clone https://github.com/zjian6666/shiying.git
cd shiying
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python server.py
```

Open [http://127.0.0.1:8765](http://127.0.0.1:8765). Keep the terminal open while using the app and press `Ctrl+C` to stop it. If the port is busy, run `python server.py --port 8766` and open the address printed in the terminal.

**macOS shortcut** · After installing the dependencies, run this command once in the project folder. You can then double-click `启动拾影.command` to open the app in your browser.

```bash
chmod +x 启动拾影.command 更新下载引擎.command
```

If you already have a Mac bundle containing `runtime/`, you can use the shortcut immediately. The GitHub repository contains the source code and excludes the bundled runtimes.

## FAQ

**Which links work?**

Shiying uses [yt-dlp](https://github.com/yt-dlp/yt-dlp) to read public videos from sites such as YouTube, Bilibili, and Vimeo. Availability depends on the site, your network, and the extractor version. Use individual video links. Playlist expansion, live recording, sign-in flows, and DRM-protected content are unsupported. Only download content you own or have permission to save.

**What if downloads are slow or previews fail?**

First check that the video plays on your computer. Under **网络与提速设置**, you can set an HTTP, HTTPS, SOCKS5, or SOCKS5H proxy without embedded credentials. For fragmented streams, try reducing the default of eight connections to four or one. Changes apply to new jobs. If several links stop working at once, stop the server, run the following command in the activated virtual environment, and restart.

```bash
python -m pip install --upgrade 'yt-dlp[default]' imageio-ffmpeg
```

**Does clearing history delete the files?**

No. The history file at `data/history.json` contains URLs, titles, download options, and local paths. Your browser also remembers preferences such as the proxy address. Keep the `data/` folder private when sharing the project. The server listens only on `127.0.0.1`. Keep it off the public internet.

## Project resources

- [Usage notes](使用说明.txt) and [test results and limitations](验证记录.txt) in Chinese
- [Python server and queue](server.py) · [macOS launcher](launcher.py) · [Web interface](web/)
- [yt-dlp](https://github.com/yt-dlp/yt-dlp) handles extraction and downloads. [FFmpeg](https://ffmpeg.org/) merges streams and converts media. The bundled Manrope font uses the [SIL Open Font License 1.1](web/assets/FONT-LICENSE.txt).

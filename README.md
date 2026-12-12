# 拾影 · Shiying

**简体中文** · [English](README.en.md)

拾影是一款在本机运行的批量视频下载工具。把一组链接粘贴到浏览器里，就能先看标题、封面和时长，再挑选要保存的视频，或只提取 MP3 音频。下载和转换都在你的电脑上完成，无需配置 API 密钥。

![拾影的批量下载界面，左侧添加链接，右侧选择画质、文件格式和下载方式](docs/shiying.png)

## 从链接到本地文件

1. **添加链接**。每行粘贴一个视频详情页或公开媒体直链，也可导入 TXT 文件。单批最多 50 条，自动合并重复链接。
2. **选择保存方式**。默认保存为 MP4，画质上限为 1080p。可选 480p 至 2160p（4K）或「最佳可用」，也可选「原始封装」或「仅音频」（MP3，转换码率 192 kbps）。实际画质取决于视频源，拾影不会放大低分辨率视频。
3. **先预览或直接下载**。点「仅解析」查看视频信息，再逐条下载或点「下载全部已解析」。也可以直接点「开始批量下载」。队列同时处理 2 个任务，支持取消和批量重试失败任务。
4. **查看文件**。完成后，文件已在 `data/downloads/` 下的独立任务目录里。点「打开」可在 macOS 访达中查看。「保存文件」会通过浏览器另存一份。

## 从源码运行

准备 **Python 3.11 或更高版本**（推荐 3.12）。部分网站的解析还需要 **Node.js 22+**，请确保终端可以运行 `node`。拾影优先使用系统中的 FFmpeg，找不到时会尝试使用 `imageio-ffmpeg` 提供的版本。

以下命令适用于 macOS 和 Linux。已下载源码压缩包的用户可在解压后的项目目录中从第三行开始执行。

```bash
git clone https://github.com/zjian6666/shiying.git
cd shiying
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python server.py
```

打开 [http://127.0.0.1:8765](http://127.0.0.1:8765)，使用期间保持终端开启。按 `Ctrl+C` 停止。端口被占用时，可运行 `python server.py --port 8766` 并打开终端显示的地址。

**macOS 快捷启动** · 首次安装依赖后，在项目目录执行一次以下命令，之后双击 `启动拾影.command` 即可自动打开浏览器。

```bash
chmod +x 启动拾影.command 更新下载引擎.command
```

若你已有包含 `runtime/` 的 Mac 整合包，可直接双击启动。GitHub 仓库只提供源码，不含整合包中的运行环境。

## 常见问题

**哪些链接可以用？**

拾影通过 [yt-dlp](https://github.com/yt-dlp/yt-dlp) 解析 YouTube、哔哩哔哩、Vimeo 等站点的公开视频。可用性取决于站点规则、网络和解析器版本。请使用单个视频链接，暂不支持播放列表展开、直播录制、登录验证或 DRM 保护的内容。请仅下载你拥有权利或已获授权的内容。

**下载慢或解析失败怎么办？**

先确认本机可以播放原视频。「网络与提速设置」支持填写不带账号密码的 HTTP、HTTPS、SOCKS5 或 SOCKS5H 代理。分片视频默认使用 8 路连接，网络不稳定时可改为 4 路或 1 路。设置只对新任务生效。若多个链接同时失效，可停止服务，在项目的虚拟环境中运行以下命令更新引擎，然后重启。

```bash
python -m pip install --upgrade 'yt-dlp[default]' imageio-ffmpeg
```

**清除记录会删除视频吗？**

不会。记录保存在 `data/history.json`，包含链接、标题、下载选项和本机路径。浏览器也会记住代理地址等偏好。分享项目时请保留 `data/` 在本机。服务仅监听 `127.0.0.1`，请勿将它暴露到公网。

## 项目资料

- [使用说明](使用说明.txt) · [验证记录及测试范围](验证记录.txt)
- [Python 服务与任务队列](server.py) · [macOS 启动器](launcher.py) · [前端界面](web/)
- [yt-dlp](https://github.com/yt-dlp/yt-dlp) 负责解析和下载，[FFmpeg](https://ffmpeg.org/) 负责合并音视频和转换格式。随附的 Manrope 字体使用 [SIL Open Font License 1.1](web/assets/FONT-LICENSE.txt)。

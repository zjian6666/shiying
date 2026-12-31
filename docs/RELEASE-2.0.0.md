# 拾影 2.0.0 · Shiying

**macOS 与 Windows 桌面版** · [简体中文](#简体中文) · [English](#english)

| 系统 / System | 直接下载 / Download | 安装 / Install |
| --- | --- | --- |
| Apple 芯片 Mac · macOS 13.5+ | **[Apple Silicon DMG](https://github.com/zjian6666/shiying/releases/download/v2.0.0/Shiying-2.0.0-macOS-arm64.dmg)** · 86.5 MiB | 拖入「应用程序」 / Drag 拾影 to Applications |
| Intel Mac · macOS 13.5+ | **[Intel DMG](https://github.com/zjian6666/shiying/releases/download/v2.0.0/Shiying-2.0.0-macOS-x86_64.dmg)** · 94.6 MiB | 拖入「应用程序」 / Drag 拾影 to Applications |
| Windows 10 / 11 x64 | **[Windows x64 ZIP](https://github.com/zjian6666/shiying/releases/download/v2.0.0/Shiying-2.0.0-Windows-x64.zip)** · 90.6 MiB | 完整解压后运行 `Shiying.exe` / Extract all files and run `Shiying.exe` |

[安装与使用说明](https://github.com/zjian6666/shiying/releases/download/v2.0.0/Shiying-2.0.0-Guide-zh-CN.txt) · [验证记录](https://github.com/zjian6666/shiying/releases/download/v2.0.0/Shiying-2.0.0-Test-Report-zh-CN.txt) · [English guide](https://github.com/zjian6666/shiying/blob/v2.0.0/README.en.md) · [Source ZIP](https://github.com/zjian6666/shiying/releases/download/v2.0.0/Shiying-2.0.0-Source.zip) · [SHA-256](https://github.com/zjian6666/shiying/releases/download/v2.0.0/SHA256SUMS.txt)

## 简体中文

拾影 2.0 把原来的本机网页工具做成了桌面客户端。复制抖音、小红书、哔哩哔哩、YouTube、X 等平台的分享文案，点「仅解析」核对作品，再按需保存。只想批量下载时，粘贴后按 `⌘ + Enter` 或 `Ctrl + Enter` 即可。

### 相比上一版的变化

- **安装与升级**　三个客户端都内置 Python、Node.js、yt-dlp 和 FFmpeg。Mac 使用系统 WebKit。Windows 优先使用 WebView2，缺少时会尝试打开默认浏览器。请保留解压后的整个目录，可双击 `SelfCheck.cmd` 离线自检。
- **批量与速度**　同时运行的任务从 2 个提高到最多 50 个，默认开启全速模式。单任务最多 16 路连接，多个任务共享连接资源。每批可导入 50 个不同链接，运行和排队合计最多 500 个。可随时降低并发数。
- **分段与续传**　普通 HTTP 视频会先检查分段响应、长度及可用的文件版本标识。其他任务完成后，大文件可以获得更多连接。分段不可靠时回到单流。遇到 429 限流时停止追加分段请求。暂停后重新解析，在地址、版本和分块仍匹配时复用已完成的分段。
- **解析与画质**　支持多条分享文案、常见短链、拖入 UTF-8 TXT、公开网页中的视频标签、结构化视频信息、嵌入播放器及部分 HLS / DASH 点播。支持按较短边判断横竖屏清晰度。默认上限 1080p，可选 4K 或「最佳可用」。
- **逐条选格式**　先解析整批链接，再点某条记录的「选格式」。普通 MP4 会尽量保留视频编码，部分不兼容的旧格式会自动转成 H.264。也可指定「兼容 MP4」、保留原始封装或提取 MP3。转码失败时保留已下载的源文件，便于重试。
- **任务管理与播放**　支持批量暂停、继续、取消和重试。可按标题、作者、平台或文件名搜索记录，直接播放成品、拖动进度条或定位文件。清除记录会保留磁盘文件。

### 文件位置与隐私

桌面版默认把新文件保存在系统「下载」目录下的「拾影」文件夹。旧版 `data/downloads/` 中的文件仍在原处，历史记录不会自动迁移。下载服务仅监听 `127.0.0.1`。解析、加载封面和下载会连接对应网站。

可按需设置代理或临时导入自己的 Netscape Cookie 文件。导入的 Cookie 仅在当前进程内存中使用。历史记录包含原始链接和本机路径，请勿公开分享。

### 实测与限制

- Apple 芯片 Mac 和 Windows x64 的 Wine 兼容环境各通过 26 项离线测试。两边均完成 50 个并发下载，每份文件都通过 SHA-256 校验。
- 抽测 48 个平台，35 个至少有一条样例解析成功。小红书与维基共享资源样例已完整下载并解码，另外 33 个平台只验证了解析或媒体响应头。另有 13 个平台的样例未通过。还单独验证了 MDN 无声短片直链。
- Apple 芯片版已在实机启动。Intel 版通过架构、签名和文件完整性检查，尚未在 Intel Mac 启动。Windows 版已在 Wine 下启动并验证服务，原生 Windows 的 WebView2 窗口仍待实机验证。Mac 使用本地临时签名，未经 Apple 公证。Windows 没有发布者签名。
- 速度受网络、源站、磁盘与分片数量影响。频繁遇到限流时可试 4–8 个任务、每个任务 4 路。单个媒体流上限为 10 GiB。站点改版、登录要求、地区和链接有效期均会影响结果。暂不展开播放列表、不录制直播、不处理图文笔记或 DRM 保护内容。请只保存自己有权下载的内容。

## English

Shiying 2.0 turns the local browser tool into a desktop app. Paste a mix of share messages from sites such as Douyin, Xiaohongshu, Bilibili, YouTube and X. Select **仅解析** to review the results, or press `⌘ + Enter` or `Ctrl + Enter` to start downloading. The interface is in Simplified Chinese.

### What changed

- **Desktop packages.** All three packages include Python, Node.js, yt-dlp and FFmpeg. macOS uses WebKit. Windows uses WebView2 and tries the default browser if the runtime is missing. Keep the extracted folder together. Run `SelfCheck.cmd` for offline diagnostics.
- **Parallel downloads.** The previous two-job limit increases to 50 concurrent jobs by default. Each job can use up to 16 connections within a shared budget. Import up to 50 distinct links per batch and queue up to 500 active and waiting jobs combined.
- **Adaptive transfers and resume.** HTTP downloads check ranges, sizes and available validators. Large transfers can use more connections as other tasks finish. Invalid ranges trigger single-stream fallback. A 429 response stops further range requests. Resume reuses completed blocks when the URL, content version and block layout still match.
- **Link handling and resolution.** Import share text, short links or UTF-8 TXT files. The engine also recognizes video tags, structured metadata, embedded players and supported on-demand HLS and DASH manifests. The resolution cap uses the shorter side for portrait video. Choose 1080p by default, up to 4K or the best available quality.
- **Per-item output.** Select **选格式** on a preview to change that item. Standard MP4 tries to preserve the video codec and can convert incompatible legacy formats to H.264. Choose H.264 MP4 explicitly, keep the original container or extract MP3 audio. A failed conversion keeps the downloaded source for retry.
- **Queue and playback.** Pause, resume, cancel or retry a batch. Search history by title, author, platform or filename. Play, seek or reveal a saved file. Clearing history leaves the files in place.

### Upgrading and privacy

New downloads go to `Downloads/拾影` by default. Files in the old `data/downloads/` directory stay there. History does not migrate automatically. The service listens only on `127.0.0.1` and contacts the relevant sites for metadata, thumbnails and media. Optional Netscape cookies stay in memory for the current run. History includes original URLs and local paths, so keep it private.

### Testing and limitations

- The Apple Silicon build and Windows x64 build under Wine each passed 26 offline tests, including 50 simultaneous transfers verified by SHA-256.
- Samples from 35 of 48 platforms returned video metadata. Xiaohongshu and Wikimedia Commons clips were downloaded and decoded in full. Checks on the other 33 covered metadata or response headers. Samples from 13 platforms failed. A separate MDN direct link also passed a full download and playback check.
- The Apple Silicon app ran on a physical Mac. The Intel build passed architecture, signature and package checks only. The Windows launcher and service ran under Wine. Native Windows WebView2 still needs hardware verification. Mac builds are ad hoc signed and unnotarized. The Windows build is unsigned.
- Speed depends on the server, network, storage and number of available segments. Try 4–8 jobs with four connections each if the site throttles requests. Each stream has a 10 GiB limit. Availability varies with site changes, login, region and link expiry. Playlist expansion, live recording, image-only posts and DRM-protected media are unsupported. Only download content you have permission to save.

## 文件校验 / Verify your download

下载后，将计算结果与 [SHA256SUMS.txt](https://github.com/zjian6666/shiying/releases/download/v2.0.0/SHA256SUMS.txt) 中同名文件的值逐字比对。Run the command for your file in its download folder and compare the result with the matching entry in the checksum manifest.

**macOS** · 选择对应芯片的命令 / Run the line for your Mac

```sh
shasum -a 256 Shiying-2.0.0-macOS-arm64.dmg
shasum -a 256 Shiying-2.0.0-macOS-x86_64.dmg
```

**Windows PowerShell**

```powershell
Get-FileHash .\Shiying-2.0.0-Windows-x64.zip -Algorithm SHA256
```

[中文主页](https://github.com/zjian6666/shiying/blob/v2.0.0/README.md) · [Build instructions](https://github.com/zjian6666/shiying/blob/v2.0.0/desktop/BUILD.md) · [Third-party notices](https://github.com/zjian6666/shiying/blob/v2.0.0/desktop/ThirdParty.txt)

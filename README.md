# 拾影 · Shiying

**简体中文** · [English](README.en.md)

拾影是一款本机批量视频下载工具。把从抖音、小红书、哔哩哔哩、YouTube、X 等平台复制的分享文案一起粘贴进来，就能查看标题、画质和时长，选择要保存的作品。它支持同时下载、暂停续传、音视频合并、MP3 提取和本地播放。

## 下载拾影 2.0.0

| 设备 | 下载客户端 | 启动方式 |
| --- | --- | --- |
| Apple 芯片 Mac，macOS 13.5 及以上 | **[下载 Apple 芯片版 DMG](https://github.com/zjian6666/shiying/releases/download/v2.0.0/Shiying-2.0.0-macOS-arm64.dmg)** · 86.5 MiB | 打开磁盘映像，将「拾影」拖入「应用程序」 |
| Intel Mac，macOS 13.5 及以上 | **[下载 Intel 版 DMG](https://github.com/zjian6666/shiying/releases/download/v2.0.0/Shiying-2.0.0-macOS-x86_64.dmg)** · 94.6 MiB | 将「拾影」拖入「应用程序」 |
| Windows 10 / 11 x64 | **[下载 Windows x64 ZIP](https://github.com/zjian6666/shiying/releases/download/v2.0.0/Shiying-2.0.0-Windows-x64.zip)** · 90.6 MiB | 完整解压后双击 `Shiying.exe` |

[全部发行文件](https://github.com/zjian6666/shiying/releases/tag/v2.0.0) · [详细更新说明](docs/RELEASE-2.0.0.md) · [SHA-256 校验清单](https://github.com/zjian6666/shiying/releases/download/v2.0.0/SHA256SUMS.txt) · [项目源码 ZIP](https://github.com/zjian6666/shiying/releases/download/v2.0.0/Shiying-2.0.0-Source.zip)

**从旧版升级**　桌面版已内置运行环境，默认保存到「下载」里的「拾影」文件夹。旧版 `data/downloads/` 里的文件仍在原处，安装客户端不会自动迁移历史记录。

2.0 将原来同时运行的 2 个任务提高到最多 **50 个**，每个任务最多 **16 路**连接。可以先解析整批链接，再为每个视频选择画质、兼容 MP4 或仅保存音频。

客户端内置 Python、Node.js、yt-dlp 和 FFmpeg。Mac 使用系统 WebKit。Windows 优先使用 [Microsoft Edge WebView2](https://developer.microsoft.com/microsoft-edge/webview2/)，缺少该运行时会尝试打开默认浏览器。请保留整个 Windows 文件夹。`SelfCheck.cmd` 可以离线检查组件。

Mac 版本使用本地临时签名，未经 Apple 公证。Windows 版本没有发布者证书。系统可能显示安全提示，请核对来源及随附的 SHA-256 清单。源码压缩包不包含运行环境。

![拾影桌面版，左侧输入分享文案，右侧选择画质、文件格式和并发数](docs/shiying.png)

## 日常使用

1. 粘贴一条或多条分享文案，也可以导入或拖入 UTF-8 编码的 TXT 文件。请保留小红书等站点分享链接的完整参数。每批最多 50 条不同链接，可继续追加。当前运行和排队的任务合计最多 500 个。
2. 默认保存 MP4，清晰度上限为 1080p。可选 480p、720p、1440p、2160p 或「最佳可用」。按较短边识别横竖屏。清晰度取决于平台提供的版本，拾影不会放大低清视频。默认 MP4 优先保留原始视频编码，遇到无法封装的旧编码时会自动转成 H.264。「兼容 MP4」会重新编码为 H.264，适合原片在设备上无法播放的情况。转码需要额外时间。「原始封装」会跳过最终的 MP4 转换。「仅音频」用于提取 MP3，转码目标为 192 kbps。
3. 点「仅解析」先看标题、时长和画质。点单条任务的「选格式」，可以在平台报告的清晰度中选择上限、改变封装或只保存音频。点「下载」或「下载全部已解析」会使用各条任务解析时的选项。也可点「开始批量下载」，或在输入框按 `⌘/Ctrl + Enter` 直接提交。
4. 下载中可逐条或整批暂停、继续、取消。失败的任务可以重试。下载完点「播放」查看文件，点「定位文件」打开所在目录。「下载记录」可按标题、作者、平台或文件名搜索。
5. 桌面版默认保存到系统下载目录下的「拾影」文件夹。每个任务独立存放，避免同名覆盖。点「更改」选择新位置。更换目录后，旧任务仍使用原目录。

## 速度与断点续传

- 「全速模式」默认开启，最多同时运行 50 个任务，每个任务最多 16 路。可在主界面降低任务数与连接上限。降低任务数会影响后续调度，正在执行的任务会继续。
- 支持 HTTP Range 的普通媒体文件可分段下载。拾影先检查服务器的响应范围、长度和版本信息，再将各段写入正确位置。多个任务共享传输连接，大文件可在其他任务结束后增加连接。普通 HTTP 分段不可用时自动改用单流。HLS 和 DASH 点播交给原生分片下载器。
- 有可靠版本标识的 HTTP 分段文件可保存检查点。继续时会重新解析链接。地址、内容版本或分块方式发生变化时，可能从头下载。普通流和分片的续传能力取决于站点。
- 实际速度取决于源站、网络、磁盘和剩余分片数。频繁出现 429 或断连时可改用 4–8 个任务、每个任务 4 路。当前单个媒体流大小上限为 10 GiB。

## 哪些链接能用

拾影加载 [yt-dlp](https://github.com/yt-dlp/yt-dlp) 的站点解析器，并对常见分享短链、公开网页中的视频标签、延迟加载的播放器、结构化视频信息和多档画质清单提供补充处理。支持部分公开 MP4、WebM、HLS、DASH 链接。打开「更多平台」可搜索本机解析器，单个站点可能对应多个解析器。

请使用单个点播作品的公开 HTTP(S) 链接。平台改版、站点限流、登录要求、失效链接和地区权限都会影响可用性。暂不展开播放列表，不录制直播，不处理图文笔记或 DRM 保护内容。**请仅下载你有权保存的内容。** 详见[实测范围与限制](验证记录.txt)。

## 数据与网络

- 下载服务仅监听 `127.0.0.1`。桌面版本自动分配端口。解析、下载和封面加载会向相应网站发起请求。
- macOS 在 `~/Library/Application Support/Shiying/`，Windows 在 `%LOCALAPPDATA%\Shiying\` 中保存设置和记录。源码默认使用 `data/`。记录含原始分享链接、标题和本机路径。清除记录会保留磁盘上的文件，包括未完成任务的临时文件。
- 「网络设置」支持 HTTP、HTTPS、SOCKS5 和 SOCKS5H 代理，留空使用系统配置。必要时可自行选择适用站点的 Netscape Cookie 文件。应用只在本次运行的内存中使用导入的 Cookie，不主动读取浏览器个人资料。不要分享 Cookie、含访问参数的链接或个人记录。

## 从源码运行

使用 Python 3.11 或更高版本，推荐 3.12。部分站点需要可执行的 Node.js，发行包采用 Node.js 24。源码版优先使用系统 FFmpeg，也可使用依赖中附带的版本。在解压的源码目录执行以下命令。

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python server.py
```

Windows PowerShell 可使用以下命令。

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe server.py
```

打开 [本机下载页面](http://127.0.0.1:8765)，使用期间保留终端，按 `Ctrl+C` 停止服务。可用 `--port 8766` 换端口，或用 `--data-dir` 和 `--downloads` 指定目录。macOS 也可先运行 `chmod +x 启动拾影.command 更新下载引擎.command`，然后双击启动脚本。已含 `runtime/` 的项目会优先使用其中的解释器。

## 开发与验证

```bash
python -B -m unittest discover -s tests -v
```

离线测试使用临时目录、本机 HTTP 服务器、合成视频和测试音，覆盖 50 任务并发、分段校验、异常回退、续传、HLS / DASH、MP3、文件访问和本机接口。需要时用 `python tests/check_public.py --more` 另做公开站点联网检测。

- [2.0 发行说明](docs/RELEASE-2.0.0.md) · [使用说明](使用说明.txt) · [验证记录](验证记录.txt) · [客户端构建](desktop/BUILD.md)
- [任务调度](server.py) · [分享链接和网页解析](sources.py) · [分段下载](transfer.py) · [界面](web/)
- [第三方说明](desktop/ThirdParty.txt) · [Manrope 字体许可](web/assets/FONT-LICENSE.txt)

#!/bin/zsh
cd "${0:A:h}"
export PYTHONDONTWRITEBYTECODE=1
python_bin="$PWD/runtime/python/bin/python3.12"
if [[ ! -x "$python_bin" ]]; then
  python_bin="$PWD/.venv/bin/python"
fi
if [[ ! -x "$python_bin" ]]; then
  print '请先按 README.md 的步骤创建 .venv 并安装依赖。'
  read '?按回车关闭此窗口…'
  exit 1
fi
print '请先关闭正在运行的拾影启动窗口。'
read '?确认服务已关闭后，按回车联网更新下载引擎…'
"$python_bin" -m ensurepip --upgrade
if ! "$python_bin" -m pip install --upgrade 'yt-dlp[default,curl-cffi]' imageio-ffmpeg 'requests[socks]'; then
  print '更新失败，请检查上方提示。'
  read '?按回车关闭此窗口…'
  exit 1
fi
print '\n更新结束。请重新双击“启动拾影.command”。'
read '?按回车关闭此窗口…'

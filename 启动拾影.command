#!/bin/zsh
cd "${0:A:h}"
export PATH="$PWD/runtime/node/bin:$PATH"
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
"$python_bin" "$PWD/launcher.py"
result=$?
if [[ $result -ne 0 ]]; then
  print '\n启动未完成。请保留上方提示，以便检查原因。'
  read '?按回车关闭此窗口…'
fi

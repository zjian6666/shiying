#!/usr/bin/env python3
"""Launch the bundled tool without installing system-wide dependencies."""
from pathlib import Path
import json
import os
import socket
import sys
import threading
import urllib.request
import webbrowser

ROOT = Path(__file__).resolve().parent
os.environ["PATH"] = str(ROOT / "runtime/node/bin") + os.pathsep + os.environ.get("PATH", "")


def open_browser(url):
    webbrowser.open(url)


def main():
    local = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    for port in range(8765, 8786):
        url = f"http://127.0.0.1:{port}"
        try:
            with local.open(url + "/api/status", timeout=.4) as r:
                info = json.load(r)
            if info.get("app") == "shiying" and info.get("version", "").startswith("2.") and not info.get("desktop"):
                print("拾影已经运行，正在打开页面。")
                open_browser(url)
                return
        except Exception:
            pass
        try:
            with socket.socket() as s:
                s.bind(("127.0.0.1", port))
            break
        except OSError:
            continue
    else:
        raise RuntimeError("没有可用的本机端口，请关闭其他拾影窗口再试。")
    print("正在启动拾影，浏览器会自动打开。")
    print("使用过程中请保持此窗口打开。停止服务请按 Control+C。\n")
    import server
    sys.argv = ["server.py", "--port", str(port)]
    timer = threading.Timer(1.0, open_browser, args=(url,))
    timer.daemon = True
    timer.start()
    server.main()


if __name__ == "__main__":
    main()

"""开发监督进程：启动服务子进程，监听源码改动后整体重启。

uvicorn 自带的 --reload 基于 multiprocessing spawn，在无控制台的后台
进程中会挂死（检测到改动但子进程永远不重启）。这里用 subprocess + 轮询
文件 mtime 代替，任何环境下都可靠。

用法：python scripts/dev_serve.py [--port 7100]
"""

import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WATCH_EXT = {".py", ".html", ".css", ".js"}
WATCH_DIRS = [ROOT / "soundsea"]


def snapshot() -> dict:
    out = {}
    for d in WATCH_DIRS:
        for p in d.rglob("*"):
            if p.is_file() and p.suffix in WATCH_EXT:
                out[p] = p.stat().st_mtime
    return out


def main() -> None:
    port = sys.argv[sys.argv.index("--port") + 1] if "--port" in sys.argv else "7100"
    cmd = [sys.executable, "-m", "soundsea", "serve", "--env", "app.env", "--port", port]
    proc = subprocess.Popen(cmd, cwd=ROOT)
    last = snapshot()
    print(f"[dev] 服务已启动 pid={proc.pid} port={port}，改动自动重启", flush=True)
    try:
        while True:
            time.sleep(1)
            if proc.poll() is not None:
                print("[dev] 服务进程退出，3 秒后拉起", flush=True)
                time.sleep(3)
                proc = subprocess.Popen(cmd, cwd=ROOT)
                last = snapshot()
                continue
            now = snapshot()
            if now != last:
                changed = [p.name for p in set(now) | set(last) if now.get(p) != last.get(p)]
                print(f"[dev] 检测到改动：{'、'.join(changed[:6])}，重启服务", flush=True)
                proc.terminate()
                try:
                    proc.wait(5)
                except subprocess.TimeoutExpired:
                    proc.kill()
                proc = subprocess.Popen(cmd, cwd=ROOT)
                last = now
    except KeyboardInterrupt:
        proc.terminate()


if __name__ == "__main__":
    main()

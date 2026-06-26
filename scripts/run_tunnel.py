#!/usr/bin/env python3
"""launchd entry：常駐 cloudflared quick tunnel（綁 design-trust-api 後端 8000）。

URL 寫到 ~/Library/Logs/DesignTrust/tunnel_url.txt。
分離通道與後端：後端重啟不會帶走通道，URL 跨後端重啟保持不變；
只有 Mac 重開或 cloudflared 自己掛掉時才會換 URL。
（做法沿用 Marvin 的 run_cloudflared.py）
"""
from __future__ import annotations

import asyncio
import os
import re
import signal
import sys
from pathlib import Path

PORT = int(os.environ.get("DESIGN_TRUST_PORT", "8000"))
URL_FILE = Path(
    os.environ.get(
        "DESIGN_TRUST_URL_FILE",
        str(Path.home() / "Library" / "Logs" / "DesignTrust" / "tunnel_url.txt"),
    )
)
URL_RE = re.compile(r"https://[a-z0-9-]+\.trycloudflare\.com")


async def _stream_until_url(proc: asyncio.subprocess.Process) -> None:
    assert proc.stderr is not None
    url = None
    while True:
        line = await proc.stderr.readline()
        if not line:
            break
        text = line.decode("utf-8", errors="ignore")
        if url is None:
            m = URL_RE.search(text)
            if m:
                url = m.group(0)
                URL_FILE.parent.mkdir(parents=True, exist_ok=True)
                URL_FILE.write_text(url + "\n")
                print(f"[run_tunnel] === tunnel URL ready: {url} ===", flush=True)


async def main_async() -> int:
    print(f"[run_tunnel] === starting cloudflared for localhost:{PORT} ===", flush=True)
    proc = await asyncio.create_subprocess_exec(
        "cloudflared", "tunnel", "--url", f"http://localhost:{PORT}",
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGTERM, signal.SIGINT):
        loop.add_signal_handler(sig, lambda p=proc: p.terminate())
    await _stream_until_url(proc)
    rc = await proc.wait()
    print(f"[run_tunnel] cloudflared exited with {rc}", flush=True)
    return rc


def main() -> int:
    try:
        return asyncio.run(main_async())
    except KeyboardInterrupt:
        return 0


if __name__ == "__main__":
    sys.exit(main())

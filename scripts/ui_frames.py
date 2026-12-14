"""Сохраняет кадры страниц для демонстрационного видео."""

from __future__ import annotations

import asyncio
import base64
import json
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

import websockets

CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
WIDTH, HEIGHT = 1600, 900
PAGES = {"workspace", "competitors", "catalog", "matching", "overview", "report", "agent"}


def target(base: str, page: str) -> str:
    """Имя страницы или готовый адрес — в URL приложения."""
    if page.startswith("http"):
        return page
    if page == "workspace":
        return base
    return f"{base}/{page}" if page in PAGES else base


async def _cdp(ws_url: str, url: str, out: Path, scenes: int, project_no: int) -> None:
    async with websockets.connect(ws_url, max_size=50_000_000) as ws:
        counter = 0

        async def send(method: str, **params) -> dict:
            nonlocal counter
            counter += 1
            await ws.send(json.dumps({"id": counter, "method": method, "params": params}))
            while True:
                message = json.loads(await ws.recv())
                if message.get("id") == counter:
                    if "error" in message:
                        raise RuntimeError(f"{method}: {message['error']}")
                    return message.get("result", {})

        await send("Emulation.setDeviceMetricsOverride",
                   width=WIDTH, height=HEIGHT, deviceScaleFactor=1, mobile=False)
        await send("Page.enable")
        await send("Page.navigate", url=url)

        
        ready = (
            "document.querySelectorAll('section').length > 1"
            " && !document.body.innerText.trim().startsWith('Skip to main content\\n' + '')"
        )
        for _ in range(25):
            await asyncio.sleep(1)
            value = (await send("Runtime.evaluate", expression=ready, returnByValue=True))
            if value.get("result", {}).get("value"):
                break
        await asyncio.sleep(3)

        if project_no >= 0:
            
            
            await send("Runtime.evaluate", expression="window.scrollTo(0,0)")

        for index in range(scenes):
            shot = await send("Page.captureScreenshot", format="png")
            path = out if scenes == 1 else out.with_name(f"{out.stem}-{index}{out.suffix}")
            path.write_bytes(base64.b64decode(shot["data"]))
            print(f"written {path} ({path.stat().st_size} bytes)")
            if index + 1 < scenes:
                
                await send(
                    "Runtime.evaluate",
                    expression=(
                        "(() => { const el = document.querySelector("
                        "'[data-testid=\"stAppViewContainer\"]') || document.scrollingElement;"
                        f" el.scrollBy(0, {HEIGHT - 80}); return el.scrollTop; }})()"
                    ),
                    returnByValue=True,
                )
                await asyncio.sleep(1.5)


def main() -> None:
    mode = sys.argv[1]
    page = sys.argv[2]
    out = Path(sys.argv[3])
    if mode == "shot":
        scenes, project_no = 1, (int(sys.argv[4]) if len(sys.argv) > 4 else -1)
    else:
        scenes = int(sys.argv[4])
        project_no = int(sys.argv[5]) if len(sys.argv) > 5 else -1
    url = target("http://127.0.0.1:8501", page)

    profile = tempfile.mkdtemp(prefix="radar-frame-")
    process = subprocess.Popen(
        [
            CHROME,
            "--headless=new",
            "--disable-gpu",
            "--hide-scrollbars",
            "--no-first-run",
            "--remote-debugging-port=9335",
            f"--user-data-dir={profile}",
            "about:blank",
        ],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        ws_url = ""
        for _ in range(40):
            try:
                with urllib.request.urlopen("http://127.0.0.1:9335/json/list") as response:
                    targets = json.load(response)
                pages = [item for item in targets if item.get("type") == "page"]
                if pages:
                    ws_url = pages[0]["webSocketDebuggerUrl"]
                    break
            except OSError:
                pass
            time.sleep(0.5)
        else:
            raise SystemExit("Chrome не поднял отладочный порт")
        asyncio.run(_cdp(ws_url, url, out, scenes, project_no))
    finally:
        process.terminate()
        process.wait(timeout=10)


if __name__ == "__main__":
    main()

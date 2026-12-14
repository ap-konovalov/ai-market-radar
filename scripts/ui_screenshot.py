"""Сохраняет снимок страницы в браузере Chrome."""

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


async def _cdp(
    ws_url: str, url: str, out: Path, height: int, width: int, anchor: str | None = None
) -> None:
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
                   width=width, height=height, deviceScaleFactor=1, mobile=False)
        await send("Page.enable")
        await send("Page.navigate", url=url)
        
        
        ready = (
            "document.body.innerText.includes('Покрытие каталога')"
            " || document.body.innerText.includes('Ассортиментный разрыв')"
            " || document.body.innerText.includes('Частые проблемы')"
            " || document.body.innerText.includes('Метрики retrieval')"
            " || document.body.innerText.includes('Сверьте карточки своего магазина')"
        )
        for _ in range(60):
            await asyncio.sleep(1)
            result = await send("Runtime.evaluate", expression=ready, returnByValue=True)
            if result.get("result", {}).get("value"):
                break
        await asyncio.sleep(3)
        if anchor:
            
            await send(
                "Runtime.evaluate",
                expression=(
                    "(() => { const h = [...document.querySelectorAll('h3, h2')]"
                    f".find(el => el.innerText.includes({json.dumps(anchor)}));"
                    " if (h) { h.scrollIntoView({block: 'start'}); return true; }"
                    " return false; })()"
                ),
                returnByValue=True,
            )
            await asyncio.sleep(2)
        shot = await send(
            "Page.captureScreenshot",
            format="png",
            captureBeyondViewport=anchor is None,
        )
        out.write_bytes(base64.b64decode(shot["data"]))


def main() -> None:
    url, target = sys.argv[1], Path(sys.argv[2])
    height = int(sys.argv[3]) if len(sys.argv) > 3 else 2400
    width = int(sys.argv[4]) if len(sys.argv) > 4 else 1600
    anchor = sys.argv[5] if len(sys.argv) > 5 else None
    profile = tempfile.mkdtemp(prefix="radar-shot-")
    process = subprocess.Popen(
        [
            CHROME,
            "--headless=new",
            "--disable-gpu",
            "--hide-scrollbars",
            "--no-first-run",
            "--remote-debugging-port=9333",
            f"--user-data-dir={profile}",
            "about:blank",
        ],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        for _ in range(40):
            try:
                with urllib.request.urlopen("http://127.0.0.1:9333/json/list") as response:
                    
                    targets = json.load(response)
                page_targets = [
                    item for item in targets if item.get("type") == "page"
                ]
                if page_targets:
                    ws_url = page_targets[0]["webSocketDebuggerUrl"]
                    break
            except OSError:
                pass
            time.sleep(0.5)
        else:
            raise SystemExit("Chrome не поднял отладочный порт")
        asyncio.run(_cdp(ws_url, url, target, height, width, anchor))
    finally:
        process.terminate()
        process.wait(timeout=10)
    print(f"written {target} ({target.stat().st_size} bytes)")


if __name__ == "__main__":
    main()

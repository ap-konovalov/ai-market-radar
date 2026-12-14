"""Сохраняет видимый текст страницы из браузера Chrome."""

import asyncio
import json
import subprocess
import sys
import tempfile
import time
import urllib.request

import websockets

CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"


async def _text(ws_url: str, url: str, wait_seconds: float, anchor: str | None) -> str:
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
                   width=1600, height=2000, deviceScaleFactor=1, mobile=False)
        await send("Page.enable")
        await send("Page.navigate", url=url)
        await asyncio.sleep(wait_seconds)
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
        result = await send(
            "Runtime.evaluate", expression="document.body.innerText", returnByValue=True
        )
        return result.get("result", {}).get("value", "")


def main() -> None:
    url = sys.argv[1]
    wait_seconds = float(sys.argv[2]) if len(sys.argv) > 2 else 12.0
    anchor = sys.argv[3] if len(sys.argv) > 3 else None
    profile = tempfile.mkdtemp(prefix="radar-text-")
    process = subprocess.Popen(
        [
            CHROME,
            "--headless=new",
            "--disable-gpu",
            "--hide-scrollbars",
            "--no-first-run",
            "--remote-debugging-port=9334",
            f"--user-data-dir={profile}",
            "about:blank",
        ],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        ws_url = None
        for _ in range(40):
            try:
                with urllib.request.urlopen("http://127.0.0.1:9334/json/list") as response:
                    targets = json.load(response)
                page_targets = [item for item in targets if item.get("type") == "page"]
                if page_targets:
                    ws_url = page_targets[0]["webSocketDebuggerUrl"]
                    break
            except OSError:
                pass
            time.sleep(0.5)
        if ws_url is None:
            raise SystemExit("Chrome не поднял отладочный порт")
        print(asyncio.run(_text(ws_url, url, wait_seconds, anchor)))
    finally:
        process.terminate()
        process.wait(timeout=10)


if __name__ == "__main__":
    main()

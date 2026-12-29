"""Opt-in browser smoke test using a supplied MP4 and a disposable local server."""

import os
import asyncio
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from time import monotonic, sleep
import sys
import socket

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))


def run(base, video):
    from playwright.sync_api import sync_playwright

    with sync_playwright() as pw:
        browser = pw.chromium.launch(channel=os.getenv("VIDEO_BROWSER", "msedge"), headless=True)
        page = browser.new_page()
        page.set_default_timeout(20000)
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.goto(base)
        page.get_by_label("开发登录码", exact=True).fill("dev-video-smoke")
        page.get_by_text("创建课程并上传视频").click()
        page.locator("input[type=file]").set_input_files(video)
        lines = page.locator(".lines button")
        lines.nth(1).wait_for(timeout=180000)
        print("Subtitle count", lines.count())
        url = page.url
        page.reload()
        lines.nth(1).click()
        page.wait_for_function("document.querySelector('video').currentTime > 0.5")
        assert lines.nth(1).locator("time").inner_text()
        assert page.url == url
        page.get_by_text("新建会诊", exact=True).click()
        page.locator("#resume").click()
        page.locator("#question").wait_for()
        page.locator("textarea").fill("A")
        page.locator("#answer").click()
        page.get_by_text("会诊小结", exact=True).wait_for()
        page.get_by_text("回看字幕 1", exact=True).first.click()
        page.wait_for_function("document.querySelector('video').currentTime < 1.5")
        page.reload()
        page.get_by_text("会诊小结", exact=True).wait_for()
        page.set_viewport_size({"width": 390, "height": 844})
        assert page.evaluate("document.documentElement.scrollWidth") <= 390
        assert not errors, errors
        browser.close()


def main():
    import uvicorn
    from fastapi.responses import FileResponse
    from fastapi.staticfiles import StaticFiles

    video = Path(sys.argv[1]).resolve(strict=True)
    dist = ROOT / "web/dist"
    with TemporaryDirectory() as tmp, socket.socket() as sock:
        os.environ.update(
            AUTH_DEV_LOGIN="true",
            AUTH_REQUIRED="true",
            INIT_MEDIA_BUCKET="false",
            DATABASE_URL="sqlite+aiosqlite:///" + Path(tmp, "ui.sqlite3").as_posix(),
            CONSULTATION_MODE="demo",
        )
        from app.main import app
        from app import db
        from app.services.multimedia import video_learning

        video_learning.VIDEOS = Path(tmp, "videos")
        app.mount("/assets", StaticFiles(directory=dist / "assets"))

        @app.get("/{route:path}")
        async def spa(route: str):
            return FileResponse(dist / "index.html")

        sock.bind(("127.0.0.1", 0))
        server = uvicorn.Server(uvicorn.Config(app, log_level="warning"))
        thread = Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
        thread.start()
        try:
            deadline = monotonic() + 10
            while not server.started and monotonic() < deadline:
                sleep(0.05)
            assert server.started
            run("http://127.0.0.1:" + str(sock.getsockname()[1]), video)
        finally:
            server.should_exit = True
            thread.join(timeout=15)
            asyncio.run(db.engine.dispose())


if __name__ == "__main__":
    main()

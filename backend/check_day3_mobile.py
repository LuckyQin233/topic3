"""可选本地手机视口测试，需安装 Playwright 和 Chrome，使用固定提案与临时数据库。"""

import time, threading, csv, secrets
from pathlib import Path
from tempfile import TemporaryDirectory
import uvicorn
from backend.app import main
from backend.check_day3 import CLOCK

from playwright.sync_api import sync_playwright

if __name__ == "__main__":
    with TemporaryDirectory() as temp:
        main.app.state.db = Path(temp) / "browser.db"
        main.app.state.clock = lambda: CLOCK
        main.app.state.clinician_key = secrets.token_hex(24)
        calls = []
        main.select_tools = lambda *_: calls
        server = uvicorn.Server(uvicorn.Config(main.app, host="127.0.0.1", port=8043, log_level="error"))
        thread = threading.Thread(target=server.run, daemon=True)
        thread.start()
        while thread.is_alive() and not server.started:
            time.sleep(0.1)
        assert server.started
        try:
            with sync_playwright() as pw:
                browser = pw.chromium.launch(channel="chrome", headless=True)
                page = browser.new_page(viewport={"width": 375, "height": 812})
                errors = []
                page.on("pageerror", lambda e: errors.append(str(e)))
                page.goto("http://127.0.0.1:8043")
                page.wait_for_function("document.querySelector('header small').innerText.includes('01')")

                def ask(q, *items):
                    global calls
                    calls = list(items)
                    page.fill("textarea", q)
                    with page.expect_response("**/api/chat") as resp:
                        page.click("button[type=submit]")
                    assert resp.value.ok
                    page.wait_for_selector("button[type=submit]:enabled")

                ask(
                    "补记昨晚八点的血压，预约周五随访",
                    ("save_measurement", dict(kind="bp", day="昨天", at="20:00")),
                    ("manage_followup", dict(day="周五")),
                )
                assert page.locator("#cards article").count() == 2
                page.reload()
                page.wait_for_selector("#cards article")
                ask(
                    "123/78，随访改到周一上午，摘要先别发",
                    ("save_measurement", dict(value=123, diastolic=78)),
                    ("manage_followup", dict(day="周一", at="上午")),
                    ("pause_summary", {}),
                )
                assert page.locator("#cards button").count() == 4
                assert page.evaluate("document.documentElement.scrollWidth") == 375
                print(page.locator("#cards").inner_text(), flush=True)
                page.locator("#cards .primary").last.click()
                page.wait_for_selector("#cards article:only-child")
                page.locator("#cards .primary").first.click()
                page.wait_for_selector("#visits details")
                page.reload()
                page.locator("#visits summary").click()
                assert "123/78" in page.locator("#visits").inner_text()
                assert not page.locator("#cards article").count()
                assert page.evaluate("document.documentElement.scrollWidth") == 375
                print("visits", page.locator("#visits summary").inner_text(), "width", 375)
                # 另开浏览器上下文，避免沿用居民会话。
                clinic = browser.new_context(viewport={"width": 1280, "height": 800})
                doctor = clinic.new_page()
                doctor.on("pageerror", lambda e: errors.append(str(e)))
                doctor.goto("http://127.0.0.1:8043/clinician")
                doctor.fill("#key", main.app.state.clinician_key)
                with doctor.expect_response("**/api/clinician/followups") as review:
                    doctor.click("button")
                assert review.value.ok
                doctor.wait_for_selector("section article")
                assert doctor.locator("section article").count() == 1
                assert "#1" in doctor.locator("section article").inner_text()
                assert "123/78" not in doctor.locator("body").inner_text()
                assert "draft" not in review.value.text() and "123/78" not in review.value.text()
                assert doctor.input_value("#key") == ""
                print("BIZ-06 两端实测", doctor.locator("section").inner_text())
                clinic.close()
                for q in list(csv.reader(Path("tests/datasets/干扰题.csv").open(encoding="utf-8-sig")))[
                    1:
                ]:
                    ask(q[0])
                    assert not page.locator("section article:last-child details").count()
                print("干扰请求10条，页面错误", errors)
                assert not errors
                browser.close()
        finally:
            server.should_exit = True
            thread.join(8)

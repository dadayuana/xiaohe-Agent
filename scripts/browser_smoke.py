"""Run the local application with disposable data and exercise its public UI."""
from pathlib import Path
from tempfile import TemporaryDirectory
import os
import secrets
import socket
import subprocess
import sys
import time
from urllib.request import urlopen

from playwright.sync_api import expect, sync_playwright

ROUTES = (
    ("home", "工作台"), ("chat", "AI 对话"), ("workspace", "工作空间"),
    ("agent", "Agent 中心"), ("experts", "专家中心"), ("skills", "技能中心"),
    ("knowledge", "知识中心"), ("connectors", "连接器中心"), ("models", "模型中心"),
    ("security", "安全中心"), ("automations", "自动化"), ("developers", "开发者"),
)

def test_ui():
    root=Path(__file__).resolve().parents[1]
    bootstrap=secrets.token_urlsafe(24)
    errors=[]
    with TemporaryDirectory(prefix="xiaohe-browser-test-") as data, socket.socket() as listener:
        listener.bind(("127.0.0.1",0))
        listener.listen()
        port=listener.getsockname()[1]
        base=f"http://127.0.0.1:{port}"
        env=dict(os.environ,XIAOHE_DATA_DIR=data,XIAOHE_PORT=str(port),XIAOHE_TOKEN=bootstrap,
                 XIAOHE_LISTEN_FD=str(listener.fileno()))
        proc=subprocess.Popen([sys.executable,"-m","xiaohe"],cwd=root,env=env,pass_fds=(listener.fileno(),))
        listener.close()
        try:
            for _ in range(80):
                if proc.poll() is not None:
                    raise RuntimeError("Runtime startup failed")
                try:
                    with urlopen(base+"/healthz",timeout=0.3) as response:
                        assert response.status==200
                    break
                except OSError:
                    time.sleep(.1)
            else:
                raise TimeoutError("Local runtime did not become ready")
            with sync_playwright() as p:
                browser=p.chromium.launch(headless=True,executable_path=os.getenv("CHROMIUM_BIN"))
                page=browser.new_page(viewport={"width":1586,"height":992})
                page.on("pageerror",lambda err: errors.append(str(err)))
                page.goto(base+"/?launch_token="+bootstrap)
                assert page.url==base+"/", "Bootstrap did not redirect to a secret-free URL"
                page.locator("nav a").first.wait_for()
                if preview := os.getenv("XIAOHE_UI_PREVIEW"):
                    page.get_by_text("本地运行",exact=True).wait_for()
                    page.screenshot(path=preview,animations="disabled")
                for width,height in ((1586,992),(390,844)):
                    page.set_viewport_size({"width":width,"height":height})
                    for route,label in ROUTES:
                        if width==390 and not page.locator(f'nav a[href="#{route}"]').is_visible():
                            page.locator("#menu").click()
                        item=page.locator(f'nav a[href="#{route}"]')
                        item.click()
                        expect(item).to_have_attribute("aria-current","page")
                        page.locator("main h1").wait_for()
                        assert page.evaluate("document.documentElement.scrollWidth<=window.innerWidth+1"),label
                page.set_viewport_size({"width":1586,"height":992})
                page.locator('nav a[href="#workspace"]').click()
                page.locator('form[data-form="workspace"] input[name="name"]').fill("浏览器验收项目")
                page.locator('form[data-form="workspace"] button[type=submit]').click()
                page.locator("#workspace option:checked").filter(has_text="浏览器验收项目").wait_for(state="attached")
                page.locator('nav a[href="#chat"]').click()
                composer=page.locator('form[data-form="run"]')
                composer.locator("textarea").fill("查询未录入资料的业务条目")
                composer.locator('button[type="submit"]').click()
                page.get_by_text("当前没有匹配的本地资料。",exact=False).first.wait_for()
                page.locator('nav a[href="#knowledge"]').click()
                upload=page.locator('form[data-form="document"]')
                upload.locator('input[type="file"]').set_input_files({
                    "name":"验收资料.txt","mimeType":"text/plain",
                    "buffer":"差旅报销市内交通限额为 300 元。".encode(),
                })
                upload.locator('button[type="submit"]').click()
                page.get_by_text("已导入并索引",exact=True).wait_for()
                page.locator('nav a[href="#chat"]').click()
                page.locator('form[data-form="run"] select[name="kind"]').select_option("report")
                page.locator('form[data-form="run"] textarea').fill("差旅报销限额")
                page.locator('form[data-form="run"] button[type="submit"]').click()
                page.get_by_role("button",name="批准写入").click()
                link=page.locator('a[href$="/artifact"]').first
                link.wait_for()
                response=page.request.get(base+link.get_attribute("href"))
                assert response.ok and "300 元" in response.text() and "验收资料.txt" in response.text()
                assert not errors,errors
                browser.close()
            print("PASS: 12 routes × 2 viewports, workspace, offline fallback, import, grounded report, approval and download; no JS errors")
        finally:
            proc.terminate()
            proc.wait(timeout=10)

if __name__=="__main__":
    test_ui()

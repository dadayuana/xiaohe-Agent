"""Run with project dependencies, playwright, and Chromium installed.
Optional: XIAOHE_CHROMIUM=/path/to/chromium XIAOHE_UI_SCREENSHOT=/tmp/xiaohe-ui-preview.png
"""
import os
import re
import socket
import subprocess
import sys
import tempfile
from pathlib import Path

from playwright.sync_api import expect, sync_playwright


def main():
    with tempfile.TemporaryDirectory(prefix="xiaohe-e2e-") as directory:
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        code = "xiaohe-browser-acceptance-token"
        env = {
            **os.environ,
            "XIAOHE_TOKEN": code,
            "XIAOHE_PORT": str(port),
            "XIAOHE_DATA_DIR": directory,
            "XIAOHE_OLLAMA_URL": "http://127.0.0.1:1",
        }
        process = subprocess.Popen([sys.executable, "-m", "xiaohe"], env=env)
        try:
            with sync_playwright() as pw:
                base = f"http://127.0.0.1:{port}"
                chromium = os.getenv("XIAOHE_CHROMIUM")
                browser = pw.chromium.launch(executable_path=chromium, headless=True)
                ctx = browser.new_context(viewport={"width": 1512, "height": 900}, accept_downloads=True)
                page = ctx.new_page()
                from urllib.request import urlopen
                import time
                for _ in range(100):
                    if process.poll() is not None:
                        raise RuntimeError("test runtime exited")
                    try:
                        with urlopen(base + "/healthz", timeout=0.3):
                            break
                    except OSError:
                        time.sleep(0.1)
                else:
                    raise RuntimeError("test runtime did not become ready")
                errors = []
                page.on("pageerror", lambda err: errors.append(str(err)))
                page.goto(base + "/?launch_token=" + code)
                expect(page.get_by_role("heading", name="你好，我是小荷助手")).to_be_visible()
                expect(page).to_have_url(base + "/")
                assert page.locator("img").first.evaluate("img=>img.naturalWidth>0")
                views = ["工作台","AI 对话","工作空间","Agent 中心","专家中心","技能中心",
                         "知识中心","连接器中心","模型中心","安全中心","自动化","开发者"]
                headings = ["你好，我是小荷助手","AI 对话","工作空间","Agent 中心","专家中心","技能中心",
                            "知识中心","连接器中心","模型中心","安全中心","自动化中心","开发者"]
                nav = page.get_by_role("navigation", name="主导航")
                def open_view(name):
                    nav.get_by_role("link", name=name, exact=True).click()
                for name, h in zip(views,headings):
                    open_view(name)
                    expect(page.get_by_role("heading", name=h,exact=True)).to_be_visible()
                    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth"), name
                    assert nav.get_by_role("link",name=name,exact=True).get_attribute("aria-current") == "page"
                print("PASS: 12 desktop views, active navigation, all fit 1512 px")
                page.set_viewport_size({"width":390,"height":844})
                for name,h in zip(views,headings):
                    page.get_by_role("button",name="展开导航").click()
                    open_view(name)
                    expect(page.get_by_role("heading",name=h,exact=True)).to_be_visible()
                    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth"), name
                page.set_viewport_size({"width":1512,"height":900})
                print("PASS: 12 responsive views at 390 px")
                open_view("工作空间")
                page.get_by_role("textbox",name="工作空间名称").fill("体验示例")
                page.get_by_role("button",name="创建工作空间").click()
                expect(page.get_by_role("heading",name="体验示例")).to_be_visible()
                open_view("知识中心")
                page.get_by_label("选择本地文件").set_input_files({
                    "name":"星环项目｜验收样例.txt","mimeType":"text/plain",
                    "buffer":"星环项目验收样例：周四发布。验收员为林工，预算上限为二十万元。此文本仅用于自动测试。".encode()})
                page.get_by_role("button",name="导入并索引").click()
                expect(page.get_by_title("星环项目｜验收样例.txt")).to_be_visible()
                page.get_by_role("textbox",name="检索关键词").fill("星环项目")
                page.get_by_role("button",name="检索",exact=True).click()
                expect(page.locator(".book-result")).to_contain_text("周四发布")
                page.get_by_role("textbox",name="搜索任务或知识").fill("星环项目")
                page.get_by_role("textbox",name="搜索任务或知识").press("Enter")
                expect(page.get_by_role("heading",name="搜索结果")).to_be_visible()
                expect(page.locator(".book-result")).to_contain_text("周四发布")
                print("PASS: create workspace, import/index TXT, search from knowledge page and global search")
                open_view("工作台")
                page.locator("textarea[name=prompt]").fill("星环项目什么时候发布？")
                page.get_by_role("button",name="发送",exact=True).click()
                expect(page.locator(".message.assistant").last).to_contain_text("周四发布")
                expect(page.locator(".message.assistant .citation").first).to_contain_text("星环项目")
                page.locator("textarea[name=prompt]").fill("星环项目的预算是多少？")
                page.get_by_role("button",name="发送",exact=True).click()
                expect(page.locator(".message.assistant")).to_have_count(2)
                expect(page.locator(".message.assistant").last).to_contain_text("二十万元")
                page.get_by_role("link",name="新建对话").click()
                expect(page.locator(".message.assistant")).to_have_count(0)
                print("PASS: real offline chat with cited answers and multi-turn continuity")
                open_view("工作台")
                page.get_by_role("link",name="生成报告",exact=True).click()
                expect(page.get_by_label("任务类型")).to_have_value("report")
                page.locator("textarea[name=prompt]").fill("根据星环项目资料生成一份项目验收报告")
                page.get_by_role("button",name="发送",exact=True).click()
                expect(page.locator(".message.assistant").last).to_contain_text("待审批")
                expect(page.get_by_role("link",name="下载报告")).to_have_count(0)
                page.get_by_role("button",name="查看待审批任务").click()
                expect(page.get_by_role("heading",name="安全中心")).to_be_visible()
                page.get_by_role("button",name="批准写入").click()
                expect(page.get_by_text("审批通过，报告可下载")).to_be_visible()
                open_view("工作台")
                with page.expect_download() as download:
                    page.get_by_role("link",name="下载产物").click()
                assert "星环项目" in Path(download.value.path()).read_text()
                page.get_by_role("link",name="生成报告",exact=True).click()
                page.locator("textarea[name=prompt]").fill("星环项目需要拒绝的示例报告")
                page.get_by_role("button",name="发送",exact=True).click()
                expect(page.get_by_role("button",name="拒绝",exact=True)).to_be_visible()
                page.get_by_role("button",name="拒绝",exact=True).click()
                expect(page.locator(".message.assistant").last).to_contain_text("已拒绝")
                expect(page.get_by_role("link",name="下载报告")).to_have_count(0)
                open_view("工作台")
                page.get_by_role("link",name="生成报告",exact=True).click()
                page.locator("textarea[name=prompt]").fill("星环项目需要取消的示例报告")
                page.get_by_role("button",name="发送",exact=True).click()
                expect(page.get_by_role("button",name="取消运行",exact=True)).to_be_visible()
                page.get_by_role("button",name="取消运行",exact=True).click()
                expect(page.locator(".message.assistant").last).to_contain_text("已取消")
                expect(page.get_by_role("link",name="下载报告")).to_have_count(0)
                assert len(list((Path(directory)/"artifacts").rglob("*.md")))==1
                print("PASS: pause-before-write, approve, report download, reject/cancel without artifact")
                open_view("专家中心")
                page.get_by_label("名称",exact=True).fill("验收协作专家")
                page.get_by_label("专家指令").fill("核验材料，并保留验收来源。")
                page.get_by_role("button",name="保存专家").click()
                expect(page.get_by_role("heading",name="验收协作专家")).to_be_visible()
                page.get_by_role("link",name="与此专家对话").click()
                expect(page.get_by_label("选择专家").locator("option:checked")).to_have_text("验收协作专家")
                open_view("开发者")
                page.get_by_role("button",name="校验并登记").click()
                expect(page.get_by_text("已登记扩展，可在对应中心查看")).to_be_visible()
                open_view("技能中心")
                expect(page.get_by_role("button",name=re.compile("团队文档检索"))).to_be_visible()
                open_view("自动化")
                page.get_by_label("任务名称").fill("星环项目检查")
                page.get_by_label("提示词").fill("按计划复核星环项目")
                page.get_by_role("button",name="创建定时任务").click()
                expect(page.get_by_role("cell",name="星环项目检查",exact=True)).to_be_visible()
                page.get_by_role("button",name="停止定时任务 星环项目检查").click()
                expect(page.get_by_role("cell",name="已停止",exact=True).first).to_be_visible()
                print("PASS: expert creation and selection, declaration registration, schedule creation and stop")
                open_view("模型中心")
                page.get_by_role("button",name="重新检测").click()
                expect(page.get_by_text("本地状态已刷新")).to_be_visible()
                page.locator("textarea[name=prompt]").fill("复测星环项目的发布日期")
                page.get_by_role("button",name="发送",exact=True).click()
                expect(page.locator(".message.assistant").last).to_contain_text("周四发布")
                print("PASS: model discovery and test from Model Center")
                open_view("自动化")
                page.reload()
                expect(page.get_by_role("heading",name="自动化中心")).to_be_visible()
                expect(page.get_by_role("cell",name="星环项目检查",exact=True)).to_be_visible()
                assert not errors, errors
                print("PASS: reload persistence, no page JavaScript errors")
                output=os.getenv("XIAOHE_UI_SCREENSHOT")
                if output:
                    open_view("工作台")
                    page.screenshot(path=output)
                    for view, stem in [("Agent 中心", "agent"), ("知识中心", "knowledge")]:
                        open_view(view)
                        expect(page.get_by_role("heading",name=view,exact=True)).to_be_visible()
                        page.screenshot(path=str(Path(output).with_name("xiaohe-ui-"+stem+".png")))
        finally:
            process.terminate()
            process.wait(timeout=10)

if __name__=="__main__":
    main()

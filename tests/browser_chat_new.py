"""Browser regression for the single composer, against real app HTTP + fixture Ollama."""
import json
import os
import re
import socket
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from tempfile import TemporaryDirectory
from urllib.request import urlopen

from playwright.sync_api import expect, sync_playwright

MODEL = "long-available-offline-llama-compatible-model-for-local-regression-testing:2026.12"
received = []
release = threading.Event()


class Model(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def do_GET(self):
        data = json.dumps({"models": [{"name": MODEL}]}).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(data)

    def do_POST(self):
        payload = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        received.append(payload)
        prompt = payload["messages"][-1]["content"]
        self.send_response(200)
        self.send_header("Content-Type", "application/x-ndjson")
        self.end_headers()

        def chunk(text, done=False, reason=None):
            row = {"message": {"content": text}, "done": done, "done_reason": reason}
            self.wfile.write((json.dumps(row) + "\n").encode())
            self.wfile.flush()

        try:
            recovery = "请从刚才断开的地方继续" in prompt
            original = payload["messages"][-3]["content"] if recovery else prompt
            if original == "连接中断验收":
                chunk("收到但未完结的正文")
                return
            if original == "自动续接验收":
                chunk("第一段已回答。" + ("第二段续接成功。" if recovery else ""), recovery, "stop" if recovery else None)
                return
            if "等待回复验收" in prompt or "中断后立即发送" in prompt or "暂停保留验收" in prompt:
                chunk("这是正在流出的第一段。")
                release.wait(12)
            refs = " [1] [2]" if "采购测试附件证据 21929" in prompt else ""
            chunk("**验收回复**"+refs+"\n\n- 已接收内容\n- <script>不可执行</script>", True, "stop")
        except (BrokenPipeError, ConnectionResetError):
            pass


def main():
    upstream = ThreadingHTTPServer(("127.0.0.1", 0), Model)
    serve = threading.Thread(target=upstream.serve_forever, daemon=True)
    serve.start()
    with TemporaryDirectory(prefix="xiaohe-browser-chat-") as tmp:
        with socket.socket() as port_sock:
            port_sock.bind(("127.0.0.1", 0))
            port = port_sock.getsockname()[1]
        token = "browser-chat-acceptance-token"
        base = f"http://127.0.0.1:{port}"
        env = dict(os.environ, XIAOHE_TOKEN=token, XIAOHE_PORT=str(port), XIAOHE_DATA_DIR=tmp,
                   XIAOHE_OLLAMA_URL=f"http://127.0.0.1:{upstream.server_port}", XIAOHE_MODEL_URL=f"http://127.0.0.1:{upstream.server_port}", XIAOHE_MODEL_PROVIDER="ollama")
        proc = subprocess.Popen([sys.executable, "-m", "xiaohe"], env=env)
        try:
            for _ in range(100):
                try:
                    with urlopen(base + "/healthz", timeout=.4):
                        break
                except OSError:
                    time.sleep(.08)
            else:
                raise AssertionError("真实网页服务启动超时")
            with sync_playwright() as pw:
                browser = pw.chromium.launch(executable_path=os.getenv("XIAOHE_CHROMIUM"), headless=True)
                page = browser.new_page(viewport={"width": 1440, "height": 900})
                failures = []
                page.set_default_timeout(9000)
                page.on("pageerror", lambda error: failures.append(str(error)))
                page.goto(base + "/?launch_token=" + token)
                expect(page.locator("#composer")).to_be_visible()
                advertised = page.request.get(base + "/api/models").json()
                assert any(item["id"] == MODEL for item in advertised), advertised
                composer = page.locator("#composer")
                textarea = composer.locator("textarea")
                page.locator("summary[aria-label='选择模型']").click()
                page.get_by_role("button", name=MODEL, exact=True).click()
                for width in (1440, 940, 700, 390):
                    page.set_viewport_size({"width": width, "height": 910})
                    expect(page.locator(".model-name")).to_have_text(MODEL)
                    sizes = page.evaluate("""() => {
                        const form = document.querySelector('#composer').getBoundingClientRect();
                        const quick = document.querySelector('.home-intro .quick').getBoundingClientRect();
                        const name = document.querySelector('.model-name');
                        return [Math.abs(form.left-quick.left), name.scrollWidth-name.clientWidth,
                                document.documentElement.scrollWidth-document.documentElement.clientWidth];
                    }""")
                    assert all(n < 2 for n in sizes), (width, sizes)
                page.set_viewport_size({"width": 1440, "height": 900})
                plus = page.locator("summary[aria-label='添加附件、技能或专家']")
                plus.click()
                page.get_by_role("group", name="技能", exact=True).get_by_role("button", name="本地文档检索").click()
                plus.click()
                page.get_by_role("group", name="专家", exact=True).get_by_role("button", name="文档审阅专家").click()
                page.locator("#chatFiles").set_input_files({"name": "采购附件.txt", "mimeType": "text/plain",
                                                           "buffer": "采购测试附件证据 21929".encode()})
                expect(page.get_by_role("button", name="移除附件 采购附件.txt")).to_be_visible()
                expect(page.locator(".attachment-draft")).to_have_text(re.compile(r"^采购附件\.txt\s*×$"))
                # A real drop event adds a second attachment, not a navigation or upload-only chip.
                data = page.evaluate_handle("""() => {
                    const data = new DataTransfer();
                    data.items.add(new File(['大写确认证据'], '审阅附件.md', {type:'text/markdown'}));
                    return data;
                }""")
                composer.dispatch_event("drop", {"dataTransfer": data})
                expect(page.get_by_role("button", name="移除附件 审阅附件.md")).to_be_visible()
                expect(page.locator(".attachment-draft").last).to_have_text(re.compile(r"^审阅附件\.md\s*×$"))
                assert textarea.evaluate("el => el.dispatchEvent(new MouseEvent('contextmenu',{bubbles:true,cancelable:true}))")
                textarea.fill("等待回复验收")
                assert textarea.evaluate("el => el.dispatchEvent(new KeyboardEvent('keydown',{key:'Enter',isComposing:true,bubbles:true,cancelable:true}))")
                assert not received
                textarea.press("Shift+Enter")
                expect(textarea).to_have_value("等待回复验收\n")
                textarea.press("Enter")
                expect(page.locator(".message.user .message-files")).to_contain_text("采购附件.txt")
                expect(page.locator(".message.user .message-files")).to_contain_text("审阅附件.md")
                expect(page.locator(".message.user .message-context")).to_contain_text("本地文档检索")
                expect(page.locator(".message.user .message-context")).to_contain_text("文档审阅专家")
                expect(page.get_by_role("button", name="暂停回答")).to_be_visible()
                expect(page.locator("[data-stream]")).to_contain_text("这是正在流出的第一段。")
                first_prompt = received[0]["messages"][-1]["content"]
                assert "采购测试附件证据 21929" in first_prompt and "大写确认证据" in first_prompt
                textarea.fill("排队问题一")
                textarea.press("Enter")
                expect(page.get_by_label("消息队列")).to_contain_text("排队问题一")
                textarea.fill("排队问题二")
                page.get_by_role("button", name="加入队列").click()
                expect(page.get_by_label("消息队列")).to_contain_text("等待发送 · 2")
                assert len(received) == 1
                release.set()
                expect(page.locator(".message.user").last).to_contain_text("排队问题二")
                expect(page.locator(".message.assistant").last.locator(".answer strong")).to_have_text("验收回复")
                assert len(received) == 3
                assert "排队问题一" in received[1]["messages"][-1]["content"]
                assert "排队问题二" in received[2]["messages"][-1]["content"]
                assert "排队问题一" in str(received[2]["messages"][:-1])
                assert "采购测试附件证据 21929" not in str(received[2]["messages"])
                assert "大写确认证据" not in str(received[2]["messages"])
                expect(page.locator(".message .answer script")).to_have_count(0)
                expect(page.locator(".answer li").last).to_contain_text("<script>不可执行</script>")
                print("PASS responsive composer, full model label, + expert/skill, pickup & drop, sent attachment visibility, Shift+Enter/Enter, incremental stream, FIFO, safe markdown")
                release.clear()
                textarea.fill("中断后立即发送")
                textarea.press("Enter")
                expect(page.locator("[data-stream]")).to_contain_text("这是正在流出的第一段。")
                textarea.fill("前后内容合在一起回答")
                textarea.press("Enter")
                page.get_by_role("button", name="立即发送", exact=True).click()
                expect(page.locator(".message.user").last).to_contain_text("前后内容合在一起回答")
                expect(page.locator(".message.assistant").last).to_contain_text("验收回复")
                assert "中断后立即发送" in str(received[-1]["messages"][:-1])
                assert "这是正在流出的第一段。" in str(received[-1]["messages"][:-1])
                release.set()
                expect(page.get_by_role("button", name="暂停回答")).to_have_count(0)
                release.clear()
                textarea.fill("暂停保留验收")
                textarea.press("Enter")
                expect(page.locator("[data-stream]")).to_contain_text("这是正在流出的第一段。")
                textarea.fill("手动发送暂停后的队列")
                textarea.press("Enter")
                page.get_by_role("button", name="暂停回答").click()
                expect(page.locator(".message.assistant").last).to_contain_text("这是正在流出的第一段。")
                expect(page.get_by_label("消息队列")).to_contain_text("手动发送暂停后的队列")
                expect(page.locator(".message.user").last).to_contain_text("暂停保留验收")
                page.get_by_role("button", name="立即发送", exact=True).click()
                expect(page.locator(".message.user").last).to_contain_text("手动发送暂停后的队列")
                expect(page.locator(".message.assistant").last).to_contain_text("验收回复")
                release.set()
                textarea.fill("自动续接验收")
                textarea.press("Enter")
                expect(page.locator(".message.user").last).to_contain_text("自动续接验收")
                expect(page.locator(".message.assistant").last).to_contain_text("第一段已回答。第二段续接成功。")
                expect(page.get_by_role("button", name="暂停回答")).to_have_count(0)
                assert page.locator(".message.assistant").last.inner_text().count("第一段已回答。") == 1
                textarea.fill("连接中断验收")
                textarea.press("Enter")
                expect(page.locator(".message.assistant").last).to_contain_text("回复未完成")
                expect(page.locator(".message.assistant").last).to_contain_text("收到但未完结的正文")
                page.once("dialog", lambda dialog: dialog.accept())
                page.get_by_role("button", name="删除记录 连接中断验收").click()
                expect(page.get_by_role("button", name="删除记录 连接中断验收")).to_have_count(0)
                page.reload()
                expect(page.get_by_role("button", name="删除记录 连接中断验收")).to_have_count(0)
                assert not failures, failures
                print("PASS immediate send preserves interrupted prompt and output; pause keeps queue; one recovery without duplicate, repeated premature EOF not completed; hide persists; no page errors")
                browser.close()
        finally:
            release.set()
            proc.terminate()
            proc.wait(timeout=10)
            upstream.shutdown()
            upstream.server_close()


if __name__ == "__main__":
    main()

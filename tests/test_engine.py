import hashlib
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from xiaohe.engine import Engine, RunConflict
from xiaohe.providers import ModelUnavailable, Ollama


class EngineTests(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.engine = Engine(self.root)
        self.refs = [{"id": "doc1", "title": "费用说明", "text": "会议费上限为 800 元。"}]

    def task(self, identifier="run1", kind="chat", model="offline"):
        return {"id": identifier, "kind": kind, "prompt": "会议费是多少？", "model": model}

    def test_offline_grounding_no_model_call(self):
        with patch.object(self.engine.provider, "chat", side_effect=AssertionError("unexpected connection")):
            result = self.engine.invoke(self.task(), self.refs)
        self.assertEqual(result["status"], "completed")
        self.assertIn("800 元", result["answer"])
        self.assertIn("[1]", result["answer"])
        self.assertEqual(result["citations"][0]["id"], "doc1")
        self.assertNotIn("text", result["citations"][0])
        self.assertIsNone(result["artifact"])

    def test_offline_no_evidence_is_transparent(self):
        result = self.engine.invoke(self.task())
        self.assertIn("没有匹配", result["answer"])
        self.assertEqual(result["citations"], [])

    def test_report_interrupt_restart_and_idempotent_run(self):
        run = self.task(kind="report")
        self.assertIsNone(self.engine.get(run))
        waiting = self.engine.invoke(run, self.refs)
        self.assertEqual(waiting["status"], "waiting_approval")
        self.assertFalse((self.root / "artifacts").exists())
        new_engine = Engine(self.root)
        self.assertEqual(new_engine.get(run), waiting)
        self.assertEqual(new_engine.invoke(run, self.refs), waiting)
        done = new_engine.resume({"id": run["id"]}, True)
        artifact = self.root / done["artifact"]["path"]
        self.assertTrue(artifact.is_file())
        self.assertIn("800 元", artifact.read_text())
        self.assertEqual(done["artifact"]["sha256"], hashlib.sha256(artifact.read_bytes()).hexdigest())
        self.assertEqual(Engine(self.root).invoke(run, self.refs), done)
        self.assertEqual(new_engine.resume(run, True), done)
        with self.assertRaises(RunConflict):
            new_engine.resume(run, False)
        self.assertEqual(len(list((self.root / "artifacts").iterdir())), 1)

    def test_recover_after_write_before_terminal_checkpoint(self):
        run = self.task(kind="report")
        self.engine.invoke(run, self.refs)
        do_write = self.engine._artifact

        def crash_after_write(state):
            do_write(state)
            raise RuntimeError("simulated stop after durable write")

        with patch.object(self.engine, "_artifact", side_effect=crash_after_write):
            with self.assertRaises(RuntimeError):
                self.engine.resume(run, True)
        self.assertEqual(len(list((self.root / "artifacts").iterdir())), 1)
        recovered = Engine(self.root)
        self.assertEqual(recovered.get(run)["status"], "running")
        with self.assertRaises(RunConflict):
            recovered.resume(run, False)
        self.assertEqual(recovered.resume(run, True)["status"], "completed")
        self.assertEqual(len(list((self.root / "artifacts").iterdir())), 1)

    def test_reject_without_side_effect(self):
        run = self.task(kind="report")
        self.engine.invoke(run)
        result = Engine(self.root).resume(run, False)
        self.assertEqual(result["status"], "rejected")
        self.assertFalse((self.root / "artifacts").exists())

    def test_same_id_cannot_attach_to_new_prompt(self):
        run = self.task()
        self.engine.invoke(run)
        with self.assertRaises(RunConflict):
            self.engine.invoke({**run, "prompt": "其他任务"})

    def test_workflow_reviews_evidence_then_awaits_approval(self):
        run = self.task(kind="workflow")
        wait = self.engine.invoke(run, self.refs)
        self.assertIn("仍需补充独立证据", wait["answer"])
        self.assertIn("复核资料完整性并标记缺口", wait["plan"])
        self.assertEqual(wait["status"], "waiting_approval")
        self.assertEqual(self.engine.resume(run, True)["status"], "completed")

    def test_path_and_unsupported_actions_refused(self):
        with self.assertRaises(ValueError):
            self.engine.invoke(self.task(identifier="../../escape", kind="report"))
        with self.assertRaises(ValueError):
            self.engine.invoke(self.task(kind="shell"))

    def test_conflicting_target_never_overwritten(self):
        run = self.task(kind="report")
        self.engine.invoke(run, self.refs)
        root = self.root / "artifacts"
        root.mkdir()
        target = root / "run1.md"
        target.write_text("existing insertion")
        with self.assertRaises(RunConflict):
            self.engine.resume(run, True)
        self.assertEqual(target.read_text(), "existing insertion")

    def test_model_citation_index_validated(self):
        with patch.object(self.engine.provider, "chat", return_value="未提供的出处 [99]"):
            result = self.engine.invoke(self.task(model="qwen2.5:0.5b"), self.refs)
        self.assertNotIn("[99]", result["answer"])
        self.assertIn("800 元", result["answer"])

    def test_model_error_does_not_fallback_silently(self):
        with patch.object(self.engine.provider, "chat", side_effect=ModelUnavailable("local error")):
            with self.assertRaises(ModelUnavailable):
                self.engine.invoke(self.task(model="qwen2.5:0.5b"))

    def test_ollama_loopback_transport_and_redirect_denial(self):
        observed = []

        class LocalModel(BaseHTTPRequestHandler):
            def log_message(self, *_):
                pass

            def respond(self, status, value=None):
                self.send_response(status)
                if status == 302:
                    self.send_header("Location", "/redirected")
                self.end_headers()
                if value:
                    self.wfile.write(json.dumps(value).encode())

            def do_GET(self):
                observed.append(self.path)
                if self.path == "/api/tags":
                    self.respond(200, {"models": [{"name": "local-fixture"}]})
                else:
                    self.respond(302)

            def do_POST(self):
                observed.append(self.path)
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                if self.path == "/api/chat" and body["messages"][0]["role"] == "system":
                    self.respond(200, {"message": {"content": "会议费为 800 元【1】"}})
                else:
                    self.respond(400)

        with ThreadingHTTPServer(("127.0.0.1", 0), LocalModel) as server:
            thread = Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                local = Engine(self.root, f"http://127.0.0.1:{server.server_port}", "ollama")
                self.assertEqual(local.models(), ["local-fixture"])
                result = local.invoke(self.task(model="local-fixture"), self.refs)
                self.assertEqual(result["answer"], "会议费为 800 元[1]")
                self.assertEqual(result["citations"][0]["number"], 1)
                with self.assertRaises(ModelUnavailable):
                    local.provider._request("GET", "/wrong")
                self.assertEqual(observed, ["/api/tags", "/api/chat", "/wrong"])
            finally:
                server.shutdown()
                thread.join()

    def test_model_url_boundary(self):
        for url in ("https://127.0.0.1", "http://192.0.2.10", "http://localhost/path",
                    "http://user@localhost", "http://127.0.0.1/?x=1"):
            with self.subTest(url=url), self.assertRaises(ValueError):
                Ollama(url)
        self.assertEqual(Ollama("http://localhost:9001").host, "127.0.0.1")


if __name__ == "__main__":
    unittest.main()

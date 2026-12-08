"""Regression checks for the final browser-facing upload/run/download API."""
import io
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from fastapi.testclient import TestClient
from openpyxl import Workbook, load_workbook
from PIL import Image, ImageDraw, ImageFont
import pytest

from xiaohe.api import create_app
from xiaohe.engine import Engine


@pytest.fixture
def client(tmp_path):
    app = create_app(tmp_path, token="test")
    with TestClient(app, base_url="http://127.0.0.1", headers={"Authorization":"Bearer test"}) as client:
        yield client


def upload(client, name, data, ws="default"):
    result = client.post("/api/attachments", data={"workspace_id":ws}, files={"file":(name,data)})
    assert result.status_code == 201, result.text
    return result.json()["id"]


def run(client, prompt, **opts):
    result = client.post("/api/runs",json={"prompt":prompt, "stream":True} | opts)
    assert result.status_code == 201, result.text
    return result.json()["id"]


def await_run(client,id):
    for _ in range(500):
        result=client.get(f"/api/runs/{id}").json()
        if result["status"] != "running":
            return result
        time.sleep(.02)
    raise AssertionError("run did not terminate")


def test_attachments_workspace_scope_and_recents(client):
    a=upload(client,"月度清单.txt","差旅报销上限 680 元。".encode())
    result=await_run(client,run(client,"读本轮文件",attachment_ids=[a],skill_id="local-search"))
    assert result["status"] == "completed" and "680 元" in result["answer"]
    assert [f["name"] for f in result["attachments"]]==["月度清单.txt"]
    wid=client.post("/api/workspaces",json={"name":"其他项目"}).json()["id"]
    bad=client.post("/api/runs",json={"prompt":"跨空间","attachment_ids":[a],"workspace_id":wid})
    assert bad.status_code==404
    assert client.delete("/api/runs/"+result["id"]).status_code==204
    assert result["id"] not in [x["id"] for x in client.get("/api/runs").json()]


def raster_pdf(text):
    try:
        font=ImageFont.truetype("DejaVuSans.ttf",62)
    except OSError:
        pytest.skip("DejaVuSans font unavailable")
    page=Image.new("RGB",(1100,380),"white")
    d=ImageDraw.Draw(page)
    d.multiline_text((65,75),text,font=font,fill="black",spacing=17)
    raw=io.BytesIO()
    page.save(raw,format="PDF",resolution=120)
    return raw.getvalue()


def test_two_rasters_download_excel_only_after_approval(client):
    import shutil
    if not shutil.which("pdftoppm") or not shutil.which("tesseract"):
        pytest.skip("Poppler/Tesseract not installed")
    p1=upload(client,"扫描 1.pdf",raster_pdf("ID: ZX10\nAmount: 1234"))
    p2=upload(client,"扫描 2.pdf",raster_pdf("ID: ZX20\nAmount: 5678"))
    w=Workbook()
    sheet=w.active
    sheet.append(["ID","Amount","Unconfirmed","Formula"])
    sheet.append(["ZX10",None,None,"=B2*2"])
    sheet.append(["ZX20",None,None,"=B3*2"])
    sheet["B2"].number_format="#,##0.00"
    raw=io.BytesIO()
    w.save(raw)
    raw=raw.getvalue()
    x=upload(client,"原始模板.xlsx",raw)
    id=run(client,"根据表格字段读取扫描件并填回表格",attachment_ids=[p1,p2,x])
    draft=await_run(client,id)
    assert draft["kind"]=="fill-sheet" and draft["status"]=="waiting_approval",draft
    url=f"/api/runs/{id}/artifact"
    assert client.get(url).status_code==404
    ready=client.post(f"/api/runs/{id}/approval",json={"approve":True})
    assert ready.status_code==200 and ready.json()["status"]=="completed",ready.text
    response=client.get(url)
    assert response.status_code==200 and "spreadsheetml" in response.headers["content-type"]
    out=load_workbook(io.BytesIO(response.content)).active
    assert (out["B2"].value,out["B3"].value)==(1234,5678)
    assert out["B2"].number_format=="#,##0.00"
    assert out["D2"].value=="=B2*2" and out["D3"].value=="=B3*2" and out["C2"].value is None
    audit=client.get(url+"/audit").json()
    assert audit["filled"]==2 and {entry["source"] for entry in audit["cells"]}=={"扫描 1.pdf","扫描 2.pdf"}
    assert all(entry["page"]==1 and entry["method"]=="ocr" for entry in audit["cells"])
    assert (client.app.state.store.root/"attachments"/x).read_bytes()==raw


def test_real_stream_protocol_normal_eof_and_partial_cancel(monkeypatch,tmp_path):
    allow=threading.Event()
    started=threading.Event()
    received=[]
    class Handler(BaseHTTPRequestHandler):
        def log_message(self,*_): pass
        def do_POST(self):
            data=json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            received.append(data)
            prompt=data["messages"][-1]["content"]
            self.send_response(200)
            self.send_header("Content-Type","application/x-ndjson")
            self.end_headers()
            def chunk(text,done=False):
                self.wfile.write((json.dumps({"message":{"content":text},"done":done})+"\n").encode())
                self.wfile.flush()
            chunk("第一段")
            if prompt == "挂机":
                started.set()
                allow.wait(5)
            if prompt == "可续接":
                return
            if prompt.startswith("请从刚才") and any(m["content"] == "可续接" for m in data["messages"]):
                chunk("末段",True)
            elif not any(m["content"] == "断流" for m in data["messages"]):
                chunk("末段",True)
    server=ThreadingHTTPServer(("127.0.0.1",0),Handler)
    threading.Thread(target=server.serve_forever,daemon=True).start()
    monkeypatch.setenv("XIAOHE_MODEL_PROVIDER","ollama")
    monkeypatch.setenv("XIAOHE_MODEL_URL",f"http://127.0.0.1:{server.server_port}")
    try:
        with TestClient(create_app(tmp_path,token="test"),base_url="http://127.0.0.1",headers={"Authorization":"Bearer test"}) as c:
            stopped=run(c,"挂机",model="model")
            assert started.wait(3)
            for _ in range(70):
                # Allow the callback to collect the first token before cancelling.
                if any(job for job in received):
                    time.sleep(.08)
                    break
                time.sleep(.02)
            cancelled=c.post(f"/api/runs/{stopped}/cancel").json()
            assert cancelled["status"]=="cancelled" and "第一段" in cancelled["answer"],cancelled
            new=run(c,"合并追问",model="model",parent_id=stopped)
            events=c.get(f"/api/runs/{new}/events")
            assert "event: done" in events.text
            result=await_run(c,new)
            assert result["answer"]=="第一段末段"
            assert "挂机" in str(received[-1]["messages"]) and "第一段" in str(received[-1]["messages"])
            recovered=await_run(c,run(c,"可续接",model="model"))
            assert recovered["status"]=="completed" and recovered["answer"]=="第一段末段",recovered
            partial=await_run(c,run(c,"断流",model="model"))
            assert partial["status"]=="incomplete" and partial["answer"]=="第一段"
            allow.set()
    finally:
        allow.set()
        server.shutdown()
        server.server_close()

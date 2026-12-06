"""Same-origin loopback API. The graph never receives a write capability from a model."""
from __future__ import annotations
import asyncio
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from io import BytesIO
import hmac
import json
import logging
from pathlib import Path
import re
import secrets
from threading import RLock
import time
from typing import Literal
from urllib.parse import urlsplit
from uuid import uuid4

from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field
from starlette.concurrency import run_in_threadpool

from . import __version__
from .engine import Engine
from .store import Store, encode

LOG = logging.getLogger(__name__)
STATIC = Path(__file__).with_name("static")
TERMINAL = {"completed", "rejected", "cancelled", "failed"}
EXPERTS = [{"id":"general","name":"通用助理","description":"整理本地信息、生成交付成果","instructions":"根据本地证据回答。", "version":"1.0.0","kind":"expert"},
           {"id":"reviewer","name":"文档审阅专家","description":"检查证据和引用","instructions":"区分已知与缺失信息，保留引用。","version":"1.0.0","kind":"expert"}]
SKILLS = [{"id":"local-search","name":"本地文档检索","description":"检索当前工作空间中的导入内容","version":"1.0.0","kind":"skill"},
          {"id":"local-report","name":"审批后生成报告","description":"生成可下载的 Markdown 报告","version":"1.0.0","kind":"skill"}]
CONNECTORS = [{"id":"local-library","name":"工作空间资料","description":"只读取用户明确导入的资料","version":"1.0.0","kind":"connector"},
              {"id":"ollama","name":"本机 Ollama","description":"仅访问本机推理服务","version":"1.0.0","kind":"connector"}]

def stamp():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")

class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

class Workspace(Input):
    name: str = Field(min_length=1,max_length=80)

class NewRun(Input):
    workspace_id: str = "default"
    prompt: str = Field(min_length=1,max_length=16000)
    kind: Literal["chat","report","workflow"] = "chat"
    model: str = Field(default="offline",min_length=1,max_length=120,pattern=r"^[A-Za-z0-9][A-Za-z0-9./:_-]*$")
    expert_id: str = "general"
    parent_id: str | None = None

class Approval(Input):
    approve: bool

class Expert(Input):
    name: str = Field(min_length=1,max_length=80)
    instructions: str = Field(min_length=1,max_length=4000)
    description: str = Field(default="",max_length=240)

class Extension(Input):
    id: str = Field(min_length=3,max_length=80,pattern=r"^[a-z][a-z0-9._-]+$")
    name: str = Field(min_length=1,max_length=80)
    version: str = Field(pattern=r"^\d{1,6}\.\d{1,6}\.\d{1,6}$")
    kind: Literal["skill","connector"]
    description: str = Field(default="",max_length=240)
    operation: Literal["local-search","local-report","local-library"]

class Automation(Input):
    name: str = Field(min_length=1,max_length=80)
    workspace_id: str = "default"
    prompt: str = Field(min_length=1,max_length=16000)
    interval_minutes: int = Field(ge=1,le=43200)

def create_app(data_dir, token=None):
    secret = token or secrets.token_urlsafe(32)
    session_secret = secrets.token_urlsafe(32)
    bootstrap_used = False
    store = Store(data_dir)
    lock = RLock()
    engine = Engine(store.root)
    base_catalog = {x["id"]:x for x in EXPERTS+SKILLS+CONNECTORS}

    def audit(db, action, run_id=None, **detail):
        db.execute("INSERT INTO audit(action,run_id,created_at,detail) VALUES (?,?,?,?)",
                   (action,run_id,stamp(),encode(detail)))

    def workspace_id(id):
        if not store.rows("SELECT 1 FROM workspaces WHERE id=?", (id,)):
            raise HTTPException(404,"工作空间不存在")
        return id

    def record(id):
        rows = store.rows("SELECT payload FROM runs WHERE id=?", (id,))
        if not rows:
            raise HTTPException(404,"任务不存在")
        return json.loads(rows[0]["payload"])

    def save(run, reason):
        run["updated_at"] = stamp()
        with store.db() as db:
            db.execute("""INSERT INTO runs VALUES (?,?,?,?)
                        ON CONFLICT(id) DO UPDATE SET status=excluded.status,payload=excluded.payload""",
                       (run["id"],run["workspace_id"],run["status"],encode(run)))
            audit(db,reason,run["id"],status=run["status"])

    def lookup(id, kind=None):
        item = base_catalog.get(id)
        if item is None:
            rows = store.rows("SELECT payload FROM catalog WHERE id=?", (id,))
            item = json.loads(rows[0]["payload"]) if rows else None
        if item is None or (kind is not None and item["kind"]!=kind):
            raise HTTPException(404,"能力不存在")
        return item

    def search_docs(wid, query, cap=8):
        tokens = list(dict.fromkeys(re.findall(r"[A-Za-z0-9_]+|[\u3400-\u9fff]{2,}", query.casefold())))[:16]
        stopwords = {"please","summarize","about","that","what","the","with",
                     "请问","帮我","一下","什么","如何","是否","多少","哪些","这个","那个","根据","相关","查询"}
        terms = []
        for token in tokens:
            if len(token)>1 and token not in stopwords:
                terms.append(token)
            if len(token)>2 and re.fullmatch(r"[\u3400-\u9fff]+",token):
                terms.extend(token[i:i+2] for i in range(len(token)-1) if token[i:i+2] not in stopwords)
        terms = list(dict.fromkeys(terms))[:32]
        if not terms:
            return []
        where = " OR ".join(["instr(lower(c.text),?)>0"]*len(terms))
        sql = f"""SELECT d.id doc_id,d.title,c.n,c.text FROM chunks c JOIN docs d ON d.id=c.doc_id
                  WHERE d.workspace_id=? AND ({where}) LIMIT 200"""
        candidates = {(x["doc_id"],x["n"]):x for x in store.rows(sql,(wid,*terms))}
        match = " OR ".join('"' + t.replace('"','""')+'"' for t in terms)
        for x in store.rows("""SELECT d.id doc_id,d.title,CAST(f.n AS INTEGER) n,f.text
                             FROM chunk_fts f JOIN docs d ON d.id=f.doc_id
                             WHERE d.workspace_id=? AND chunk_fts MATCH ?
                             ORDER BY bm25(chunk_fts) LIMIT 24""",(wid,match)):
            candidates[(x["doc_id"],x["n"])] = x
        items=sorted(candidates.values(),key=lambda x:(-sum(t in x["text"].casefold() for t in terms),x["title"],x["n"]))
        return [x | {"ref":f'{x["doc_id"]}:{x["n"]+1}'} for x in items[:cap]]

    def new_run(body, automation_id=None):
        workspace_id(body.workspace_id)
        expert = lookup(body.expert_id,"expert")
        history = []
        current = body.parent_id
        while current and len(history)<12:
            previous = record(current)
            if previous["workspace_id"] != body.workspace_id:
                raise HTTPException(403,"不能引用其他工作空间的会话")
            if previous["status"] != "completed" or previous["kind"] != "chat" or body.kind != "chat":
                raise HTTPException(409,"只能继续已完成的对话")
            history[0:0] = [{"role":"user","content":previous["prompt"]},{"role":"assistant","content":previous.get("answer","")}]
            current = previous.get("parent_id")
        run = body.model_dump() | {"id":uuid4().hex,"status":"running","created_at":stamp(),
            "answer":"","plan":[],"citations":[],"artifact":None,"automation_id":automation_id}
        save(run,"run.started")
        try:
            evidence = search_docs(body.workspace_id,body.prompt)
            engine_run = run | {"history":history}
            result = engine.invoke(engine_run,evidence,expert)
            run.update(result)
        except Exception as error:
            LOG.warning("Task execution failed: %s",type(error).__name__)
            run.update(status="failed",error="本次任务执行失败，请检查模型服务或本地运行日志。")
        save(run, f'run.{run["status"]}')
        return run

    def tick():
        now=time.time()
        for item in store.rows("SELECT * FROM automation WHERE enabled=1 AND next_at<=? ORDER BY next_at LIMIT 5",(now,)):
            with store.db() as db:
                changed=db.execute("UPDATE automation SET next_at=? WHERE id=? AND enabled=1 AND next_at<=?",
                    (now+item["interval_minutes"]*60,item["id"],now)).rowcount
            if not changed:
                continue
            run=new_run(NewRun(workspace_id=item["workspace_id"],prompt=item["prompt"],kind="workflow"),item["id"])
            with store.db() as db:
                db.execute("UPDATE automation SET last_run_id=? WHERE id=?",(run["id"],item["id"]))

    def reconcile():
        for item in store.rows("SELECT payload FROM runs WHERE status IN ('running','waiting_approval')"):
            run=json.loads(item["payload"])
            try:
                checkpoint=engine.get(run["id"])
                if checkpoint and checkpoint["status"] in TERMINAL:
                    run.update(checkpoint)
                elif run["status"]=="running" and checkpoint and checkpoint["status"]=="waiting_approval":
                    run.update(checkpoint)
                elif run["status"]=="running":
                    run.update(status="failed",error="上次运行未完成，请重新发起任务。")
                else:
                    continue
                save(run,"run.reconciled")
            except Exception as error:
                LOG.warning("Checkpoint recovery failed: %s",type(error).__name__)

    @asynccontextmanager
    async def lifespan(_app):
        await run_in_threadpool(reconcile)
        async def scheduler():
            while True:
                try:
                    await run_in_threadpool(tick)
                except Exception as error:
                    LOG.warning("Automation check failed: %s",type(error).__name__)
                await asyncio.sleep(5)
        task=asyncio.create_task(scheduler())
        try:
            yield
        finally:
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass

    app = FastAPI(title="小荷助手",version=__version__,docs_url=None,redoc_url=None,openapi_url=None,lifespan=lifespan)
    app.state.store = store
    app.state.tick = tick

    @app.middleware("http")
    async def permission(request: Request, call_next):
        host=request.headers.get("host","")
        try:
            is_loopback=(urlsplit("//"+host).hostname in {"127.0.0.1","localhost","::1"}) and not any(c in host for c in "/@?#\\")
        except ValueError:
            is_loopback=False
        if not is_loopback:
            return JSONResponse({"detail":"仅允许本机访问"},400)
        origin=request.headers.get("origin")
        if origin and origin!=f"http://{host}":
            return JSONResponse({"detail":"跨站请求已拒绝"},403)
        if request.url.path.startswith("/api/"):
            given=request.headers.get("authorization","")
            bearer=given.startswith("Bearer ")
            key=given[7:] if bearer else request.cookies.get("xiaohe_session","")
            if not hmac.compare_digest(key.encode(),(secret if bearer else session_secret).encode()):
                return JSONResponse({"detail":"先通过启动链接打开小荷助手"},401)
            if request.method not in {"GET","HEAD","OPTIONS"}:
                if not bearer and origin!=f"http://{host}" and request.headers.get("sec-fetch-site")!="same-origin":
                    return JSONResponse({"detail":"无法验证请求来源"},403)
                try:
                    if int(request.headers.get("content-length","0"))>3_100_000:
                        return JSONResponse({"detail":"请求体超过本地大小限制"},413)
                except ValueError:
                    return JSONResponse({"detail":"请求体大小无效"},400)
        response=await call_next(request)
        response.headers["Referrer-Policy"]="no-referrer"
        response.headers["X-Content-Type-Options"]="nosniff"
        response.headers["X-Frame-Options"]="DENY"
        if request.url.path.startswith("/api/") or request.url.path=="/":
            response.headers["Cache-Control"]="no-store"
        if request.url.path=="/":
            response.headers["Content-Security-Policy"]=(
                "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; "
                "connect-src 'self'; base-uri 'none'; frame-ancestors 'none'; object-src 'none'; form-action 'self'"
            )
        return response

    @app.get("/")
    def home(launch_token:str|None=None):
        nonlocal bootstrap_used
        if launch_token is not None:
            with lock:
                if bootstrap_used or not hmac.compare_digest(launch_token.encode(),secret.encode()):
                    raise HTTPException(403,"启动链接无效或已使用")
                bootstrap_used = True
            result=RedirectResponse("/",303)
            result.set_cookie("xiaohe_session",session_secret,httponly=True,samesite="strict")
            return result
        if (STATIC/"index.html").exists():
            return FileResponse(STATIC/"index.html")
        return JSONResponse({"name":"小荷助手","status":"runtime only"})

    @app.get("/healthz")
    def health():
        return {"service":"xiaohe","status":"ready"}

    @app.get("/api/status")
    def status():
        return {"name":"小荷助手","version":__version__,"status":"ok","mode":"local","storage":"SQLite","runtime":"LangGraph"}

    @app.get("/api/workspaces")
    def workspaces():
        return store.rows("SELECT * FROM workspaces ORDER BY rowid")

    @app.post("/api/workspaces",status_code=201)
    def workspace(body:Workspace):
        item={"id":uuid4().hex,"name":body.name,"created_at":stamp()}
        with store.db() as db:
            db.execute("INSERT INTO workspaces VALUES (:id,:name,:created_at)",item)
            audit(db,"workspace.created",workspace_id=item["id"])
        return item

    @app.get("/api/runs")
    def runs(workspace_id:str|None=None):
        args=() if workspace_id is None else (workspace_id,)
        clause="" if workspace_id is None else " WHERE workspace_id=?"
        return [json.loads(row["payload"]) for row in store.rows("SELECT payload FROM runs"+clause+" ORDER BY rowid DESC LIMIT 250",args)]

    @app.post("/api/runs",status_code=201)
    def run(body:NewRun):
        return new_run(body)

    @app.get("/api/runs/{id}")
    def get_run(id:str):
        return record(id)

    @app.get("/api/runs/{id}/events")
    def events(id:str):
        record(id)
        def stream():
            rows=store.rows("SELECT * FROM audit WHERE run_id=? ORDER BY id",(id,))
            for row in rows:
                row["detail"]=json.loads(row["detail"])
                yield f'id: {row["id"]}\ndata: {encode(row)}\n\n'
            yield f'event: done\ndata: {encode({"status":record(id)["status"]})}\n\n'
        return StreamingResponse(stream(),media_type="text/event-stream")

    @app.post("/api/runs/{id}/approval")
    def approval(id:str,body:Approval):
        with lock:
            run=record(id)
            if run["status"] in {"completed","rejected"} and run.get("decision") is body.approve:
                return run
            if run["status"]!="waiting_approval":
                raise HTTPException(409,"当前任务不在待审批状态")
            if run.get("decision") is not None and run["decision"] is not body.approve:
                raise HTTPException(409,"审批决定已记录，不可改为相反决定")
            if run.get("decision") is None:
                run["decision"]=body.approve
                save(run,"approval.approved" if body.approve else "approval.rejected")
            try:
                result=engine.resume(run,body.approve)
            except Exception as error:
                LOG.warning("Task resume failed: %s",type(error).__name__)
                raise HTTPException(503,"暂时无法恢复任务，请检查本地服务后重试") from None
            run.update(result,decision=body.approve)
            save(run,f'run.{run["status"]}')
            return run

    @app.post("/api/runs/{id}/cancel")
    def cancel(id:str):
        with lock:
            run=record(id)
            if run["status"]=="cancelled":
                return run
            if run["status"]!="waiting_approval" or run.get("decision") is not None:
                raise HTTPException(409,"只能取消尚未作出决定的待审批任务")
            run.update(status="cancelled")
            save(run,"run.cancelled")
            return run

    @app.get("/api/runs/{id}/artifact")
    def artifact(id:str):
        value=record(id)
        item=value.get("artifact")
        if value["status"]!="completed" or not item:
            raise HTTPException(404,"没有可下载成果")
        path=(store.root/item["path"]).resolve()
        if not path.is_relative_to(store.root/"artifacts") or not path.is_file():
            raise HTTPException(404,"成果文件不可用")
        return FileResponse(path,filename=item["name"],media_type="text/markdown")

    @app.get("/api/documents")
    def docs(workspace_id:str|None=None):
        if workspace_id is None:
            return store.rows("SELECT * FROM docs ORDER BY rowid DESC")
        return store.rows("SELECT * FROM docs WHERE workspace_id=? ORDER BY rowid DESC",(workspace_id,))

    @app.post("/api/documents",status_code=201)
    def import_document(workspace_id_:str=Form(alias="workspace_id"),file:UploadFile=File()):
        wid=workspace_id(workspace_id_)
        name=(file.filename or "").replace("\\","/").rsplit("/",1)[-1]
        suffix=Path(name).suffix.lower()
        if not name or len(name)>200 or suffix not in {".txt",".md",".csv",".json",".pdf"}:
            raise HTTPException(415,"支持 UTF-8 TXT、Markdown、CSV、JSON 和带文字层的 PDF")
        data=file.file.read(3_000_001)
        if len(data)>3_000_000:
            raise HTTPException(413,"文件不得超过 3 MB")
        try:
            if suffix==".pdf":
                from pypdf import PdfReader
                pdf=PdfReader(BytesIO(data))
                if pdf.is_encrypted or len(pdf.pages)>120:
                    raise ValueError("encrypted or too many pages")
                content="\n".join((pg.extract_text() or "") for pg in pdf.pages)
            else:
                content=data.decode("utf-8-sig")
        except Exception:
            raise HTTPException(422,"无法读取文档文字") from None
        if not content.strip() or "\0" in content or len(content)>400_000:
            raise HTTPException(422,"文档必须包含有效文本，且不得超过 40 万字符")
        item={"id":uuid4().hex,"workspace_id":wid,"title":name,"chars":len(content),"created_at":stamp()}
        with store.db() as db:
            db.execute("INSERT INTO docs VALUES (:id,:workspace_id,:title,:chars,:created_at)",item)
            for n,i in enumerate(range(0,len(content),640)):
                tup=(item["id"],n,content[i:i+768])
                db.execute("INSERT INTO chunks VALUES (?,?,?)",tup)
                db.execute("INSERT INTO chunk_fts VALUES (?,?,?)",tup)
            audit(db,"document.imported",doc_id=item["id"],workspace_id=wid)
        return item

    @app.get("/api/search")
    def search(workspace_id:str="default",q:str=""):
        if not store.rows("SELECT 1 FROM workspaces WHERE id=?",(workspace_id,)):
            raise HTTPException(404,"工作空间不存在")
        return search_docs(workspace_id,q[:500])

    @app.get("/api/catalog")
    def catalog():
        rows=[json.loads(x["payload"]) for x in store.rows("SELECT payload FROM catalog ORDER BY rowid")]
        return {name:[x for x in [*base_catalog.values(),*rows] if x["kind"]==kind] for name,kind in
                (("experts","expert"),("skills","skill"),("connectors","connector"))}

    @app.get("/api/experts")
    def experts():
        return catalog()["experts"]

    @app.post("/api/experts",status_code=201)
    def add_expert(body:Expert):
        item=body.model_dump()|{"id":uuid4().hex,"kind":"expert","version":"1.0.0"}
        with store.db() as db:
            db.execute("INSERT INTO catalog VALUES (?,?,?)",(item["id"],"expert",encode(item)))
            audit(db,"expert.created",expert_id=item["id"])
        return item

    @app.post("/api/extensions",status_code=201)
    def extension(body:Extension):
        if body.kind=="connector" and body.operation!="local-library" or body.kind=="skill" and body.operation=="local-library":
            raise HTTPException(422,"扩展类型与操作不匹配")
        if body.id in base_catalog:
            raise HTTPException(409,"不能覆盖内置能力")
        item=body.model_dump()
        with store.db() as db:
            if not db.execute("INSERT OR IGNORE INTO catalog VALUES (?,?,?)",(body.id,body.kind,encode(item))).rowcount:
                raise HTTPException(409,"同名扩展已登记")
            audit(db,"extension.registered",extension_id=body.id)
        return item

    @app.get("/api/models")
    def models():
        result=[{"id":"offline","name":"本地证据模式","provider":"builtin","status":"ready"}]
        try:
            provider="llamacpp" if type(engine.provider).__name__=="LlamaCpp" else "ollama"
            for name in engine.models()[:100]:
                if name!="offline" and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9./:_-]{0,119}",name):
                    result.append({"id":name,"name":name,"provider":provider,"status":"ready"})
        except Exception as error:
            LOG.debug("Local model discovery: %s",type(error).__name__)
        return result

    @app.get("/api/audit")
    def audit_log():
        return [x|{"detail":json.loads(x["detail"])} for x in store.rows("SELECT * FROM audit ORDER BY id DESC LIMIT 250")]

    @app.get("/api/automations")
    def automations():
        return store.rows("SELECT * FROM automation ORDER BY rowid DESC")

    @app.post("/api/automations",status_code=201)
    def automation(body:Automation):
        workspace_id(body.workspace_id)
        item=body.model_dump()|{"id":uuid4().hex,"next_at":time.time()+60*body.interval_minutes,"enabled":1}
        with store.db() as db:
            db.execute("""INSERT INTO automation(id,name,workspace_id,prompt,interval_minutes,next_at,enabled)
                         VALUES (:id,:name,:workspace_id,:prompt,:interval_minutes,:next_at,:enabled)""",item)
            audit(db,"automation.created",automation_id=item["id"])
        return item

    @app.post("/api/automations/{id}/stop")
    def stop_automation(id:str):
        with store.db() as db:
            if not db.execute("UPDATE automation SET enabled=0 WHERE id=?",(id,)).rowcount:
                raise HTTPException(404,"自动化任务不存在")
            audit(db,"automation.stopped",automation_id=id)
        return {"id":id,"enabled":False}

    @app.get("/api/metrics")
    def metrics():
        with store.db() as db:
            return dict(db.execute("""SELECT
                (SELECT count(*) FROM workspaces) workspaces,
                (SELECT count(*) FROM runs) runs,
                (SELECT count(*) FROM runs WHERE status='completed') completed,
                (SELECT count(*) FROM runs WHERE status='waiting_approval') waiting_approval,
                (SELECT count(*) FROM docs) documents,
                (SELECT count(*) FROM automation WHERE enabled=1) automations""").fetchone())

    if STATIC.exists():
        app.mount("/static",StaticFiles(directory=STATIC),name="static")
    return app

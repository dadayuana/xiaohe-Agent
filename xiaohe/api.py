"""Same-origin loopback API. The graph never receives a write capability from a model."""
from __future__ import annotations
import asyncio
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from io import BytesIO
import hmac
import json
import logging
import hashlib
import os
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
from .attachments import LIMIT, read_attachment
from .office import OfficeError
from .providers import ConfiguredOpenAI, GenerationCancelled, ModelUnavailable, StreamInterrupted
from .store import Store, encode

LOG = logging.getLogger(__name__)
STATIC = Path(__file__).with_name("static")
TERMINAL = {"completed", "rejected", "cancelled", "failed", "incomplete"}
EXPERTS = [{"id":"general","name":"通用助理","description":"整理本地信息、生成交付成果","instructions":"根据本地证据回答。", "version":"1.0.0","kind":"expert"},
           {"id":"reviewer","name":"文档审阅专家","description":"检查证据和引用","instructions":"区分已知与缺失信息，保留引用。","version":"1.0.0","kind":"expert"}]
SKILLS = [{"id":"local-search","name":"本地文档检索","description":"检索当前工作空间中的导入内容","version":"1.0.0","kind":"skill"},
          {"id":"local-report","name":"审批后生成报告","description":"生成可下载的 Markdown 报告","version":"1.0.0","kind":"skill"},
          {"id":"fill-sheet","name":"PDF 回填 Excel","description":"识别来源并填写原表副本，保留公式和格式","version":"1.0.0","kind":"skill"}]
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
    stream: bool = False
    skill_id: str | None = Field(default=None, max_length=96)
    attachment_ids: list[str] = Field(default_factory=list, max_length=8)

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
    jobs = {}
    executor = ThreadPoolExecutor(max_workers=4, thread_name_prefix="xiaohe-run")
    files_root = store.root / "attachments"
    files_root.mkdir(exist_ok=True, mode=0o700)
    if files_root.is_symlink():
        raise ValueError("附件目录不安全")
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
        skill = lookup(body.skill_id,"skill") if body.skill_id else None
        action = (skill.get("operation") or skill["id"]) if skill else None
        parent = body.parent_id
        history = []
        files = []
        provider = engine.provider
        scope = hashlib.sha256(repr((type(provider).__name__, provider.host, provider.port)).encode()).hexdigest()
        for id in dict.fromkeys(body.attachment_ids):
            rows = store.rows("SELECT id,workspace_id,name,size FROM attachments WHERE id=?", (id,))
            if not rows or rows[0]["workspace_id"] != body.workspace_id:
                raise HTTPException(404,"附件不在当前工作空间")
            files.append({k:rows[0][k] for k in ("id","name","size")})
        xlsx = sum(Path(f["name"]).suffix.lower() == ".xlsx" for f in files)
        pdfs = sum(Path(f["name"]).suffix.lower() == ".pdf" for f in files)
        explicit_fill = re.search(r"填(?:写|入|到|回|充|表)|回填|录入|表格.{0,10}字段|字段.{0,10}表格|populate|fill", body.prompt, re.I)
        negate_fill = re.search(r"(?:不用|不必|不要|无需|先不).{0,4}(?:填|录入)", body.prompt)
        kind = body.kind
        if action == "fill-sheet" or (xlsx and pdfs and explicit_fill and not negate_fill):
            if xlsx != 1 or not pdfs:
                raise HTTPException(422,"表格回填需要一份 XLSX 和至少一份 PDF")
            kind = "fill-sheet"
        elif action == "local-report":
            kind = "report"
        while parent and len(history) < 12:
            previous = record(parent)
            if previous["workspace_id"] != body.workspace_id:
                raise HTTPException(403,"不能引用其他工作空间的会话")
            if previous["status"] not in {"completed","cancelled","incomplete"} or previous["kind"] != "chat" or kind != "chat":
                break
            if (body.model != previous.get("model") or
                    (isinstance(provider, ConfiguredOpenAI) and previous.get("model_scope") != scope)):
                break
            history[0:0] = [{"role":"user","content":previous["prompt"]}]
            if previous.get("answer"):
                history.insert(1, {"role":"assistant","content":previous["answer"]})
            parent = previous.get("parent_id")
        run = body.model_dump(exclude={"attachment_ids"}) | {"id":uuid4().hex,"status":"running","created_at":stamp(),
            "answer":"","plan":[],"citations":[],"artifact":None,"automation_id":automation_id,
            "kind":kind,"attachments":files,"model_scope":scope}
        live={"events":[],"parts":[],"cancelled":False}
        def emit(part):
            with lock:
                if live["cancelled"]:
                    raise GenerationCancelled()
                live["events"].append(part)
                live["parts"].append(part)
        def execute():
            try:
                if live["cancelled"]:
                    return run
                evidence = []
                if kind != "fill-sheet":
                    if files:
                        unread = []
                        for item in files:
                            if live["cancelled"]:
                                raise GenerationCancelled()
                            try:
                                part = read_attachment(files_root/item["id"],item["name"]).strip()
                            except Exception:
                                part = ""
                            if part:
                                evidence.append({"title":item["name"],"id":item["id"],"text":part[:12000]})
                            else:
                                unread.append(item["name"])
                        if unread:
                            run["warnings"] = ["未读取以下附件；扫描表格任务可选 PDF 回填 Excel：" + "、".join(unread)]
                        if not evidence:
                            raise OfficeError("这些附件没有可识别的文本。扫描 PDF 配合 XLSX 可使用「PDF 回填 Excel」。")
                    elif not (isinstance(provider, ConfiguredOpenAI) and body.model != "offline" and action != "local-search"):
                        evidence = search_docs(body.workspace_id,body.prompt)
                result = engine.invoke(run | {"history":history},evidence,expert,
                                       delivery=(emit,lambda:live["cancelled"]) if body.stream else None)
                run.update(result)
            except GenerationCancelled:
                run.update(status="cancelled",answer="".join(live["parts"]))
            except StreamInterrupted as error:
                run.update(status="incomplete",answer="".join(live["parts"]),error=str(error))
            except (OfficeError, ModelUnavailable) as error:
                run.update(status="failed",error=str(error))
            except Exception as error:
                LOG.warning("Task execution failed: %s",type(error).__name__,exc_info=True)
                run.update(status="failed",error="本次任务执行失败，请检查模型服务或本地运行日志。")
            finally:
                with lock:
                    if not live["cancelled"]:
                        save(run, f'run.{run["status"]}')
                    else:
                        (store.root/"staged"/(run["id"]+".xlsx")).unlink(missing_ok=True)
                    jobs.pop(run["id"], None)
            return run
        with lock:
            if body.stream and len(jobs)>=12:
                raise HTTPException(429,"待处理任务过多，请稍后再试")
            save(run,"run.started")
            if body.stream:
                jobs[run["id"]] = live
                initial = run.copy()
                executor.submit(execute)
                return initial
        return execute()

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
            with lock:
                for live in jobs.values():
                    live["cancelled"] = True
            executor.shutdown(wait=False, cancel_futures=True)
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass

    app = FastAPI(title="小荷助手",version=__version__,docs_url=None,redoc_url=None,openapi_url=None,lifespan=lifespan)
    app.state.engine = engine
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
                    upload = request.url.path == "/api/attachments"
                    size = request.headers.get("content-length")
                    if upload and (not size or request.headers.get("transfer-encoding")):
                        return JSONResponse({"detail":"上传请求须带有效文件大小"},411)
                    if int(size or "0") < 0 or int(size or "0") > (LIMIT+100_000 if upload else 3_100_000):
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
        clause="" if workspace_id is None else " AND workspace_id=?"
        return [json.loads(row["payload"]) for row in store.rows("SELECT payload FROM runs WHERE NOT EXISTS (SELECT 1 FROM run_hidden WHERE run_hidden.id=runs.id)"+clause+" ORDER BY rowid DESC LIMIT 250",args)]

    @app.delete("/api/runs/{id}", status_code=204)
    def hide_run(id:str):
        with lock:
            item = record(id)
            if item["status"] not in TERMINAL:
                raise HTTPException(409,"请先处理或停止任务")
            with store.db() as db:
                db.execute("INSERT OR IGNORE INTO run_hidden VALUES (?)",(id,))
                audit(db,"run.hidden",id)

    @app.post("/api/runs",status_code=201)
    def run(body:NewRun):
        return new_run(body)

    @app.get("/api/runs/{id}")
    def get_run(id:str):
        return record(id)

    @app.get("/api/runs/{id}/events")
    def events(id:str,request:Request):
        record(id)
        with lock:
            live=jobs.get(id)
        elapsed_id=request.headers.get("last-event-id","0")
        offset=int(elapsed_id) if re.fullmatch(r"[0-9]{1,8}",elapsed_id) else 0
        async def stream():
            cursor=offset
            if live is None and not offset:
                rows=store.rows("SELECT * FROM audit WHERE run_id=? ORDER BY id",(id,))
                for row in rows:
                    row["detail"]=json.loads(row["detail"])
                    yield f'data: {encode(row)}\n\n'
            ping=time.monotonic()
            while True:
                if live:
                    with lock:
                        lines=live["events"][cursor:]
                    if lines:
                        cursor+=len(lines)
                        yield f'id: {cursor}\nevent: delta\ndata: {encode({"text":"".join(lines)})}\n\n'
                status=await run_in_threadpool(lambda:record(id)["status"])
                if status!="running":
                    if live:
                        with lock:
                            tail=live["events"][cursor:]
                        if tail:
                            cursor+=len(tail)
                            yield f'id: {cursor}\nevent: delta\ndata: {encode({"text":"".join(tail)})}\n\n'
                    yield f'event: done\ndata: {encode({"status":status})}\n\n'
                    break
                if time.monotonic()-ping>=8:
                    yield ": waiting\n\n"
                    ping=time.monotonic()
                if await request.is_disconnected():
                    break
                await asyncio.sleep(.075)
        return StreamingResponse(stream(),media_type="text/event-stream",
                                 headers={"X-Accel-Buffering":"no","Cache-Control":"no-cache"})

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
            if run.get("kind")=="fill-sheet":
                (store.root/"staged"/(id+".xlsx")).unlink(missing_ok=True)
            return run

    @app.post("/api/runs/{id}/cancel")
    def cancel(id:str):
        with lock:
            run=record(id)
            if run["status"]=="cancelled":
                return run
            if run["status"]=="running" and id in jobs:
                live=jobs[id]
                live["cancelled"]=True
                run.update(status="cancelled",answer="".join(live["parts"]))
                save(run,"run.cancelled")
                return run
            if run["status"]!="waiting_approval" or run.get("decision") is not None:
                raise HTTPException(409,"只能取消尚未作出决定的待审批任务")
            run.update(status="cancelled")
            (store.root/"staged"/(id+".xlsx")).unlink(missing_ok=True)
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
        media = ("application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
                 if item.get("type")=="xlsx" else "text/markdown")
        return FileResponse(path,filename=item["name"],media_type=media)

    @app.get("/api/runs/{id}/artifact/audit")
    def artifact_audit(id:str):
        item = record(id)
        artifact = item.get("artifact") or {}
        if item["status"]!="completed" or not artifact.get("audit"):
            raise HTTPException(404,"没有可下载的核对记录")
        return JSONResponse(artifact["audit"],headers={"Content-Disposition":f'attachment; filename="{id}-sources.json"'})

    @app.post("/api/attachments",status_code=201)
    def upload_attachment(workspace_id_:str=Form(alias="workspace_id"),file:UploadFile=File()):
        wid=workspace_id(workspace_id_)
        name=(file.filename or "").replace(chr(92),"/").rsplit("/",1)[-1]
        if not (1<=len(name)<=200) or name in {".",".."} or any(ord(c)<32 for c in name):
            raise HTTPException(422,"文件名无效")
        id=uuid4().hex
        target=files_root/id
        size=0
        try:
            with os.fdopen(os.open(target,os.O_CREAT|os.O_WRONLY|os.O_EXCL,0o600),"wb") as output:
                for chunk in iter(lambda:file.file.read(1024*1024),b""):
                    size += len(chunk)
                    if size>LIMIT:
                        raise HTTPException(413,"每份附件上限为 25 MB")
                    output.write(chunk)
            if not size:
                raise HTTPException(422,"不能上传空文件")
            with store.db() as db:
                db.execute("INSERT INTO attachments VALUES (?,?,?,?)",(id,wid,name,size))
                audit(db,"attachment.saved",workspace_id=wid,attachment_id=id,size=size)
        except Exception:
            target.unlink(missing_ok=True)
            raise
        return {"id":id,"name":name,"title":name,"size":size}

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
            provider={ "ConfiguredOpenAI":"openai","LlamaCpp":"llamacpp" }.get(type(engine.provider).__name__,"ollama")
            for name in engine.models()[:100]:
                if name!="offline" and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9./:_-]{0,119}",name):
                    result.append({"id":name,"name":name,"provider":provider,"status":"ready","remote":provider=="openai"})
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

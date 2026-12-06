"""Acceptance tests against the same FastAPI entry point used by the local UI.

The deterministic offline provider makes this suite reproducible without an
Ollama installation, a remote model, credentials, or external services.
"""

import hashlib
import json
import time

import pytest
from fastapi.testclient import TestClient

from xiaohe.api import create_app


TOKEN = "test-local-token"
AUTH = {"Authorization": f"Bearer {TOKEN}"}
TEST_ORIGIN = "http://127.0.0.1:8765"
TERMINAL = {"completed", "rejected", "cancelled", "failed", "waiting_approval"}


def open_client(directory):
    return TestClient(create_app(directory, token=TOKEN), base_url=TEST_ORIGIN, headers=AUTH)


@pytest.fixture
def client(tmp_path):
    with open_client(tmp_path) as client:
        yield client


def ok(response):
    assert 200 <= response.status_code < 300, f"{response.status_code}: {response.text[:600]}"
    return response.json()


def workspace(client, name="交付验收"):
    value = ok(client.post("/api/workspaces", json={"name": name}))
    assert value["name"] == name
    return value["id"]


def wait_for(client, run_id, *statuses):
    until = time.monotonic() + 10
    while time.monotonic() < until:
        result = ok(client.get(f"/api/runs/{run_id}"))
        state = result["status"]
        if state in statuses:
            return result
        if state in TERMINAL:
            pytest.fail(f"Expected {statuses}, got {state}: {result}")
        time.sleep(0.025)
    pytest.fail(f"{run_id} never reached {statuses}: {result}")


def create_run(client, workspace_id, *, kind="chat", prompt="请说明现场验收流程", **options):
    payload = {"workspace_id": workspace_id, "kind": kind, "model": "offline", "prompt": prompt}
    return ok(client.post("/api/runs", json=payload | options))["id"]


def import_document(client, workspace_id, name="交付说明.txt", body="蓝桉验收号 AX-77 仅用于验收登记。"):
    return ok(client.post("/api/documents", data={"workspace_id": workspace_id},
                          files={"file": (name, body.encode(), "text/plain")}))


def test_status_and_builtin_offline_model(client):
    status = ok(client.get("/api/status"))
    models = ok(client.get("/api/models"))
    assert isinstance(status, dict) and status
    assert "offline" in json.dumps(models).lower(), models


def test_private_api_rejects_missing_and_invalid_credentials(tmp_path):
    with TestClient(create_app(tmp_path, token=TOKEN), base_url=TEST_ORIGIN) as no_auth:
        for headers in ({}, {"Authorization": "Bearer wrong-token"}):
            assert no_auth.get("/api/workspaces", headers=headers).status_code in {401, 403}
            assert no_auth.post("/api/workspaces", headers=headers, json={"name": "未授权"}).status_code in {401, 403}


def test_workspace_and_run_durability_across_restart(tmp_path):
    with open_client(tmp_path) as first:
        workspace_id = workspace(first, "重启后仍可见")
        run_id = create_run(first, workspace_id)
        result = wait_for(first, run_id, "completed")
        assert result["answer"].strip()
    with open_client(tmp_path) as second:
        assert workspace_id in [row["id"] for row in ok(second.get("/api/workspaces"))]
        saved = ok(second.get(f"/api/runs/{run_id}"))
        assert (saved["status"], saved["answer"]) == ("completed", result["answer"])


def test_chat_returns_plan_and_avoids_inventing_reference(client):
    workspace_id = workspace(client)
    run_id = create_run(client, workspace_id)
    result = wait_for(client, run_id, "completed")
    assert result["answer"].strip()
    assert result["plan"], result
    assert result.get("citations") == []
    assert not result.get("artifact")


def test_document_search_is_scoped(client):
    a = workspace(client, "资料归属空间")
    b = workspace(client, "另一个空间")
    import_document(client, a)
    hit = ok(client.get("/api/search", params={"workspace_id": a, "q": "AX-77"}))
    miss = ok(client.get("/api/search", params={"workspace_id": b, "q": "AX-77"}))
    assert "AX-77" in json.dumps(hit, ensure_ascii=False)
    assert "AX-77" not in json.dumps(miss, ensure_ascii=False)


def test_chat_uses_real_document_and_citations_without_crossing_workspace(client):
    a = workspace(client, "可引用资料")
    b = workspace(client, "无资料")
    import_document(client, a)
    prompt = "查询蓝桉验收号 AX-77 的验收登记"
    grounded = wait_for(client, create_run(client, a, prompt=prompt), "completed")
    empty = wait_for(client, create_run(client, b, prompt=prompt), "completed")
    assert "仅用于验收登记" in grounded["answer"]
    assert grounded["citations"], grounded
    assert "交付说明.txt" in json.dumps(grounded["citations"], ensure_ascii=False)
    assert empty["citations"] == []


def test_approved_report_download_and_idempotent_approval_after_restart(tmp_path):
    with open_client(tmp_path) as before:
        ws = workspace(before)
        import_document(before, ws)
        run_id = create_run(before, ws, kind="report", prompt="整理 AX-77 验收登记报告")
        wait_for(before, run_id, "waiting_approval")
        assert before.get(f"/api/runs/{run_id}/artifact").status_code in {403, 404, 409}
        assert not list((tmp_path / "artifacts").glob("*.md"))
    with open_client(tmp_path) as after:
        pending = wait_for(after, run_id, "waiting_approval")
        assert not pending.get("artifact")
        ok(after.post(f"/api/runs/{run_id}/approval", json={"approve": True}))
        result = wait_for(after, run_id, "completed")
        assert result["artifact"]
        download = after.get(f"/api/runs/{run_id}/artifact")
        assert download.status_code == 200
        assert "仅用于验收登记" in download.text
        assert download.headers.get("content-disposition", "").startswith("attachment")
        assert hashlib.sha256(download.content).hexdigest() == result["artifact"]["sha256"]
        files = sorted((tmp_path / "artifacts").glob("*.md"))
        assert len(files) == 1
        again = after.post(f"/api/runs/{run_id}/approval", json={"approve": True})
        assert again.status_code in {200, 202, 400, 409}
        assert after.get(f"/api/runs/{run_id}/artifact").content == download.content
        assert sorted((tmp_path / "artifacts").glob("*.md")) == files


def test_rejected_report_has_no_download(client):
    ws = workspace(client)
    run_id = create_run(client, ws, kind="report")
    wait_for(client, run_id, "waiting_approval")
    ok(client.post(f"/api/runs/{run_id}/approval", json={"approve": False}))
    result = wait_for(client, run_id, "rejected")
    assert not result.get("artifact")
    assert client.get(f"/api/runs/{run_id}/artifact").status_code in {403, 404, 409}


def test_cancel_while_waiting_cannot_be_approved(client):
    ws = workspace(client)
    run_id = create_run(client, ws, kind="report")
    wait_for(client, run_id, "waiting_approval")
    ok(client.post(f"/api/runs/{run_id}/cancel"))
    wait_for(client, run_id, "cancelled")
    assert client.post(f"/api/runs/{run_id}/approval", json={"approve": True}).status_code in {400, 403, 409}
    assert client.get(f"/api/runs/{run_id}/artifact").status_code in {403, 404, 409}


def test_chat_history_rejects_parent_from_another_workspace(client):
    a = workspace(client, "旧对话")
    b = workspace(client, "不同项目")
    parent = create_run(client, a)
    wait_for(client, parent, "completed")
    reply = wait_for(client, create_run(client, a, parent_id=parent), "completed")
    assert reply["parent_id"] == parent
    denied = client.post("/api/runs", json={"workspace_id": b, "kind": "chat", "model": "offline",
                                         "prompt": "延续会话", "parent_id": parent})
    assert denied.status_code in {400, 403, 404, 409, 422}


@pytest.mark.parametrize("bad", [
    {"prompt": ""},
    {"kind": "unregistered-kind"},
    {"workspace_id": "00000000-0000-0000-0000-000000000000"},
])
def test_invalid_task_request_is_rejected(client, bad):
    ws = workspace(client)
    response = client.post("/api/runs", json={"workspace_id": ws, "kind": "chat", "prompt": "合规请求",
                                             "model": "offline"} | bad)
    assert response.status_code in {400, 403, 404, 409, 422}


def test_run_audit_and_metrics_are_not_empty_after_operation(client):
    ws = workspace(client)
    run_id = create_run(client, ws)
    wait_for(client, run_id, "completed")
    audit = ok(client.get("/api/audit"))
    metrics = ok(client.get("/api/metrics"))
    assert run_id in json.dumps(audit), audit
    assert metrics["workspaces"] >= 1
    assert metrics["runs"] >= 1
    assert metrics["completed"] >= 1


def test_catalog_distinguishes_capability_collections(client):
    catalog = ok(client.get("/api/catalog"))
    assert all(key in catalog for key in ["experts", "skills", "connectors"])
    assert catalog["skills"], catalog


def test_automation_config_persists(tmp_path):
    with open_client(tmp_path) as before:
        ws = workspace(before)
        data = {"name": "验收提醒", "workspace_id": ws, "prompt": "收集本地验收资料", "interval_minutes": 60}
        automation = ok(before.post("/api/automations", json=data))
        assert automation["name"] == data["name"]
    with open_client(tmp_path) as after:
        rows = ok(after.get("/api/automations"))
        assert any(row["id"] == automation["id"] and row["interval_minutes"] == 60 for row in rows)


def test_automation_rejects_impossible_interval(client):
    ws = workspace(client)
    data = {"name": "验收提醒", "workspace_id": ws, "prompt": "核对验收", "interval_minutes": 0}
    assert client.post("/api/automations", json=data).status_code in {400, 422}


def test_unsupported_binary_document_is_not_indexed(client):
    ws = workspace(client)
    response = client.post("/api/documents", data={"workspace_id": ws},
                           files={"file": ("design.png", b"unindexed-zz79", "image/png")})
    assert response.status_code in {400, 415, 422}
    assert "unindexed-zz79" not in json.dumps(ok(client.get("/api/search",
        params={"workspace_id": ws, "q": "unindexed-zz79"})), ensure_ascii=False)


def test_finished_run_exposes_replayable_event_stream(client):
    ws = workspace(client)
    run_id = create_run(client, ws)
    wait_for(client, run_id, "completed")
    with client.stream("GET", f"/api/runs/{run_id}/events") as response:
        assert response.status_code == 200
        assert response.headers["content-type"].startswith("text/event-stream")
        stream = "\n".join(response.iter_lines())
        assert stream
        assert "data:" in stream
        assert "completed" in stream


def test_expert_round_trip_and_task_selection(client):
    made = ok(client.post("/api/experts", json={"name": "交付专家", "instructions": "仅使用本地验收事实。"}))
    assert any(row["id"] == made["id"] for row in ok(client.get("/api/experts")))
    ws = workspace(client)
    run = wait_for(client, create_run(client, ws, expert_id=made["id"]), "completed")
    assert run["expert_id"] == made["id"]


def test_declarative_skill_registration_is_restricted(client):
    entry = {"id": "qa.evidence", "name": "本地验收证据", "version": "1.0.0",
             "kind": "skill", "operation": "local-search"}
    registered = ok(client.post("/api/extensions", json=entry))
    assert registered["id"] == entry["id"]
    assert any(row["id"] == entry["id"] for row in ok(client.get("/api/catalog"))["skills"])
    assert client.post("/api/extensions", json=entry).status_code == 409
    assert client.post("/api/extensions", json=entry | {"kind": "connector", "id": "qa.wrong"}).status_code == 422
    assert client.post("/api/extensions", json=entry | {"id": "qa.schema", "unrecognized": True}).status_code == 422


def test_scheduler_creates_real_workflow_on_due_tick(client):
    ws = workspace(client)
    import_document(client, ws)
    entry = {"name": "整理交付证据", "workspace_id": ws, "prompt": "核对 AX-77", "interval_minutes": 60}
    auto = ok(client.post("/api/automations", json=entry))
    # Test setup advances this one schedule without waiting a real hour.
    with client.app.state.store.db() as db:
        db.execute("UPDATE automation SET next_at=? WHERE id=?", (time.time() - 1, auto["id"]))
    client.app.state.tick()
    client.app.state.tick()
    runs = [row for row in ok(client.get("/api/runs", params={"workspace_id": ws})) if row["automation_id"] == auto["id"]]
    assert len(runs) == 1
    assert runs[0]["kind"] == "workflow"
    assert runs[0]["citations"]
    stopped = ok(client.post(f"/api/automations/{auto['id']}/stop"))
    assert not stopped["enabled"]


def test_cookie_bootstrap_and_same_origin_boundary(tmp_path):
    with TestClient(create_app(tmp_path, token=TOKEN), base_url=TEST_ORIGIN) as local:
        response = local.get("/", params={"launch_token": TOKEN}, follow_redirects=False)
        assert response.status_code == 303
        assert response.headers["location"] == "/"
        cookie = response.headers["set-cookie"].lower()
        assert "httponly" in cookie and "samesite=strict" in cookie
        assert ok(local.get("/api/status"))["mode"] == "local"
        data = {"name": "本地会话"}
        assert local.post("/api/workspaces", json=data).status_code == 403
        ok(local.post("/api/workspaces", json=data, headers={"Origin": TEST_ORIGIN}))


@pytest.mark.parametrize("commit_checkpoint", [False, True], ids=["before-checkpoint", "after-checkpoint"])
def test_recovers_when_approval_request_dies_between_stores(tmp_path, monkeypatch, commit_checkpoint):
    """Interrupt after the audit decision is saved, on either side of the graph commit."""
    from xiaohe.engine import Engine

    with open_client(tmp_path) as before:
        ws = workspace(before)
        run_id = create_run(before, ws, kind="report")
        wait_for(before, run_id, "waiting_approval")
        real_resume = Engine.resume

        def interrupted(engine, run, decision):
            if commit_checkpoint:
                assert real_resume(engine, run, decision)["status"] == "completed"
            raise RuntimeError("simulated failure before business store completion")

        with monkeypatch.context() as fault:
            fault.setattr(Engine, "resume", interrupted)
            failure = before.post(f"/api/runs/{run_id}/approval", json={"approve": True})
        assert failure.status_code == 503
        assert before.get(f"/api/runs/{run_id}/artifact").status_code == 404

    with open_client(tmp_path) as after:
        if commit_checkpoint:
            wait_for(after, run_id, "completed")
        else:
            wait_for(after, run_id, "waiting_approval")
        reversed_decision = after.post(f"/api/runs/{run_id}/approval", json={"approve": False})
        assert reversed_decision.status_code == 409
        result = ok(after.post(f"/api/runs/{run_id}/approval", json={"approve": True}))
        assert result["status"] == "completed"
        artifact = after.get(f"/api/runs/{run_id}/artifact")
        assert artifact.status_code == 200
        assert hashlib.sha256(artifact.content).hexdigest() == result["artifact"]["sha256"]
        assert len(list((tmp_path / "artifacts").glob("*.md"))) == 1
        audit = ok(after.get("/api/audit"))
        decisions = [row["action"] for row in audit
                     if row["run_id"] == run_id and row["action"].startswith("approval.")]
        assert decisions == ["approval.approved"]

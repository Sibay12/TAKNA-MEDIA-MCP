from __future__ import annotations
import os, sqlite3, json, uuid, time, hmac
from pathlib import Path
from typing import Any
from fastapi import FastAPI, HTTPException, Header
from pydantic import BaseModel, Field

DATA_DIR = Path(os.getenv("DATA_DIR", "/data"))
DATA_DIR.mkdir(parents=True, exist_ok=True)
DB_PATH = DATA_DIR / "takna_media.db"
app = FastAPI(title="TAKNA MEDIA MCP Core API", version="0.2.0")
ADMIN_WORKER_TOKEN = os.getenv("ADMIN_WORKER_TOKEN", "")
WORKER_SHARED_TOKEN = os.getenv("WORKER_SHARED_TOKEN", "")
WORKER_STALE_SECONDS = int(os.getenv("WORKER_STALE_SECONDS", "90"))

def connect():
    con = sqlite3.connect(DB_PATH)
    con.row_factory = sqlite3.Row
    return con

@app.on_event("startup")
def init_db():
    with connect() as con:
        con.executescript("""
        CREATE TABLE IF NOT EXISTS projects(id TEXT PRIMARY KEY, owner_id TEXT NOT NULL, title TEXT NOT NULL, settings_json TEXT NOT NULL, created_at INTEGER NOT NULL);
        CREATE TABLE IF NOT EXISTS characters(id TEXT PRIMARY KEY, project_id TEXT NOT NULL, name TEXT NOT NULL, description TEXT NOT NULL, visual_profile_json TEXT NOT NULL, reference_assets_json TEXT NOT NULL, created_at INTEGER NOT NULL);
        CREATE TABLE IF NOT EXISTS scenes(id TEXT PRIMARY KEY, project_id TEXT NOT NULL, character_ids_json TEXT NOT NULL, prompt TEXT NOT NULL, generation_spec_json TEXT NOT NULL, created_at INTEGER NOT NULL);
        CREATE TABLE IF NOT EXISTS workers(worker_id TEXT PRIMARY KEY, display_name TEXT NOT NULL, base_url TEXT, capabilities_json TEXT NOT NULL, max_concurrent_jobs INTEGER NOT NULL, status TEXT NOT NULL, current_jobs INTEGER NOT NULL, last_heartbeat INTEGER NOT NULL, created_at INTEGER NOT NULL);
        """)

def authorize(provided: str | None, expected: str, label: str):
    if not expected or not provided or not hmac.compare_digest(provided, expected):
        raise HTTPException(401, f"Invalid or unconfigured {label}")

class ProjectIn(BaseModel):
    owner_id: str = Field(min_length=1, max_length=128)
    title: str = Field(min_length=1, max_length=200)
    settings: dict[str, Any] = Field(default_factory=dict)

class CharacterIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    description: str = Field(min_length=1, max_length=4000)
    visual_profile: dict[str, Any] = Field(default_factory=dict)
    reference_asset_ids: list[str] = Field(default_factory=list)

class SceneIn(BaseModel):
    prompt: str = Field(min_length=1, max_length=8000)
    character_ids: list[str] = Field(default_factory=list)
    generation_spec: dict[str, Any] = Field(default_factory=dict)

class WorkerIn(BaseModel):
    worker_id: str = Field(min_length=2, max_length=100, pattern=r"^[a-zA-Z0-9._-]+$")
    display_name: str = Field(min_length=1, max_length=120)
    base_url: str | None = None
    capabilities: list[str] = Field(default_factory=lambda: ["video-render"])
    max_concurrent_jobs: int = Field(default=1, ge=1, le=64)

class HeartbeatIn(BaseModel):
    status: str = Field(default="online", pattern=r"^(online|busy|draining|offline)$")
    current_jobs: int = Field(default=0, ge=0)
    capabilities: list[str] | None = None
    max_concurrent_jobs: int | None = Field(default=None, ge=1, le=64)

def character_json(row):
    return {"character_id": row["id"], "project_id": row["project_id"], "name": row["name"],
            "description": row["description"], "visual_profile": json.loads(row["visual_profile_json"]),
            "reference_asset_ids": json.loads(row["reference_assets_json"])}

@app.get("/health")
def health():
    return {"status": "ok", "service": "takna-media-core", "version": "0.2.0"}

@app.post("/v1/projects")
def create_project(body: ProjectIn):
    pid = "TAKNA-PROJ-" + uuid.uuid4().hex[:12].upper()
    with connect() as con:
        con.execute("INSERT INTO projects VALUES(?,?,?,?,?)", (pid, body.owner_id, body.title, json.dumps(body.settings), int(time.time())))
    return {"project_id": pid, "title": body.title, "status": "created"}

@app.get("/v1/projects/{project_id}")
def get_project(project_id: str):
    with connect() as con:
        p = con.execute("SELECT * FROM projects WHERE id=?", (project_id,)).fetchone()
        if not p: raise HTTPException(404, "Project not found")
        rows = con.execute("SELECT * FROM characters WHERE project_id=? ORDER BY created_at", (project_id,)).fetchall()
    return {"project_id": p["id"], "owner_id": p["owner_id"], "title": p["title"],
            "settings": json.loads(p["settings_json"]), "characters": [character_json(x) for x in rows]}

@app.post("/v1/projects/{project_id}/characters")
def create_character(project_id: str, body: CharacterIn):
    cid = "TAKNA-CHAR-" + uuid.uuid4().hex[:12].upper()
    with connect() as con:
        if not con.execute("SELECT 1 FROM projects WHERE id=?", (project_id,)).fetchone():
            raise HTTPException(404, "Project not found")
        con.execute("INSERT INTO characters VALUES(?,?,?,?,?,?,?)", (cid, project_id, body.name, body.description,
          json.dumps(body.visual_profile), json.dumps(body.reference_asset_ids), int(time.time())))
    return {"character_id": cid, "project_id": project_id, "status": "created"}

@app.get("/v1/projects/{project_id}/characters/{character_id}/context")
def character_context(project_id: str, character_id: str):
    with connect() as con:
        row = con.execute("SELECT * FROM characters WHERE id=? AND project_id=?", (character_id, project_id)).fetchone()
    if not row: raise HTTPException(404, "Character not found in this project")
    return {**character_json(row), "consistency_instructions": [
      "Use supplied reference images as canonical character identity.",
      "Preserve face, facial features, apparent age, hairstyle, body proportions and distinguishing marks.",
      "Do not redesign the character unless an explicit approved change is requested."
    ]}

@app.post("/v1/projects/{project_id}/scenes")
def create_scene(project_id: str, body: SceneIn):
    sid = "TAKNA-SCENE-" + uuid.uuid4().hex[:12].upper()
    with connect() as con:
        if not con.execute("SELECT 1 FROM projects WHERE id=?", (project_id,)).fetchone():
            raise HTTPException(404, "Project not found")
        if body.character_ids:
            marks = ",".join("?" for _ in body.character_ids)
            rows = con.execute(f"SELECT id FROM characters WHERE project_id=? AND id IN ({marks})", [project_id, *body.character_ids]).fetchall()
            if len(rows) != len(set(body.character_ids)):
                raise HTTPException(400, "One or more characters do not belong to this project")
        con.execute("INSERT INTO scenes VALUES(?,?,?,?,?,?)", (sid, project_id, json.dumps(body.character_ids), body.prompt, json.dumps(body.generation_spec), int(time.time())))
    return {"scene_id": sid, "project_id": project_id, "status": "queued_for_generation",
            "note": "A real model adapter and worker scheduler are still required."}

@app.get("/v1/projects/{project_id}/scenes/{scene_id}/generation-context")
def scene_context(project_id: str, scene_id: str):
    with connect() as con:
        s = con.execute("SELECT * FROM scenes WHERE id=? AND project_id=?", (scene_id, project_id)).fetchone()
        if not s: raise HTTPException(404, "Scene not found")
        chars = []
        for cid in json.loads(s["character_ids_json"]):
            c = con.execute("SELECT * FROM characters WHERE id=? AND project_id=?", (cid, project_id)).fetchone()
            if c: chars.append(character_json(c))
    return {"scene_id": scene_id, "project_id": project_id, "prompt": s["prompt"],
            "generation_spec": json.loads(s["generation_spec_json"]), "characters": chars,
            "instruction": "Pass profiles and reference asset IDs to a model supporting identity/reference conditioning."}

@app.post("/v1/admin/workers")
def register_worker(body: WorkerIn, x_admin_token: str | None = Header(default=None)):
    authorize(x_admin_token, ADMIN_WORKER_TOKEN, "admin worker token")
    now = int(time.time())
    with connect() as con:
        con.execute("""INSERT INTO workers VALUES(?,?,?,?,?,'online',0,?,?)
          ON CONFLICT(worker_id) DO UPDATE SET display_name=excluded.display_name,base_url=excluded.base_url,
          capabilities_json=excluded.capabilities_json,max_concurrent_jobs=excluded.max_concurrent_jobs,
          status='online',last_heartbeat=excluded.last_heartbeat""",
          (body.worker_id, body.display_name, body.base_url, json.dumps(body.capabilities), body.max_concurrent_jobs, now, now))
    return {"worker_id": body.worker_id, "status": "registered", "note": "Registry only; rendering runtime is not included."}

@app.get("/v1/admin/workers")
def list_workers(x_admin_token: str | None = Header(default=None)):
    authorize(x_admin_token, ADMIN_WORKER_TOKEN, "admin worker token")
    now = int(time.time())
    with connect() as con:
        rows = con.execute("SELECT * FROM workers ORDER BY created_at,worker_id").fetchall()
    items = []
    for r in rows:
        live = now - r["last_heartbeat"] <= WORKER_STALE_SECONDS and r["status"] != "offline"
        items.append({"worker_id": r["worker_id"], "display_name": r["display_name"], "base_url": r["base_url"],
          "capabilities": json.loads(r["capabilities_json"]), "max_concurrent_jobs": r["max_concurrent_jobs"],
          "current_jobs": r["current_jobs"], "status": r["status"] if live else "stale/offline",
          "last_heartbeat": r["last_heartbeat"]})
    return {"workers": items, "total": len(items), "stale_after_seconds": WORKER_STALE_SECONDS}

@app.delete("/v1/admin/workers/{worker_id}")
def remove_worker(worker_id: str, x_admin_token: str | None = Header(default=None)):
    authorize(x_admin_token, ADMIN_WORKER_TOKEN, "admin worker token")
    with connect() as con:
        cur = con.execute("DELETE FROM workers WHERE worker_id=?", (worker_id,))
        if cur.rowcount == 0: raise HTTPException(404, "Worker not found")
    return {"worker_id": worker_id, "status": "removed"}

@app.post("/v1/workers/{worker_id}/heartbeat")
def heartbeat(worker_id: str, body: HeartbeatIn, x_worker_token: str | None = Header(default=None)):
    authorize(x_worker_token, WORKER_SHARED_TOKEN, "worker token")
    now = int(time.time())
    with connect() as con:
        row = con.execute("SELECT worker_id FROM workers WHERE worker_id=?", (worker_id,)).fetchone()
        if not row: raise HTTPException(404, "Worker is not registered")
        fields, args = ["status=?", "current_jobs=?", "last_heartbeat=?"], [body.status, body.current_jobs, now]
        if body.capabilities is not None:
            fields.append("capabilities_json=?"); args.append(json.dumps(body.capabilities))
        if body.max_concurrent_jobs is not None:
            fields.append("max_concurrent_jobs=?"); args.append(body.max_concurrent_jobs)
        args.append(worker_id)
        con.execute(f"UPDATE workers SET {','.join(fields)} WHERE worker_id=?", args)
    return {"worker_id": worker_id, "status": "heartbeat_accepted", "timestamp": now}

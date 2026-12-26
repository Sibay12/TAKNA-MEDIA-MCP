# TAKNA MEDIA MCP — Scalable Core Foundation (v0.2.0)

Free-first development scaffold for project/character memory and a dynamically extensible rendering-worker fleet.

## Server layout
- **Server 1:** customer portal, Master Admin, authentication, billing/credits, API gateway, project/character memory, job controller and worker registry.
- **Servers 2, 3, 4 and future Server N:** independent rendering/video workers. The design is not limited to three workers.
- Each worker has a unique ID, advertised capabilities, concurrency limit and heartbeat. Future scheduling must use capability, health, queue depth and available compute.
- Current code registers and monitors workers; it does **not** yet dispatch or execute rendering jobs.

## Add another rendering server
1. Install Docker Engine and Compose on the new machine.
2. Copy `deploy/worker.compose.yml` and `deploy/worker.env.example`; rename the latter to `.env`.
3. Set a unique `WORKER_ID`, internal Server 1 URL, worker token, image and capabilities.
4. Start with `docker compose -f worker.compose.yml up -d`.
5. Register the worker using `POST /v1/admin/workers` and the admin token.

The worker image is a placeholder until a real rendering runtime and heartbeat client are implemented.

## API
- `GET /health`
- `POST /v1/projects`
- `GET /v1/projects/{project_id}`
- `POST /v1/projects/{project_id}/characters`
- `GET /v1/projects/{project_id}/characters/{character_id}/context`
- `POST /v1/projects/{project_id}/scenes`
- `GET /v1/projects/{project_id}/scenes/{scene_id}/generation-context`
- `POST /v1/admin/workers`
- `GET /v1/admin/workers`
- `DELETE /v1/admin/workers/{worker_id}`
- `POST /v1/workers/{worker_id}/heartbeat`

## Character consistency
A project stores persistent Character IDs, visual profiles and reference asset IDs. Every scene can reference the same Character IDs and retrieve the reusable character context. Actual visual consistency depends on the selected generation model supporting reference-image/identity conditioning; metadata alone cannot guarantee identical faces.

## Run locally
```bash
python -m venv .venv
# Windows: .venv\Scripts\activate
# Linux/macOS: source .venv/bin/activate
pip install -r requirements.txt
uvicorn app.main:app --reload
```
Open `http://127.0.0.1:8000/docs`.

## Important implementation status
This repository is a foundation, not a finished production platform. Remaining work includes:
- MCP transport and OAuth for supported Claude clients.
- Customer/admin authentication, RBAC and tenant isolation.
- PostgreSQL, migrations, secure reference-image/object storage and retention.
- Encrypted customer API-key vault and provider adapters.
- Actual image/video model adapters and worker runtime.
- Capability-aware job scheduler, leases, retries, checkpoints and cancellation.
- GPU/VRAM/CPU/RAM/disk metrics, admin controls, monitoring and backups.
- Payment gateway integration, invoices, credit ledger and production security hardening.

No paid API is invoked by this scaffold. Do not commit secrets or real environment files. Use TLS, private networking, least-privilege credentials and secure secret storage before deployment.

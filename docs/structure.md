# mrgr — Project Structure & Developer Guide

## Directory Layout

```
mrgr/
├── requirements.txt             # Host env setup: deploy tool + PyYAML/Jinja2/paramiko
├── _lib/                        # Shared Python libraries (built into mrgr_lib:latest)
│   ├── Dockerfile               # Builds the base image; copies libs to /_lib/
│   ├── common/                  # Pydantic v2 base types (IntDatetime, etc.)
│   │   ├── setup.py
│   │   └── common/__init__.py
│   ├── api_interface/           # Shared Pydantic schemas for RPC / API contracts
│   │   ├── setup.py             # pip install -e ../_lib/api_interface
│   │   └── api_interface/
│   │       └── schemas/
│   │           └── git.py       # Git RPC schemas (SignatureSchema, CommitSchema, …)
│   └── entity_stream/           # CDC streaming library (NATS JetStream key-value buckets)
│       ├── setup.py
│       ├── requirements.txt     # click, aiokafka, nats-py
│       ├── scripts/cdc_consumer # CLI: database change stream → bus (BUS_TYPE=nats)
│       └── entity_stream/
│           ├── entity_stream_consumer.py   # SSE: reads the per-account stream topic
│           ├── entity_stream_serializer.py # reads the CDC topic, fans out to per-account topics
│           ├── cdc_streamer.py             # CDCStreamer: DB engine → bus writer
│           ├── cdc_consumer.py             # CDCConsumer: reads a CDC topic from the bus
│           ├── schemas/stream_event.py     # StreamEventSchema base
│           └── engines/
│               ├── bus/nats.py             # NatsBusEngine (used by backend and notifications)
│               ├── bus/kafka.py            # KafkaBusEngine (alternative bus)
│               ├── db/mongo.py             # MongoDB change stream → events
│               └── db/postgres.py          # Postgres wal2json → events
│
├── backend/
│   ├── main.py                  # FastAPI app, root_path="/api"
│   ├── settings.py              # MONGO_*, NATS_*, ADVERTISED_MEDIAMTX_*, DEBUG
│   ├── deps.py                  # AsyncMongoClient, repo deps, service deps
│   ├── requirements.txt         # fastapi, uvicorn, sse-starlette, pymongo, nats-py, …
│   ├── Dockerfile               # python:3.12-slim; entity_stream comes via PYTHONPATH volume
│   ├── pyrightconfig.json       # extraPaths: ["../_lib/entity_stream"] for IDE
│   ├── app/                     # Domain layer — pure Python, no I/O
│   │   ├── base.py              # DomainEntity(BaseModel) with PrivateAttr
│   │   ├── exceptions.py        # DomainError, NotFound, Forbidden, ConflictUpdate
│   │   ├── entities/project.py  # Project(DomainEntity) with merge()
│   │   └── services/projects.py # ProjectsService dataclass: create/get/save
│   ├── infra/                   # Infrastructure layer — MongoDB access
│   │   ├── base.py              # QuerySet(dict) {"$and": []} with deepcopy filter()
│   │   ├── query/project.py     # ProjectQuerySet: by_uuid/for_account/active
│   │   └── repositories/projects.py  # find_one_and_update upsert pattern
│   ├── api/                     # API layer — HTTP I/O, Pydantic schemas
│   │   ├── deps.py              # X-Account-Id header → account_id
│   │   ├── schemas/project.py   # ProjectSchema with to_entity/from_entity + stream event
│   │   ├── schemas/stream.py    # StreamPushRequestSchema / StreamPushResponseSchema
│   │   ├── schemas/__init__.py  # ENTITY_SCHEMA_MAPPING = {Project: ProjectSchema}
│   │   └── endpoints/stream.py  # GET /stream/ (SSE) + POST /stream/ (CRUD)
│   └── scripts/
│       ├── api.sh               # uvicorn main:app --reload
│       ├── stream_serializer.py # EntityStreamSerializer with projects mapping
│       └── stream_serializer.sh # python scripts/stream_serializer.py
│
└── frontend/
    ├── index.tsx                # DOMContentLoaded → appStore.openStream() → ReactDOM.render
    ├── app_store/index.ts       # AppStore: ProjectStore + StreamEndpoint wiring
    ├── app_store/stream/        # SSE → MobX pipeline (entity, entity_repository,
    │                            #   stream_endpoint, sync_manager, stream_consumer/)
    ├── components/App.tsx       # observer() React component
    ├── utils/api.ts             # consumeSSE(), performApiRequest()
    ├── webpack.config.js        # entry ./index.tsx → static/main.js; @/ alias
    └── static/index.html        # loads /config.js then /main.js
```

---

## `_lib/api_interface` — Shared RPC Schemas

`api_interface` is a standalone pip-installable package that lives in `_lib/api_interface/`. Its purpose is to define the data contracts between microservices so that both sides of an RPC call (e.g. agent and backend) can import the same Pydantic models for serialisation and deserialisation.

### Naming convention

Every Pydantic model in `api_interface` must be suffixed with `Schema`:

```python
# correct
class CommitSchema(BaseModel): ...
class DiffFileSchema(BaseModel): ...

# wrong — ambiguous, clashes with domain entities
class Commit(BaseModel): ...
```

### Package layout

```
_lib/api_interface/
├── setup.py                          # name="api_interface", pydantic>=2.0
└── api_interface/
    ├── __init__.py
    └── schemas/
        ├── __init__.py
        └── git.py                    # SignatureSchema, CommitSchema, DiffSchema, …
```

Add a new domain's schemas as a new file under `api_interface/schemas/` (e.g. `projects.py`). Do **not** put schemas for different domains in the same file.

### Installing in a service

Add to the service's `requirements.txt`:

```
-e ../_lib/api_interface
```

Add to the service's `pyrightconfig.json` so the IDE resolves the import:

```json
{
  "extraPaths": ["../_lib/api_interface"]
}
```

### How it fits the RPC pattern

The **agent** imports schemas to construct typed objects and calls `.model_dump()` before sending JSON over the WebSocket:

```python
from api_interface.schemas.git import CommitSchema
return CommitSchema(id=str(c.id), ...).model_dump()
```

The **backend** imports the same schemas to deserialise the response into typed objects:

```python
from api_interface.schemas.git import CommitSchema
commit = CommitSchema.model_validate(response["commit"])
```

This keeps the wire format in one place and catches field-name drift at import time rather than at runtime.

---

### The `_lib` Base Image

**Critical pattern:** before building any service image the tool always builds `mrgr_lib:latest` first:

```
_lib/  →  docker build  →  mrgr_lib:latest
```

The `_lib/Dockerfile` copies the library source to `/_lib/` inside the image. Service Dockerfiles that need libraries do:

```dockerfile
FROM mrgr_lib:latest
RUN pip install /_lib/entity_stream[mongo] --break-system-packages
```

In **dev mode** services get `PYTHONPATH=/pkgs:.` and a volume mount instead:
```yaml
volumes:
  "/pkgs/entity_stream": "{{ project_dir }}/_lib/entity_stream/entity_stream"
```

This means the library source is live-editable without rebuilding images in dev.

---

## CDC Streaming Pipeline

```
MongoDB (replica set required)
  └─► MongoCDCEngine (change stream)
        └─► CDCStreamer (cdc_consumer CLI)
              └─► NATS topic: cdc_backend
                    └─► EntityStreamSerializer
                          └─► NATS topic: stream.{account_id}
                                └─► EntityStreamConsumer
                                      └─► SSE → frontend EntityRepository<T>
```

### Services Involved

| Service | Role |
|---|---|
| `mongo` | MongoDB with `--replSet rpl0` (change streams need replica set) |
| `nats` | NATS with JetStream; each topic is a key-value bucket (`.` in the name becomes `_`) |
| `cdc_consumer` | Runs `cdc_consumer` CLI — watches MongoDB → writes to `cdc_backend` |
| `stream_serializer` | Runs `scripts/stream_serializer.py` — reads `cdc_backend`, fans out to `stream.{account_id}` |
| `backend` | Runs `api.sh` — exposes SSE endpoint that reads `stream.{account_id}` |

### Adding a New Entity to the Stream

1. **app/entities/new_entity.py** — `NewEntity(DomainEntity)` with `merge()` checking `updated_at`
2. **api/schemas/new_entity.py** — `NewEntitySchema` with `to_entity/from_entity` + `NewEntityStreamEventSchema.from_debezium_event()`
3. **api/schemas/__init__.py** — add to `ENTITY_SCHEMA_MAPPING`
4. **api/schemas/stream.py** — add `new_entity: list[NewEntitySchema]` to push request/response
5. **api/endpoints/stream.py** — add `new_entity_service` dep + entry in `service_map`
6. **scripts/stream_serializer.py** — add `"new_entities": NewEntityStreamEventSchema` to `entity_mapping`

The `from_debezium_event` pattern (the MongoDB document lands as `event`, use `event["_id"]` for id):
```python
@classmethod
def from_debezium_event(cls, event, event_type):
    return cls(
        stream_ids=[event["account_id"]],
        event_type=StreamEventType.DELETE if event.get("is_deleted") else event_type,
        entity_type="new_entity",
        entity=NewEntitySchema(id=event["_id"], **{k: v for k, v in event.items() if k != "_id"})
    )
```

---

## Backend Layered Architecture

```
api/             HTTP boundary — Pydantic I/O, FastAPI deps, no business logic
  └── schemas/   Input/output types; to_entity() converts to domain; from_entity() converts back
  └── endpoints/ Route handlers; orchestrate service calls
  └── deps.py    Header parsing (X-Account-Id)
app/             Domain — pure Python, no I/O imports
  └── entities/  Pydantic models with merge() for conflict-safe updates
  └── services/  Dataclass services; take repo + account_id; raise DomainErrors
  └── exceptions.py  NotFound / Forbidden / ConflictUpdate
infra/           I/O — MongoDB only
  └── query/     QuerySet({"$and": []}) builders, deepcopy-safe filter()
  └── repositories/  find_one_and_update upsert (create-or-update in one call)
deps.py          DI wiring — AsyncMongoClient, repo deps, service deps (FastAPI Depends chain)
```

### Key Patterns

**Conflict-safe merge** — `updated_at` guards all writes:
```python
def merge(self, other: "Project"):
    if other.updated_at <= self.updated_at:
        raise ConflictUpdate("Conflict update")
    # apply fields...
```

**Upsert** — single MongoDB call for create-or-update:
```python
collection.find_one_and_update(
    QuerySet().by_uuid(entity.id),
    {"$set": entity.model_dump(exclude={"id"}), "$setOnInsert": {"_id": entity.id}},
    upsert=True
)
```

**`updated_at` as float timestamp** — `SyncManager` overwrites `entity.localValue.updated_at` with `(Date.now() + repo.timeDiff) / 1000` (a float Unix timestamp) before POSTing. Backend entity schemas must accept this. Pydantic v2 natively coerces floats to `datetime`, so declaring `updated_at: datetime` works without a custom type. The frontend `updated_at` field on the TypeScript interface can be `string | number` to accommodate both ISO strings (from stream) and floats (from SyncManager round-trips).

**Auth** — `X-Account-Id` header passed by the frontend. `account_id_required_dep` raises 401 if absent.

**Service constructor** — always a `@dataclass` with `repo` + `account_id`; injected via `Depends`.

---

## Frontend Stream Architecture

```
SSEStreamConsumer (auto-reconnecting EventSource with resume_token)
  └─► BaseStreamConsumer (routes events by event_type)
        ├── "time"             → stores server time diff
        ├── "initial"          → EntityRepository.addRemote()
        ├── "initial_finished" → marks store as initialized
        ├── "invalidate"       → clears all repositories
        └── entity events      → EntityRepository.addRemote()

EntityRepository<T>          MobX observable; keyed by primary key
  └─► Entity<T>               localValue / remoteValue / remoteFutureValue

SyncManager                  Batches changed entities; POSTs to /stream/ every 2s
StreamEndpoint               Connects repositories to consumer + sync manager
```

### Adding a New Entity to the Frontend

1. **app_store/new_entity.ts** — create a store class with `EntityRepository<T>` excluded from MobX (`{ repository: false, root: false }`); receive the root `AppStore` as `root: any` in constructor for cross-store access
2. **app_store/index.ts** — instantiate the store (passing `this` as root) and register its repository with `StreamEndpoint`:
   ```typescript
   this.newEntity = new NewEntityStore(this);
   this.streamEndpoint = new StreamEndpoint({
       ...,
       new_entity: this.newEntity.repository,   // key must exactly match entity_type from backend
   });
   ```
3. The `BaseStreamConsumer` routes server-sent events by `entity_type` to the matching repository automatically. `SyncManager` (wired inside `StreamEndpoint`) picks up any entity where `isChanged=true` and POSTs it to `/api/stream/` every 2s.

**Creating new records**: call `repository.addRemote(data)` then immediately `entity.update(entity.remoteValue!)`. The first call sets `remoteValue` and leaves `localValue=null` (not synced). The `update()` call copies `remoteValue` to `localValue` (`isChanged=true`), causing `SyncManager` to sync it on its next cycle.

**Stream key constraint**: the string key in the `StreamEndpoint` constructor dict (e.g., `"project"`) must exactly match the `entity_type` field emitted by `NewEntityStreamEventSchema` on the backend. Mismatch means events are silently dropped.

---

## Nginx / Proxy Routing

The proxy is configured via `SERVERS` env var (JSON):

```json
[{"name": "localhost", "services": [
  {"upstream": "backend", "path": "/api"},
  {"upstream": "frontend", "path": "/"}
]}]
```

`main.py` renders `nginx.conf.j2` from this JSON at startup. Service names resolve via Docker overlay network. The backend's `root_path="/api"` matches.

Dev: `http://localhost:8085` → proxy → services  
Prod: domain name → proxy → services

---

## Key Environment Variables

| Variable | Default | Used by |
|---|---|---|
| `MONGO_PATH` | `mongodb://mongo:27017/` | backend, stream_serializer |
| `MONGO_DB` | `mrgr` | backend |
| `MONGO_REPLICA_SET` | _(none)_ | backend (pymongo) |
| `NATS_URL` | `nats://nats:4222` | backend, stream_serializer, cdc_consumer |
| `NATS_CDC_TOPIC` | `cdc_backend` | stream_serializer reads |
| `NATS_STREAM_TOPIC` | `stream` | stream_serializer writes `stream.{account_id}`; backend reads |
| `BUS_TYPE` | `kafka` (set `nats`) | cdc_consumer (which bus to write to) |
| `MONGO_DATABASE` | _(none)_ | cdc_consumer (which DBs to watch) |
| `CDC_TOPIC` | _(none)_ | cdc_consumer (where to write CDC events, e.g. `cdc_backend`) |
| `PYTHONPATH` | `/pkgs:.` | backend, stream_serializer (finds entity_stream lib) |
| `DEBUG` | `false` | backend |

---

## Frontend Dependencies

All frontend npm dependencies are installed automatically inside the Docker container on build — **never run `npm install` locally or modify `node_modules` directly**. To add a package, add it to `frontend/package.json` under `dependencies` and rebuild the container. The `frontend/Dockerfile` runs `npm install` as part of the image build.

---

## Gotchas

- **MongoDB must run as a replica set** — change streams require it.
- **MongoDB runs without authentication** — the MongoDB image starts `mongod` without `--auth` and no `MONGO_INITDB_ROOT_USERNAME` is set. All connection strings (`MONGO_PATH`, `MONGO_URI`) omit credentials. If you need auth in future, set `MONGO_INITDB_ROOT_USERNAME`/`MONGO_INITDB_ROOT_PASSWORD` for MongoDB and include credentials in the backend and CDC consumer connection strings; you must also drop the existing data volume to trigger user creation on first boot.
- **entity_stream is not on PyPI** — in dev it's volume-mounted to `/pkgs/entity_stream` and PYTHONPATH makes it importable. In prod it must be installed from `mrgr_lib:latest` (which has it at `/_lib/entity_stream`). The backend Dockerfile currently relies on the dev volume; for a prod backend image, do `FROM mrgr_lib:latest` and install it.
- **stream_serializer shares the backend image** — it runs the backend image with a different `cmd`. Same image, different entrypoint.
- **Topic per account** — each account gets its own topic `stream.{account_id}` (NATS key-value bucket `stream_{account_id}`). The `EntityStreamConsumer` reads only its topic; `EntityStreamSerializer` fans CDC events out to all relevant accounts.
- **resume_token is a NATS stream sequence number** — passed as a query param to `GET /stream/`; on reconnect the consumer starts after that sequence, avoiding a full replay.
- **`initial_until` uses `IntDatetime` (Unix timestamp float), not ISO string** — `StreamEventSchema.initial_until` is typed as `Optional[IntDatetime]`. `IntDatetime` serializes to a float via `PlainSerializer(lambda v: v.timestamp())`. The consumer compares with `datetime.fromtimestamp(value)`. Do **not** use `datetime.min` as the sentinel — `datetime(1, 1, 1).timestamp()` raises `ValueError: year 0 is out of range`. Use `datetime(1970, 1, 1)` instead (timestamp `0.0`, always in the past).
- **`common` lib must be installed before `entity_stream`** — `entity_stream` now depends on `common` (for `IntDatetime`). The `cdc_consumer` Dockerfile installs both: `pip install /_lib/common` then `pip install /_lib/entity_stream[mongo]`. In dev the volume mount for `common` must be in PYTHONPATH alongside entity_stream.
- **QuerySet is immutable by design** — every `filter()` call returns a `deepcopy`, so you can chain filters without mutating the base query.

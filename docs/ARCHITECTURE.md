# Architecture: DocuMind Platform

## High-Level Overview

```
┌─────────────────────────────────────────────────────────────────────┐
│                          CLIENT LAYER                               │
│                                                                     │
│   ┌──────────┐   ┌──────────┐   ┌──────────┐   ┌──────────────┐   │
│   │  Web UI  │   │ REST API │   │ Chat API │   │ Open WebUI   │   │
│   │ (React)  │   │ (manage) │   │(OpenAI-  │   │ (compatible) │   │
│   │          │   │          │   │ compat)  │   │              │   │
│   └────┬─────┘   └────┬─────┘   └────┬─────┘   └──────┬───────┘   │
│        └───────────────┴──────────────┴────────────────┘           │
└────────────────────────────────┬────────────────────────────────────┘
                                 │
                                 ▼
┌─────────────────────────────────────────────────────────────────────┐
│                        API GATEWAY                                  │
│           (FastAPI · Auth · Rate Limiting · Tenant Routing)         │
└───────┬──────────────┬──────────────┬──────────────┬────────────────┘
        │              │              │              │
        ▼              ▼              ▼              ▼
┌──────────────┐ ┌───────────┐ ┌───────────┐ ┌──────────┐ ┌───────────────┐
│  Connector   │ │ Extraction│ │  Privacy  │ │  Agent   │ │   Document    │
│  Service     │ │  Workers  │ │  Service  │ │  Service │ │   Service     │
│              │ │           │ │           │ │          │ │               │
│ Sync, OAuth, │ │ OCR, PDF, │ │ PII Detect│ │ ReAct,  │ │ CRUD, Search, │
│ Change Detect│ │ Vision,   │ │ Anonymize,│ │ Tools,  │ │ Permissions   │
│              │ │ Sectioning│ │ De-token  │ │ Stream  │ │               │
└──────┬───────┘ └─────┬─────┘ └─────┬─────┘ └────┬────┘ └───────┬───────┘
       │               │             │               │
       ▼               ▼             ▼               ▼
┌─────────────────────────────────────────────────────────────────────┐
│                        DATA LAYER                                   │
│                                                                     │
│   ┌──────────────┐  ┌───────────┐  ┌───────────┐  ┌─────────────┐  │
│   │  PostgreSQL  │  │ pgvector  │  │  Redis    │  │ Object      │  │
│   │  (tenants,   │  │(embeddings│  │ (cache,   │  │ Storage     │  │
│   │   docs,      │  │ search)   │  │  queues,  │  │ (S3/MinIO   │  │
│   │   metadata,  │  │           │  │  sessions,│  │  extracted  │  │
│   │   PII audit) │  │           │  │  token    │  │  artifacts) │  │
│   │              │  │           │  │  maps)    │  │             │  │
│   └──────────────┘  └───────────┘  └───────────┘  └─────────────┘  │
└─────────────────────────────────────────────────────────────────────┘
```

## Service Architecture

### 1. API Gateway (FastAPI)

The single entry point for all client interactions. Extends the current `main.py`.

```
pipelines/
├── api/
│   ├── main.py              # FastAPI app, lifespan, middleware
│   ├── auth.py              # JWT + API key auth, tenant resolution
│   ├── routes/
│   │   ├── chat.py          # POST /v1/chat/completions (OpenAI-compat)
│   │   ├── models.py        # GET  /v1/models
│   │   ├── connectors.py    # CRUD /v1/connectors
│   │   ├── documents.py     # CRUD /v1/documents, search, re-index
│   │   ├── preview.py       # GET  /preview/{doc_id}/{page_num}
│   │   └── webhooks.py      # Connector sync status callbacks
│   └── middleware/
│       ├── tenant.py        # Extract tenant from JWT/API key
│       └── rate_limit.py    # Per-tenant rate limiting (Redis)
```

**Key decisions:**

- Tenant ID injected into every request context via middleware
- All downstream services receive tenant_id as a parameter
- OpenAI-compatible endpoints preserved for Open WebUI compatibility

### 2. Connector Service

Manages connections to external document sources with a pluggable interface.

```
pipelines/
├── connectors/
│   ├── base.py              # Abstract DocumentSource interface
│   ├── registry.py          # Connector type registry
│   ├── sync.py              # Sync orchestrator (incremental change detection)
│   ├── providers/
│   │   ├── google_drive.py  # Google Drive (OAuth2 + API)
│   │   ├── dropbox.py       # Dropbox (OAuth2 + API)
│   │   ├── s3.py            # S3 / MinIO (access key)
│   │   ├── sharepoint.py    # SharePoint / OneDrive (MS Graph API)
│   │   ├── paperless.py     # Paperless-ngx (existing client, adapted)
│   │   ├── filesystem.py    # Local / NFS mount
│   │   └── imap.py          # Email attachments
│   └── models.py            # ConnectorConfig, SyncState, SyncEvent
```

**DocumentSource interface:**

```python
class DocumentSource(ABC):
    """Base interface for all storage connectors."""

    @abstractmethod
    async def authenticate(self, credentials: dict) -> bool:
        """Validate and store credentials."""

    @abstractmethod
    async def list_folders(self) -> list[Folder]:
        """List available folders/paths for user to select scope."""

    @abstractmethod
    async def detect_changes(self, since: datetime) -> ChangeSet:
        """Return new, modified, and deleted document IDs since last sync."""

    @abstractmethod
    async def download(self, doc_id: str) -> tuple[bytes, DocumentMetadata]:
        """Download document content and metadata."""

    @abstractmethod
    async def get_metadata(self, doc_id: str) -> DocumentMetadata:
        """Get document metadata without downloading content."""
```

**Sync flow:**

```
┌─────────┐     ┌──────────┐     ┌────────────┐     ┌────────────┐
│ Cron /  │────▶│ Detect   │────▶│ Download   │────▶│ Queue for  │
│ Webhook │     │ Changes  │     │ New/Modified│     │ Extraction │
└─────────┘     └──────────┘     └────────────┘     └────────────┘
                                       │
                                       ▼
                                 ┌────────────┐
                                 │ Mark       │
                                 │ Deleted    │
                                 └────────────┘
```

### 3. Extraction Workers

Async workers that process documents from the queue. This is the existing extraction pipeline, adapted for multi-tenancy and job queue processing.

```
pipelines/
├── extraction/              # (existing, largely unchanged)
│   ├── models.py            # ExtractedPage, SectionInfo
│   ├── router.py            # classify_pdf, is_content_legible
│   ├── digital.py           # PyMuPDF extraction
│   ├── scanned.py           # pdf2image + PaddleOCR
│   ├── ocr.py               # PaddleOCR singleton
│   ├── vision.py            # Vision LLM for images
│   ├── embedding.py         # Embedding generation
│   ├── sectioner.py         # Document sectioning
│   ├── worker.py            # NEW: Queue consumer, picks jobs, runs pipeline
│   └── formats/             # NEW: Non-PDF extractors
│       ├── docx.py
│       ├── pptx.py
│       ├── xlsx.py
│       └── image.py
```

**Worker flow:**

```
Redis Queue ──▶ Worker picks job ──▶ Classify format
                                          │
                    ┌─────────────────────┬┴──────────────────┐
                    ▼                     ▼                    ▼
               PDF Pipeline         DOCX/PPTX/XLSX       Image OCR
            (existing router)       (new extractors)     (direct OCR)
                    │                     │                    │
                    └─────────────────────┴────────────────────┘
                                          │
                                          ▼
                                   Generate Embeddings
                                          │
                                          ▼
                                   PII Detection + Sensitivity Labels
                                   (offline, per-page, stored in DB)
                                          │
                                          ▼
                                   Store in DB (tenant-scoped)
                                          │
                                          ▼
                                   Notify via webhook
```

**Scaling strategy:**

- Workers are stateless — scale horizontally
- GPU workers handle OCR/vision; CPU workers handle digital PDFs and text formats
- Job priority: user-triggered re-index > scheduled sync > backfill

### 4. Privacy Service

The privacy layer that ensures PII/PHI never reaches cloud LLMs. Operates at two stages: extraction-time classification and query-time anonymization. See `docs/PRIVACY_RESEARCH.md` for competitive analysis.

```
pipelines/
├── privacy/
│   ├── detector.py          # PIIDetector ABC + registry
│   ├── anonymizer.py        # Reversible tokenization engine
│   ├── rails.py             # Input / retrieval / output rail orchestrator
│   ├── models.py            # PIIEntity, AnonymizedResult, TokenMap, SensitivityLabel
│   ├── config.py            # Per-tenant privacy policy (entity types, actions, thresholds)
│   ├── backends/
│   │   ├── presidio.py      # Free tier: spaCy NER + regex (~85-90% F1)
│   │   ├── presidio_tx.py   # Pro tier: Presidio + transformer NER (~90-95% F1)
│   │   ├── tonic.py         # Enterprise: Tonic.ai Textual API (>95% precision)
│   │   └── private_ai.py    # Enterprise: Private AI on-prem (>96% F1, 52 languages)
│   └── store.py             # Token map storage (Redis, session-scoped)
```

**PIIDetector interface (pluggable backends):**

```python
class PIIDetector(ABC):
    """Base interface for PII detection backends."""

    @abstractmethod
    async def detect(self, text: str, entity_types: list[str] | None = None) -> list[PIIEntity]:
        """Detect PII entities in text. Returns entities with type, span, and confidence."""

    @abstractmethod
    async def anonymize(
        self, text: str, entities: list[PIIEntity], mode: AnonymizeMode
    ) -> AnonymizedResult:
        """Replace detected entities. Modes: REDACT, TOKENIZE, SYNTHESIZE."""

    @abstractmethod
    async def deanonymize(self, text: str, token_map: TokenMap) -> str:
        """Reverse tokenization using session token map."""


class AnonymizeMode(Enum):
    REDACT = "redact"         # [PERSON] — non-reversible, complete removal
    TOKENIZE = "tokenize"     # [PERSON_1] — reversible, preserves co-reference
    SYNTHESIZE = "synthesize" # "Robert Chen" — reversible, realistic fakes
```

**Two-stage pipeline:**

```
STAGE 1: Extraction-time (offline, thorough)
══════════════════════════════════════════════
PDF → Extract pages → [PIIDetector.detect()] → Store sensitivity labels per page
                                                  │
                                                  ▼
                                         Page.sensitivity_labels = ["PII", "PHI"]
                                         Page.pii_entities = [{type: "SSN", span: ...}, ...]


STAGE 2: Query-time (real-time, per-request)
══════════════════════════════════════════════

                    ┌─────────────────────────────────────────────┐
                    │              Privacy Rails                   │
                    │                                             │
User Query ─────────┼──▶ [Input Rail]                            │
                    │      (optional: detect PII in query)        │
                    │                                             │
Retrieved Chunks ───┼──▶ [Retrieval Rail]                        │
                    │      1. Check chunk sensitivity labels      │
                    │         → BLOCK high-sensitivity chunks     │
                    │      2. Anonymize remaining chunks          │
                    │         → [PERSON_1], [SSN_1] tokens       │
                    │      3. Store token map in Redis            │
                    │                          │                  │
                    │                          ▼                  │
                    │               Anonymized chunks → LLM      │
                    │                          │                  │
                    │                          ▼                  │
LLM Response ───────┼──▶ [Output Rail]                           │
                    │      1. De-tokenize (reverse token map)     │
                    │      2. Safety scan (catch any PII leak)    │
                    │                          │                  │
                    │                          ▼                  │
                    │               Clean response → User         │
                    └─────────────────────────────────────────────┘
```

**Reversible tokenization engine:**

```python
class TokenMap:
    """Session-scoped mapping of tokens to original values."""
    session_id: str
    mappings: dict[str, str]  # {"PERSON_1": "John Smith", "SSN_1": "123-45-6789"}
    entity_counter: dict[str, int]  # {"PERSON": 2, "SSN": 1} — for numbering

    def get_or_create_token(self, entity_type: str, original_value: str) -> str:
        """Returns existing token if same value seen before (co-reference),
        or creates new numbered token."""
        for token, value in self.mappings.items():
            if value == original_value and token.startswith(entity_type):
                return token  # Co-reference: same entity → same token
        self.entity_counter[entity_type] += 1
        token = f"{entity_type}_{self.entity_counter[entity_type]}"
        self.mappings[token] = original_value
        return token
```

Key design: `TokenMap` stored in Redis with session TTL. Same entity across multiple retrieved chunks gets the same token (critical for multi-chunk RAG). The LLM sees `[PERSON_1]` consistently, preserving its ability to reason about entity relationships.

**Per-tenant privacy configuration:**

```python
@dataclass
class PrivacyPolicy:
    enabled: bool = False
    mode: AnonymizeMode = AnonymizeMode.TOKENIZE
    backend: str = "presidio"  # or "presidio_tx", "tonic", "private_ai"
    entity_actions: dict[str, str] = {
        "US_SSN": "block",      # Block entire chunk if SSN found
        "CREDIT_CARD": "block",
        "PERSON": "tokenize",   # Replace with [PERSON_1]
        "EMAIL": "tokenize",
        "PHONE": "tokenize",
        "ADDRESS": "tokenize",
        "ORGANIZATION": "allow", # Don't touch company names
    }
    confidence_threshold: float = 0.7
    audit_detections: bool = True
    output_safety_scan: bool = True  # Post-LLM PII leak detection
```

**Performance budget (must fit within existing query latency):**

| Stage | Backend | Latency | Notes |
|-------|---------|---------|-------|
| Extraction-time detection | Presidio (spaCy) | 10-50ms/page | Runs during extraction, no query cost |
| Query-time label check | DB lookup | <1ms | Pre-computed labels, fast filter |
| Query-time anonymization | Presidio (spaCy) | 10-50ms/chunk | ~3-5 chunks typical = 30-250ms |
| Query-time anonymization | Presidio (transformer) | 50-200ms/chunk | GPU recommended for Pro tier |
| De-tokenization | Token map lookup | <5ms | Simple string replacement |
| Output safety scan | Same as anonymization | 10-50ms | Single pass on response |
| **Total overhead** | | **50-300ms** | Acceptable (LLM inference = 1-5s) |

### 5. Agent Service

The ReAct agent, evolved from the current 2-node graph. Now tenant-aware with generalized tools.

```
pipelines/
├── agent/
│   ├── graph.py             # (existing) 2-node ReAct loop
│   ├── llm.py               # (extended) Multi-provider LLM factory
│   ├── state.py             # (existing) AgentState
│   ├── context.py           # (extended) Tenant context + preview URL
│   ├── nodes/
│   │   └── search_node.py   # (existing) Agent node
│   ├── tools/
│   │   ├── search_index.py  # Replaces search_database — tenant-scoped vector + text search
│   │   ├── fetch_source.py  # Replaces search_paperless — fetch from any connector
│   │   └── preview_page.py  # Replaces preview_document — tenant-scoped preview
│   └── prompts/
│       └── system.py        # (existing decomposition.py, renamed)
```

**Tool evolution from current to SaaS:**

| Current Tool | SaaS Tool | Change |
|-------------|-----------|--------|
| `search_database(query)` | `search_index(query, filters?)` | Adds tenant scoping, connector/date/type filters |
| `search_paperless(query, download_id?)` | `fetch_source(query, connector_id?, download_id?)` | Searches across all connected sources, not just paperless |
| `preview_document(doc_id, pages?)` | `preview_page(doc_id, pages?)` | Tenant-scoped, otherwise same |

**LLM provider abstraction:**

```python
# agent/llm.py — extended

class LLMProvider(ABC):
    @abstractmethod
    async def create_chat_model(self, **kwargs) -> BaseChatModel: ...

class OllamaProvider(LLMProvider):     # Existing — self-hosted
class OpenAIProvider(LLMProvider):     # New — OpenAI API
class AnthropicProvider(LLMProvider):  # New — Claude API
class AzureProvider(LLMProvider):      # New — Azure OpenAI

def get_llm(tenant: Tenant) -> BaseChatModel:
    """Factory that returns the right model based on tenant config."""
    provider = PROVIDERS[tenant.llm_provider]
    return provider.create_chat_model(
        model=tenant.llm_model,
        api_key=tenant.llm_api_key,
    )
```

### 5. Document Service

Manages document metadata, search, and permissions. Extends the current store layer.

```
pipelines/
├── store/
│   ├── db.py                # (existing) Engine, sessions, migrations
│   ├── models.py            # (extended) Add Tenant, Connector, SyncState tables
│   ├── document_store.py    # (extended) Tenant-scoped queries
│   └── migrations/
│       ├── 001_initial.sql
│       ├── 002_multi_tenant.sql    # NEW
│       └── 003_connectors.sql      # NEW
```

## Data Model

```
┌──────────────┐
│   Tenant     │
├──────────────┤
│ id           │      ┌──────────────────┐
│ name         │      │   Connector      │
│ plan         │      ├──────────────────┤
│ llm_provider │◄────┐│ id               │
│ llm_model    │     ││ tenant_id (FK)   │
│ api_key_enc  │     ││ type (enum)      │
│ created_at   │     ││ credentials_enc  │
└──────────────┘     ││ folder_scope     │
                     ││ sync_interval    │
                     ││ last_synced_at   │
                     │└──────────────────┘
                     │
                     │  ┌──────────────────┐
                     │  │   Document       │
                     │  ├──────────────────┤
                     └──│ tenant_id (FK)   │
                        │ connector_id(FK) │      ┌──────────────────┐
                        │ source_id        │      │   Section        │
                        │ title            │      ├──────────────────┤
                        │ file_type        │      │ document_id (FK) │
                        │ summary          │      │ title            │
                        │ page_count       │      │ summary          │
                        │ extracted_at     │      │ start_page       │
                        │ source_modified  │      │ end_page         │
                        └──────┬───────────┘      └──────────────────┘
                               │
                        ┌──────┴───────────┐
                        │   Page           │
                        ├──────────────────┤
                        │ document_id (FK) │
                        │ page_num         │
                        │ content          │
                        │ embedding (768)  │
                        │ image_descs      │
                        │ sensitivity_labels│  ← NEW: ["PII","PHI"]
                        │ pii_entities_json │  ← NEW: detected entities
                        └──────────────────┘

┌──────────────────┐
│ PrivacyPolicy    │  (per-tenant privacy configuration)
├──────────────────┤
│ tenant_id (FK)   │
│ enabled          │
│ mode (enum)      │  ← REDACT / TOKENIZE / SYNTHESIZE
│ backend          │  ← presidio / presidio_tx / tonic / private_ai
│ entity_actions   │  ← JSONB: {SSN: "block", PERSON: "tokenize", ...}
│ confidence_thresh│
│ audit_enabled    │
└──────────────────┘

┌──────────────────┐
│ PIIAuditLog      │  (compliance audit trail)
├──────────────────┤
│ id               │
│ tenant_id (FK)   │
│ document_id (FK) │
│ entity_type      │
│ action_taken     │  ← blocked / tokenized / allowed
│ query_id         │
│ timestamp        │
└──────────────────┘
```

**Tenant isolation strategy:**

- **MVP**: Row-level security via `tenant_id` on every table + enforced at query layer
- **Scale**: Option to migrate high-volume tenants to dedicated schemas

## Infrastructure

### Cloud Deployment (SaaS)

```
┌─────────────────────────────────────────────────────────┐
│                    Load Balancer (nginx/ALB)             │
└───────────────────────┬─────────────────────────────────┘
                        │
          ┌─────────────┼─────────────┐
          ▼             ▼             ▼
    ┌───────────┐ ┌───────────┐ ┌───────────┐
    │ API Pod 1 │ │ API Pod 2 │ │ API Pod N │    ← Kubernetes / ECS
    └───────────┘ └───────────┘ └───────────┘
          │
    ┌─────┴──────────────────────────────────┐
    │           Redis (ElastiCache)           │
    │    Job Queue · Cache · Rate Limits      │
    └─────┬──────────────────────────────────┘
          │
    ┌─────┴─────────┐  ┌────────────────────┐
    │ CPU Workers   │  │  GPU Workers       │
    │ (digital PDF, │  │  (OCR, vision,     │
    │  DOCX, text)  │  │   scanned PDF)     │
    │  Auto-scale   │  │  Spot instances    │
    └───────────────┘  └────────────────────┘
          │
    ┌─────┴──────────────────────────────────┐
    │         PostgreSQL (RDS)                │
    │    + pgvector extension                 │
    │    Tenants · Documents · Embeddings     │
    └────────────────────────────────────────┘
          │
    ┌─────┴──────────────────────────────────┐
    │         S3 / MinIO                      │
    │    Original files · Extracted artifacts │
    └────────────────────────────────────────┘
```

### Self-Hosted Deployment

```yaml
# docker-compose.yml (self-hosted)
services:
  api:
    image: documind/api:latest
    ports: ["9099:9099"]
    environment:
      - DATABASE_URL=postgres://...
      - REDIS_URL=redis://...
      - LLM_PROVIDER=ollama  # or openai, anthropic
      - LLM_BASE_URL=http://ollama:11434

  worker-cpu:
    image: documind/worker:latest
    command: ["worker", "--type=cpu"]

  worker-gpu:
    image: documind/worker:latest-gpu
    command: ["worker", "--type=gpu"]
    deploy:
      resources:
        reservations:
          devices:
            - capabilities: [gpu]

  postgres:
    image: pgvector/pgvector:pg16

  redis:
    image: redis:7-alpine
```

## Migration Path from Current Codebase

The goal is to evolve, not rewrite. Each phase builds on the previous.

### Phase 1: Abstract the Storage Layer (2-3 weeks)

```
Current:  paperless_tools.py → PaperlessClient → paperless-ngx
Target:   tools/*.py → DocumentSource interface → [any connector]
```

1. Extract `DocumentSource` ABC from the existing `PaperlessClient`
2. Wrap `PaperlessClient` as a `PaperlessProvider` implementing `DocumentSource`
3. Replace hardcoded paperless calls in tools with interface calls
4. Add `GoogleDriveProvider` and `S3Provider` as first new connectors
5. Connector configuration stored in DB, selected per-tenant

### Phase 2: Add Multi-Tenancy (2-3 weeks)

1. Add `Tenant` and `Connector` tables
2. Add `tenant_id` column to existing Document, Section, Page tables
3. Middleware to extract tenant from API key / JWT
4. Scope all DB queries by tenant_id
5. Per-tenant LLM configuration

### Phase 3: Job Queue for Extraction (1-2 weeks)

1. Add Redis + worker process
2. Move extraction from synchronous (in-request) to async (queue)
3. Sync orchestrator: cron-triggered change detection → queue jobs
4. Webhook/SSE notifications for extraction completion

### Phase 4: Privacy Layer (2-3 weeks)

1. Add `PIIDetector` ABC and Presidio backend implementation
2. Add reversible tokenization engine with Redis-backed `TokenMap`
3. Integrate PII detection into extraction pipeline (store sensitivity labels)
4. Add retrieval rail: filter/anonymize chunks before LLM context
5. Add output rail: de-tokenize response + safety scan
6. Per-tenant privacy configuration (entity types, actions, thresholds)
7. PII audit logging

### Phase 5: Web UI (3-4 weeks)

1. React frontend: connector setup wizard, document browser, chat
2. OAuth flows for Google Drive, Dropbox, SharePoint
3. Dashboard with sync status, document counts, usage metrics

### Phase 6: Productionize (2-3 weeks)

1. Kubernetes manifests / Helm chart
2. CI/CD pipeline
3. Monitoring (Prometheus + Grafana)
4. Billing integration (Stripe)
5. SOC 2 groundwork (audit logging, encryption)

## Technology Choices

| Component | Choice | Rationale |
|-----------|--------|-----------|
| API Framework | FastAPI | Already in use, async-native, OpenAPI docs |
| Agent | LangGraph | Already in use, proven ReAct loop |
| Task Queue | Redis + arq (or Celery) | Lightweight, async-native (arq), or battle-tested (Celery) |
| Database | PostgreSQL + pgvector | Already in use, proven at scale, vector search built-in |
| Object Storage | S3 / MinIO | Standard, works cloud and self-hosted |
| Frontend | React + Tailwind | Standard modern stack, fast iteration |
| Auth | JWT + API keys | Simple MVP, upgrade to Auth0/Clerk for SSO later |
| PII Detection | Presidio (free) → Tonic/Private AI (enterprise) | Pluggable; Presidio is OSS with good baseline accuracy |
| Token Map Store | Redis | Session-scoped, fast lookup, TTL-based cleanup |
| OCR | PaddleOCR | Already in use, best open-source accuracy |
| Deployment | Docker Compose → Kubernetes | Start simple, scale when needed |

## Key Design Principles

1. **Connector as a plugin**: Adding a new storage connector should be one file implementing `DocumentSource`, registered in the registry. No changes to agent, extraction, or API code.

2. **Tenant isolation by default**: Every query, every tool call, every background job is scoped to a tenant. No global state that could leak across tenants.

3. **Extraction is the moat**: Invest in extraction quality (scanned PDFs, mixed documents, diagrams) as the primary differentiator. This is the hardest part to replicate.

4. **Agent is model-agnostic**: The ReAct loop works with any LLM provider. Tenants choose their model. The system prompt and tools are the same regardless of provider.

5. **Self-hosted parity**: Every feature available in the cloud tier must work in the self-hosted Docker Compose deployment. The only difference is managed infrastructure.

6. **Privacy as a first-class feature**: PII detection and anonymization is built into the pipeline, not bolted on. The `PIIDetector` interface allows swapping backends (Presidio → Tonic → Private AI) without changing any agent, extraction, or API code. Two-stage design (extraction-time labels + query-time anonymization) keeps query latency low while providing thorough detection.

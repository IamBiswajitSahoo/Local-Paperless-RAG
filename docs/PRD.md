# PRD: DocuMind — Agentic Document RAG Platform

## 1. Problem Statement

Organizations and individuals store documents across dozens of systems — Google Drive, Dropbox, SharePoint, S3, NAS devices, and document management systems. Finding information across these silos requires manually searching each system, reading through documents, and synthesizing answers.

Existing solutions fall into two camps:

- **Simple chat tools** (ChatPDF, Humata): Upload individual files, no persistent index, no connectors, poor OCR
- **Enterprise platforms** (Glean, Vectara): $50K+/year, complex onboarding, overkill for small-to-mid teams

There is no mid-market product that combines **deep document extraction** (OCR, vision, scanned PDF handling) with **pluggable storage connectors** and **agentic reasoning** at an accessible price point.

## 2. Product Vision

**DocuMind** is an agentic document intelligence platform that connects to your document sources, deeply extracts and indexes content (including scanned/image-heavy PDFs), and provides AI-powered search and Q&A with citations.

**One-liner:** Connect your docs, ask anything, get grounded answers with citations.

## 3. Target Users

### Primary: Small-to-Mid Teams (5-50 people)

- **Knowledge workers** in legal, finance, compliance, consulting, healthcare who deal with large volumes of PDFs (contracts, reports, invoices, medical records)
- **IT/Ops teams** managing internal documentation across multiple systems
- **Research teams** needing to search across paper archives and digital repositories

### Secondary: Individual Power Users

- Consultants, lawyers, and researchers managing personal document libraries
- Paperless-ngx / self-hosted document management enthusiasts (existing user base)

### Persona: Sarah, Compliance Manager

Sarah's team manages 10,000+ regulatory documents across SharePoint, email attachments saved to Google Drive, and scanned paper records. When a regulator asks "show me your policy on X from 2023," her team spends hours searching. She needs one place to ask questions across all sources with traceable citations.

## 4. Core Value Propositions

1. **Extraction quality**: Best-in-class handling of scanned, mixed, and image-heavy PDFs — not just digital text. Classification (digital/scanned/mixed), PaddleOCR, vision LLM for diagrams, intelligent sectioning.
2. **Connect everything**: Plug in Google Drive, Dropbox, S3, SharePoint, paperless-ngx, local folders — documents sync automatically.
3. **Agentic, not just search**: The agent reasons about *which* sources to check, *what* to extract, and *how* to synthesize — not just keyword matching.
4. **Citations and previews**: Every answer traces back to source pages. Illegible OCR falls back to rendered page images.
5. **Built-in privacy layer**: PII/PHI detection and reversible tokenization — cloud LLMs never see real sensitive data, but users see original text in responses. Toggle-on, no middleware integration required.
6. **Privacy-first options**: Self-hosted tier with local LLMs for sensitive industries (legal, healthcare, government).

## 5. Competitive Positioning

```
                    Extraction Quality
                         ^
                         |
              DocuMind   |   Glean/Vectara
            (mid-market, |  (enterprise,
             deep OCR)   |   broad connectors)
                         |
  ───────────────────────┼───────────────────> Connector Breadth
                         |
           PrivateGPT/   |   ChatGPT + connectors
           AnythingLLM   |  (consumer, shallow
          (self-hosted,  |   extraction)
           no connectors)|
                         |
```

**Direct competitors and differentiation:**

| Competitor | Their strength | DocuMind's edge |
|-----------|---------------|----------------|
| RAGFlow | Good OSS extraction + RAG | Managed SaaS, connector ecosystem, agentic reasoning, built-in privacy layer |
| Onyx (Danswer) | 40+ connectors | Superior extraction pipeline (scanned PDFs, vision), PII redaction |
| Vectara | RAG API, hallucination scoring | End-to-end product (not just an API), better extraction, reversible PII tokens |
| ChatGPT | Ubiquity, general purpose | Specialized extraction, persistent index, self-hosted option, PII never reaches LLM |
| Glean | 100+ connectors, sensitive data detection | Mid-market pricing, self-hosted option, open-source privacy layer |
| Unstructured.io | Extraction API | Full product (not just parsing), agent + Q&A + privacy included |

## 6. Feature Requirements

### 6.1 MVP (Phase 1) — "Connect and Ask"

#### Storage Connectors

- **P0**: Google Drive, Dropbox, S3/MinIO, Local filesystem
- **P1**: SharePoint/OneDrive, paperless-ngx, Email (IMAP)
- **P2**: Confluence, Notion, Box

Each connector must support:

- OAuth2 or API key authentication
- Incremental sync (detect new/modified/deleted documents)
- Folder/path scoping (user selects which folders to index)
- File type filtering (PDF, DOCX, images, etc.)

#### Document Extraction Pipeline

Reuse and extend the existing PaperlessRAG extraction:

- PDF classification: digital / scanned / mixed
- Digital extraction: PyMuPDF text + images + vector diagram rasterization
- Scanned extraction: pdf2image + PaddleOCR (PPStructure)
- Vision: LLaVA/equivalent for image descriptions and diagram understanding
- Sectioning: TOC detection, LLM boundary detection, fixed-size fallback
- Embedding: configurable model (nomic-embed-text default)
- Legibility checking: LLM-based quality gate with preview fallback
- **New**: DOCX, PPTX, XLSX support (via python-docx, python-pptx, openpyxl)
- **New**: Image-only files (JPG, PNG, TIFF) via direct OCR

#### Privacy Layer (PII/PHI Protection)

A first-class, toggle-on privacy feature — the key differentiator no competitor offers as built-in. See `docs/PRIVACY_RESEARCH.md` for competitive analysis.

**Two-stage approach (inspired by Rubrik + Tonic.ai):**

1. **At extraction time** (offline): Run PII detection on extracted pages, store sensitivity labels per page/section. No query-time cost.
2. **At query time** (real-time): Before retrieved chunks reach the LLM:
   - Filter high-sensitivity chunks based on tenant policy (block mode)
   - Anonymize remaining chunks with reversible tokens (mask mode)
   - De-tokenize LLM response before showing to user

**Reversible tokenization (inspired by Tonic.ai Textual):**

```
Retrieved:  "John Smith's SSN is 123-45-6789"
To LLM:     "[PERSON_1]'s SSN is [SSN_1]"
From LLM:   "[PERSON_1] has an SSN on file"
To user:    "John Smith has an SSN on file"
```

- Session-scoped token map (Redis) stores `{PERSON_1: "John Smith", SSN_1: "123-45-6789"}`
- Entity co-reference maintained across chunks (same person = same token)
- LLM can still reason about relationships (PERSON_1 vs PERSON_2)
- <1% RAG quality impact (semantic structure preserved)

**Pluggable detection backends (inspired by NeMo Guardrails):**

- **Free tier**: Microsoft Presidio (OSS) — spaCy NER + regex, ~85-90% F1, 10-50ms/chunk
- **Pro tier**: Enhanced Presidio with transformer backend — higher accuracy, GPU recommended
- **Enterprise tier**: Tonic.ai Textual or Private AI integration — >95% precision, 52 languages

**Rail architecture:**

- **Input rail** (optional): Detect PII in user queries
- **Retrieval rail** (primary): Filter/anonymize retrieved chunks before LLM context
- **Output rail** (safety net): Scan LLM response for any PII that leaked through

**Configurable per tenant:**

- Toggle: off / detect-only / mask / block
- Entity types to detect (PII, PHI, PCI, custom patterns)
- Action per entity type (e.g., block SSNs, mask names, allow company names)
- Audit logging of all detections

#### Agent and Q&A

- ReAct agent loop with tool calling (existing architecture)
- Tools: `search_index`, `fetch_document`, `preview_page`
- Conversational follow-ups with conversation checkpointing
- Citation generation: every claim links to source document + page
- Streaming responses (SSE)

#### Multi-Tenancy

- Tenant isolation: separate Postgres schemas or row-level security
- API key authentication per tenant
- Usage tracking: documents indexed, queries made, storage used

#### API

- OpenAI-compatible `/v1/chat/completions` (existing)
- REST API for connector management (CRUD)
- REST API for document management (list, search, delete, re-index)
- Webhook notifications for sync status

#### Web UI

- Dashboard: connected sources, document count, recent queries
- Connector setup wizard (OAuth flows, folder selection)
- Chat interface with citations and page previews
- Document browser with search and filtering

### 6.2 Growth (Phase 2) — "Team Intelligence"

- **Team workspaces**: shared document pools with role-based access
- **Scheduled syncs**: cron-based re-indexing with change detection
- **Custom extraction rules**: per-document-type templates (invoices, contracts)
- **Answer caching**: frequently asked questions served from cache
- **Audit log**: who asked what, which documents were accessed, PII detections
- **Bring your own LLM**: OpenAI, Anthropic, Azure OpenAI, or self-hosted Ollama/vLLM
- **Advanced privacy**: Custom PII entity types (employee IDs, internal codes), per-team privacy policies, synthesis mode (realistic fake data instead of tokens)

### 6.3 Scale (Phase 3) — "Enterprise Ready"

- **SSO/SAML**: enterprise identity provider integration
- **Document-level permissions**: respect source system ACLs
- **On-prem deployment**: Helm chart / Docker Compose for self-hosted
- **GPU job scheduling**: extraction workers auto-scale based on queue depth
- **Analytics**: query patterns, knowledge gaps, most-referenced documents
- **Compliance**: SOC 2 Type II, HIPAA BAA, GDPR data residency
- **Premium PII backends**: Tonic.ai Textual / Private AI integration for >95% accuracy, 52 languages
- **Confidential computing option**: TEE deployment (Intel TDX / NVIDIA H100) for maximum security — data encrypted even during processing

## 7. Non-Functional Requirements

| Requirement | Target |
|------------|--------|
| Extraction latency (per page) | < 5s digital, < 15s scanned |
| Query response time (p95) | < 3s for indexed documents |
| Sync latency | < 5 min from source change to indexed |
| Availability | 99.9% for cloud tier |
| Document storage | Up to 100K documents per tenant (growth tier) |
| Concurrent queries | 50 per tenant |
| Data retention | Configurable per tenant, default 90 days for deleted source docs |

## 8. Pricing Model

### Free Tier

- 1 connector, 100 documents, 50 queries/day
- PII detection with Presidio (basic, ~85-90% accuracy)
- Community support

### Pro ($29/month)

- 5 connectors, 5,000 documents, unlimited queries
- PII detection with enhanced Presidio (transformer backend, ~90-95% accuracy)
- Custom PII entity types, per-team privacy policies
- Email support, 3 team members

### Business ($99/month)

- Unlimited connectors, 50,000 documents
- 20 team members, audit log, priority support
- Bring your own LLM
- Full privacy suite: reversible tokens, synthesis mode, output safety rail
- PII audit dashboard

### Enterprise (Custom)

- Unlimited everything, SSO/SAML, on-prem option
- SLA, dedicated support, custom connectors
- SOC 2, HIPAA compliance
- Premium PII backends (Tonic.ai Textual / Private AI) — >95% accuracy, 52 languages
- Confidential computing deployment option (TEE)

### Usage-Based Add-ons

- Additional documents: $0.002/doc/month (storage + embedding)
- GPU extraction: $0.01/page (scanned/OCR)
- API overages: $0.001/query beyond plan limit

## 9. Success Metrics

| Metric | 3-month target | 6-month target |
|--------|---------------|---------------|
| Registered tenants | 500 | 2,000 |
| Paying customers | 50 | 200 |
| Documents indexed | 500K | 5M |
| Daily active users | 100 | 500 |
| Query accuracy (human eval) | 80% | 90% |
| Extraction success rate | 95% | 98% |
| MRR | $5K | $25K |

## 10. Risks and Mitigations

| Risk | Impact | Mitigation |
|------|--------|-----------|
| ChatGPT adds better document handling | High | Differentiate on extraction quality (scanned PDFs), self-hosted option, and specialized workflows |
| GPU costs for extraction at scale | Medium | Tiered extraction (skip OCR for digital PDFs), batch processing during off-peak, pass-through pricing |
| OAuth/connector maintenance burden | Medium | Start with 4 connectors, use existing libraries (google-api-python-client, dropbox SDK), abstract early |
| LLM quality variance across providers | Medium | Benchmark suite per model, recommend minimum model tier per plan |
| Data privacy concerns | High | Self-hosted tier, encryption at rest, tenant isolation, no training on user data, SOC 2 early |

## 11. Open Questions

1. **Build vs. integrate extraction?** Use Unstructured.io for parsing and focus on the agent/connector layer? Or keep the custom pipeline as the moat?
2. **Vector DB choice**: pgvector (current) vs. dedicated (Qdrant, Weaviate) at scale?
3. **LLM default**: Host a shared inference endpoint (vLLM) or require users to bring API keys?
4. **Mobile**: Is a mobile-responsive web UI sufficient or do we need native apps?
5. **Marketplace**: Should third-party connector development be supported via a plugin API?

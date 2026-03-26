# Privacy Layer Research: How Competitors Protect Documents Before LLM Inference

## Overview

This document captures technical implementation details from Tier 3 (active privacy) and Tier 4 (privacy middleware) products. The goal is to inform the DocuMind privacy layer design.

---

## Tier 3: Built-In Active Privacy

### Glean — Sensitive Data Detection

**Detection method:** Three-layered system (not a single model)

**Layer 1 — Infotype classifiers (pattern-based):**

- 100+ predefined "infotypes" as pattern matchers (SSNs, credit cards, JWT tokens, OAuth tokens, API keys)
- Regex + custom term matching for org-specific identifiers
- Configurable confidence threshold per infotype

**Layer 2 — Contextual AI models (beta, ~80% accuracy):**

- Combines traditional classifiers with an **enterprise knowledge graph**
- Examines: document context, activity signals, enterprise relationships
- Key capability: "Security best practices" doc with example credentials treated differently from "Production database backup" with same patterns — understands context like "example", "sample", "template"
- Trained on full enterprise context (document content, activities, permissions)

**Layer 3 — Natural language fine-tuning (beta):**

- Admins define sensitivity rules using natural language descriptions
- No regex writing or classifier training required

**Pipeline stages (three-stage, not two):**

```
Stage A (Pre-Indexing):
  Microsoft Purview labels → items excluded from index entirely
  Sensitive findings policies → continuous scanning, auto-hide flagged docs

Stage B (At Retrieval):
  ACL enforcement → content user can't access in source system excluded
  Auto-hidden content → excluded from search results and Assistant responses

Stage C (Before LLM Response — AWARE framework):
  Agent alignment models → check what agent plans to do before allowing
  AI security policies → block or flag violations before response delivery
  Content filters for secrets and PHI
```

**Entity types:** 100+ predefined infotypes: credentials/secrets, PCI, PHI, PII, financial + custom regex, term lists, and natural language definitions.

**Admin configuration (Glean Protect console):**

- Pre-built templates for common categories (secrets, PCI, PHI, sensitive IDs)
- Per-infotype confidence thresholds
- Actions: auto-hide, flag for review, block (agents), export to SIEM/SOAR
- Policies scoped to specific agent types (Assistant, Interactive, Automated)
- Monitoring dashboard with detection events + audit logs
- Integration with Tines SOAR for full remediation at source

**Key architectural insight:** Glean's approach is **access control + context limitation**, not text-level redaction. Authorized users get full-quality answers; unauthorized users get responses based only on permitted content.

**Known weakness (identified by Knostic):** Enforces "can-access" but not "need-to-know" — users with broad read permissions can receive contextually inappropriate information via semantic search. Fundamental tradeoff in permissions-based (vs. intent-based) privacy models.

**Patent:** US20240256582A1 — "Search with Generative AI" (filed July 2023). Covers ACL-based access restrictions during retrieval for GPT-generated responses. No patent specifically on sensitive data detection in RAG.

### Amazon Bedrock Guardrails — PII Masking

**Detection method:** Hybrid ML + regex (powered by Amazon Comprehend)

**Masking format:**

```
Input:  "John Smith's email is john@example.com and Jane Doe's is jane@example.com"
Masked: "{NAME_1}'s email is {EMAIL_1} and {NAME_2}'s is {EMAIL_2}"
```

- Numbered placeholders maintain entity co-reference
- **NOT reversible** — no mapping stored for de-masking
- Applied at both input and output stages (configurable)

**Two action modes:**

- `ANONYMIZE`: Replace with numbered placeholder
- `BLOCK`: Reject entire request if entity type detected

**30+ built-in entity types:** NAME, EMAIL, PHONE, US_SSN, CREDIT_CARD, DRIVER_ID, PASSPORT, IP_ADDRESS, MAC_ADDRESS, AWS_ACCESS_KEY, etc. Custom regex patterns supported.

**Bonus feature:** Contextual grounding checks — compares LLM output against retrieved context, scores claims for grounding, can block ungrounded (hallucinated) claims.

**Limitation:** AWS-only managed service, cannot be self-hosted. The standalone `ApplyGuardrail` API exists but requires Bedrock access.

### Rubrik Annapurna — Zero-Trust RAG Filtering

**Core approach:** Filter/mask sensitive data **before embedding** (not at retrieval time). "Zero-copy" — raw files never leave Rubrik Security Cloud.

**Architecture (pre-embedding pipeline):**

```
1. Content Parsing    → extract text from files in Rubrik backups
2. Sensitive Scanning → DSPM engine: regex + NER + ML, captures exact char offsets + type
3. Policy Action      → Drop chunk/doc OR Mask sensitive values (replace with redaction string)
4. Chunking           → only sanitized text gets chunked
5. Embedding          → embeddings generated (e.g., OpenAI text-embedding-3)
6. Vector Storage     → Pinecone (with RBAC metadata tags)

Original document content NEVER reaches the vector DB or LLM.
```

**Key insight:** Heavy lifting happens **pre-embedding** (offline), not at query time. Embeddings are generated from already-sanitized text. This means query-time overhead is zero for privacy — it's just standard vector retrieval.

**DSPM integration:**

- Reuses the **exact same policies** from Rubrik DSPM (no duplicate config)
- Policy changes in DSPM auto-propagate to RAG pipeline
- Re-indexing triggered when policies or source data change

**Detection methods (DSPM scanner):**

- Pattern matching for structured PII (SSN, credit card with Luhn validation, phone, email)
- NER classifiers for disambiguation (9-digit SSN vs. 9-digit routing number)
- ML-based classification for unstructured sensitive content
- Custom classifiers, keyword rules, metadata-based (file location, type, access patterns)

**Action modes:**

- **Drop** (available now): remove entire chunk or document from embedding pipeline
- **Mask** (GA August 2025): replace sensitive value with redaction string, then embed masked text
- Configurable per DSPM policy — different entity types can get different treatment

**Integration:** Rubrik (data security + embedding) → Pinecone (vector storage + RBAC retrieval) → Amazon Bedrock (LLM inference).

**Key distinction:** Annapurna filters **before embedding**, not after retrieval. The LLM and vector DB never see sensitive data at all — not even in masked form. More conservative but eliminates masking-failure risk entirely.

---

## Tier 4: Privacy Middleware

### Tonic.ai Textual — Reversible Token Anonymization

**Detection architecture:** Proprietary transformer encoder models (NOT spaCy, NOT LLM inference)

- **Model distillation approach:** LLM generates training annotations → lightweight encoder model trained on those annotations → encoder runs at production speed
- Architecture: encoder-only transformers (BERT/RoBERTa family) fine-tuned for token classification
- Hardware: requires 16GB GPU RAM minimum, 6GB GPU per ML worker
- Custom entity training: write annotation guidelines → upload 10-100 validation docs → LLM annotates bulk data → train encoder. Achieved **0.947 F1** on 1,119 LLM-annotated docs with zero human labels.

**Detection pipeline:**

1. **Pattern matching** — regex for structured PII (SSN, credit card + Luhn, phone)
2. **Transformer NER** — custom fine-tuned encoder models
3. **Context resolver** — disambiguates entities using surrounding text ("Washington" = person vs. city?)
4. **Confidence scoring** — configurable threshold for action

**46+ entity types:** Names (given/family), DOB, age, occupation, SSN, passport, driver's license, phone, email, address, credit card, bank account, healthcare ID, medical record number, monetary values, nationalities, organizations, IP address, passwords, URLs + custom types. 50+ languages (multilingual transformer backbone).

**Three anonymization modes:**

| Mode | Example | Use case |
|------|---------|----------|
| Redact | "John" → `[PERSON]` | Complete PII removal |
| Tokenize | "John" → `[PERSON_1]` | Reversible (for RAG) |
| Synthesize | "John Smith" → "Robert Chen" | Realistic fakes for testing/demos |

**Reversible tokens — how they work:**

```
Original: "John Smith's SSN is 123-45-6789 and he lives at 42 Oak Street"
                                    ↓
                         [Tonic Textual Detection]
                                    ↓
Token Map (stored in Tonic's PostgreSQL, deterministic):
  { "NAME_GIVEN_l2m5sb": "John Smith", "SSN_a7k2p1": "123-45-6789", "LOCATION_j40pk6": "42 Oak Street" }
                                    ↓
Redacted: "{NAME_GIVEN_l2m5sb}'s SSN is {SSN_a7k2p1} and he lives at {LOCATION_j40pk6}"
                                    ↓
                          [LLM processes this]
                                    ↓
LLM Response: "{NAME_GIVEN_l2m5sb} has a social security number on file"
                                    ↓
                         [unredact() call reverses from map]
                                    ↓
User sees: "John Smith has a social security number on file"
```

**Deterministic consistency:** Same original value ALWAYS maps to same token. "John Smith" appearing 5 times → `NAME_GIVEN_l2m5sb` all 5 times. Different person "Helen" → different token `NAME_GIVEN_9ha3m2`. Preserves co-reference.

**Why <1% RAG quality impact:**

- Semantic structure preserved (grammar, relationships, context words)
- Entity types encoded in tokens (`PERSON`, `SSN`) give LLM type information
- Numbered tokens maintain co-reference (PERSON_1 vs PERSON_2)
- Only values replaced, not surrounding context
- Quality drops only when entity-specific knowledge matters (rare in doc Q&A)

**LangChain integration (`langchain-textual`):**

```python
chain = (
    retriever
    | anonymizer.anonymize_documents()    # Post-retrieval: mask PII
    | prompt_template
    | llm
    | anonymizer.deanonymize_response()   # Post-LLM: restore originals
)
```

Position: **post-retrieval, pre-LLM**. Query itself is NOT anonymized (needs to be intact for retrieval).

**Synthesis mode details:**

- Generative models create contextually appropriate fakes
- Names replaced with similar cultural origin (configurable)
- Addresses replaced with valid-format addresses in same region
- Deterministic per session — same input always gets same replacement
- Cross-document consistency — "John Smith" in 10 docs all get same synthetic
- **Important: synthesis is NOT reversible** — no mapping to recover originals. Only tokenize mode supports `unredact()`
- Can mix modes per entity type: synthesize names (readability) while tokenizing SSNs (maximum safety)

**Performance:**

- Batch: 1,000-5,000 tokens/sec
- Real-time: sub-100ms per chunk (500-2000 tokens)
- Pipeline overhead: 50-200ms total (anonymize + de-anonymize)
- Accuracy: >95% precision, >90% recall on common types
- Deployed as stateless microservice, horizontally scalable
- Token maps stored in Redis

**Fully proprietary.** Self-hosted Docker option for enterprise.

### Microsoft Presidio (Open Source)

**Architecture:**

```
Analyzer:   Input → NlpEngine (tokenize, NER) → RecognizerRegistry (all run in parallel)
                  → ContextAwareEnhancer (boost scores from context words)
                  → Deduplicate & merge (highest confidence wins on overlaps)

Anonymizer: Detected entities → Operator per entity type → Anonymized text
```

**Detection: recognizer registry pattern**

All recognizers run in parallel. Results merged with configurable score threshold (default 0.4).

1. **Pattern-based recognizers** — regex + validation (credit card with Luhn, SSN format, phone, IP, IBAN, crypto wallets)
2. **NER-based recognizers** (pluggable backends):
   - Default: **spaCy `en_core_web_lg`** (CNN-based, ~560MB, fast on CPU)
   - `en_core_web_trf`: spaCy transformer pipeline (RoBERTa), more accurate, much slower on CPU
   - HuggingFace transformers via `TransformersNlpEngine` (e.g., `dslim/bert-base-NER`)
   - Stanza (Stanford NLP) via `StanzaNlpEngine`
   - Azure AI Language (cloud)
   - **Can mix models:** one as primary NlpEngine + others as additional recognizers
3. **Rule-based recognizers** — context words boost confidence ("Mr." → PERSON, "SSN:" → US_SSN), deny lists
4. **Custom recognizers** — Python API, YAML config, remote HTTP service, or full `EntityRecognizer` subclass

**Anonymizer operators:**

| Operator | Example | Reversible? |
|----------|---------|-------------|
| `replace` | "John" → `<PERSON>` | No |
| `redact` | "John" → "" | No |
| `hash` | "John" → "527bd5b5d..." | No (random salt since v2.2.361) |
| `mask` | "123-45-6789" → "***-**-6789" | No |
| `encrypt` | "John" → "eyJhbGci..." | **Yes (AES/Rijndael with key)** |
| `custom` | Any subclass of Operator | Depends |

**LlamaIndex integration:** `NERPIINodePostprocessor` — post-retrieval, pre-LLM. Stores mapping in node metadata but does **NOT** auto-de-anonymize responses (you build that yourself).

**Performance:**

- spaCy `en_core_web_lg`: fast enough for real-time RAG on typical chunks (512-2048 tokens)
- spaCy `en_core_web_trf`: dramatically slower on CPU, not suitable for real-time without GPU
- NLP engine loading is primary latency source; regex recognizers are near-instantaneous
- No official per-chunk benchmarks published; community reports vary by configuration

**Limitations:**

- No built-in synthesis/fake data generation
- No numbered co-reference tokens (`[PERSON_1]`) — encrypt operator gives reversibility but not co-reference
- No multi-document entity linking
- False positives on ambiguous patterns (9-digit numbers, common first names like "Will", "Grace")
- No official F1 scores published; provides `presidio-evaluator` tool for self-benchmarking
- Language coverage: default recognizers English-focused; other languages need appropriate spaCy/Stanza models
- **Microsoft explicitly states: "there is no guarantee that Presidio will find all sensitive information"**

**Custom entity types (5 methods):**

```python
# Method 1: Deny list
titles_recognizer = PatternRecognizer(supported_entity="TITLE", deny_list=["Mr.", "Mrs."])

# Method 2: Regex pattern with context
emp_pattern = Pattern(name="emp_id", regex=r"EMP-\d{6}", score=0.85)
emp_recognizer = PatternRecognizer(
    supported_entity="EMPLOYEE_ID",
    patterns=[emp_pattern],
    context=["employee", "staff", "worker"]  # context words boost score
)

# Method 3: Remote recognizer (call external NER service via HTTP)
# Method 4: YAML configuration (deploy without code)
# Method 5: Full EntityRecognizer subclass (access spaCy NLP features)
analyzer.registry.add_recognizer(emp_recognizer)
```

### NVIDIA NeMo Guardrails (Open Source)

**Architecture:** Programmable middleware wrapping LLM interactions.

```
User Input → [Input Rails] → LLM → [Output Rails] → Response
                               ↑
                       [Retrieval Rails] (for RAG)
```

**Three supported PII backends:**

1. **NVIDIA GLiNER-PII**: Lightweight generalist NER model, runs as REST server, configurable confidence thresholds
2. **Presidio**: Most common backend, used via `guardrails_pii` validator
3. **Private AI / Limina**: Commercial, configured via `server_endpoint` in YAML

**Community consensus: combining Presidio + GLiNER yields best results** — GLiNER for context-dependent entities, Presidio for structured patterns via regex.

**Retrieval rails (most relevant for RAG):**

Process chunks **after retrieval but before prompt construction** — can reject or alter chunks without modifying the vector store.

```python
@action(is_system_action=True)
async def check_retrieved_chunks(context: dict):
    chunks = context.get("relevant_chunks", [])
    filtered = []
    for chunk in chunks:
        if not contains_pii(chunk):
            filtered.append(chunk)
        else:
            filtered.append(mask_pii_in_chunk(chunk))
    return filtered
```

**Colang 1.0 rules:**

```colang
define flow mask pii on input
  $has_pii = execute detect_pii(text=$user_message)
  if $has_pii
    $user_message = execute mask_pii(text=$user_message)

define flow safe retrieval
  user asked a question
  execute retrieve_relevant_chunks
  execute mask_pii_in_chunks
  execute generate_response_from_chunks
```

**Configuration:**

```yaml
rails:
  input:
    flows:
      - mask pii on input
sensitive_data_detection:
  input:
    entities: [PERSON, EMAIL_ADDRESS]
    server_endpoint: "http://gliner-server:8000"
    confidence_threshold: 0.5
```

**Performance overhead:** ~0.5s per request from CoT prompting (determines which rails to apply, requires extra LLM call). First rail incurs most latency; additional rails add minimal cost. NeMo adds ~1 extra LLM inference per prompt. PII-specific rails using GLiNER (local model) add only NER inference time, not additional LLM calls.

### Private AI / Limina — On-Prem PII Detection

**Architecture:** Docker container running in your infrastructure. Data never leaves. Now rebranded as **Limina AI**.

**Detection:** Fine-tuned transformer encoder models (proprietary, likely DeBERTa-class). NOT spaCy or HuggingFace public models. Native multi-lingual support across 52 languages, handles mixed-language documents.

**Key RAG feature: `link_batch=True`**

```python
result = client.process_text(
    text=chunk,
    link_batch=True,  # Cross-chunk entity co-reference
    processed_text={"type": "MARKER"}  # [PERSON_1] style
)
```

If "John Smith" appears in chunks 1, 3, and 7, all become `[PERSON_1]`. Critical for RAG where entities span multiple retrieved chunks.

**Three output modes:** MARKER (tokens, reversible), SYNTHETIC (pseudonymized fakes, reversible), MASK (****)

**Accuracy (benchmarked on ~45K words of manually annotated English text, verified 3x):**

- **Limina/Private AI:** 0.2-7% miss rate
- **General-purpose solutions:** 13.8-46.5% miss rate
- Primary metric: recall (miss rate), since false negatives are more dangerous than false positives

**Performance:** 20-50ms per chunk (GPU), 100-300ms (CPU). Requires NVIDIA T4+ for production. Container is 2-4GB. Also integrates with NeMo Guardrails as a PII detection backend.

### Opaque Systems — Confidential Computing (TEEs)

**Fundamentally different approach:** Data stays **encrypted even during computation** using hardware TEEs. Founded from UC Berkeley RISELab research (MC2 project). Founder Raluca Ada Popa won ACM Grace Murray Hopper Award.

**Supported hardware:**

- **NVIDIA H100 (Hopper)** — primary target. On-die hardware root of trust, AES-GCM-256 encryption for CPU-GPU DMA transfers. GPU memory protected from host.
- **Intel TDX** (4th gen Xeon "Sapphire Rapids"+) — VM-level isolation, large memory
- **AMD SEV-SNP** (EPYC 3rd gen "Milan"+) — VM-level memory encryption
- **NVIDIA Blackwell / Vera Rubin** — next-gen confidential GPU support
- Production path: **AMD SEV-SNP or Intel TDX (CPU) + NVIDIA H100 (GPU TEE)**
- Available on Azure Confidential VMs, AWS Nitro Enclaves, GCP Confidential VMs

**RAG flow inside TEE:**

```
1. Query arrives (encrypted) → enters TEE → decrypted in enclave
2. Embedding generated (in TEE)
3. Vector search (decrypted in TEE)
4. Retrieved chunks (decrypted in TEE)
5. LLM inference (in TEE, using GPU TEE — H100 DMA encryption)
6. Response encrypted → sent to user
7. User decrypts with their key

At NO point is data visible in plaintext outside the TEE.
Remote attestation: cryptographic proof that correct, unmodified code runs in genuine TEE.
Data owner verifies attestation before releasing decryption keys.
```

**Built on LangGraph:** Entire agent graph runs inside the enclave. Any LangGraph agent topology supported. NeMo Guardrails with Colang policies enforced at runtime inside TEE. **Cryptographic audit trail** — every agent action logged with tamper-proof verifiable proofs.

**Performance overhead (published benchmarks):**

- **H100 confidential mode: <7% overhead** for full RAG pipeline
- Most queries: <5% overhead
- Llama-3.1-70B: **nearly zero** overhead (computation/IO ratio improves with model size)
- Bottleneck: CPU-GPU I/O over PCIe (encryption of bounce buffer), not computation
- TTFT slightly elevated; ITL (inter-token latency) negligible — streaming works fine
- **Intel TDX (CPU-only): 1-2% overhead** on memory-bound workloads
- SGX-only: 5-30%, not practical for large models
- Cost premium: ~20-40% higher than standard cloud VMs
- Case study: ServiceNow reduced commission inquiry response from 4 days to **8 seconds** using Opaque

---

## Comparison Matrix

| Feature | Glean | Bedrock | Rubrik | Tonic.ai | Presidio | NeMo | Private AI | Opaque |
|---------|-------|---------|--------|----------|----------|------|-----------|--------|
| Detection method | ML + regex + custom | ML + regex | ML + regex + metadata | Transformer + regex + context | spaCy/transformers + regex | Framework (bring backend) | Custom transformers | N/A (encrypted) |
| Pipeline stage | Ingestion + retrieval | Input + output | Ingestion + retrieval | Post-retrieval | Post-retrieval | Any (configurable) | Post-retrieval | All stages encrypted |
| Reversible tokens | No | No | No | Yes (core feature) | Yes (encrypt operator) | No | Yes (MARKER mode) | N/A |
| Entity co-reference | Unknown | Yes (numbered) | N/A (blocks chunks) | Yes (numbered) | No | No | Yes (link_batch) | N/A |
| Self-hostable | No | No | With Rubrik | Enterprise Docker | Yes (OSS) | Yes (OSS) | Yes (on-prem) | With TEE hardware |
| Latency per chunk | Fast (pre-classified) | Managed | Fast (policy lookup) | 50-200ms | 10-50ms (spaCy) | 30-100ms | 20-50ms (GPU) | 10-20% overhead |
| Accuracy | Unknown | ~90-95% F1 | Unknown | >95% precision | ~85-90% F1 | Depends on backend | >96% F1 | N/A |
| Cost | Enterprise SaaS | Per-assessment | Enterprise license | Paid + free tier | Free (OSS) | Free (OSS) | Paid | Cloud premium |
| Custom entity types | Yes | Yes (regex) | Yes | Yes | Yes (Python/YAML) | Yes (Colang) | Yes | N/A |

---

## Key Patterns for DocuMind's Privacy Layer

### Pattern 1: Two-Stage Detection (Rubrik + Glean)

Classify sensitivity **at extraction time** (offline, thorough) and use labels for **fast query-time filtering**:

```
Extraction: PDF → Extract → [PII Detection] → Store pages + sensitivity labels
Query:      Retrieve → [Check labels against policy] → Filter → LLM
```

Benefits: Query-time filtering is a fast lookup, not real-time NER. Extraction already takes seconds per page, so adding PII detection adds minimal relative overhead.

### Pattern 2: Reversible Tokenization (Tonic + Private AI)

For chunks that DO reach the LLM, replace PII with numbered tokens and reverse after:

```
Retrieved chunks → [PERSON_1], [SSN_1] → LLM → Response with tokens → De-tokenize → User
```

Benefits: LLM never sees real PII but can still reason about entity relationships. <1% quality impact.

### Pattern 3: Pluggable Detection Backend (NeMo pattern)

Abstract the PII detection behind an interface so backends can be swapped:

```python
class PIIDetector(ABC):
    async def detect(self, text: str) -> list[PIIEntity]: ...
    async def anonymize(self, text: str, entities: list, mode: str) -> AnonymizedResult: ...
    async def deanonymize(self, text: str, token_map: dict) -> str: ...

class PresidioPIIDetector(PIIDetector): ...    # Free tier (OSS)
class TonicPIIDetector(PIIDetector): ...       # Premium (higher accuracy)
class PrivateAIPIIDetector(PIIDetector): ...   # Enterprise (on-prem, 52 languages)
```

### Pattern 4: Rail Architecture (NeMo)

Structure privacy as input/retrieval/output rails:

- **Input rail**: Detect PII in user queries (optional — usually left intact for retrieval quality)
- **Retrieval rail**: Filter or anonymize retrieved chunks before LLM context
- **Output rail**: Scan LLM response for any PII that leaked through (safety net)

### Recommended DocuMind Implementation

Combine all four patterns:

1. **At extraction time**: Run PII detection, store sensitivity labels per page/section (Pattern 1)
2. **At query time**: Filter high-sensitivity chunks based on tenant policy (Pattern 1)
3. **Pre-LLM**: Anonymize remaining chunks with reversible tokens (Pattern 2)
4. **Post-LLM**: De-tokenize response + output safety scan (Pattern 4)
5. **Pluggable backend**: Presidio for free tier, Tonic/Private AI for paid tiers (Pattern 3)

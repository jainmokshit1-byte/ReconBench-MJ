# ReconBench Complete Database Schema Documentation

> **Generated:** 2026-11-04 · **Database Target:** PostgreSQL 16+ with `pg_trgm` · **Alembic Revision Head:** `0037` (Forward-Only)
> **Schema Scope:** Complete specification of all 54 application tables, 880 columns, 180 foreign keys, 96 indexes, 153 constraints, 40 PostgreSQL ENUMs, 5 custom DOMAINs, and 4 database VIEWs.

---

## Table of Contents
1. [Source of Truth & Architectural Design](#1-source-of-truth--architectural-design)
2. [Database Schema Inventory at a Glance](#2-database-schema-inventory-at-a-glance)
3. [Custom PostgreSQL Types: Enums and Domains](#3-custom-postgresql-types-enums-and-domains)
4. [Detailed Table Catalog (All 54 Tables)](#4-detailed-table-catalog-all-54-tables)
   - [1. Tenancy, Identity & Access Control](#1-tenancy-identity--access-control)
   - [2. Vendor Management](#2-vendor-management)
   - [3. Ingestion & File Pipeline](#3-ingestion--file-pipeline)
   - [4. Document Header, Lines & Extraction Evidence](#4-document-header-lines--extraction-evidence)
   - [5. Document Linking & PO Line Ledgers](#5-document-linking--po-line-ledgers)
   - [6. Engine Configuration & Reason Codes](#6-engine-configuration--reason-codes)
   - [7. Reconciliation Runs, Manifests & Cases](#7-reconciliation-runs-manifests--cases)
   - [8. Review Overlays & Tamper-Evident Audit](#8-review-overlays--tamper-evident-audit)
   - [9. Exports & Reporting](#9-exports--reporting)
   - [10. Operations, Queuing & Worker Coordination](#10-operations-queuing--worker-coordination)
   - [11. AI Assistance, Consensus & Provider Operations](#11-ai-assistance-consensus--provider-operations)
5. [Database Views](#5-database-views)
6. [Relational Architecture & Entity Relationships](#6-relational-architecture--entity-relationships)
7. [Comprehensive Mermaid ER Diagram](#7-comprehensive-mermaid-er-diagram)
8. [Migration Status & Schema Drift Verification](#8-migration-status--schema-drift-verification)
9. [Architectural Invariants, Security & Anomaly Notes](#9-architectural-invariants-security--anomaly-notes)

---

## 1. Source of Truth & Architectural Design

### 1.1 Sources Evaluated
In this codebase, database schemas are coordinated across three distinct levels:
1. **Authoritative Executable DDL:** `backend/migrations/versions/0001_setup.py` through `0037_serial_diff_reason.py`. These forward-only Alembic revisions execute raw SQL blocks establishing the actual PostgreSQL schema.
2. **Static Application Metadata:** `backend/reconbench_app/db/metadata.py`. This module declares SQLAlchemy 2.0 Core `sa.Table` objects (`sa.MetaData()`). The application does **not** use an ORM DeclarativeBase (`Base = declarative_base()`); it uses pure SQLAlchemy Core queries (`sa.select`, `sa.insert`, `sa.update`, `sa.delete`) executed via repository helpers in `backend/reconbench_app/db/repository.py`.
3. **Locked Catalog Contract:** `backend/reconbench_app/db/schema_contract.json`. A frozen catalog snapshot used by `scripts/check_schema_drift.py` to verify that migrated database instances match exact table, view, column, domain, enum, foreign key, index, role, and privilege specifications.

### 1.2 Model vs Migration Parity
- **Tables:** Exactly 54 tables exist in `metadata.tables` and are created in Alembic revisions 0001–0037 (0 missing, 0 extra).
- **Columns:** All 880 columns declared across `metadata.tables` are created in initial tables or `ALTER TABLE ADD COLUMN` statements across migrations 0001–0037.
- **Third-Party Queue Schema:** The background queue (`procrastinate`) maintains its own schema (`procrastinate_jobs`, `procrastinate_events`, etc.) separately via `make queue-schema` and is deliberately excluded from ReconBench application metadata.

---

## 2. Database Schema Inventory at a Glance

| # | Table Name | Functional Subsystem | Columns | Foreign Keys | Initial Migration | Storage Purpose |
|---|---|---|---|---|---|---|
| 1 | `workspace` | Tenancy, Identity & Access Control | 3 | 0 | `0002_identity_access.py` | Root multi-tenant partition holding organizational data, user memberships, and configurations. |
| 2 | `app_user` | Tenancy, Identity & Access Control | 13 | 1 | `0002_identity_access.py` | User accounts with Argon2id password hashes, assigned role permissions, and active statuses. |
| 3 | `session` | Tenancy, Identity & Access Control | 12 | 2 | `0002_identity_access.py` | Server-side web user sessions storing hashed session tokens, CSRF tokens, and TTL expirations. |
| 4 | `rate_limit_event` | Tenancy, Identity & Access Control | 8 | 2 | `0002_identity_access.py` | Security log tracking login attempts and AI test requests for IP and account lockout enforcement. |
| 5 | `vendor` | Vendor Management | 15 | 3 | `0003_vendors.py` | Canonical supplier entities with normalized names, PANs, anchor rules, and soft-merge pointers. |
| 6 | `vendor_gstin` | Vendor Management | 8 | 2 | `0003_vendors.py` | 15-character GSTIN tax registrations belonging to each canonical vendor. |
| 7 | `vendor_alias` | Vendor Management | 9 | 4 | `0003_vendors.py` | Historical, learned, or manual alternate naming variants mapped to canonical vendors. |
| 8 | `vendor_merge_suggestion` | Vendor Management | 14 | 6 | `0003_vendors.py` | Fuzzy-matched candidate duplicate vendor pairs pending manual or AI-assisted review. |
| 9 | `batch` | Ingestion & File Pipeline | 11 | 2 | `0004_ingestion.py` | Administrative grouping for document ingestions by accounting period or upload batch. |
| 10 | `source_file` | Ingestion & File Pipeline | 35 | 5 | `0004_ingestion.py` | Physical file uploads (PDF, XML, CSV, ZIP) tracked by SHA-256 hash, storage locator, and parse status. |
| 11 | `layout_profile` | Ingestion & File Pipeline | 10 | 3 | `0004_ingestion.py` | Parsing specifications, XML field extractors, CSV column mappings, and PDF layout templates. |
| 12 | `document` | Document Header, Lines & Extraction Evidence | 25 | 5 | `0005_documents.py` | Logical business document header (PO, GRN, invoice) referencing the current active version. |
| 13 | `document_version` | Document Header, Lines & Extraction Evidence | 53 | 5 | `0005_documents.py` | Immutable content snapshot of document header fields, tax subtotals, dates, and reading states. |
| 14 | `doc_line` | Document Header, Lines & Extraction Evidence | 28 | 2 | `0005_documents.py` | Immutable line items belonging to a document version with quantities, unit rates, and tax amounts. |
| 15 | `document_text` | Document Header, Lines & Extraction Evidence | 8 | 2 | `0005_documents.py` | Extracted text content per document page for candidate extraction, search, and AI grounding. |
| 16 | `field_evidence` | Document Header, Lines & Extraction Evidence | 17 | 4 | `0005_documents.py` | Audit trail of bounding boxes, page offsets, confidence scores, and source origins for extracted fields. |
| 17 | `document_warning` | Document Header, Lines & Extraction Evidence | 12 | 5 | `0005_documents.py` | Non-fatal warnings and diagnostic flags emitted during document parsing and validation. |
| 18 | `document_identity` | Document Header, Lines & Extraction Evidence | 7 | 2 | `0023_document_identity.py` | Cryptographic content fingerprints and visual hashes for duplicate detection and re-scan grouping. |
| 19 | `document_page_image` | Document Header, Lines & Extraction Evidence | 13 | 2 | `0020_vision_pages.py` | Rendered raster page images of documents used for vision LLM readers and UI preview displays. |
| 20 | `duplicate_hold` | Document Header, Lines & Extraction Evidence | 13 | 4 | `0031_duplicate_hold.py` | Quarantine ledger holding suspected duplicate invoice uploads pending operator disposition. |
| 21 | `link` | Document Linking & PO Line Ledgers | 22 | 7 | `0006_linking_ledger.py` | Immutable two-way document relationships (Invoice->PO, GRN->PO, Invoice->GRN) with confidence scores. |
| 22 | `link_current` | Document Linking & PO Line Ledgers | 8 | 4 | `0006_linking_ledger.py` | Mutable pointer and state cache tracking the active resolved link for each document. |
| 23 | `link_resolution` | Document Linking & PO Line Ledgers | 10 | 2 | `0006_linking_ledger.py` | Detailed audit log of the link search ladder execution, candidate scores, and link decisions. |
| 24 | `po_line_ledger` | Document Linking & PO Line Ledgers | 17 | 4 | `0006_linking_ledger.py` | Cumulative quantity and value tracking (ordered, received, billed, open) per PO line. |
| 25 | `ledger_entry` | Document Linking & PO Line Ledgers | 18 | 5 | `0006_linking_ledger.py` | Immutable accounting event log recording transactions that increment or decrement PO line ledger balances. |
| 26 | `opening_balance` | Document Linking & PO Line Ledgers | 14 | 4 | `0006_linking_ledger.py` | Pre-existing purchase order line balances imported from legacy ERP systems before ReconBench cutoff. |
| 27 | `config_version` | Engine Configuration & Reason Codes | 10 | 3 | `0007_configuration.py` | Immutable versioned snapshot of reconciliation engine rules, tolerances, slabs, and weights. |
| 28 | `config_active` | Engine Configuration & Reason Codes | 6 | 3 | `0007_configuration.py` | Singleton pointer record indicating the currently active config_version for each workspace. |
| 29 | `reason_code` | Engine Configuration & Reason Codes | 13 | 1 | `0007_configuration.py` | System catalogue defining review reason codes, exception severity levels, stages, and guidance messages. |
| 30 | `recon_run` | Reconciliation Runs, Manifests & Cases | 29 | 4 | `0008_reconciliation.py` | Execution metadata and engine version parameters for a three-way reconciliation run. |
| 31 | `run_manifest` | Reconciliation Runs, Manifests & Cases | 7 | 2 | `0008_reconciliation.py` | Cryptographic manifest of all document versions and config versions included in a reconciliation run. |
| 32 | `recon_case` | Reconciliation Runs, Manifests & Cases | 30 | 6 | `0008_reconciliation.py` | Reconciliation verdict and payable calculations for an invoice within a specific reconciliation run. |
| 33 | `recon_line_result` | Reconciliation Runs, Manifests & Cases | 37 | 6 | `0008_reconciliation.py` | Line-level matching result comparing an invoice line with an aligned PO line and computing variances. |
| 34 | `case_current` | Review Overlays & Tamper-Evident Audit | 15 | 6 | `0009_review_audit.py` | Mutable pointer to the most recent reconciliation case for each invoice, caching effective status. |
| 35 | `case_action` | Review Overlays & Tamper-Evident Audit | 15 | 5 | `0009_review_audit.py` | Immutable log of human reviewer actions (approvals, holds, overrides, notes) applied to cases. |
| 36 | `audit_log` | Review Overlays & Tamper-Evident Audit | 14 | 2 | `0009_review_audit.py` | Cryptographically chained, append-only, tamper-evident audit trail of all sensitive workspace mutations. |
| 37 | `export_file` | Exports & Reporting | 23 | 3 | `0010_export.py` | Asynchronously generated Excel reports and exports, tracking build progress and S3 download links. |
| 38 | `idempotency_key` | Operations, Queuing & Worker Coordination | 12 | 2 | `0012_operations.py` | 24-hour cache storing API responses for repeated requests carrying an Idempotency-Key header. |
| 39 | `processing_event` | Operations, Queuing & Worker Coordination | 14 | 4 | `0012_operations.py` | Diagnostic stage-by-stage event log tracking file processing through the ingestion pipeline. |
| 40 | `dirty_scope` | Operations, Queuing & Worker Coordination | 10 | 1 | `0012_operations.py` | Dirty marking queue recording tenant entities needing background re-linking or ledger recomputation. |
| 41 | `worker_control` | Operations, Queuing & Worker Coordination | 3 | 0 | `0016_worker_maintenance_fence.py` | Global singleton holding maintenance pause flags to coordinate graceful worker drains and updates. |
| 42 | `secret` | AI Assistance, Consensus & Provider Operations | 12 | 3 | `0011_ai_assist.py` | Encrypted cryptographic key storage (e.g. AI API keys) sealed with workspace public keys. |
| 43 | `ai_setting` | AI Assistance, Consensus & Provider Operations | 32 | 4 | `0011_ai_assist.py` | Workspace-level AI configuration controlling enabled providers, models, modes, and monthly USD caps. |
| 44 | `ai_cache` | AI Assistance, Consensus & Provider Operations | 14 | 1 | `0011_ai_assist.py` | Content-addressed cache of structured LLM prompt responses keyed by document hash and prompt template. |
| 45 | `ai_call_log` | AI Assistance, Consensus & Provider Operations | 21 | 5 | `0011_ai_assist.py` | Telemetry log tracking model calls, token counts, latency, and costs (excluding document payload text). |
| 46 | `ai_request` | AI Assistance, Consensus & Provider Operations | 46 | 5 | `0017_ai_assist_ledger.py` | Background job queue records tracking asynchronous AI worker tasks and token budget reservations. |
| 47 | `ai_worker_heartbeat` | AI Assistance, Consensus & Provider Operations | 4 | 0 | `0017_ai_assist_ledger.py` | Global singleton tracking dedicated AI worker process health, active task counts, and heartbeat. |
| 48 | `ai_line_opinion` | AI Assistance, Consensus & Provider Operations | 13 | 7 | `0017_ai_assist_ledger.py` | Append-only AI advisory opinions on case line match discrepancies and item classification. |
| 49 | `consensus_run` | AI Assistance, Consensus & Provider Operations | 12 | 5 | `0021_consensus.py` | Dark consensus benchmark executions comparing multiple readers (rules OCR vs vision LLM) across fields. |
| 50 | `consensus_decision` | AI Assistance, Consensus & Provider Operations | 19 | 3 | `0021_consensus.py` | Field-level consensus determinations recording agreement or arbitrator decisions between readers. |
| 51 | `ai_provider_config` | AI Assistance, Consensus & Provider Operations | 34 | 5 | `0026_ai_providers.py` | Provider-specific connection endpoints, circuit breakers, credentials, and quota configurations. |
| 52 | `reader_comparison` | AI Assistance, Consensus & Provider Operations | 12 | 3 | `0027_reader_comparison.py` | Shadow evaluation records comparing raw extractions between vision readers and OCR rule extractors. |
| 53 | `ai_endpoint_allow` | AI Assistance, Consensus & Provider Operations | 6 | 2 | `0028_provider_connections.py` | Security whitelist of approved network endpoints permitted for outbound AI model calls. |
| 54 | `provider_measurement` | AI Assistance, Consensus & Provider Operations | 14 | 2 | `0028_provider_connections.py` | Historical extraction accuracy and latency telemetry measured per AI provider and model. |

---

## 3. Custom PostgreSQL Types: Enums and Domains

### 3.1 Custom Domains
PostgreSQL domains enforce strict financial precision, bounding rules, and hash constraints across all tables without floating-point representations:

| Domain Name | Underlying Base Type | Constraints / Check Expression | Business Usage |
|---|---|---|---|
| `d_amount` | `numeric` | `None (unconstrained)` | Financial rupee amounts (taxable totals, line amounts, payable amounts) |
| `d_hash` | `text` | `VALUE ~ '^[0-9a-f]{64}$'::text` | 64-character lowercase hexadecimal SHA-256 hash digests |
| `d_qty` | `numeric` | `None (unconstrained)` | Inventory quantities (ordered, received, billed, open quantities) |
| `d_score` | `numeric` | `VALUE >= 0::numeric AND VALUE <= 1::numeric` | Confidence and similarity scores bounded strictly between 0.0000 and 1.0000 |
| `d_taxrate` | `numeric` | `VALUE >= 0::numeric AND VALUE <= 100::numeric` | GST percentage tax rates bounded between 0.00% and 100.00% |

### 3.2 Custom Enums (40 Types)

| Enum Type Name | Valid Values (Labels) | Used By Tables |
|---|---|---|
| `action_type` | `'confirm_link'`, `'change_link'`, `'approve'`, `'hold'`, `'reject'`, `'note'`, `'release'` | *(Catalogue / View only)* |
| `ai_apply_mode` | `'suggest'`, `'merge'` | *(Catalogue / View only)* |
| `ai_hook` | `'h1_extract'`, `'h2_item'`, `'h3_rerank'`, `'h4_vendor'`, `'h5_explain'`, `'h6_vision'` | *(Catalogue / View only)* |
| `ai_key_storage` | `'session'`, `'saved'` | *(Catalogue / View only)* |
| `ai_mode` | `'rules_only'`, `'ai_assisted'`, `'ai_first'` | *(Catalogue / View only)* |
| `ai_opinion` | `'same'`, `'different'`, `'unsure'` | *(Catalogue / View only)* |
| `ai_outcome` | `'ok'`, `'cache_hit'`, `'invalid_output'`, `'ungrounded'`, `'timeout'`, `'rate_limited'`, `'bad_key'`, `'budget_stopped'`, `'error'` | *(Catalogue / View only)* |
| `ai_provider` | `'claude'`, `'openai'`, `'gemini'`, `'vllm'` | *(Catalogue / View only)* |
| `ai_reader_strategy` | `'off'`, `'shadow'`, `'single'` | *(Catalogue / View only)* |
| `alias_source` | `'merge'`, `'manual'`, `'learned'`, `'seed'` | *(Catalogue / View only)* |
| `alignment_state` | `'aligned'`, `'unsure'`, `'not_on_po'`, `'charge'`, `'unlinked'` | *(Catalogue / View only)* |
| `case_status` | `'duplicate'`, `'unlinked'`, `'needs_review'`, `'exception'`, `'pending'`, `'matched_flags'`, `'matched'` | *(Catalogue / View only)* |
| `doc_type` | `'po'`, `'grn'`, `'invoice'` | *(Catalogue / View only)* |
| `export_status` | `'queued'`, `'building'`, `'ready'`, `'failed'`, `'expired'` | *(Catalogue / View only)* |
| `extraction_method` | `'xml_profile'`, `'csv_mapping'`, `'pdf_text'`, `'pdf_ocr'`, `'ai_fallback'`, `'ai_first'`, `'manual'`, `'shell'` | *(Catalogue / View only)* |
| `field_source` | `'rule'`, `'ai'`, `'manual'` | *(Catalogue / View only)* |
| `file_format` | `'xml'`, `'csv'`, `'pdf'`, `'zip'` | *(Catalogue / View only)* |
| `file_status` | `'staged'`, `'queued'`, `'parsing'`, `'parsed'`, `'partial'`, `'failed'`, `'needs_password'`, `'removed'` | *(Catalogue / View only)* |
| `line_type` | `'goods'`, `'charge'` | *(Catalogue / View only)* |
| `link_level` | `'header'`, `'line'` | *(Catalogue / View only)* |
| `link_method` | `'labeled'`, `'reverse'`, `'via_grn'`, `'content'`, `'manual'` | *(Catalogue / View only)* |
| `link_state` | `'auto'`, `'suggested'`, `'confirmed'`, `'rejected'` | *(Catalogue / View only)* |
| `link_type` | `'inv_po'`, `'grn_po'`, `'inv_grn'` | *(Catalogue / View only)* |
| `mismatch_state` | `'none'`, `'suggested'`, `'accepted'`, `'kept'` | *(Catalogue / View only)* |
| `overlay_type` | `'approved'`, `'on_hold'`, `'rejected'` | *(Catalogue / View only)* |
| `po_status` | `'open'`, `'closed'`, `'cancelled'` | *(Catalogue / View only)* |
| `processing_stage` | `'received'`, `'sniffed'`, `'parsed'`, `'qa'`, `'gated'`, `'upserted'`, `'vendor_resolved'`, `'linked'`, `'ledger_updated'`, `'evaluated'` | *(Catalogue / View only)* |
| `reason_level` | `'block'`, `'review'`, `'fail'`, `'pending'`, `'warn'`, `'info'` | *(Catalogue / View only)* |
| `resolution_outcome` | `'linked'`, `'suggested'`, `'unlinked'` | *(Catalogue / View only)* |
| `run_status` | `'queued'`, `'running'`, `'succeeded'`, `'failed'` | *(Catalogue / View only)* |
| `run_trigger` | `'user'`, `'auto_pending'`, `'manual_recon'` | *(Catalogue / View only)* |
| `scope_type` | `'vendor'`, `'po'`, `'invoice'` | *(Catalogue / View only)* |
| `stage_outcome` | `'ok'`, `'warn'`, `'error'`, `'skipped'` | *(Catalogue / View only)* |
| `suggestion_state` | `'pending'`, `'accepted'`, `'rejected'` | *(Catalogue / View only)* |
| `upload_zone` | `'po'`, `'grn'`, `'invoice'`, `'opening_balance'` | *(Catalogue / View only)* |
| `user_role` | `'ap_executive'`, `'manager'`, `'auditor'` | *(Catalogue / View only)* |
| `vendor_anchor` | `'gstin'`, `'pan'`, `'name'` | *(Catalogue / View only)* |
| `vendor_name_status` | `'manual'`, `'verified'`, `'provisional'`, `'pending'` | *(Catalogue / View only)* |
| `vendor_rule` | `'gstin'`, `'pan'`, `'name_exact'`, `'alias'`, `'fuzzy'`, `'manual'`, `'none'` | *(Catalogue / View only)* |
| `warn_level` | `'info'`, `'warning'`, `'error'` | *(Catalogue / View only)* |

---

## 4. Detailed Table Catalog (All 54 Tables)

### 1. Tenancy, Identity & Access Control

#### Table: `workspace`
- **Origin / Declaration:** Declared in [`backend/reconbench_app/db/metadata.py`](file:///c:/Users/jainm/Desktop/reconbench/backend/reconbench_app/db/metadata.py) | Created in [`backend/migrations/versions/0002_identity_access.py`](file:///c:/Users/jainm/Desktop/reconbench/backend/migrations/versions/0002_identity_access.py)
- **Description:** Root multi-tenant partition holding organizational data, user memberships, and configurations.

**Columns:**
| Column Name | Type | Nullable | Default | PK | Unique |
|---|---|---|---|---|---|
| `id` | `UUID` | NO | — | ✓ |  |
| `name` | `TEXT` | NO | — |  |  |
| `created_at` | `TIMESTAMP` | NO | `now()` |  |  |

**Foreign Keys:** None.

---

#### Table: `app_user`
- **Origin / Declaration:** Declared in [`backend/reconbench_app/db/metadata.py`](file:///c:/Users/jainm/Desktop/reconbench/backend/reconbench_app/db/metadata.py) | Created in [`backend/migrations/versions/0002_identity_access.py`](file:///c:/Users/jainm/Desktop/reconbench/backend/migrations/versions/0002_identity_access.py)
- **Description:** User accounts with Argon2id password hashes, assigned role permissions, and active statuses.

**Columns:**
| Column Name | Type | Nullable | Default | PK | Unique |
|---|---|---|---|---|---|
| `id` | `UUID` | NO | — | ✓ |  |
| `workspace_id` | `UUID` | NO | — |  |  |
| `email` | `TEXT` | NO | — |  |  |
| `display_name` | `TEXT` | NO | — |  |  |
| `role` | `VARCHAR(12)` | NO | `'manager'::user_role` |  |  |
| `password_hash` | `TEXT` | NO | — |  |  |
| `is_active` | `BOOLEAN` | NO | `true` |  |  |
| `failed_logins` | `INTEGER` | NO | `0` |  |  |
| `locked_until` | `TIMESTAMP` | YES | — |  |  |
| `last_login_at` | `TIMESTAMP` | YES | — |  |  |
| `created_at` | `TIMESTAMP` | NO | `now()` |  |  |
| `updated_at` | `TIMESTAMP` | NO | `now()` |  |  |
| `version` | `INTEGER` | NO | `1` |  |  |

**Foreign Keys:**
| Constraint Name | Local Column(s) | References | On Delete | On Update |
|---|---|---|---|---|
| `app_user_workspace_id_fkey` | `workspace_id` | `workspace`(`id`) | NO ACTION | NO ACTION |

**Indexes:**
| Index Name | Columns | Unique |
|---|---|---|
| `app_user_email_uq` | `workspace_id`, `email` | ✓ UNIQUE |

**Check & Unique Constraints:**
| Constraint Name | Type | Expression / Details |
|---|---|---|
| `app_user_email_lower` | `CheckConstraint` | `email = lower(email)` |

---

#### Table: `session`
- **Origin / Declaration:** Declared in [`backend/reconbench_app/db/metadata.py`](file:///c:/Users/jainm/Desktop/reconbench/backend/reconbench_app/db/metadata.py) | Created in [`backend/migrations/versions/0002_identity_access.py`](file:///c:/Users/jainm/Desktop/reconbench/backend/migrations/versions/0002_identity_access.py)
- **Description:** Server-side web user sessions storing hashed session tokens, CSRF tokens, and TTL expirations.

**Columns:**
| Column Name | Type | Nullable | Default | PK | Unique |
|---|---|---|---|---|---|
| `id` | `UUID` | NO | — | ✓ |  |
| `workspace_id` | `UUID` | NO | — |  |  |
| `user_id` | `UUID` | NO | — |  |  |
| `token_hash` | `DOMAIN` | NO | — |  |  |
| `csrf_hash` | `DOMAIN` | NO | — |  |  |
| `created_at` | `TIMESTAMP` | NO | `now()` |  |  |
| `last_seen_at` | `TIMESTAMP` | NO | `now()` |  |  |
| `idle_expires_at` | `TIMESTAMP` | NO | — |  |  |
| `abs_expires_at` | `TIMESTAMP` | NO | — |  |  |
| `revoked_at` | `TIMESTAMP` | YES | — |  |  |
| `ip` | `INET` | YES | — |  |  |
| `user_agent` | `TEXT` | YES | — |  |  |

**Foreign Keys:**
| Constraint Name | Local Column(s) | References | On Delete | On Update |
|---|---|---|---|---|
| `session_user_id_fkey` | `user_id` | `app_user`(`id`) | NO ACTION | NO ACTION |
| `session_workspace_id_fkey` | `workspace_id` | `workspace`(`id`) | NO ACTION | NO ACTION |

**Indexes:**
| Index Name | Columns | Unique |
|---|---|---|
| `session_user_ix` | `user_id` | NO |
| `session_token_uq` | `token_hash` | ✓ UNIQUE |

**Check & Unique Constraints:**
| Constraint Name | Type | Expression / Details |
|---|---|---|
| `session_workspace_id_id_user_id_key` | `UniqueConstraint` | ``workspace_id`, `id`, `user_id`` |

---

#### Table: `rate_limit_event`
- **Origin / Declaration:** Declared in [`backend/reconbench_app/db/metadata.py`](file:///c:/Users/jainm/Desktop/reconbench/backend/reconbench_app/db/metadata.py) | Created in [`backend/migrations/versions/0002_identity_access.py`](file:///c:/Users/jainm/Desktop/reconbench/backend/migrations/versions/0002_identity_access.py)
- **Description:** Security log tracking login attempts and AI test requests for IP and account lockout enforcement.

**Columns:**
| Column Name | Type | Nullable | Default | PK | Unique |
|---|---|---|---|---|---|
| `id` | `UUID` | NO | — | ✓ |  |
| `workspace_id` | `UUID` | NO | — |  |  |
| `kind` | `TEXT` | NO | — |  |  |
| `user_id` | `UUID` | YES | — |  |  |
| `email` | `TEXT` | YES | — |  |  |
| `ip` | `INET` | YES | — |  |  |
| `succeeded` | `BOOLEAN` | NO | — |  |  |
| `occurred_at` | `TIMESTAMP` | NO | `now()` |  |  |

**Foreign Keys:**
| Constraint Name | Local Column(s) | References | On Delete | On Update |
|---|---|---|---|---|
| `rate_limit_event_workspace_id_fkey` | `workspace_id` | `workspace`(`id`) | NO ACTION | NO ACTION |
| `rate_limit_event_user_id_fkey` | `user_id` | `app_user`(`id`) | NO ACTION | NO ACTION |

**Indexes:**
| Index Name | Columns | Unique |
|---|---|---|
| `rate_limit_ip_ix` | `workspace_id`, `kind`, `ip`, `occurred_at` | NO |
| `rate_limit_email_ix` | `workspace_id`, `kind`, `email`, `occurred_at` | NO |

**Check & Unique Constraints:**
| Constraint Name | Type | Expression / Details |
|---|---|---|
| `rate_limit_event_kind_check` | `CheckConstraint` | `kind = ANY (ARRAY['login'::text, 'ai_test'::text])` |

---

### 2. Vendor Management

#### Table: `vendor`
- **Origin / Declaration:** Declared in [`backend/reconbench_app/db/metadata.py`](file:///c:/Users/jainm/Desktop/reconbench/backend/reconbench_app/db/metadata.py) | Created in [`backend/migrations/versions/0003_vendors.py`](file:///c:/Users/jainm/Desktop/reconbench/backend/migrations/versions/0003_vendors.py)
- **Description:** Canonical supplier entities with normalized names, PANs, anchor rules, and soft-merge pointers.

**Columns:**
| Column Name | Type | Nullable | Default | PK | Unique |
|---|---|---|---|---|---|
| `id` | `UUID` | NO | — | ✓ |  |
| `workspace_id` | `UUID` | NO | — |  |  |
| `canonical_name` | `TEXT` | NO | — |  |  |
| `normalized_name` | `TEXT` | NO | — |  |  |
| `pan` | `TEXT` | YES | — |  |  |
| `anchor` | `VARCHAR(5)` | NO | — |  |  |
| `created_by_rule` | `VARCHAR(10)` | YES | — |  |  |
| `merged_into` | `UUID` | YES | — |  |  |
| `merged_at` | `TIMESTAMP` | YES | — |  |  |
| `merged_by` | `UUID` | YES | — |  |  |
| `input_seq` | `BIGINT` | NO | `0` |  |  |
| `created_at` | `TIMESTAMP` | NO | `now()` |  |  |
| `updated_at` | `TIMESTAMP` | NO | `now()` |  |  |
| `version` | `INTEGER` | NO | `1` |  |  |
| `name_status` | `VARCHAR(11)` | NO | `'provisional'::vendor_name_status` |  |  |

**Foreign Keys:**
| Constraint Name | Local Column(s) | References | On Delete | On Update |
|---|---|---|---|---|
| `vendor_workspace_id_fkey` | `workspace_id` | `workspace`(`id`) | NO ACTION | NO ACTION |
| `vendor_merged_into_fkey` | `merged_into` | `vendor`(`id`) | NO ACTION | NO ACTION |
| `vendor_merged_by_fkey` | `merged_by` | `app_user`(`id`) | NO ACTION | NO ACTION |

**Indexes:**
| Index Name | Columns | Unique |
|---|---|---|
| `vendor_name_trgm` | `normalized_name` | NO |
| `vendor_active_ix` | `workspace_id` | NO |
| `vendor_pan_ix` | `workspace_id`, `pan` | NO |

**Check & Unique Constraints:**
| Constraint Name | Type | Expression / Details |
|---|---|---|
| `vendor_no_self_merge` | `CheckConstraint` | `merged_into IS NULL OR merged_into <> id` |

---

#### Table: `vendor_gstin`
- **Origin / Declaration:** Declared in [`backend/reconbench_app/db/metadata.py`](file:///c:/Users/jainm/Desktop/reconbench/backend/reconbench_app/db/metadata.py) | Created in [`backend/migrations/versions/0003_vendors.py`](file:///c:/Users/jainm/Desktop/reconbench/backend/migrations/versions/0003_vendors.py)
- **Description:** 15-character GSTIN tax registrations belonging to each canonical vendor.

**Columns:**
| Column Name | Type | Nullable | Default | PK | Unique |
|---|---|---|---|---|---|
| `id` | `UUID` | NO | — | ✓ |  |
| `workspace_id` | `UUID` | NO | — |  |  |
| `vendor_id` | `UUID` | NO | — |  |  |
| `gstin` | `TEXT` | NO | — |  |  |
| `state_code` | `TEXT` | NO | — |  |  |
| `pan` | `TEXT` | NO | — |  |  |
| `checksum_ok` | `BOOLEAN` | NO | — |  |  |
| `first_seen_at` | `TIMESTAMP` | NO | `now()` |  |  |

**Foreign Keys:**
| Constraint Name | Local Column(s) | References | On Delete | On Update |
|---|---|---|---|---|
| `vendor_gstin_vendor_id_fkey` | `vendor_id` | `vendor`(`id`) | NO ACTION | NO ACTION |
| `vendor_gstin_workspace_id_fkey` | `workspace_id` | `workspace`(`id`) | NO ACTION | NO ACTION |

**Indexes:**
| Index Name | Columns | Unique |
|---|---|---|
| `vendor_gstin_vendor_ix` | `vendor_id` | NO |
| `vendor_gstin_pan_ix` | `workspace_id`, `pan` | NO |

**Check & Unique Constraints:**
| Constraint Name | Type | Expression / Details |
|---|---|---|
| `vendor_gstin_workspace_id_gstin_key` | `UniqueConstraint` | ``workspace_id`, `gstin`` |

---

#### Table: `vendor_alias`
- **Origin / Declaration:** Declared in [`backend/reconbench_app/db/metadata.py`](file:///c:/Users/jainm/Desktop/reconbench/backend/reconbench_app/db/metadata.py) | Created in [`backend/migrations/versions/0003_vendors.py`](file:///c:/Users/jainm/Desktop/reconbench/backend/migrations/versions/0003_vendors.py)
- **Description:** Historical, learned, or manual alternate naming variants mapped to canonical vendors.

**Columns:**
| Column Name | Type | Nullable | Default | PK | Unique |
|---|---|---|---|---|---|
| `id` | `UUID` | NO | — | ✓ |  |
| `workspace_id` | `UUID` | NO | — |  |  |
| `vendor_id` | `UUID` | NO | — |  |  |
| `alias_raw` | `TEXT` | NO | — |  |  |
| `alias_norm` | `TEXT` | NO | — |  |  |
| `source` | `VARCHAR(7)` | NO | — |  |  |
| `suggestion_id` | `UUID` | YES | — |  |  |
| `created_by` | `UUID` | YES | — |  |  |
| `created_at` | `TIMESTAMP` | NO | `now()` |  |  |

**Foreign Keys:**
| Constraint Name | Local Column(s) | References | On Delete | On Update |
|---|---|---|---|---|
| `vendor_alias_created_by_fkey` | `created_by` | `app_user`(`id`) | NO ACTION | NO ACTION |
| `vendor_alias_suggestion_id_fkey` | `suggestion_id` | `vendor_merge_suggestion`(`id`) | NO ACTION | NO ACTION |
| `vendor_alias_vendor_id_fkey` | `vendor_id` | `vendor`(`id`) | NO ACTION | NO ACTION |
| `vendor_alias_workspace_id_fkey` | `workspace_id` | `workspace`(`id`) | NO ACTION | NO ACTION |

**Indexes:**
| Index Name | Columns | Unique |
|---|---|---|
| `vendor_alias_vendor_ix` | `vendor_id` | NO |
| `vendor_alias_trgm` | `alias_norm` | NO |

**Check & Unique Constraints:**
| Constraint Name | Type | Expression / Details |
|---|---|---|
| `vendor_alias_workspace_id_alias_norm_key` | `UniqueConstraint` | ``workspace_id`, `alias_norm`` |

---

#### Table: `vendor_merge_suggestion`
- **Origin / Declaration:** Declared in [`backend/reconbench_app/db/metadata.py`](file:///c:/Users/jainm/Desktop/reconbench/backend/reconbench_app/db/metadata.py) | Created in [`backend/migrations/versions/0003_vendors.py`](file:///c:/Users/jainm/Desktop/reconbench/backend/migrations/versions/0003_vendors.py)
- **Description:** Fuzzy-matched candidate duplicate vendor pairs pending manual or AI-assisted review.

**Columns:**
| Column Name | Type | Nullable | Default | PK | Unique |
|---|---|---|---|---|---|
| `id` | `UUID` | NO | — | ✓ |  |
| `workspace_id` | `UUID` | NO | — |  |  |
| `vendor_a_id` | `UUID` | NO | — |  |  |
| `vendor_b_id` | `UUID` | NO | — |  |  |
| `score` | `DOMAIN` | NO | — |  |  |
| `state` | `VARCHAR(8)` | NO | `'pending'::suggestion_state` |  |  |
| `ai_opinion` | `VARCHAR(9)` | YES | — |  |  |
| `ai_reason` | `TEXT` | YES | — |  |  |
| `survivor_vendor_id` | `UUID` | YES | — |  |  |
| `decided_by` | `UUID` | YES | — |  |  |
| `decided_at` | `TIMESTAMP` | YES | — |  |  |
| `created_at` | `TIMESTAMP` | NO | `now()` |  |  |
| `version` | `INTEGER` | NO | `1` |  |  |
| `ai_call_id` | `UUID` | YES | — |  |  |

**Foreign Keys:**
| Constraint Name | Local Column(s) | References | On Delete | On Update |
|---|---|---|---|---|
| `vendor_merge_suggestion_ai_call_id_fkey` | `ai_call_id` | `ai_call_log`(`id`) | NO ACTION | NO ACTION |
| `vendor_merge_suggestion_survivor_vendor_id_fkey` | `survivor_vendor_id` | `vendor`(`id`) | NO ACTION | NO ACTION |
| `vendor_merge_suggestion_vendor_a_id_fkey` | `vendor_a_id` | `vendor`(`id`) | NO ACTION | NO ACTION |
| `vendor_merge_suggestion_decided_by_fkey` | `decided_by` | `app_user`(`id`) | NO ACTION | NO ACTION |
| `vendor_merge_suggestion_vendor_b_id_fkey` | `vendor_b_id` | `vendor`(`id`) | NO ACTION | NO ACTION |
| `vendor_merge_suggestion_workspace_id_fkey` | `workspace_id` | `workspace`(`id`) | NO ACTION | NO ACTION |

**Indexes:**
| Index Name | Columns | Unique |
|---|---|---|
| `vms_pending_ix` | `workspace_id` | NO |
| `vms_pair_uq` | `workspace_id`, `vendor_a_id`, `vendor_b_id` | ✓ UNIQUE |

**Check & Unique Constraints:**
| Constraint Name | Type | Expression / Details |
|---|---|---|
| `vms_pair_order` | `CheckConstraint` | `vendor_a_id < vendor_b_id` |

---

### 3. Ingestion & File Pipeline

#### Table: `batch`
- **Origin / Declaration:** Declared in [`backend/reconbench_app/db/metadata.py`](file:///c:/Users/jainm/Desktop/reconbench/backend/reconbench_app/db/metadata.py) | Created in [`backend/migrations/versions/0004_ingestion.py`](file:///c:/Users/jainm/Desktop/reconbench/backend/migrations/versions/0004_ingestion.py)
- **Description:** Administrative grouping for document ingestions by accounting period or upload batch.

**Columns:**
| Column Name | Type | Nullable | Default | PK | Unique |
|---|---|---|---|---|---|
| `id` | `UUID` | NO | — | ✓ |  |
| `workspace_id` | `UUID` | NO | — |  |  |
| `label` | `TEXT` | YES | — |  |  |
| `label_is_suggested` | `BOOLEAN` | NO | `false` |  |  |
| `period_start` | `DATE` | YES | — |  |  |
| `period_end` | `DATE` | YES | — |  |  |
| `created_by` | `UUID` | YES | — |  |  |
| `created_at` | `TIMESTAMP` | NO | `now()` |  |  |
| `updated_at` | `TIMESTAMP` | NO | `now()` |  |  |
| `version` | `INTEGER` | NO | `1` |  |  |
| `provider_override` | `VARCHAR(6)` | YES | — |  |  |

**Foreign Keys:**
| Constraint Name | Local Column(s) | References | On Delete | On Update |
|---|---|---|---|---|
| `batch_workspace_id_fkey` | `workspace_id` | `workspace`(`id`) | NO ACTION | NO ACTION |
| `batch_created_by_fkey` | `created_by` | `app_user`(`id`) | NO ACTION | NO ACTION |

**Indexes:**
| Index Name | Columns | Unique |
|---|---|---|
| `batch_recent_ix` | `workspace_id`, `created_at` | NO |

**Check & Unique Constraints:**
| Constraint Name | Type | Expression / Details |
|---|---|---|
| `batch_period_ck` | `CheckConstraint` | `period_start IS NULL OR period_end IS NULL OR period_end >= period_start` |

---

#### Table: `source_file`
- **Origin / Declaration:** Declared in [`backend/reconbench_app/db/metadata.py`](file:///c:/Users/jainm/Desktop/reconbench/backend/reconbench_app/db/metadata.py) | Created in [`backend/migrations/versions/0004_ingestion.py`](file:///c:/Users/jainm/Desktop/reconbench/backend/migrations/versions/0004_ingestion.py)
- **Description:** Physical file uploads (PDF, XML, CSV, ZIP) tracked by SHA-256 hash, storage locator, and parse status.

**Columns:**
| Column Name | Type | Nullable | Default | PK | Unique |
|---|---|---|---|---|---|
| `id` | `UUID` | NO | — | ✓ |  |
| `workspace_id` | `UUID` | NO | — |  |  |
| `batch_id` | `UUID` | YES | — |  |  |
| `parent_file_id` | `UUID` | YES | — |  |  |
| `sha256` | `DOMAIN` | NO | — |  |  |
| `display_name` | `TEXT` | NO | — |  |  |
| `archive_path` | `TEXT` | YES | — |  |  |
| `zone` | `VARCHAR(15)` | NO | — |  |  |
| `zone_uploaded` | `VARCHAR(15)` | NO | — |  |  |
| `format` | `VARCHAR(3)` | NO | — |  |  |
| `sniffed_type` | `VARCHAR(7)` | YES | — |  |  |
| `mismatch_state` | `VARCHAR(9)` | NO | `'none'::mismatch_state` |  |  |
| `status` | `VARCHAR(14)` | NO | `'staged'::file_status` |  |  |
| `error_code` | `TEXT` | YES | — |  |  |
| `error_message` | `TEXT` | YES | — |  |  |
| `attempt_count` | `INTEGER` | NO | `0` |  |  |
| `size_bytes` | `BIGINT` | NO | — |  |  |
| `page_count` | `INTEGER` | YES | — |  |  |
| `object_key` | `TEXT` | NO | — |  |  |
| `layout_signature` | `TEXT` | YES | — |  |  |
| `parser_version` | `TEXT` | YES | — |  |  |
| `docs_found` | `INTEGER` | NO | `0` |  |  |
| `docs_new` | `INTEGER` | NO | `0` |  |  |
| `docs_updated` | `INTEGER` | NO | `0` |  |  |
| `docs_skipped` | `INTEGER` | NO | `0` |  |  |
| `reupload_skips` | `INTEGER` | NO | `0` |  |  |
| `uploaded_by` | `UUID` | YES | — |  |  |
| `uploaded_at` | `TIMESTAMP` | NO | `now()` |  |  |
| `queued_at` | `TIMESTAMP` | YES | — |  |  |
| `parse_started_at` | `TIMESTAMP` | YES | — |  |  |
| `parse_finished_at` | `TIMESTAMP` | YES | — |  |  |
| `removed_at` | `TIMESTAMP` | YES | — |  |  |
| `removed_by` | `UUID` | YES | — |  |  |
| `object_purged_at` | `TIMESTAMP` | YES | — |  |  |
| `version` | `INTEGER` | NO | `1` |  |  |

**Foreign Keys:**
| Constraint Name | Local Column(s) | References | On Delete | On Update |
|---|---|---|---|---|
| `source_file_parent_file_id_fkey` | `parent_file_id` | `source_file`(`id`) | NO ACTION | NO ACTION |
| `source_file_removed_by_fkey` | `removed_by` | `app_user`(`id`) | NO ACTION | NO ACTION |
| `source_file_uploaded_by_fkey` | `uploaded_by` | `app_user`(`id`) | NO ACTION | NO ACTION |
| `source_file_workspace_id_fkey` | `workspace_id` | `workspace`(`id`) | NO ACTION | NO ACTION |
| `source_file_batch_id_fkey` | `batch_id` | `batch`(`id`) | NO ACTION | NO ACTION |

**Indexes:**
| Index Name | Columns | Unique |
|---|---|---|
| `source_file_parent_ix` | `parent_file_id` | NO |
| `source_file_sha_uq` | `workspace_id`, `sha256` | ✓ UNIQUE |
| `source_file_status_ix` | `workspace_id`, `status`, `uploaded_at` | NO |
| `source_file_batch_ix` | `workspace_id`, `batch_id`, `status` | NO |

**Check & Unique Constraints:**
| Constraint Name | Type | Expression / Details |
|---|---|---|
| `source_file_removed_ck` | `CheckConstraint` | `(status = 'removed'::file_status) = (removed_at IS NOT NULL)` |

---

#### Table: `layout_profile`
- **Origin / Declaration:** Declared in [`backend/reconbench_app/db/metadata.py`](file:///c:/Users/jainm/Desktop/reconbench/backend/reconbench_app/db/metadata.py) | Created in [`backend/migrations/versions/0004_ingestion.py`](file:///c:/Users/jainm/Desktop/reconbench/backend/migrations/versions/0004_ingestion.py)
- **Description:** Parsing specifications, XML field extractors, CSV column mappings, and PDF layout templates.

**Columns:**
| Column Name | Type | Nullable | Default | PK | Unique |
|---|---|---|---|---|---|
| `id` | `UUID` | NO | — | ✓ |  |
| `workspace_id` | `UUID` | NO | — |  |  |
| `signature` | `TEXT` | NO | — |  |  |
| `kind` | `TEXT` | NO | — |  |  |
| `vendor_id` | `UUID` | YES | — |  |  |
| `body` | `JSONB` | NO | — |  |  |
| `created_by` | `UUID` | YES | — |  |  |
| `created_at` | `TIMESTAMP` | NO | `now()` |  |  |
| `updated_at` | `TIMESTAMP` | NO | `now()` |  |  |
| `version` | `INTEGER` | NO | `1` |  |  |

**Foreign Keys:**
| Constraint Name | Local Column(s) | References | On Delete | On Update |
|---|---|---|---|---|
| `layout_profile_vendor_id_fkey` | `vendor_id` | `vendor`(`id`) | NO ACTION | NO ACTION |
| `layout_profile_created_by_fkey` | `created_by` | `app_user`(`id`) | NO ACTION | NO ACTION |
| `layout_profile_workspace_id_fkey` | `workspace_id` | `workspace`(`id`) | NO ACTION | NO ACTION |

**Check & Unique Constraints:**
| Constraint Name | Type | Expression / Details |
|---|---|---|
| `layout_profile_kind_check` | `CheckConstraint` | `kind = ANY (ARRAY['xml_profile'::text, 'csv_mapping'::text, 'pdf_labels'::text])` |
| `layout_profile_workspace_id_signature_kind_vendor_id_key` | `UniqueConstraint` | ``workspace_id`, `signature`, `kind`, `vendor_id`` |

---

### 4. Document Header, Lines & Extraction Evidence

#### Table: `document`
- **Origin / Declaration:** Declared in [`backend/reconbench_app/db/metadata.py`](file:///c:/Users/jainm/Desktop/reconbench/backend/reconbench_app/db/metadata.py) | Created in [`backend/migrations/versions/0005_documents.py`](file:///c:/Users/jainm/Desktop/reconbench/backend/migrations/versions/0005_documents.py)
- **Description:** Logical business document header (PO, GRN, invoice) referencing the current active version.

**Columns:**
| Column Name | Type | Nullable | Default | PK | Unique |
|---|---|---|---|---|---|
| `id` | `UUID` | NO | — | ✓ |  |
| `workspace_id` | `UUID` | NO | — |  |  |
| `doc_type` | `VARCHAR(7)` | NO | — |  |  |
| `natural_key` | `DOMAIN` | NO | — |  |  |
| `batch_id` | `UUID` | YES | — |  |  |
| `current_version_id` | `UUID` | YES | — |  |  |
| `vendor_identity` | `TEXT` | YES | — |  |  |
| `vendor_id` | `UUID` | YES | — |  |  |
| `vendor_rule` | `VARCHAR(10)` | NO | `'none'::vendor_rule` |  |  |
| `vendor_score` | `DOMAIN` | YES | — |  |  |
| `vendor_locked` | `BOOLEAN` | NO | `false` |  |  |
| `vendor_resolved_at` | `TIMESTAMP` | YES | — |  |  |
| `doc_no` | `TEXT` | YES | — |  |  |
| `canonical_doc_no` | `TEXT` | YES | — |  |  |
| `doc_date` | `DATE` | YES | — |  |  |
| `grand_total` | `DOMAIN` | YES | — |  |  |
| `needs_verification` | `BOOLEAN` | NO | `false` |  |  |
| `withdrawn_at` | `TIMESTAMP` | YES | — |  |  |
| `withdrawn_by` | `UUID` | YES | — |  |  |
| `input_seq` | `BIGINT` | NO | `0` |  |  |
| `first_seen_at` | `TIMESTAMP` | NO | `now()` |  |  |
| `updated_at` | `TIMESTAMP` | NO | `now()` |  |  |
| `version` | `INTEGER` | NO | `1` |  |  |
| `reading_state` | `TEXT` | NO | `'ready'::text` |  |  |
| `reading_failure_code` | `TEXT` | YES | — |  |  |

**Foreign Keys:**
| Constraint Name | Local Column(s) | References | On Delete | On Update |
|---|---|---|---|---|
| `document_workspace_id_fkey` | `workspace_id` | `workspace`(`id`) | NO ACTION | NO ACTION |
| `document_batch_id_fkey` | `batch_id` | `batch`(`id`) | NO ACTION | NO ACTION |
| `document_current_version_fk` | `current_version_id` | `document_version`(`id`) | NO ACTION | NO ACTION |
| `document_withdrawn_by_fkey` | `withdrawn_by` | `app_user`(`id`) | NO ACTION | NO ACTION |
| `document_vendor_id_fkey` | `vendor_id` | `vendor`(`id`) | NO ACTION | NO ACTION |

**Indexes:**
| Index Name | Columns | Unique |
|---|---|---|
| `document_vendor_ix` | `workspace_id`, `doc_type`, `vendor_id`, `doc_date` | NO |
| `document_canon_trgm` | `canonical_doc_no` | NO |
| `document_natural_uq` | `workspace_id`, `natural_key` | ✓ UNIQUE |
| `document_live_ix` | `workspace_id`, `vendor_id`, `doc_type` | NO |
| `document_batch_ix` | `batch_id` | NO |

**Check & Unique Constraints:**
| Constraint Name | Type | Expression / Details |
|---|---|---|
| `document_reading_state_ck` | `CheckConstraint` | `reading_state IN ('ready', 'waiting', 'failed') AND (reading_state = 'failed') = (reading_failure_code IS NOT NULL)` |

---

#### Table: `document_version`
- **Origin / Declaration:** Declared in [`backend/reconbench_app/db/metadata.py`](file:///c:/Users/jainm/Desktop/reconbench/backend/reconbench_app/db/metadata.py) | Created in [`backend/migrations/versions/0005_documents.py`](file:///c:/Users/jainm/Desktop/reconbench/backend/migrations/versions/0005_documents.py)
- **Description:** Immutable content snapshot of document header fields, tax subtotals, dates, and reading states.

**Columns:**
| Column Name | Type | Nullable | Default | PK | Unique |
|---|---|---|---|---|---|
| `id` | `UUID` | NO | — | ✓ |  |
| `workspace_id` | `UUID` | NO | — |  |  |
| `document_id` | `UUID` | NO | — |  |  |
| `seq` | `INTEGER` | NO | — |  |  |
| `revision` | `TEXT` | YES | — |  |  |
| `revision_rank` | `INTEGER` | NO | `0` |  |  |
| `content_hash` | `DOMAIN` | NO | — |  |  |
| `doc_no` | `TEXT` | YES | — |  |  |
| `canonical_doc_no` | `TEXT` | YES | — |  |  |
| `doc_date` | `DATE` | YES | — |  |  |
| `po_status` | `VARCHAR(9)` | YES | — |  |  |
| `vendor_name` | `TEXT` | YES | — |  |  |
| `vendor_name_norm` | `TEXT` | YES | — |  |  |
| `vendor_gstin` | `TEXT` | YES | — |  |  |
| `vendor_pan` | `TEXT` | YES | — |  |  |
| `vendor_state_code` | `TEXT` | YES | — |  |  |
| `buyer_gstin` | `TEXT` | YES | — |  |  |
| `ship_to` | `TEXT` | YES | — |  |  |
| `place_of_supply` | `TEXT` | YES | — |  |  |
| `payment_terms_text` | `TEXT` | YES | — |  |  |
| `payment_terms_days` | `INTEGER` | YES | — |  |  |
| `delivery_date` | `DATE` | YES | — |  |  |
| `currency` | `CHAR(3)` | NO | `'INR'::bpchar` |  |  |
| `taxable_total` | `DOMAIN` | YES | — |  |  |
| `cgst_total` | `DOMAIN` | YES | — |  |  |
| `sgst_total` | `DOMAIN` | YES | — |  |  |
| `igst_total` | `DOMAIN` | YES | — |  |  |
| `round_off` | `DOMAIN` | YES | — |  |  |
| `grand_total` | `DOMAIN` | YES | — |  |  |
| `po_refs` | `ARRAY` | NO | `'{}'::text[]` |  |  |
| `canonical_po_refs` | `ARRAY` | NO | `'{}'::text[]` |  |  |
| `grn_refs` | `ARRAY` | NO | `'{}'::text[]` |  |  |
| `canonical_grn_refs` | `ARRAY` | NO | `'{}'::text[]` |  |  |
| `challan_no` | `TEXT` | YES | — |  |  |
| `canonical_challan_no` | `TEXT` | YES | — |  |  |
| `e_way_bill_no` | `TEXT` | YES | — |  |  |
| `irn` | `TEXT` | YES | — |  |  |
| `supplier_invoice_no` | `TEXT` | YES | — |  |  |
| `canonical_supplier_invoice_no` | `TEXT` | YES | — |  |  |
| `extraction_method` | `VARCHAR(11)` | NO | — |  |  |
| `extraction_conf` | `DOMAIN` | YES | — |  |  |
| `needs_verification` | `BOOLEAN` | NO | `false` |  |  |
| `verification_reasons` | `ARRAY` | NO | `'{}'::text[]` |  |  |
| `extras` | `JSONB` | NO | `'{}'::jsonb` |  |  |
| `source_file_id` | `UUID` | NO | — |  |  |
| `locator` | `JSONB` | YES | — |  |  |
| `page_count` | `INTEGER` | YES | — |  |  |
| `parser_version` | `TEXT` | NO | — |  |  |
| `layout_signature` | `TEXT` | YES | — |  |  |
| `derived_from_version_id` | `UUID` | YES | — |  |  |
| `created_by` | `UUID` | YES | — |  |  |
| `created_at` | `TIMESTAMP` | NO | `now()` |  |  |
| `reading_method` | `TEXT` | NO | `'rules'::text` |  |  |

**Foreign Keys:**
| Constraint Name | Local Column(s) | References | On Delete | On Update |
|---|---|---|---|---|
| `document_version_workspace_id_fkey` | `workspace_id` | `workspace`(`id`) | NO ACTION | NO ACTION |
| `document_version_created_by_fkey` | `created_by` | `app_user`(`id`) | NO ACTION | NO ACTION |
| `document_version_derived_from_version_id_fkey` | `derived_from_version_id` | `document_version`(`id`) | NO ACTION | NO ACTION |
| `document_version_document_id_fkey` | `document_id` | `document`(`id`) | NO ACTION | NO ACTION |
| `document_version_source_file_id_fkey` | `source_file_id` | `source_file`(`id`) | NO ACTION | NO ACTION |

**Indexes:**
| Index Name | Columns | Unique |
|---|---|---|
| `document_version_governing_ix` | `document_id`, `revision_rank`, `seq` | NO |
| `document_version_file_ix` | `source_file_id` | NO |
| `document_version_irn_ix` | `workspace_id`, `irn` | NO |
| `document_version_po_refs_ix` | `canonical_po_refs` | NO |

**Check & Unique Constraints:**
| Constraint Name | Type | Expression / Details |
|---|---|---|
| `document_version_document_id_seq_key` | `UniqueConstraint` | ``document_id`, `seq`` |
| `document_version_reading_method_ck` | `CheckConstraint` | `reading_method IN ('rules', 'ai') AND (extraction_method = 'manual' OR (extraction_method IN ('ai_first', 'ai_fallback')) = (reading_method = 'ai'))` |

---

#### Table: `doc_line`
- **Origin / Declaration:** Declared in [`backend/reconbench_app/db/metadata.py`](file:///c:/Users/jainm/Desktop/reconbench/backend/reconbench_app/db/metadata.py) | Created in [`backend/migrations/versions/0005_documents.py`](file:///c:/Users/jainm/Desktop/reconbench/backend/migrations/versions/0005_documents.py)
- **Description:** Immutable line items belonging to a document version with quantities, unit rates, and tax amounts.

**Columns:**
| Column Name | Type | Nullable | Default | PK | Unique |
|---|---|---|---|---|---|
| `id` | `UUID` | NO | — | ✓ |  |
| `workspace_id` | `UUID` | NO | — |  |  |
| `document_version_id` | `UUID` | NO | — |  |  |
| `line_no` | `INTEGER` | NO | — |  |  |
| `line_type` | `VARCHAR(6)` | NO | `'goods'::line_type` |  |  |
| `description` | `TEXT` | YES | — |  |  |
| `description_norm` | `TEXT` | YES | — |  |  |
| `tokens` | `ARRAY` | NO | `'{}'::text[]` |  |  |
| `spec_tokens` | `ARRAY` | NO | `'{}'::text[]` |  |  |
| `item_code` | `TEXT` | YES | — |  |  |
| `hsn_sac` | `TEXT` | YES | — |  |  |
| `uom` | `TEXT` | YES | — |  |  |
| `uom_as_read` | `TEXT` | YES | — |  |  |
| `quantity` | `DOMAIN` | YES | — |  |  |
| `rate` | `DOMAIN` | YES | — |  |  |
| `discount` | `DOMAIN` | YES | — |  |  |
| `amount` | `DOMAIN` | YES | — |  |  |
| `tax_rate` | `DOMAIN` | YES | — |  |  |
| `cgst_amount` | `DOMAIN` | YES | — |  |  |
| `sgst_amount` | `DOMAIN` | YES | — |  |  |
| `igst_amount` | `DOMAIN` | YES | — |  |  |
| `po_ref` | `TEXT` | YES | — |  |  |
| `canonical_po_ref` | `TEXT` | YES | — |  |  |
| `po_line_ref` | `TEXT` | YES | — |  |  |
| `received_qty` | `DOMAIN` | YES | — |  |  |
| `rejected_qty` | `DOMAIN` | YES | — |  |  |
| `accepted_qty` | `DOMAIN` | YES | — |  |  |
| `extras` | `JSONB` | NO | `'{}'::jsonb` |  |  |

**Foreign Keys:**
| Constraint Name | Local Column(s) | References | On Delete | On Update |
|---|---|---|---|---|
| `doc_line_document_version_id_fkey` | `document_version_id` | `document_version`(`id`) | NO ACTION | NO ACTION |
| `doc_line_workspace_id_fkey` | `workspace_id` | `workspace`(`id`) | NO ACTION | NO ACTION |

**Check & Unique Constraints:**
| Constraint Name | Type | Expression / Details |
|---|---|---|
| `doc_line_document_version_id_line_no_key` | `UniqueConstraint` | ``document_version_id`, `line_no`` |

---

#### Table: `document_text`
- **Origin / Declaration:** Declared in [`backend/reconbench_app/db/metadata.py`](file:///c:/Users/jainm/Desktop/reconbench/backend/reconbench_app/db/metadata.py) | Created in [`backend/migrations/versions/0005_documents.py`](file:///c:/Users/jainm/Desktop/reconbench/backend/migrations/versions/0005_documents.py)
- **Description:** Extracted text content per document page for candidate extraction, search, and AI grounding.

**Columns:**
| Column Name | Type | Nullable | Default | PK | Unique |
|---|---|---|---|---|---|
| `document_version_id` | `UUID` | NO | — | ✓ |  |
| `page` | `INTEGER` | NO | — | ✓ |  |
| `workspace_id` | `UUID` | NO | — |  |  |
| `content` | `TEXT` | NO | — |  |  |
| `char_count` | `INTEGER` | NO | — |  |  |
| `is_ocr` | `BOOLEAN` | NO | `false` |  |  |
| `created_at` | `TIMESTAMP` | NO | `now()` |  |  |
| `scanned` | `BOOLEAN` | NO | `false` |  |  |

**Foreign Keys:**
| Constraint Name | Local Column(s) | References | On Delete | On Update |
|---|---|---|---|---|
| `document_text_workspace_id_fkey` | `workspace_id` | `workspace`(`id`) | NO ACTION | NO ACTION |
| `document_text_document_version_id_fkey` | `document_version_id` | `document_version`(`id`) | NO ACTION | NO ACTION |

---

#### Table: `field_evidence`
- **Origin / Declaration:** Declared in [`backend/reconbench_app/db/metadata.py`](file:///c:/Users/jainm/Desktop/reconbench/backend/reconbench_app/db/metadata.py) | Created in [`backend/migrations/versions/0005_documents.py`](file:///c:/Users/jainm/Desktop/reconbench/backend/migrations/versions/0005_documents.py)
- **Description:** Audit trail of bounding boxes, page offsets, confidence scores, and source origins for extracted fields.

**Columns:**
| Column Name | Type | Nullable | Default | PK | Unique |
|---|---|---|---|---|---|
| `id` | `UUID` | NO | — | ✓ |  |
| `workspace_id` | `UUID` | NO | — |  |  |
| `document_version_id` | `UUID` | YES | — |  |  |
| `doc_line_id` | `UUID` | YES | — |  |  |
| `field_name` | `TEXT` | NO | — |  |  |
| `value_text` | `TEXT` | YES | — |  |  |
| `confidence` | `DOMAIN` | YES | — |  |  |
| `source` | `VARCHAR(6)` | NO | — |  |  |
| `origin` | `TEXT` | YES | — |  |  |
| `verification` | `TEXT` | NO | `'none'` |  |  |
| `verified_by` | `TEXT` | YES | — |  |  |
| `verified_at` | `TIMESTAMP` | YES | — |  |  |
| `page` | `INTEGER` | YES | — |  |  |
| `bbox` | `JSONB` | YES | — |  |  |
| `snippet` | `TEXT` | YES | — |  |  |
| `created_at` | `TIMESTAMP` | NO | `now()` |  |  |
| `ai_call_id` | `UUID` | YES | — |  |  |

**Foreign Keys:**
| Constraint Name | Local Column(s) | References | On Delete | On Update |
|---|---|---|---|---|
| `field_evidence_ai_call_id_fkey` | `ai_call_id` | `ai_call_log`(`id`) | NO ACTION | NO ACTION |
| `field_evidence_doc_line_id_fkey` | `doc_line_id` | `doc_line`(`id`) | NO ACTION | NO ACTION |
| `field_evidence_document_version_id_fkey` | `document_version_id` | `document_version`(`id`) | NO ACTION | NO ACTION |
| `field_evidence_workspace_id_fkey` | `workspace_id` | `workspace`(`id`) | NO ACTION | NO ACTION |

**Indexes:**
| Index Name | Columns | Unique |
|---|---|---|
| `field_evidence_line_ix` | `doc_line_id`, `field_name` | NO |
| `field_evidence_version_ix` | `document_version_id`, `field_name` | NO |
| `field_evidence_verification_ix` | `workspace_id`, `document_version_id`, `field_name`, `created_at`, `id` | NO |
| `field_evidence_line_verification_ix` | `workspace_id`, `doc_line_id`, `field_name`, `created_at`, `id` | NO |

**Check & Unique Constraints:**
| Constraint Name | Type | Expression / Details |
|---|---|---|
| `field_evidence_origin_ck` | `CheckConstraint` | `origin IS NULL OR origin IN ('ocr', 'manual', 'erp_import', 'ai')` |
| `field_evidence_verification_ck` | `CheckConstraint` | `verification IN ('none', 'user', 'system_check')` |
| `field_evidence_owner_ck` | `CheckConstraint` | `(document_version_id IS NOT NULL) <> (doc_line_id IS NOT NULL)` |

---

#### Table: `document_warning`
- **Origin / Declaration:** Declared in [`backend/reconbench_app/db/metadata.py`](file:///c:/Users/jainm/Desktop/reconbench/backend/reconbench_app/db/metadata.py) | Created in [`backend/migrations/versions/0005_documents.py`](file:///c:/Users/jainm/Desktop/reconbench/backend/migrations/versions/0005_documents.py)
- **Description:** Non-fatal warnings and diagnostic flags emitted during document parsing and validation.

**Columns:**
| Column Name | Type | Nullable | Default | PK | Unique |
|---|---|---|---|---|---|
| `id` | `UUID` | NO | — | ✓ |  |
| `workspace_id` | `UUID` | NO | — |  |  |
| `document_id` | `UUID` | YES | — |  |  |
| `document_version_id` | `UUID` | YES | — |  |  |
| `source_file_id` | `UUID` | YES | — |  |  |
| `code` | `TEXT` | NO | — |  |  |
| `level` | `VARCHAR(7)` | NO | `'warning'::warn_level` |  |  |
| `message` | `TEXT` | NO | — |  |  |
| `detail` | `JSONB` | YES | — |  |  |
| `resolved_at` | `TIMESTAMP` | YES | — |  |  |
| `resolved_by` | `UUID` | YES | — |  |  |
| `created_at` | `TIMESTAMP` | NO | `now()` |  |  |

**Foreign Keys:**
| Constraint Name | Local Column(s) | References | On Delete | On Update |
|---|---|---|---|---|
| `document_warning_document_id_fkey` | `document_id` | `document`(`id`) | NO ACTION | NO ACTION |
| `document_warning_document_version_id_fkey` | `document_version_id` | `document_version`(`id`) | NO ACTION | NO ACTION |
| `document_warning_resolved_by_fkey` | `resolved_by` | `app_user`(`id`) | NO ACTION | NO ACTION |
| `document_warning_source_file_id_fkey` | `source_file_id` | `source_file`(`id`) | NO ACTION | NO ACTION |
| `document_warning_workspace_id_fkey` | `workspace_id` | `workspace`(`id`) | NO ACTION | NO ACTION |

**Indexes:**
| Index Name | Columns | Unique |
|---|---|---|
| `document_warning_doc_ix` | `document_id` | NO |
| `document_warning_open_ix` | `workspace_id`, `code`, `created_at` | NO |
| `document_warning_file_ix` | `source_file_id` | NO |

**Check & Unique Constraints:**
| Constraint Name | Type | Expression / Details |
|---|---|---|
| `document_warning_target_ck` | `CheckConstraint` | `document_id IS NOT NULL OR source_file_id IS NOT NULL` |

---

#### Table: `document_identity`
- **Origin / Declaration:** Declared in [`backend/reconbench_app/db/metadata.py`](file:///c:/Users/jainm/Desktop/reconbench/backend/reconbench_app/db/metadata.py) | Created in [`backend/migrations/versions/0023_document_identity.py`](file:///c:/Users/jainm/Desktop/reconbench/backend/migrations/versions/0023_document_identity.py)
- **Description:** Cryptographic content fingerprints and visual hashes for duplicate detection and re-scan grouping.

**Columns:**
| Column Name | Type | Nullable | Default | PK | Unique |
|---|---|---|---|---|---|
| `document_version_id` | `UUID` | NO | — | ✓ |  |
| `workspace_id` | `UUID` | NO | — |  |  |
| `source_sha256` | `DOMAIN` | NO | — |  |  |
| `source_locator` | `TEXT` | YES | — |  |  |
| `page_hashes` | `ARRAY` | NO | `'{}'::text[]` |  |  |
| `content_fingerprint` | `DOMAIN` | YES | — |  |  |
| `created_at` | `TIMESTAMP` | NO | `now()` |  |  |

**Foreign Keys:**
| Constraint Name | Local Column(s) | References | On Delete | On Update |
|---|---|---|---|---|
| `document_identity_workspace_id_fkey` | `workspace_id` | `workspace`(`id`) | NO ACTION | NO ACTION |
| `document_identity_document_version_id_fkey` | `document_version_id` | `document_version`(`id`) | NO ACTION | NO ACTION |

**Indexes:**
| Index Name | Columns | Unique |
|---|---|---|
| `document_identity_fingerprint_ix` | `workspace_id`, `content_fingerprint` | NO |
| `document_identity_source_ix` | `workspace_id`, `source_sha256`, `source_locator` | NO |

**Check & Unique Constraints:**
| Constraint Name | Type | Expression / Details |
|---|---|---|
| `document_identity_page_hashes_ck` | `CheckConstraint` | `cardinality(page_hashes) <= 100` |

---

#### Table: `document_page_image`
- **Origin / Declaration:** Declared in [`backend/reconbench_app/db/metadata.py`](file:///c:/Users/jainm/Desktop/reconbench/backend/reconbench_app/db/metadata.py) | Created in [`backend/migrations/versions/0020_vision_pages.py`](file:///c:/Users/jainm/Desktop/reconbench/backend/migrations/versions/0020_vision_pages.py)
- **Description:** Rendered raster page images of documents used for vision LLM readers and UI preview displays.

**Columns:**
| Column Name | Type | Nullable | Default | PK | Unique |
|---|---|---|---|---|---|
| `document_version_id` | `UUID` | NO | — | ✓ |  |
| `page` | `INTEGER` | NO | — | ✓ |  |
| `workspace_id` | `UUID` | NO | — |  |  |
| `image_sha256` | `DOMAIN` | NO | — |  |  |
| `mime_type` | `TEXT` | NO | — |  |  |
| `width` | `INTEGER` | NO | — |  |  |
| `height` | `INTEGER` | NO | — |  |  |
| `byte_size` | `INTEGER` | NO | — |  |  |
| `render` | `JSONB` | NO | — |  |  |
| `mask` | `JSONB` | NO | — |  |  |
| `image` | `BYTEA` | YES | — |  |  |
| `purged_at` | `TIMESTAMP` | YES | — |  |  |
| `created_at` | `TIMESTAMP` | NO | `now()` |  |  |

**Foreign Keys:**
| Constraint Name | Local Column(s) | References | On Delete | On Update |
|---|---|---|---|---|
| `document_page_image_document_version_id_fkey` | `document_version_id` | `document_version`(`id`) | NO ACTION | NO ACTION |
| `document_page_image_workspace_id_fkey` | `workspace_id` | `workspace`(`id`) | NO ACTION | NO ACTION |

**Indexes:**
| Index Name | Columns | Unique |
|---|---|---|
| `document_page_image_live_ix` | `workspace_id`, `document_version_id` | NO |

**Check & Unique Constraints:**
| Constraint Name | Type | Expression / Details |
|---|---|---|
| `document_page_image_page_ck` | `CheckConstraint` | `page >= 1` |
| `document_page_image_purge_ck` | `CheckConstraint` | `(image IS NULL) = (purged_at IS NOT NULL)` |
| `document_page_image_bytes_ck` | `CheckConstraint` | `image IS NULL OR octet_length(image) = byte_size` |
| `document_page_image_mime_ck` | `CheckConstraint` | `mime_type = ANY (ARRAY['image/jpeg'::text, 'image/png'::text])` |
| `document_page_image_size_ck` | `CheckConstraint` | `width > 0 AND height > 0 AND byte_size > 0` |

---

#### Table: `duplicate_hold`
- **Origin / Declaration:** Declared in [`backend/reconbench_app/db/metadata.py`](file:///c:/Users/jainm/Desktop/reconbench/backend/reconbench_app/db/metadata.py) | Created in [`backend/migrations/versions/0031_duplicate_hold.py`](file:///c:/Users/jainm/Desktop/reconbench/backend/migrations/versions/0031_duplicate_hold.py)
- **Description:** Quarantine ledger holding suspected duplicate invoice uploads pending operator disposition.

**Columns:**
| Column Name | Type | Nullable | Default | PK | Unique |
|---|---|---|---|---|---|
| `id` | `UUID` | NO | — | ✓ |  |
| `workspace_id` | `UUID` | NO | — |  |  |
| `source_file_id` | `UUID` | NO | — |  |  |
| `source_locator` | `TEXT` | NO | `''::text` |  |  |
| `kind` | `TEXT` | NO | — |  |  |
| `reason` | `TEXT` | NO | — |  |  |
| `duplicate_of_document_id` | `UUID` | NO | — |  |  |
| `doc_no` | `TEXT` | YES | — |  |  |
| `state` | `TEXT` | NO | `'open'::text` |  |  |
| `created_at` | `TIMESTAMP` | NO | `now()` |  |  |
| `decided_by` | `UUID` | YES | — |  |  |
| `decided_at` | `TIMESTAMP` | YES | — |  |  |
| `version` | `INTEGER` | NO | `1` |  |  |

**Foreign Keys:**
| Constraint Name | Local Column(s) | References | On Delete | On Update |
|---|---|---|---|---|
| `duplicate_hold_workspace_id_fkey` | `workspace_id` | `workspace`(`id`) | NO ACTION | NO ACTION |
| `duplicate_hold_source_file_id_fkey` | `source_file_id` | `source_file`(`id`) | NO ACTION | NO ACTION |
| `duplicate_hold_duplicate_of_document_id_fkey` | `duplicate_of_document_id` | `document`(`id`) | NO ACTION | NO ACTION |
| `duplicate_hold_decided_by_fkey` | `decided_by` | `app_user`(`id`) | NO ACTION | NO ACTION |

**Indexes:**
| Index Name | Columns | Unique |
|---|---|---|
| `duplicate_hold_open_ix` | `workspace_id`, `state`, `created_at` | NO |
| `duplicate_hold_original_ix` | `workspace_id`, `duplicate_of_document_id` | NO |

**Check & Unique Constraints:**
| Constraint Name | Type | Expression / Details |
|---|---|---|
| `duplicate_hold_text_len_ck` | `CheckConstraint` | `length(reason) >= 1 AND length(reason) <= 64 AND length(source_locator) <= 512 AND (doc_no IS NULL OR length(doc_no) <= 256)` |
| `duplicate_hold_document_key` | `UniqueConstraint` | ``workspace_id`, `source_file_id`, `source_locator`` |
| `duplicate_hold_version_ck` | `CheckConstraint` | `version >= 1` |
| `duplicate_hold_state_ck` | `CheckConstraint` | `state = ANY (ARRAY['open'::text, 'discarded'::text, 'replaced'::text, 'kept'::text])` |
| `duplicate_hold_decision_ck` | `CheckConstraint` | `((state = 'open'::text) = (decided_at IS NULL)) AND ((state <> 'replaced'::text) OR (kind = 'duplicate'::text)) AND ((state <> 'kept'::text) OR (kind = 'possible'::text))` |
| `duplicate_hold_kind_ck` | `CheckConstraint` | `kind = ANY (ARRAY['duplicate'::text, 'possible'::text])` |

---

### 5. Document Linking & PO Line Ledgers

#### Table: `link`
- **Origin / Declaration:** Declared in [`backend/reconbench_app/db/metadata.py`](file:///c:/Users/jainm/Desktop/reconbench/backend/reconbench_app/db/metadata.py) | Created in [`backend/migrations/versions/0006_linking_ledger.py`](file:///c:/Users/jainm/Desktop/reconbench/backend/migrations/versions/0006_linking_ledger.py)
- **Description:** Immutable two-way document relationships (Invoice->PO, GRN->PO, Invoice->GRN) with confidence scores.

**Columns:**
| Column Name | Type | Nullable | Default | PK | Unique |
|---|---|---|---|---|---|
| `id` | `UUID` | NO | — | ✓ |  |
| `workspace_id` | `UUID` | NO | — |  |  |
| `link_type` | `VARCHAR(7)` | NO | — |  |  |
| `level` | `VARCHAR(6)` | NO | — |  |  |
| `from_document_id` | `UUID` | NO | — |  |  |
| `from_line_no` | `INTEGER` | YES | — |  |  |
| `to_document_id` | `UUID` | NO | — |  |  |
| `version_no` | `INTEGER` | NO | — |  |  |
| `supersedes_link_id` | `UUID` | YES | — |  |  |
| `method` | `VARCHAR(7)` | NO | — |  |  |
| `confidence` | `DOMAIN` | NO | — |  |  |
| `state` | `VARCHAR(9)` | NO | — |  |  |
| `ai_suggested` | `BOOLEAN` | NO | `false` |  |  |
| `evidence_snippet` | `TEXT` | YES | — |  |  |
| `evidence_page` | `INTEGER` | YES | — |  |  |
| `evidence` | `JSONB` | YES | — |  |  |
| `detail_code` | `TEXT` | YES | — |  |  |
| `created_by` | `UUID` | YES | — |  |  |
| `confirmed_by` | `UUID` | YES | — |  |  |
| `confirmed_at` | `TIMESTAMP` | YES | — |  |  |
| `created_at` | `TIMESTAMP` | NO | `now()` |  |  |
| `ai_call_id` | `UUID` | YES | — |  |  |

**Foreign Keys:**
| Constraint Name | Local Column(s) | References | On Delete | On Update |
|---|---|---|---|---|
| `link_confirmed_by_fkey` | `confirmed_by` | `app_user`(`id`) | NO ACTION | NO ACTION |
| `link_to_document_id_fkey` | `to_document_id` | `document`(`id`) | NO ACTION | NO ACTION |
| `link_ai_call_id_fkey` | `ai_call_id` | `ai_call_log`(`id`) | NO ACTION | NO ACTION |
| `link_workspace_id_fkey` | `workspace_id` | `workspace`(`id`) | NO ACTION | NO ACTION |
| `link_created_by_fkey` | `created_by` | `app_user`(`id`) | NO ACTION | NO ACTION |
| `link_from_document_id_fkey` | `from_document_id` | `document`(`id`) | NO ACTION | NO ACTION |
| `link_supersedes_link_id_fkey` | `supersedes_link_id` | `link`(`id`) | NO ACTION | NO ACTION |

**Indexes:**
| Index Name | Columns | Unique |
|---|---|---|
| `link_ai_call_uq` | `ai_call_id` | ✓ UNIQUE |
| `link_to_state_ix` | `to_document_id`, `state` | NO |
| `link_from_ix` | `from_document_id` | NO |

**Check & Unique Constraints:**
| Constraint Name | Type | Expression / Details |
|---|---|---|
| `link_workspace_id_link_type_from_document_id_from_line_no_t_key` | `UniqueConstraint` | ``workspace_id`, `link_type`, `from_document_id`, `from_line_no`, `to_document_id`, `version_no`` |
| `link_level_ck` | `CheckConstraint` | `(level = 'line'::link_level) = (from_line_no IS NOT NULL)` |
| `link_manual_ck` | `CheckConstraint` | `method <> 'manual'::link_method OR confidence::numeric = 1::numeric` |
| `link_confirmed_ck` | `CheckConstraint` | `state <> 'confirmed'::link_state OR confirmed_by IS NOT NULL` |
| `link_not_self_ck` | `CheckConstraint` | `from_document_id <> to_document_id` |

---

#### Table: `link_current`
- **Origin / Declaration:** Declared in [`backend/reconbench_app/db/metadata.py`](file:///c:/Users/jainm/Desktop/reconbench/backend/reconbench_app/db/metadata.py) | Created in [`backend/migrations/versions/0006_linking_ledger.py`](file:///c:/Users/jainm/Desktop/reconbench/backend/migrations/versions/0006_linking_ledger.py)
- **Description:** Mutable pointer and state cache tracking the active resolved link for each document.

**Columns:**
| Column Name | Type | Nullable | Default | PK | Unique |
|---|---|---|---|---|---|
| `id` | `UUID` | NO | — | ✓ |  |
| `workspace_id` | `UUID` | NO | — |  |  |
| `link_type` | `VARCHAR(7)` | NO | — |  |  |
| `from_document_id` | `UUID` | NO | — |  |  |
| `from_line_no` | `INTEGER` | YES | — |  |  |
| `to_document_id` | `UUID` | NO | — |  |  |
| `current_link_id` | `UUID` | NO | — |  |  |
| `updated_at` | `TIMESTAMP` | NO | `now()` |  |  |

**Foreign Keys:**
| Constraint Name | Local Column(s) | References | On Delete | On Update |
|---|---|---|---|---|
| `link_current_current_link_id_fkey` | `current_link_id` | `link`(`id`) | NO ACTION | NO ACTION |
| `link_current_from_document_id_fkey` | `from_document_id` | `document`(`id`) | NO ACTION | NO ACTION |
| `link_current_to_document_id_fkey` | `to_document_id` | `document`(`id`) | NO ACTION | NO ACTION |
| `link_current_workspace_id_fkey` | `workspace_id` | `workspace`(`id`) | NO ACTION | NO ACTION |

**Indexes:**
| Index Name | Columns | Unique |
|---|---|---|
| `link_current_to_ix` | `to_document_id` | NO |
| `link_current_from_ix` | `from_document_id` | NO |

**Check & Unique Constraints:**
| Constraint Name | Type | Expression / Details |
|---|---|---|
| `link_current_workspace_id_link_type_from_document_id_from_l_key` | `UniqueConstraint` | ``workspace_id`, `link_type`, `from_document_id`, `from_line_no`, `to_document_id`` |

---

#### Table: `link_resolution`
- **Origin / Declaration:** Declared in [`backend/reconbench_app/db/metadata.py`](file:///c:/Users/jainm/Desktop/reconbench/backend/reconbench_app/db/metadata.py) | Created in [`backend/migrations/versions/0006_linking_ledger.py`](file:///c:/Users/jainm/Desktop/reconbench/backend/migrations/versions/0006_linking_ledger.py)
- **Description:** Detailed audit log of the link search ladder execution, candidate scores, and link decisions.

**Columns:**
| Column Name | Type | Nullable | Default | PK | Unique |
|---|---|---|---|---|---|
| `id` | `UUID` | NO | — | ✓ |  |
| `workspace_id` | `UUID` | NO | — |  |  |
| `document_id` | `UUID` | NO | — |  |  |
| `outcome` | `VARCHAR(9)` | NO | — |  |  |
| `resolved_step` | `SMALLINT` | YES | — |  |  |
| `detail_code` | `TEXT` | YES | — |  |  |
| `cited_refs` | `ARRAY` | NO | `'{}'::text[]` |  |  |
| `candidates` | `JSONB` | NO | `'[]'::jsonb` |  |  |
| `input_hash` | `DOMAIN` | NO | — |  |  |
| `computed_at` | `TIMESTAMP` | NO | `now()` |  |  |

**Foreign Keys:**
| Constraint Name | Local Column(s) | References | On Delete | On Update |
|---|---|---|---|---|
| `link_resolution_workspace_id_fkey` | `workspace_id` | `workspace`(`id`) | NO ACTION | NO ACTION |
| `link_resolution_document_id_fkey` | `document_id` | `document`(`id`) | NO ACTION | NO ACTION |

**Check & Unique Constraints:**
| Constraint Name | Type | Expression / Details |
|---|---|---|
| `link_resolution_resolved_step_check` | `CheckConstraint` | `resolved_step >= 0 AND resolved_step <= 4` |
| `link_resolution_workspace_id_document_id_key` | `UniqueConstraint` | ``workspace_id`, `document_id`` |

---

#### Table: `po_line_ledger`
- **Origin / Declaration:** Declared in [`backend/reconbench_app/db/metadata.py`](file:///c:/Users/jainm/Desktop/reconbench/backend/reconbench_app/db/metadata.py) | Created in [`backend/migrations/versions/0006_linking_ledger.py`](file:///c:/Users/jainm/Desktop/reconbench/backend/migrations/versions/0006_linking_ledger.py)
- **Description:** Cumulative quantity and value tracking (ordered, received, billed, open) per PO line.

**Columns:**
| Column Name | Type | Nullable | Default | PK | Unique |
|---|---|---|---|---|---|
| `id` | `UUID` | NO | — | ✓ |  |
| `workspace_id` | `UUID` | NO | — |  |  |
| `po_document_id` | `UUID` | NO | — |  |  |
| `po_version_id` | `UUID` | NO | — |  |  |
| `po_line_no` | `INTEGER` | NO | — |  |  |
| `po_doc_line_id` | `UUID` | NO | — |  |  |
| `uom` | `TEXT` | YES | — |  |  |
| `po_rate` | `DOMAIN` | YES | — |  |  |
| `ordered` | `DOMAIN` | NO | — |  |  |
| `received_accepted` | `DOMAIN` | NO | `0` |  |  |
| `received_rejected` | `DOMAIN` | NO | `0` |  |  |
| `billed` | `DOMAIN` | NO | `0` |  |  |
| `open_qty` | `NUMERIC(18, 4)` | YES | `((ordered)::numeric - (billed)::numeric)` |  |  |
| `grni_qty` | `NUMERIC(18, 4)` | YES | `GREATEST(((received_accepted)::numeric - (billed)::numeric), (0)::numeric)` |  |  |
| `completeness_warning` | `BOOLEAN` | NO | `false` |  |  |
| `input_hash` | `DOMAIN` | NO | — |  |  |
| `computed_at` | `TIMESTAMP` | NO | `now()` |  |  |

**Foreign Keys:**
| Constraint Name | Local Column(s) | References | On Delete | On Update |
|---|---|---|---|---|
| `po_line_ledger_po_version_id_fkey` | `po_version_id` | `document_version`(`id`) | NO ACTION | NO ACTION |
| `po_line_ledger_workspace_id_fkey` | `workspace_id` | `workspace`(`id`) | NO ACTION | NO ACTION |
| `po_line_ledger_po_doc_line_id_fkey` | `po_doc_line_id` | `doc_line`(`id`) | NO ACTION | NO ACTION |
| `po_line_ledger_po_document_id_fkey` | `po_document_id` | `document`(`id`) | NO ACTION | NO ACTION |

**Indexes:**
| Index Name | Columns | Unique |
|---|---|---|
| `po_line_ledger_grni_ix` | `workspace_id`, `po_document_id` | NO |

**Check & Unique Constraints:**
| Constraint Name | Type | Expression / Details |
|---|---|---|
| `po_line_ledger_workspace_id_po_document_id_po_line_no_key` | `UniqueConstraint` | ``workspace_id`, `po_document_id`, `po_line_no`` |

---

#### Table: `ledger_entry`
- **Origin / Declaration:** Declared in [`backend/reconbench_app/db/metadata.py`](file:///c:/Users/jainm/Desktop/reconbench/backend/reconbench_app/db/metadata.py) | Created in [`backend/migrations/versions/0006_linking_ledger.py`](file:///c:/Users/jainm/Desktop/reconbench/backend/migrations/versions/0006_linking_ledger.py)
- **Description:** Immutable accounting event log recording transactions that increment or decrement PO line ledger balances.

**Columns:**
| Column Name | Type | Nullable | Default | PK | Unique |
|---|---|---|---|---|---|
| `id` | `UUID` | NO | — | ✓ |  |
| `workspace_id` | `UUID` | NO | — |  |  |
| `po_line_ledger_id` | `UUID` | NO | — |  |  |
| `kind` | `TEXT` | NO | — |  |  |
| `seq` | `INTEGER` | NO | — |  |  |
| `source_document_id` | `UUID` | YES | — |  |  |
| `source_doc_line_id` | `UUID` | YES | — |  |  |
| `opening_balance_id` | `UUID` | YES | — |  |  |
| `sort_date` | `DATE` | YES | — |  |  |
| `sort_no` | `TEXT` | YES | — |  |  |
| `sort_key` | `DOMAIN` | YES | — |  |  |
| `accepted_delta` | `DOMAIN` | NO | `0` |  |  |
| `rejected_delta` | `DOMAIN` | NO | `0` |  |  |
| `billed_delta` | `DOMAIN` | NO | `0` |  |  |
| `consumes` | `BOOLEAN` | NO | `true` |  |  |
| `excluded_reason` | `TEXT` | YES | — |  |  |
| `alignment_score` | `DOMAIN` | YES | — |  |  |
| `alignment_state` | `VARCHAR(9)` | YES | — |  |  |

**Foreign Keys:**
| Constraint Name | Local Column(s) | References | On Delete | On Update |
|---|---|---|---|---|
| `ledger_entry_source_doc_line_id_fkey` | `source_doc_line_id` | `doc_line`(`id`) | NO ACTION | NO ACTION |
| `ledger_entry_source_document_id_fkey` | `source_document_id` | `document`(`id`) | NO ACTION | NO ACTION |
| `ledger_entry_workspace_id_fkey` | `workspace_id` | `workspace`(`id`) | NO ACTION | NO ACTION |
| `ledger_entry_opening_balance_id_fkey` | `opening_balance_id` | `opening_balance`(`id`) | NO ACTION | NO ACTION |
| `ledger_entry_po_line_ledger_id_fkey` | `po_line_ledger_id` | `po_line_ledger`(`id`) | CASCADE | NO ACTION |

**Indexes:**
| Index Name | Columns | Unique |
|---|---|---|
| `ledger_entry_doc_ix` | `source_document_id` | NO |
| `ledger_entry_line_uq` | `po_line_ledger_id`, `source_doc_line_id` | ✓ UNIQUE |

**Check & Unique Constraints:**
| Constraint Name | Type | Expression / Details |
|---|---|---|
| `ledger_entry_excluded_reason_check` | `CheckConstraint` | `excluded_reason = ANY (ARRAY['duplicate'::text, 'rejected'::text])` |
| `ledger_entry_kind_check` | `CheckConstraint` | `kind = ANY (ARRAY['opening'::text, 'grn'::text, 'invoice'::text])` |
| `ledger_entry_po_line_ledger_id_seq_key` | `UniqueConstraint` | ``po_line_ledger_id`, `seq`` |
| `ledger_entry_consumes_ck` | `CheckConstraint` | `consumes = (excluded_reason IS NULL)` |
| `ledger_entry_source_ck` | `CheckConstraint` | `kind = 'opening'::text AND opening_balance_id IS NOT NULL AND source_doc_line_id IS NULL OR (kind = ANY (ARRAY['grn'::text, 'invoice'::text])) AND source_doc_line_id IS NOT NULL AND opening_balance_id IS NULL` |

---

#### Table: `opening_balance`
- **Origin / Declaration:** Declared in [`backend/reconbench_app/db/metadata.py`](file:///c:/Users/jainm/Desktop/reconbench/backend/reconbench_app/db/metadata.py) | Created in [`backend/migrations/versions/0006_linking_ledger.py`](file:///c:/Users/jainm/Desktop/reconbench/backend/migrations/versions/0006_linking_ledger.py)
- **Description:** Pre-existing purchase order line balances imported from legacy ERP systems before ReconBench cutoff.

**Columns:**
| Column Name | Type | Nullable | Default | PK | Unique |
|---|---|---|---|---|---|
| `id` | `UUID` | NO | — | ✓ |  |
| `workspace_id` | `UUID` | NO | — |  |  |
| `source_file_id` | `UUID` | NO | — |  |  |
| `row_no` | `INTEGER` | NO | — |  |  |
| `vendor_id` | `UUID` | YES | — |  |  |
| `po_no_raw` | `TEXT` | NO | — |  |  |
| `canonical_po_no` | `TEXT` | NO | — |  |  |
| `po_line_no` | `INTEGER` | NO | — |  |  |
| `po_document_id` | `UUID` | YES | — |  |  |
| `received_qty` | `DOMAIN` | NO | `0` |  |  |
| `billed_qty` | `DOMAIN` | NO | `0` |  |  |
| `as_of_date` | `DATE` | NO | — |  |  |
| `withdrawn_at` | `TIMESTAMP` | YES | — |  |  |
| `created_at` | `TIMESTAMP` | NO | `now()` |  |  |

**Foreign Keys:**
| Constraint Name | Local Column(s) | References | On Delete | On Update |
|---|---|---|---|---|
| `opening_balance_workspace_id_fkey` | `workspace_id` | `workspace`(`id`) | NO ACTION | NO ACTION |
| `opening_balance_po_document_id_fkey` | `po_document_id` | `document`(`id`) | NO ACTION | NO ACTION |
| `opening_balance_source_file_id_fkey` | `source_file_id` | `source_file`(`id`) | NO ACTION | NO ACTION |
| `opening_balance_vendor_id_fkey` | `vendor_id` | `vendor`(`id`) | NO ACTION | NO ACTION |

**Indexes:**
| Index Name | Columns | Unique |
|---|---|---|
| `opening_balance_po_ix` | `workspace_id`, `canonical_po_no`, `po_line_no` | NO |

**Check & Unique Constraints:**
| Constraint Name | Type | Expression / Details |
|---|---|---|
| `opening_balance_source_file_id_row_no_key` | `UniqueConstraint` | ``source_file_id`, `row_no`` |

---

### 6. Engine Configuration & Reason Codes

#### Table: `config_version`
- **Origin / Declaration:** Declared in [`backend/reconbench_app/db/metadata.py`](file:///c:/Users/jainm/Desktop/reconbench/backend/reconbench_app/db/metadata.py) | Created in [`backend/migrations/versions/0007_configuration.py`](file:///c:/Users/jainm/Desktop/reconbench/backend/migrations/versions/0007_configuration.py)
- **Description:** Immutable versioned snapshot of reconciliation engine rules, tolerances, slabs, and weights.

**Columns:**
| Column Name | Type | Nullable | Default | PK | Unique |
|---|---|---|---|---|---|
| `id` | `UUID` | NO | — | ✓ |  |
| `workspace_id` | `UUID` | NO | — |  |  |
| `seq` | `INTEGER` | NO | — |  |  |
| `parent_version_id` | `UUID` | YES | — |  |  |
| `body` | `JSONB` | NO | — |  |  |
| `engine_hash` | `DOMAIN` | NO | — |  |  |
| `body_hash` | `DOMAIN` | NO | — |  |  |
| `change_note` | `TEXT` | YES | — |  |  |
| `created_by` | `UUID` | YES | — |  |  |
| `created_at` | `TIMESTAMP` | NO | `now()` |  |  |

**Foreign Keys:**
| Constraint Name | Local Column(s) | References | On Delete | On Update |
|---|---|---|---|---|
| `config_version_created_by_fkey` | `created_by` | `app_user`(`id`) | NO ACTION | NO ACTION |
| `config_version_parent_version_id_fkey` | `parent_version_id` | `config_version`(`id`) | NO ACTION | NO ACTION |
| `config_version_workspace_id_fkey` | `workspace_id` | `workspace`(`id`) | NO ACTION | NO ACTION |

**Check & Unique Constraints:**
| Constraint Name | Type | Expression / Details |
|---|---|---|
| `config_version_workspace_id_seq_key` | `UniqueConstraint` | ``workspace_id`, `seq`` |

---

#### Table: `config_active`
- **Origin / Declaration:** Declared in [`backend/reconbench_app/db/metadata.py`](file:///c:/Users/jainm/Desktop/reconbench/backend/reconbench_app/db/metadata.py) | Created in [`backend/migrations/versions/0007_configuration.py`](file:///c:/Users/jainm/Desktop/reconbench/backend/migrations/versions/0007_configuration.py)
- **Description:** Singleton pointer record indicating the currently active config_version for each workspace.

**Columns:**
| Column Name | Type | Nullable | Default | PK | Unique |
|---|---|---|---|---|---|
| `id` | `UUID` | NO | — | ✓ |  |
| `workspace_id` | `UUID` | NO | — |  |  |
| `config_version_id` | `UUID` | NO | — |  |  |
| `activated_by` | `UUID` | YES | — |  |  |
| `activated_at` | `TIMESTAMP` | NO | `now()` |  |  |
| `version` | `INTEGER` | NO | `1` |  |  |

**Foreign Keys:**
| Constraint Name | Local Column(s) | References | On Delete | On Update |
|---|---|---|---|---|
| `config_active_activated_by_fkey` | `activated_by` | `app_user`(`id`) | NO ACTION | NO ACTION |
| `config_active_config_version_id_fkey` | `config_version_id` | `config_version`(`id`) | NO ACTION | NO ACTION |
| `config_active_workspace_id_fkey` | `workspace_id` | `workspace`(`id`) | NO ACTION | NO ACTION |

**Check & Unique Constraints:**
| Constraint Name | Type | Expression / Details |
|---|---|---|
| `config_active_workspace_id_key` | `UniqueConstraint` | ``workspace_id`` |

---

#### Table: `reason_code`
- **Origin / Declaration:** Declared in [`backend/reconbench_app/db/metadata.py`](file:///c:/Users/jainm/Desktop/reconbench/backend/reconbench_app/db/metadata.py) | Created in [`backend/migrations/versions/0007_configuration.py`](file:///c:/Users/jainm/Desktop/reconbench/backend/migrations/versions/0007_configuration.py)
- **Description:** System catalogue defining review reason codes, exception severity levels, stages, and guidance messages.

**Columns:**
| Column Name | Type | Nullable | Default | PK | Unique |
|---|---|---|---|---|---|
| `id` | `UUID` | NO | — | ✓ |  |
| `workspace_id` | `UUID` | NO | — |  |  |
| `code` | `TEXT` | NO | — |  |  |
| `level` | `VARCHAR(7)` | NO | — |  |  |
| `stage` | `TEXT` | NO | — |  |  |
| `title` | `TEXT` | NO | — |  |  |
| `message` | `TEXT` | NO | — |  |  |
| `suggested_action` | `TEXT` | NO | — |  |  |
| `overridable` | `BOOLEAN` | NO | `true` |  |  |
| `level_configurable` | `BOOLEAN` | NO | `false` |  |  |
| `is_proposed` | `BOOLEAN` | NO | `false` |  |  |
| `is_active` | `BOOLEAN` | NO | `true` |  |  |
| `updated_at` | `TIMESTAMP` | NO | `now()` |  |  |

**Foreign Keys:**
| Constraint Name | Local Column(s) | References | On Delete | On Update |
|---|---|---|---|---|
| `reason_code_workspace_id_fkey` | `workspace_id` | `workspace`(`id`) | NO ACTION | NO ACTION |

**Check & Unique Constraints:**
| Constraint Name | Type | Expression / Details |
|---|---|---|
| `reason_code_stage_check` | `CheckConstraint` | `stage = ANY (ARRAY['S1'::text, 'S2'::text, 'S3'::text, 'S4'::text, 'S5'::text, 'S6'::text, 'S7'::text])` |
| `reason_code_workspace_id_code_key` | `UniqueConstraint` | ``workspace_id`, `code`` |
| `reason_code_fmt_ck` | `CheckConstraint` | `code ~ '^[A-Z][A-Z0-9_]+$'::text` |

---

### 7. Reconciliation Runs, Manifests & Cases

#### Table: `recon_run`
- **Origin / Declaration:** Declared in [`backend/reconbench_app/db/metadata.py`](file:///c:/Users/jainm/Desktop/reconbench/backend/reconbench_app/db/metadata.py) | Created in [`backend/migrations/versions/0008_reconciliation.py`](file:///c:/Users/jainm/Desktop/reconbench/backend/migrations/versions/0008_reconciliation.py)
- **Description:** Execution metadata and engine version parameters for a three-way reconciliation run.

**Columns:**
| Column Name | Type | Nullable | Default | PK | Unique |
|---|---|---|---|---|---|
| `id` | `UUID` | NO | — | ✓ |  |
| `workspace_id` | `UUID` | NO | — |  |  |
| `status` | `VARCHAR(9)` | NO | `'queued'::run_status` |  |  |
| `trigger_kind` | `VARCHAR(12)` | NO | `'user'::run_trigger` |  |  |
| `scope` | `JSONB` | NO | — |  |  |
| `scope_hash` | `DOMAIN` | NO | — |  |  |
| `run_date` | `DATE` | NO | — |  |  |
| `engine_version` | `TEXT` | NO | — |  |  |
| `rules_hash` | `DOMAIN` | NO | — |  |  |
| `config_version_id` | `UUID` | NO | — |  |  |
| `manifest_hash` | `DOMAIN` | YES | — |  |  |
| `replay_of_run_id` | `UUID` | YES | — |  |  |
| `ai_mode` | `VARCHAR(11)` | NO | `'rules_only'::ai_mode` |  |  |
| `ai_provider` | `VARCHAR(6)` | YES | — |  |  |
| `ai_model` | `TEXT` | YES | — |  |  |
| `ai_prompt_versions` | `JSONB` | YES | — |  |  |
| `ai_consent` | `BOOLEAN` | NO | `false` |  |  |
| `total_cases` | `INTEGER` | NO | `0` |  |  |
| `done_cases` | `INTEGER` | NO | `0` |  |  |
| `status_counts` | `JSONB` | NO | `'{}'::jsonb` |  |  |
| `metrics` | `JSONB` | NO | `'{}'::jsonb` |  |  |
| `error_code` | `TEXT` | YES | — |  |  |
| `error_message` | `TEXT` | YES | — |  |  |
| `job_id` | `BIGINT` | YES | — |  |  |
| `requested_by` | `UUID` | YES | — |  |  |
| `queued_at` | `TIMESTAMP` | NO | `now()` |  |  |
| `started_at` | `TIMESTAMP` | YES | — |  |  |
| `finished_at` | `TIMESTAMP` | YES | — |  |  |
| `version` | `INTEGER` | NO | `1` |  |  |

**Foreign Keys:**
| Constraint Name | Local Column(s) | References | On Delete | On Update |
|---|---|---|---|---|
| `recon_run_config_version_id_fkey` | `config_version_id` | `config_version`(`id`) | NO ACTION | NO ACTION |
| `recon_run_replay_of_run_id_fkey` | `replay_of_run_id` | `recon_run`(`id`) | NO ACTION | NO ACTION |
| `recon_run_requested_by_fkey` | `requested_by` | `app_user`(`id`) | NO ACTION | NO ACTION |
| `recon_run_workspace_id_fkey` | `workspace_id` | `workspace`(`id`) | NO ACTION | NO ACTION |

**Indexes:**
| Index Name | Columns | Unique |
|---|---|---|
| `recon_run_active_ix` | `workspace_id` | NO |
| `recon_run_recent_ix` | `workspace_id`, `queued_at` | NO |

**Check & Unique Constraints:**
| Constraint Name | Type | Expression / Details |
|---|---|---|
| `recon_run_progress_ck` | `CheckConstraint` | `done_cases <= total_cases` |
| `recon_run_ai_consent_ck` | `CheckConstraint` | `ai_mode = 'rules_only'::ai_mode OR ai_consent` |

---

#### Table: `run_manifest`
- **Origin / Declaration:** Declared in [`backend/reconbench_app/db/metadata.py`](file:///c:/Users/jainm/Desktop/reconbench/backend/reconbench_app/db/metadata.py) | Created in [`backend/migrations/versions/0008_reconciliation.py`](file:///c:/Users/jainm/Desktop/reconbench/backend/migrations/versions/0008_reconciliation.py)
- **Description:** Cryptographic manifest of all document versions and config versions included in a reconciliation run.

**Columns:**
| Column Name | Type | Nullable | Default | PK | Unique |
|---|---|---|---|---|---|
| `id` | `UUID` | NO | — | ✓ |  |
| `workspace_id` | `UUID` | NO | — |  |  |
| `run_id` | `UUID` | NO | — |  |  |
| `manifest_hash` | `DOMAIN` | NO | — |  |  |
| `item_count` | `INTEGER` | NO | — |  |  |
| `items` | `JSONB` | NO | — |  |  |
| `created_at` | `TIMESTAMP` | NO | `now()` |  |  |

**Foreign Keys:**
| Constraint Name | Local Column(s) | References | On Delete | On Update |
|---|---|---|---|---|
| `run_manifest_run_id_fkey` | `run_id` | `recon_run`(`id`) | NO ACTION | NO ACTION |
| `run_manifest_workspace_id_fkey` | `workspace_id` | `workspace`(`id`) | NO ACTION | NO ACTION |

**Check & Unique Constraints:**
| Constraint Name | Type | Expression / Details |
|---|---|---|
| `run_manifest_run_id_key` | `UniqueConstraint` | ``run_id`` |

---

#### Table: `recon_case`
- **Origin / Declaration:** Declared in [`backend/reconbench_app/db/metadata.py`](file:///c:/Users/jainm/Desktop/reconbench/backend/reconbench_app/db/metadata.py) | Created in [`backend/migrations/versions/0008_reconciliation.py`](file:///c:/Users/jainm/Desktop/reconbench/backend/migrations/versions/0008_reconciliation.py)
- **Description:** Reconciliation verdict and payable calculations for an invoice within a specific reconciliation run.

**Columns:**
| Column Name | Type | Nullable | Default | PK | Unique |
|---|---|---|---|---|---|
| `id` | `UUID` | NO | — | ✓ |  |
| `workspace_id` | `UUID` | NO | — |  |  |
| `run_id` | `UUID` | NO | — |  |  |
| `invoice_id` | `UUID` | NO | — |  |  |
| `invoice_version_id` | `UUID` | NO | — |  |  |
| `vendor_id` | `UUID` | YES | — |  |  |
| `status` | `VARCHAR(13)` | NO | — |  |  |
| `aged` | `BOOLEAN` | NO | `false` |  |  |
| `pending_days` | `INTEGER` | YES | — |  |  |
| `duplicate_of_id` | `UUID` | YES | — |  |  |
| `invoice_taxable` | `DOMAIN` | YES | — |  |  |
| `invoice_total` | `DOMAIN` | YES | — |  |  |
| `expected_taxable` | `DOMAIN` | YES | — |  |  |
| `variance` | `DOMAIN` | YES | — |  |  |
| `variance_pct` | `NUMERIC(9, 4)` | YES | — |  |  |
| `payable_taxable` | `DOMAIN` | NO | `0` |  |  |
| `at_risk` | `DOMAIN` | NO | `0` |  |  |
| `at_risk_gst` | `DOMAIN` | NO | `0` |  |  |
| `blocked_value` | `DOMAIN` | NO | `0` |  |  |
| `payment_due_date` | `DATE` | YES | — |  |  |
| `po_nos` | `ARRAY` | NO | `'{}'::text[]` |  |  |
| `grn_nos` | `ARRAY` | NO | `'{}'::text[]` |  |  |
| `link_summary` | `JSONB` | NO | `'[]'::jsonb` |  |  |
| `reason_codes` | `ARRAY` | NO | `'{}'::text[]` |  |  |
| `checks` | `JSONB` | NO | `'[]'::jsonb` |  |  |
| `inputs` | `JSONB` | NO | — |  |  |
| `input_fingerprint` | `DOMAIN` | NO | — |  |  |
| `vendor_seq` | `BIGINT` | YES | — |  |  |
| `po_seqs` | `JSONB` | NO | `'{}'::jsonb` |  |  |
| `created_at` | `TIMESTAMP` | NO | `now()` |  |  |

**Foreign Keys:**
| Constraint Name | Local Column(s) | References | On Delete | On Update |
|---|---|---|---|---|
| `recon_case_invoice_version_id_fkey` | `invoice_version_id` | `document_version`(`id`) | NO ACTION | NO ACTION |
| `recon_case_run_id_fkey` | `run_id` | `recon_run`(`id`) | NO ACTION | NO ACTION |
| `recon_case_vendor_id_fkey` | `vendor_id` | `vendor`(`id`) | NO ACTION | NO ACTION |
| `recon_case_workspace_id_fkey` | `workspace_id` | `workspace`(`id`) | NO ACTION | NO ACTION |
| `recon_case_duplicate_of_id_fkey` | `duplicate_of_id` | `document`(`id`) | NO ACTION | NO ACTION |
| `recon_case_invoice_id_fkey` | `invoice_id` | `document`(`id`) | NO ACTION | NO ACTION |

**Indexes:**
| Index Name | Columns | Unique |
|---|---|---|
| `recon_case_run_status_ix` | `run_id`, `status` | NO |
| `recon_case_reason_gin` | `reason_codes` | NO |
| `recon_case_vendor_ix` | `workspace_id`, `vendor_id`, `status` | NO |
| `recon_case_invoice_ix` | `invoice_id`, `created_at` | NO |

**Check & Unique Constraints:**
| Constraint Name | Type | Expression / Details |
|---|---|---|
| `recon_case_atrisk_ck` | `CheckConstraint` | `(status <> ALL (ARRAY['duplicate'::case_status, 'unlinked'::case_status])) OR at_risk::numeric = 0::numeric` |
| `recon_case_run_id_invoice_id_key` | `UniqueConstraint` | ``run_id`, `invoice_id`` |
| `recon_case_blocked_ck` | `CheckConstraint` | `(status = ANY (ARRAY['duplicate'::case_status, 'unlinked'::case_status])) OR blocked_value::numeric = 0::numeric` |
| `recon_case_aged_ck` | `CheckConstraint` | `NOT aged OR status = 'exception'::case_status` |

---

#### Table: `recon_line_result`
- **Origin / Declaration:** Declared in [`backend/reconbench_app/db/metadata.py`](file:///c:/Users/jainm/Desktop/reconbench/backend/reconbench_app/db/metadata.py) | Created in [`backend/migrations/versions/0008_reconciliation.py`](file:///c:/Users/jainm/Desktop/reconbench/backend/migrations/versions/0008_reconciliation.py)
- **Description:** Line-level matching result comparing an invoice line with an aligned PO line and computing variances.

**Columns:**
| Column Name | Type | Nullable | Default | PK | Unique |
|---|---|---|---|---|---|
| `id` | `UUID` | NO | — | ✓ |  |
| `workspace_id` | `UUID` | NO | — |  |  |
| `run_id` | `UUID` | NO | — |  |  |
| `case_id` | `UUID` | NO | — |  |  |
| `invoice_line_id` | `UUID` | NO | — |  |  |
| `line_no` | `INTEGER` | NO | — |  |  |
| `line_type` | `VARCHAR(6)` | NO | — |  |  |
| `status` | `VARCHAR(13)` | NO | — |  |  |
| `po_document_id` | `UUID` | YES | — |  |  |
| `po_line_no` | `INTEGER` | YES | — |  |  |
| `po_doc_line_id` | `UUID` | YES | — |  |  |
| `alignment_score` | `DOMAIN` | YES | — |  |  |
| `alignment_state` | `VARCHAR(9)` | NO | — |  |  |
| `ai_item_opinion` | `VARCHAR(9)` | YES | — |  |  |
| `ai_item_reason` | `TEXT` | YES | — |  |  |
| `grn_document_ids` | `ARRAY` | NO | `'{}'::uuid[]` |  |  |
| `uom` | `TEXT` | YES | — |  |  |
| `po_qty` | `DOMAIN` | YES | — |  |  |
| `po_cap` | `DOMAIN` | YES | — |  |  |
| `billed_before` | `DOMAIN` | YES | — |  |  |
| `billed_qty` | `DOMAIN` | YES | — |  |  |
| `grn_accepted_cum` | `DOMAIN` | YES | — |  |  |
| `grn_rejected_cum` | `DOMAIN` | YES | — |  |  |
| `eligible_qty` | `DOMAIN` | YES | — |  |  |
| `balance_after` | `DOMAIN` | YES | — |  |  |
| `shortfall_qty` | `DOMAIN` | YES | — |  |  |
| `provisional_before_count` | `INTEGER` | NO | `0` |  |  |
| `po_rate` | `DOMAIN` | YES | — |  |  |
| `invoice_net_rate` | `DOMAIN` | YES | — |  |  |
| `rate_var_pct` | `NUMERIC(9, 4)` | YES | — |  |  |
| `payable_rate` | `DOMAIN` | YES | — |  |  |
| `line_taxable` | `DOMAIN` | YES | — |  |  |
| `payable_taxable` | `DOMAIN` | YES | — |  |  |
| `at_risk` | `DOMAIN` | YES | — |  |  |
| `reason_codes` | `ARRAY` | NO | `'{}'::text[]` |  |  |
| `checks` | `JSONB` | NO | `'[]'::jsonb` |  |  |
| `created_at` | `TIMESTAMP` | NO | `now()` |  |  |

**Foreign Keys:**
| Constraint Name | Local Column(s) | References | On Delete | On Update |
|---|---|---|---|---|
| `recon_line_result_po_document_id_fkey` | `po_document_id` | `document`(`id`) | NO ACTION | NO ACTION |
| `recon_line_result_run_id_fkey` | `run_id` | `recon_run`(`id`) | NO ACTION | NO ACTION |
| `recon_line_result_workspace_id_fkey` | `workspace_id` | `workspace`(`id`) | NO ACTION | NO ACTION |
| `recon_line_result_case_id_fkey` | `case_id` | `recon_case`(`id`) | NO ACTION | NO ACTION |
| `recon_line_result_invoice_line_id_fkey` | `invoice_line_id` | `doc_line`(`id`) | NO ACTION | NO ACTION |
| `recon_line_result_po_doc_line_id_fkey` | `po_doc_line_id` | `doc_line`(`id`) | NO ACTION | NO ACTION |

**Indexes:**
| Index Name | Columns | Unique |
|---|---|---|
| `recon_line_result_po_ix` | `po_document_id`, `po_line_no` | NO |
| `recon_line_result_reason_gin` | `reason_codes` | NO |
| `recon_line_result_run_ix` | `run_id` | NO |

**Check & Unique Constraints:**
| Constraint Name | Type | Expression / Details |
|---|---|---|
| `recon_line_result_case_id_line_no_key` | `UniqueConstraint` | ``case_id`, `line_no`` |

---

### 8. Review Overlays & Tamper-Evident Audit

#### Table: `case_current`
- **Origin / Declaration:** Declared in [`backend/reconbench_app/db/metadata.py`](file:///c:/Users/jainm/Desktop/reconbench/backend/reconbench_app/db/metadata.py) | Created in [`backend/migrations/versions/0009_review_audit.py`](file:///c:/Users/jainm/Desktop/reconbench/backend/migrations/versions/0009_review_audit.py)
- **Description:** Mutable pointer to the most recent reconciliation case for each invoice, caching effective status.

**Columns:**
| Column Name | Type | Nullable | Default | PK | Unique |
|---|---|---|---|---|---|
| `id` | `UUID` | NO | — | ✓ |  |
| `workspace_id` | `UUID` | NO | — |  |  |
| `invoice_id` | `UUID` | NO | — |  |  |
| `case_id` | `UUID` | NO | — |  |  |
| `run_id` | `UUID` | NO | — |  |  |
| `vendor_id` | `UUID` | YES | — |  |  |
| `invoice_date` | `DATE` | YES | — |  |  |
| `computed_status` | `VARCHAR(13)` | NO | — |  |  |
| `overlay` | `VARCHAR(8)` | YES | — |  |  |
| `effective_status` | `TEXT` | NO | — |  |  |
| `severity_rank` | `SMALLINT` | NO | — |  |  |
| `human_touched` | `BOOLEAN` | NO | `false` |  |  |
| `latest_action_id` | `UUID` | YES | — |  |  |
| `version` | `INTEGER` | NO | `1` |  |  |
| `updated_at` | `TIMESTAMP` | NO | `now()` |  |  |

**Foreign Keys:**
| Constraint Name | Local Column(s) | References | On Delete | On Update |
|---|---|---|---|---|
| `case_current_latest_action_id_fkey` | `latest_action_id` | `case_action`(`id`) | NO ACTION | NO ACTION |
| `case_current_run_id_fkey` | `run_id` | `recon_run`(`id`) | NO ACTION | NO ACTION |
| `case_current_vendor_id_fkey` | `vendor_id` | `vendor`(`id`) | NO ACTION | NO ACTION |
| `case_current_workspace_id_fkey` | `workspace_id` | `workspace`(`id`) | NO ACTION | NO ACTION |
| `case_current_case_id_fkey` | `case_id` | `recon_case`(`id`) | NO ACTION | NO ACTION |
| `case_current_invoice_id_fkey` | `invoice_id` | `document`(`id`) | NO ACTION | NO ACTION |

**Indexes:**
| Index Name | Columns | Unique |
|---|---|---|
| `case_current_run_ix` | `run_id` | NO |
| `case_current_list_ix` | `workspace_id`, `severity_rank`, `invoice_date`, `invoice_id` | NO |
| `case_current_vendor_ix` | `workspace_id`, `vendor_id`, `effective_status` | NO |
| `case_current_status_ix` | `workspace_id`, `effective_status`, `invoice_date` | NO |

**Check & Unique Constraints:**
| Constraint Name | Type | Expression / Details |
|---|---|---|
| `case_current_workspace_id_invoice_id_key` | `UniqueConstraint` | ``workspace_id`, `invoice_id`` |
| `case_current_effective_ck` | `CheckConstraint` | `effective_status = ANY (ARRAY['duplicate'::text, 'unlinked'::text, 'needs_review'::text, 'exception'::text, 'pending'::text, 'matched_flags'::text, 'matched'::text, 'approved'::text, 'on_hold'::text, 'rejected'::text])` |

---

#### Table: `case_action`
- **Origin / Declaration:** Declared in [`backend/reconbench_app/db/metadata.py`](file:///c:/Users/jainm/Desktop/reconbench/backend/reconbench_app/db/metadata.py) | Created in [`backend/migrations/versions/0009_review_audit.py`](file:///c:/Users/jainm/Desktop/reconbench/backend/migrations/versions/0009_review_audit.py)
- **Description:** Immutable log of human reviewer actions (approvals, holds, overrides, notes) applied to cases.

**Columns:**
| Column Name | Type | Nullable | Default | PK | Unique |
|---|---|---|---|---|---|
| `id` | `UUID` | NO | — | ✓ |  |
| `workspace_id` | `UUID` | NO | — |  |  |
| `invoice_id` | `UUID` | NO | — |  |  |
| `case_id` | `UUID` | YES | — |  |  |
| `action` | `VARCHAR(12)` | NO | — |  |  |
| `reason` | `TEXT` | YES | — |  |  |
| `note` | `TEXT` | YES | — |  |  |
| `link_id` | `UUID` | YES | — |  |  |
| `actor_id` | `UUID` | NO | — |  |  |
| `actor_role` | `VARCHAR(12)` | NO | — |  |  |
| `computed_status` | `VARCHAR(13)` | YES | — |  |  |
| `reason_codes` | `ARRAY` | NO | `'{}'::text[]` |  |  |
| `input_fingerprint` | `DOMAIN` | YES | — |  |  |
| `bulk_id` | `UUID` | YES | — |  |  |
| `occurred_at` | `TIMESTAMP` | NO | `clock_timestamp()` |  |  |

**Foreign Keys:**
| Constraint Name | Local Column(s) | References | On Delete | On Update |
|---|---|---|---|---|
| `case_action_invoice_id_fkey` | `invoice_id` | `document`(`id`) | NO ACTION | NO ACTION |
| `case_action_link_id_fkey` | `link_id` | `link`(`id`) | NO ACTION | NO ACTION |
| `case_action_workspace_id_fkey` | `workspace_id` | `workspace`(`id`) | NO ACTION | NO ACTION |
| `case_action_actor_id_fkey` | `actor_id` | `app_user`(`id`) | NO ACTION | NO ACTION |
| `case_action_case_id_fkey` | `case_id` | `recon_case`(`id`) | NO ACTION | NO ACTION |

**Indexes:**
| Index Name | Columns | Unique |
|---|---|---|
| `case_action_actor_ix` | `actor_id`, `occurred_at` | NO |
| `case_action_bulk_ix` | `bulk_id` | NO |
| `case_action_invoice_ix` | `invoice_id`, `occurred_at` | NO |

**Check & Unique Constraints:**
| Constraint Name | Type | Expression / Details |
|---|---|---|
| `case_action_link_ck` | `CheckConstraint` | `(action <> ALL (ARRAY['confirm_link'::action_type, 'change_link'::action_type])) OR link_id IS NOT NULL` |
| `case_action_note_ck` | `CheckConstraint` | `action <> 'note'::action_type OR length(btrim(COALESCE(note, ''::text))) > 0` |
| `case_action_approve_ck` | `CheckConstraint` | `action <> 'approve'::action_type OR length(btrim(COALESCE(reason, ''::text))) > 0` |
| `case_action_print_ck` | `CheckConstraint` | `(action <> ALL (ARRAY['approve'::action_type, 'hold'::action_type, 'reject'::action_type])) OR input_fingerprint IS NOT NULL` |

---

#### Table: `audit_log`
- **Origin / Declaration:** Declared in [`backend/reconbench_app/db/metadata.py`](file:///c:/Users/jainm/Desktop/reconbench/backend/reconbench_app/db/metadata.py) | Created in [`backend/migrations/versions/0009_review_audit.py`](file:///c:/Users/jainm/Desktop/reconbench/backend/migrations/versions/0009_review_audit.py)
- **Description:** Cryptographically chained, append-only, tamper-evident audit trail of all sensitive workspace mutations.

**Columns:**
| Column Name | Type | Nullable | Default | PK | Unique |
|---|---|---|---|---|---|
| `id` | `UUID` | NO | — | ✓ |  |
| `workspace_id` | `UUID` | NO | — |  |  |
| `seq` | `BIGINT` | NO | — |  |  |
| `actor_id` | `UUID` | YES | — |  |  |
| `actor_role` | `VARCHAR(12)` | YES | — |  |  |
| `action` | `TEXT` | NO | — |  |  |
| `target_type` | `TEXT` | NO | — |  |  |
| `target_id` | `UUID` | YES | — |  |  |
| `before_state` | `JSONB` | YES | — |  |  |
| `after_state` | `JSONB` | YES | — |  |  |
| `reason` | `TEXT` | YES | — |  |  |
| `occurred_at` | `TIMESTAMP` | NO | — |  |  |
| `prev_hash` | `DOMAIN` | YES | — |  |  |
| `row_hash` | `DOMAIN` | NO | — |  |  |

**Foreign Keys:**
| Constraint Name | Local Column(s) | References | On Delete | On Update |
|---|---|---|---|---|
| `audit_log_workspace_id_fkey` | `workspace_id` | `workspace`(`id`) | NO ACTION | NO ACTION |
| `audit_log_actor_id_fkey` | `actor_id` | `app_user`(`id`) | NO ACTION | NO ACTION |

**Indexes:**
| Index Name | Columns | Unique |
|---|---|---|
| `audit_log_chain_ix` | `workspace_id`, `seq` | NO |
| `audit_log_actor_ix` | `workspace_id`, `actor_id`, `seq` | NO |
| `audit_log_target_ix` | `workspace_id`, `target_type`, `target_id`, `seq` | NO |

**Check & Unique Constraints:**
| Constraint Name | Type | Expression / Details |
|---|---|---|
| `audit_log_seq_key` | `UniqueConstraint` | ``seq`` |

---

### 9. Exports & Reporting

#### Table: `export_file`
- **Origin / Declaration:** Declared in [`backend/reconbench_app/db/metadata.py`](file:///c:/Users/jainm/Desktop/reconbench/backend/reconbench_app/db/metadata.py) | Created in [`backend/migrations/versions/0010_export.py`](file:///c:/Users/jainm/Desktop/reconbench/backend/migrations/versions/0010_export.py)
- **Description:** Asynchronously generated Excel reports and exports, tracking build progress and S3 download links.

**Columns:**
| Column Name | Type | Nullable | Default | PK | Unique |
|---|---|---|---|---|---|
| `id` | `UUID` | NO | — | ✓ |  |
| `workspace_id` | `UUID` | NO | — |  |  |
| `run_id` | `UUID` | NO | — |  |  |
| `included_run_ids` | `ARRAY` | NO | `'{}'::uuid[]` |  |  |
| `filter` | `JSONB` | NO | — |  |  |
| `filter_hash` | `DOMAIN` | NO | — |  |  |
| `scope` | `TEXT` | NO | — |  |  |
| `as_of` | `TIMESTAMP` | NO | — |  |  |
| `status` | `VARCHAR(8)` | NO | `'queued'::export_status` |  |  |
| `sheets` | `ARRAY` | NO | `'{}'::text[]` |  |  |
| `case_count` | `INTEGER` | YES | — |  |  |
| `object_key` | `TEXT` | YES | — |  |  |
| `size_bytes` | `BIGINT` | YES | — |  |  |
| `error_code` | `TEXT` | YES | — |  |  |
| `error_message` | `TEXT` | YES | — |  |  |
| `job_id` | `BIGINT` | YES | — |  |  |
| `requested_by` | `UUID` | NO | — |  |  |
| `created_at` | `TIMESTAMP` | NO | `now()` |  |  |
| `built_at` | `TIMESTAMP` | YES | — |  |  |
| `expires_at` | `TIMESTAMP` | YES | — |  |  |
| `last_downloaded_at` | `TIMESTAMP` | YES | — |  |  |
| `download_count` | `INTEGER` | NO | `0` |  |  |
| `version` | `INTEGER` | NO | `1` |  |  |

**Foreign Keys:**
| Constraint Name | Local Column(s) | References | On Delete | On Update |
|---|---|---|---|---|
| `export_file_requested_by_fkey` | `requested_by` | `app_user`(`id`) | NO ACTION | NO ACTION |
| `export_file_run_id_fkey` | `run_id` | `recon_run`(`id`) | NO ACTION | NO ACTION |
| `export_file_workspace_id_fkey` | `workspace_id` | `workspace`(`id`) | NO ACTION | NO ACTION |

**Indexes:**
| Index Name | Columns | Unique |
|---|---|---|
| `export_file_expiry_ix` | `expires_at` | NO |
| `export_file_run_ix` | `run_id`, `filter_hash` | NO |

**Check & Unique Constraints:**
| Constraint Name | Type | Expression / Details |
|---|---|---|
| `export_file_scope_check` | `CheckConstraint` | `scope = ANY (ARRAY['filtered'::text, 'all'::text])` |
| `export_ready_ck` | `CheckConstraint` | `status <> 'ready'::export_status OR object_key IS NOT NULL AND expires_at IS NOT NULL` |

---

### 10. Operations, Queuing & Worker Coordination

#### Table: `idempotency_key`
- **Origin / Declaration:** Declared in [`backend/reconbench_app/db/metadata.py`](file:///c:/Users/jainm/Desktop/reconbench/backend/reconbench_app/db/metadata.py) | Created in [`backend/migrations/versions/0012_operations.py`](file:///c:/Users/jainm/Desktop/reconbench/backend/migrations/versions/0012_operations.py)
- **Description:** 24-hour cache storing API responses for repeated requests carrying an Idempotency-Key header.

**Columns:**
| Column Name | Type | Nullable | Default | PK | Unique |
|---|---|---|---|---|---|
| `id` | `UUID` | NO | — | ✓ |  |
| `workspace_id` | `UUID` | NO | — |  |  |
| `user_id` | `UUID` | NO | — |  |  |
| `idem_key` | `TEXT` | NO | — |  |  |
| `endpoint` | `TEXT` | NO | — |  |  |
| `request_hash` | `DOMAIN` | NO | — |  |  |
| `response_status` | `INTEGER` | YES | — |  |  |
| `response_body` | `JSONB` | YES | — |  |  |
| `resource_type` | `TEXT` | YES | — |  |  |
| `resource_id` | `UUID` | YES | — |  |  |
| `created_at` | `TIMESTAMP` | NO | `now()` |  |  |
| `expires_at` | `TIMESTAMP` | NO | — |  |  |

**Foreign Keys:**
| Constraint Name | Local Column(s) | References | On Delete | On Update |
|---|---|---|---|---|
| `idempotency_key_user_id_fkey` | `user_id` | `app_user`(`id`) | NO ACTION | NO ACTION |
| `idempotency_key_workspace_id_fkey` | `workspace_id` | `workspace`(`id`) | NO ACTION | NO ACTION |

**Indexes:**
| Index Name | Columns | Unique |
|---|---|---|
| `idempotency_key_expiry_ix` | `expires_at` | NO |

**Check & Unique Constraints:**
| Constraint Name | Type | Expression / Details |
|---|---|---|
| `idempotency_key_workspace_id_user_id_endpoint_idem_key_key` | `UniqueConstraint` | ``workspace_id`, `user_id`, `endpoint`, `idem_key`` |

---

#### Table: `processing_event`
- **Origin / Declaration:** Declared in [`backend/reconbench_app/db/metadata.py`](file:///c:/Users/jainm/Desktop/reconbench/backend/reconbench_app/db/metadata.py) | Created in [`backend/migrations/versions/0012_operations.py`](file:///c:/Users/jainm/Desktop/reconbench/backend/migrations/versions/0012_operations.py)
- **Description:** Diagnostic stage-by-stage event log tracking file processing through the ingestion pipeline.

**Columns:**
| Column Name | Type | Nullable | Default | PK | Unique |
|---|---|---|---|---|---|
| `id` | `UUID` | NO | — | ✓ |  |
| `workspace_id` | `UUID` | NO | — |  |  |
| `source_file_id` | `UUID` | YES | — |  |  |
| `document_id` | `UUID` | YES | — |  |  |
| `document_version_id` | `UUID` | YES | — |  |  |
| `stage` | `VARCHAR(15)` | NO | — |  |  |
| `outcome` | `VARCHAR(7)` | NO | — |  |  |
| `duration_ms` | `INTEGER` | YES | — |  |  |
| `parser_version` | `TEXT` | YES | — |  |  |
| `warning_codes` | `ARRAY` | NO | `'{}'::text[]` |  |  |
| `error_code` | `TEXT` | YES | — |  |  |
| `job_id` | `BIGINT` | YES | — |  |  |
| `detail` | `JSONB` | YES | — |  |  |
| `occurred_at` | `TIMESTAMP` | NO | `now()` |  |  |

**Foreign Keys:**
| Constraint Name | Local Column(s) | References | On Delete | On Update |
|---|---|---|---|---|
| `processing_event_source_file_id_fkey` | `source_file_id` | `source_file`(`id`) | NO ACTION | NO ACTION |
| `processing_event_workspace_id_fkey` | `workspace_id` | `workspace`(`id`) | NO ACTION | NO ACTION |
| `processing_event_document_id_fkey` | `document_id` | `document`(`id`) | NO ACTION | NO ACTION |
| `processing_event_document_version_id_fkey` | `document_version_id` | `document_version`(`id`) | NO ACTION | NO ACTION |

**Indexes:**
| Index Name | Columns | Unique |
|---|---|---|
| `processing_event_file_ix` | `source_file_id`, `occurred_at` | NO |
| `processing_event_err_ix` | `workspace_id`, `occurred_at` | NO |
| `processing_event_doc_ix` | `document_id`, `occurred_at` | NO |

**Check & Unique Constraints:**
| Constraint Name | Type | Expression / Details |
|---|---|---|
| `processing_event_target_ck` | `CheckConstraint` | `source_file_id IS NOT NULL OR document_id IS NOT NULL` |

---

#### Table: `dirty_scope`
- **Origin / Declaration:** Declared in [`backend/reconbench_app/db/metadata.py`](file:///c:/Users/jainm/Desktop/reconbench/backend/reconbench_app/db/metadata.py) | Created in [`backend/migrations/versions/0012_operations.py`](file:///c:/Users/jainm/Desktop/reconbench/backend/migrations/versions/0012_operations.py)
- **Description:** Dirty marking queue recording tenant entities needing background re-linking or ledger recomputation.

**Columns:**
| Column Name | Type | Nullable | Default | PK | Unique |
|---|---|---|---|---|---|
| `id` | `UUID` | NO | — | ✓ |  |
| `workspace_id` | `UUID` | NO | — |  |  |
| `scope_kind` | `VARCHAR(7)` | NO | — |  |  |
| `scope_id` | `UUID` | NO | — |  |  |
| `reason` | `TEXT` | NO | — |  |  |
| `mark_count` | `INTEGER` | NO | `1` |  |  |
| `first_marked_at` | `TIMESTAMP` | NO | `now()` |  |  |
| `last_marked_at` | `TIMESTAMP` | NO | `now()` |  |  |
| `claimed_at` | `TIMESTAMP` | YES | — |  |  |
| `processed_at` | `TIMESTAMP` | YES | — |  |  |

**Foreign Keys:**
| Constraint Name | Local Column(s) | References | On Delete | On Update |
|---|---|---|---|---|
| `dirty_scope_workspace_id_fkey` | `workspace_id` | `workspace`(`id`) | NO ACTION | NO ACTION |

**Indexes:**
| Index Name | Columns | Unique |
|---|---|---|
| `dirty_scope_work_ix` | `workspace_id`, `first_marked_at` | NO |
| `dirty_scope_open_uq` | `workspace_id`, `scope_kind`, `scope_id` | ✓ UNIQUE |

---

#### Table: `worker_control`
- **Origin / Declaration:** Declared in [`backend/reconbench_app/db/metadata.py`](file:///c:/Users/jainm/Desktop/reconbench/backend/reconbench_app/db/metadata.py) | Created in [`backend/migrations/versions/0016_worker_maintenance_fence.py`](file:///c:/Users/jainm/Desktop/reconbench/backend/migrations/versions/0016_worker_maintenance_fence.py)
- **Description:** Global singleton holding maintenance pause flags to coordinate graceful worker drains and updates.

**Columns:**
| Column Name | Type | Nullable | Default | PK | Unique |
|---|---|---|---|---|---|
| `control_id` | `SMALLINT` | NO | `1` | ✓ |  |
| `paused` | `BOOLEAN` | NO | `false` |  |  |
| `updated_at` | `TIMESTAMP` | NO | `now()` |  |  |

**Foreign Keys:** None.

**Check & Unique Constraints:**
| Constraint Name | Type | Expression / Details |
|---|---|---|
| `worker_control_singleton_ck` | `CheckConstraint` | `control_id = 1` |

---

### 11. AI Assistance, Consensus & Provider Operations

#### Table: `secret`
- **Origin / Declaration:** Declared in [`backend/reconbench_app/db/metadata.py`](file:///c:/Users/jainm/Desktop/reconbench/backend/reconbench_app/db/metadata.py) | Created in [`backend/migrations/versions/0011_ai_assist.py`](file:///c:/Users/jainm/Desktop/reconbench/backend/migrations/versions/0011_ai_assist.py)
- **Description:** Encrypted cryptographic key storage (e.g. AI API keys) sealed with workspace public keys.

**Columns:**
| Column Name | Type | Nullable | Default | PK | Unique |
|---|---|---|---|---|---|
| `id` | `UUID` | NO | — | ✓ |  |
| `workspace_id` | `UUID` | NO | — |  |  |
| `purpose` | `TEXT` | NO | — |  |  |
| `ciphertext` | `BYTEA` | NO | — |  |  |
| `nonce` | `BYTEA` | NO | — |  |  |
| `key_id` | `TEXT` | NO | — |  |  |
| `key_hint` | `TEXT` | YES | — |  |  |
| `expires_at` | `TIMESTAMP` | YES | — |  |  |
| `created_by` | `UUID` | NO | — |  |  |
| `created_at` | `TIMESTAMP` | NO | `now()` |  |  |
| `rotated_at` | `TIMESTAMP` | YES | — |  |  |
| `session_id` | `UUID` | YES | — |  |  |

**Foreign Keys:**
| Constraint Name | Local Column(s) | References | On Delete | On Update |
|---|---|---|---|---|
| `secret_session_fkey` | `workspace_id`, `session_id`, `created_by` | `session`(`workspace_id`, `id`, `user_id`) | NO ACTION | NO ACTION |
| `secret_workspace_id_fkey` | `workspace_id` | `workspace`(`id`) | NO ACTION | NO ACTION |
| `secret_created_by_fkey` | `created_by` | `app_user`(`id`) | NO ACTION | NO ACTION |

**Indexes:**
| Index Name | Columns | Unique |
|---|---|---|
| `secret_expiry_ix` | `expires_at` | NO |
| `secret_session_ix` | `session_id` | NO |

**Check & Unique Constraints:**
| Constraint Name | Type | Expression / Details |
|---|---|---|
| `secret_session_binding_ck` | `CheckConstraint` | `(session_id IS NULL) = (expires_at IS NULL)` |
| `secret_purpose_check` | `CheckConstraint` | `purpose = 'ai_api_key'::text` |

---

#### Table: `ai_setting`
- **Origin / Declaration:** Declared in [`backend/reconbench_app/db/metadata.py`](file:///c:/Users/jainm/Desktop/reconbench/backend/reconbench_app/db/metadata.py) | Created in [`backend/migrations/versions/0011_ai_assist.py`](file:///c:/Users/jainm/Desktop/reconbench/backend/migrations/versions/0011_ai_assist.py)
- **Description:** Workspace-level AI configuration controlling enabled providers, models, modes, and monthly USD caps.

**Columns:**
| Column Name | Type | Nullable | Default | PK | Unique |
|---|---|---|---|---|---|
| `id` | `UUID` | NO | — | ✓ |  |
| `workspace_id` | `UUID` | NO | — |  |  |
| `mode` | `VARCHAR(11)` | NO | `'rules_only'::ai_mode` |  |  |
| `provider` | `VARCHAR(6)` | YES | — |  |  |
| `model` | `TEXT` | YES | — |  |  |
| `budget_cap_usd` | `NUMERIC(12, 4)` | YES | — |  |  |
| `key_storage` | `VARCHAR(7)` | NO | `'session'::ai_key_storage` |  |  |
| `key_secret_id` | `UUID` | YES | — |  |  |
| `consent_given` | `BOOLEAN` | NO | `false` |  |  |
| `consent_by` | `UUID` | YES | — |  |  |
| `consent_at` | `TIMESTAMP` | YES | — |  |  |
| `consent_text_version` | `TEXT` | YES | — |  |  |
| `redaction_enabled` | `BOOLEAN` | NO | `true` |  |  |
| `auto_accept_ai_links` | `BOOLEAN` | NO | `false` |  |  |
| `auto_accept_threshold` | `DOMAIN` | YES | — |  |  |
| `status_code` | `TEXT` | NO | `'RULES_ONLY'::text` |  |  |
| `last_test_at` | `TIMESTAMP` | YES | — |  |  |
| `last_test_ok` | `BOOLEAN` | YES | — |  |  |
| `updated_by` | `UUID` | YES | — |  |  |
| `updated_at` | `TIMESTAMP` | NO | `now()` |  |  |
| `version` | `INTEGER` | NO | `1` |  |  |
| `consent_fingerprint` | `DOMAIN` | YES | — |  |  |
| `vision_enabled` | `BOOLEAN` | NO | `false` |  |  |
| `auto_verify_field_types` | `ARRAY` | NO | `'{}'::text[]` |  |  |
| `reader_strategy` | `VARCHAR(6)` | NO | `'off'::ai_reader_strategy` |  |  |
| `primary_reader` | `VARCHAR(6)` | YES | — |  |  |
| `extraction_provider` | `VARCHAR(6)` | YES | — |  |  |
| `assist_provider` | `VARCHAR(6)` | YES | — |  |  |
| `shadow_provider` | `VARCHAR(6)` | YES | — |  |  |
| `allow_provider_fallback` | `BOOLEAN` | NO | `false` |  |  |
| `apply_mode` | `VARCHAR(7)` | NO | `'suggest'::ai_apply_mode` |  |  |
| `scanned_invoice_reader` | `TEXT` | NO | `'rules'::text` |  |  |

**Foreign Keys:**
| Constraint Name | Local Column(s) | References | On Delete | On Update |
|---|---|---|---|---|
| `ai_setting_workspace_id_fkey` | `workspace_id` | `workspace`(`id`) | NO ACTION | NO ACTION |
| `ai_setting_consent_by_fkey` | `consent_by` | `app_user`(`id`) | NO ACTION | NO ACTION |
| `ai_setting_key_secret_id_fkey` | `key_secret_id` | `secret`(`id`) | NO ACTION | NO ACTION |
| `ai_setting_updated_by_fkey` | `updated_by` | `app_user`(`id`) | NO ACTION | NO ACTION |

**Check & Unique Constraints:**
| Constraint Name | Type | Expression / Details |
|---|---|---|
| `ai_setting_budget_cap_usd_check` | `CheckConstraint` | `budget_cap_usd IS NULL OR budget_cap_usd >= 0::numeric` |
| `ai_setting_auto_ck` | `CheckConstraint` | `NOT auto_accept_ai_links OR auto_accept_threshold IS NOT NULL` |
| `ai_setting_scanned_invoice_reader_ck` | `CheckConstraint` | `scanned_invoice_reader IN ('rules', 'ai')` |
| `ai_setting_mode_ck` | `CheckConstraint` | `mode = 'rules_only'::ai_mode OR consent_given AND provider IS NOT NULL AND model IS NOT NULL` |
| `ai_setting_workspace_id_key` | `UniqueConstraint` | ``workspace_id`` |
| `ai_setting_auto_verify_field_types_ck` | `CheckConstraint` | `auto_verify_field_types <@ ARRAY['doc_date'::text, 'doc_no'::text, 'gstin'::text, 'line_amount'::text, 'reference'::text] AND cardinality(auto_verify_field_types) <= 5` |
| `ai_setting_consent_ck` | `CheckConstraint` | `NOT consent_given OR (consent_fingerprint IS NOT NULL AND consent_by IS NOT NULL AND consent_at IS NOT NULL AND consent_text_version IS NOT NULL)` |
| `ai_setting_reader_strategy_ck` | `CheckConstraint` | `(reader_strategy = 'off'::ai_reader_strategy) = (primary_reader IS NULL)` |

---

#### Table: `ai_cache`
- **Origin / Declaration:** Declared in [`backend/reconbench_app/db/metadata.py`](file:///c:/Users/jainm/Desktop/reconbench/backend/reconbench_app/db/metadata.py) | Created in [`backend/migrations/versions/0011_ai_assist.py`](file:///c:/Users/jainm/Desktop/reconbench/backend/migrations/versions/0011_ai_assist.py)
- **Description:** Content-addressed cache of structured LLM prompt responses keyed by document hash and prompt template.

**Columns:**
| Column Name | Type | Nullable | Default | PK | Unique |
|---|---|---|---|---|---|
| `id` | `UUID` | NO | — | ✓ |  |
| `workspace_id` | `UUID` | NO | — |  |  |
| `cache_key` | `DOMAIN` | NO | — |  |  |
| `hook` | `VARCHAR(10)` | NO | — |  |  |
| `model` | `TEXT` | NO | — |  |  |
| `prompt_version` | `TEXT` | NO | — |  |  |
| `document_hash` | `DOMAIN` | YES | — |  |  |
| `response` | `JSONB` | NO | — |  |  |
| `hit_count` | `INTEGER` | NO | `0` |  |  |
| `created_at` | `TIMESTAMP` | NO | `now()` |  |  |
| `last_hit_at` | `TIMESTAMP` | YES | — |  |  |
| `provider` | `VARCHAR(6)` | YES | — |  |  |
| `schema_version` | `TEXT` | YES | — |  |  |
| `reader_params` | `JSONB` | YES | — |  |  |

**Foreign Keys:**
| Constraint Name | Local Column(s) | References | On Delete | On Update |
|---|---|---|---|---|
| `ai_cache_workspace_id_fkey` | `workspace_id` | `workspace`(`id`) | NO ACTION | NO ACTION |

**Check & Unique Constraints:**
| Constraint Name | Type | Expression / Details |
|---|---|---|
| `ai_cache_reader_params_ck` | `CheckConstraint` | `(reader_params IS NULL) OR (jsonb_typeof(reader_params) = 'object'::text)` |
| `ai_cache_workspace_id_cache_key_key` | `UniqueConstraint` | ``workspace_id`, `cache_key`` |
| `ai_cache_schema_version_ck` | `CheckConstraint` | `(schema_version IS NULL) OR ((length(schema_version) >= 1) AND (length(schema_version) <= 64))` |

---

#### Table: `ai_call_log`
- **Origin / Declaration:** Declared in [`backend/reconbench_app/db/metadata.py`](file:///c:/Users/jainm/Desktop/reconbench/backend/reconbench_app/db/metadata.py) | Created in [`backend/migrations/versions/0011_ai_assist.py`](file:///c:/Users/jainm/Desktop/reconbench/backend/migrations/versions/0011_ai_assist.py)
- **Description:** Telemetry log tracking model calls, token counts, latency, and costs (excluding document payload text).

**Columns:**
| Column Name | Type | Nullable | Default | PK | Unique |
|---|---|---|---|---|---|
| `id` | `UUID` | NO | — | ✓ |  |
| `workspace_id` | `UUID` | NO | — |  |  |
| `run_id` | `UUID` | YES | — |  |  |
| `document_id` | `UUID` | YES | — |  |  |
| `document_version_id` | `UUID` | YES | — |  |  |
| `hook` | `VARCHAR(10)` | NO | — |  |  |
| `provider` | `VARCHAR(6)` | NO | — |  |  |
| `model` | `TEXT` | NO | — |  |  |
| `prompt_version` | `TEXT` | NO | — |  |  |
| `input_hash` | `DOMAIN` | NO | — |  |  |
| `outcome` | `VARCHAR(14)` | NO | — |  |  |
| `error_code` | `TEXT` | YES | — |  |  |
| `redacted` | `BOOLEAN` | NO | — |  |  |
| `tokens_in` | `INTEGER` | YES | — |  |  |
| `tokens_out` | `INTEGER` | YES | — |  |  |
| `cost_usd` | `NUMERIC(12, 6)` | YES | — |  |  |
| `latency_ms` | `INTEGER` | YES | — |  |  |
| `job_id` | `BIGINT` | YES | — |  |  |
| `created_at` | `TIMESTAMP` | NO | `now()` |  |  |
| `ai_request_id` | `UUID` | YES | — |  |  |
| `tokens_thought` | `INTEGER` | YES | — |  |  |

**Foreign Keys:**
| Constraint Name | Local Column(s) | References | On Delete | On Update |
|---|---|---|---|---|
| `ai_call_log_ai_request_id_fkey` | `ai_request_id` | `ai_request`(`id`) | NO ACTION | NO ACTION |
| `ai_call_log_document_id_fkey` | `document_id` | `document`(`id`) | NO ACTION | NO ACTION |
| `ai_call_log_document_version_id_fkey` | `document_version_id` | `document_version`(`id`) | NO ACTION | NO ACTION |
| `ai_call_log_run_id_fkey` | `run_id` | `recon_run`(`id`) | NO ACTION | NO ACTION |
| `ai_call_log_workspace_id_fkey` | `workspace_id` | `workspace`(`id`) | NO ACTION | NO ACTION |

**Indexes:**
| Index Name | Columns | Unique |
|---|---|---|
| `ai_call_log_doc_ix` | `document_id` | NO |
| `ai_call_log_time_ix` | `workspace_id`, `created_at` | NO |
| `ai_call_log_request_ix` | `ai_request_id` | NO |
| `ai_call_log_run_ix` | `run_id` | NO |

**Check & Unique Constraints:**
| Constraint Name | Type | Expression / Details |
|---|---|---|
| `ai_call_log_tokens_thought_ck` | `CheckConstraint` | `tokens_thought IS NULL OR tokens_thought >= 0` |

---

#### Table: `ai_request`
- **Origin / Declaration:** Declared in [`backend/reconbench_app/db/metadata.py`](file:///c:/Users/jainm/Desktop/reconbench/backend/reconbench_app/db/metadata.py) | Created in [`backend/migrations/versions/0017_ai_assist_ledger.py`](file:///c:/Users/jainm/Desktop/reconbench/backend/migrations/versions/0017_ai_assist_ledger.py)
- **Description:** Background job queue records tracking asynchronous AI worker tasks and token budget reservations.

**Columns:**
| Column Name | Type | Nullable | Default | PK | Unique |
|---|---|---|---|---|---|
| `id` | `UUID` | NO | — | ✓ |  |
| `workspace_id` | `UUID` | NO | — |  |  |
| `call_kind` | `TEXT` | NO | — |  |  |
| `hook` | `VARCHAR(10)` | YES | — |  |  |
| `mode` | `VARCHAR(11)` | NO | — |  |  |
| `subject_type` | `TEXT` | NO | — |  |  |
| `subject_id` | `UUID` | YES | — |  |  |
| `subject_version` | `TEXT` | NO | — |  |  |
| `run_id` | `UUID` | YES | — |  |  |
| `operation_key` | `TEXT` | NO | — |  |  |
| `requested_by` | `UUID` | YES | — |  |  |
| `settings_version` | `INTEGER` | NO | — |  |  |
| `consent_fingerprint` | `DOMAIN` | YES | — |  |  |
| `provider` | `VARCHAR(6)` | NO | — |  |  |
| `model` | `TEXT` | NO | — |  |  |
| `prompt_version` | `TEXT` | NO | — |  |  |
| `schema_version` | `TEXT` | NO | — |  |  |
| `redaction_version` | `TEXT` | NO | — |  |  |
| `request_key` | `DOMAIN` | NO | — |  |  |
| `cache_key` | `DOMAIN` | YES | — |  |  |
| `attempt_no` | `INTEGER` | NO | `1` |  |  |
| `request_state` | `TEXT` | NO | `'queued'::text` |  |  |
| `apply_outcome` | `TEXT` | NO | `'pending'::text` |  |  |
| `skip_code` | `TEXT` | YES | — |  |  |
| `error_code` | `TEXT` | YES | — |  |  |
| `reserved_input_tokens` | `INTEGER` | NO | `0` |  |  |
| `reserved_output_tokens` | `INTEGER` | NO | `0` |  |  |
| `reservation_is_estimate` | `BOOLEAN` | NO | `true` |  |  |
| `reserved_usd` | `NUMERIC(12, 6)` | YES | — |  |  |
| `price_version` | `TEXT` | YES | — |  |  |
| `tokens_input` | `INTEGER` | YES | — |  |  |
| `tokens_output` | `INTEGER` | YES | — |  |  |
| `tokens_thought` | `INTEGER` | YES | — |  |  |
| `usage_known` | `BOOLEAN` | NO | `false` |  |  |
| `actual_usd` | `NUMERIC(12, 6)` | YES | — |  |  |
| `ai_cache_id` | `UUID` | YES | — |  |  |
| `job_id` | `BIGINT` | YES | — |  |  |
| `lease_expires_at` | `TIMESTAMP` | YES | — |  |  |
| `created_at` | `TIMESTAMP` | NO | `now()` |  |  |
| `reserved_at` | `TIMESTAMP` | YES | — |  |  |
| `sent_at` | `TIMESTAMP` | YES | — |  |  |
| `finished_at` | `TIMESTAMP` | YES | — |  |  |
| `acknowledged_by` | `UUID` | YES | — |  |  |
| `acknowledged_at` | `TIMESTAMP` | YES | — |  |  |
| `reader_params` | `JSONB` | NO | `'{}'::jsonb` |  |  |
| `shadow` | `BOOLEAN` | NO | `false` |  |  |

**Foreign Keys:**
| Constraint Name | Local Column(s) | References | On Delete | On Update |
|---|---|---|---|---|
| `ai_request_run_id_fkey` | `run_id` | `recon_run`(`id`) | NO ACTION | NO ACTION |
| `ai_request_workspace_id_fkey` | `workspace_id` | `workspace`(`id`) | NO ACTION | NO ACTION |
| `ai_request_acknowledged_by_fkey` | `acknowledged_by` | `app_user`(`id`) | NO ACTION | NO ACTION |
| `ai_request_ai_cache_id_fkey` | `ai_cache_id` | `ai_cache`(`id`) | SET NULL | NO ACTION |
| `ai_request_requested_by_fkey` | `requested_by` | `app_user`(`id`) | NO ACTION | NO ACTION |

**Indexes:**
| Index Name | Columns | Unique |
|---|---|---|
| `ai_request_cache_ix` | `workspace_id`, `cache_key` | NO |
| `ai_request_window_ix` | `workspace_id`, `reserved_at` | NO |
| `ai_request_live_uq` | `workspace_id`, `request_key` | ✓ UNIQUE |
| `ai_request_operation_ix` | `workspace_id`, `operation_key` | NO |
| `ai_request_subject_ix` | `workspace_id`, `subject_type`, `subject_id` | NO |
| `ai_request_inflight_ix` | `workspace_id` | NO |
| `ai_request_run_ix` | `run_id` | NO |
| `ai_request_sweep_ix` | `request_state`, `lease_expires_at` | NO |

**Check & Unique Constraints:**
| Constraint Name | Type | Expression / Details |
|---|---|---|
| `ai_request_sent_ck` | `CheckConstraint` | `(request_state = ANY (ARRAY['sending'::text, 'succeeded'::text, 'failed'::text, 'uncertain'::text])) = (sent_at IS NOT NULL)` |
| `ai_request_finished_ck` | `CheckConstraint` | `(request_state = ANY (ARRAY['succeeded'::text, 'failed'::text, 'uncertain'::text, 'released'::text, 'skipped'::text])) = (finished_at IS NOT NULL)` |
| `ai_request_call_kind_ck` | `CheckConstraint` | `call_kind = ANY (ARRAY['hook'::text, 'provider_test'::text, 'synthetic_smoke'::text])` |
| `ai_request_skip_ck` | `CheckConstraint` | `(request_state = 'skipped'::text) = (skip_code IS NOT NULL)` |
| `ai_request_error_ck` | `CheckConstraint` | `(request_state <> ALL (ARRAY['failed'::text, 'uncertain'::text])) OR (error_code IS NOT NULL)` |
| `ai_request_hook_ck` | `CheckConstraint` | `((call_kind = 'hook'::text) = (hook IS NOT NULL)) AND ((hook IS NULL) OR (hook <> 'h5_explain'::ai_hook))` |
| `ai_request_tokens_ck` | `CheckConstraint` | `reserved_input_tokens >= 0 AND reserved_output_tokens >= 0 AND (tokens_input IS NULL OR tokens_input >= 0) AND (tokens_output IS NULL OR tokens_output >= 0) AND (tokens_thought IS NULL OR tokens_thought >= 0)` |
| `ai_request_mode_ck` | `CheckConstraint` | `(call_kind <> 'hook'::text) OR (mode <> 'rules_only'::ai_mode)` |
| `ai_request_reader_params_ck` | `CheckConstraint` | `jsonb_typeof(reader_params) = 'object'::text` |
| `ai_request_consent_ck` | `CheckConstraint` | `(call_kind <> 'hook'::text) OR (consent_fingerprint IS NOT NULL)` |
| `ai_request_shadow_ck` | `CheckConstraint` | `(NOT shadow) OR (hook = 'h6_vision'::ai_hook)` |
| `ai_request_subject_type_ck` | `CheckConstraint` | `subject_type = ANY (ARRAY['document_version'::text, 'recon_line_batch'::text, 'link_resolution'::text, 'vendor_merge_suggestion'::text, 'fixture'::text])` |
| `ai_request_usage_ck` | `CheckConstraint` | `(NOT usage_known) OR (tokens_input IS NOT NULL AND tokens_output IS NOT NULL)` |
| `ai_request_subject_ck` | `CheckConstraint` | `(subject_type = 'fixture'::text) = (subject_id IS NULL)` |
| `ai_request_usd_ck` | `CheckConstraint` | `(reserved_usd IS NULL OR reserved_usd >= 0) AND (actual_usd IS NULL OR actual_usd >= 0) AND ((reserved_usd IS NULL AND actual_usd IS NULL) OR price_version IS NOT NULL)` |
| `ai_request_text_len_ck` | `CheckConstraint` | `length(subject_version) BETWEEN 1 AND 200 AND length(operation_key) BETWEEN 1 AND 200 AND length(model) BETWEEN 1 AND 200 AND length(prompt_version) BETWEEN 1 AND 64 AND length(schema_version) BETWEEN 1 AND 64 AND length(redaction_version) BETWEEN 1 AND 64 AND (skip_code IS NULL OR length(skip_code) BETWEEN 1 AND 64) AND (error_code IS NULL OR length(error_code) BETWEEN 1 AND 64) AND (price_version IS NULL OR length(price_version) BETWEEN 1 AND 64)` |
| `ai_request_ack_ck` | `CheckConstraint` | `((acknowledged_by IS NULL) = (acknowledged_at IS NULL)) AND (acknowledged_at IS NULL OR request_state = 'uncertain'::text)` |
| `ai_request_attempt_ck` | `CheckConstraint` | `attempt_no >= 1` |
| `ai_request_state_ck` | `CheckConstraint` | `request_state = ANY (ARRAY['queued'::text, 'reserved'::text, 'sending'::text, 'succeeded'::text, 'failed'::text, 'uncertain'::text, 'released'::text, 'skipped'::text])` |
| `ai_request_apply_ck` | `CheckConstraint` | `apply_outcome = ANY (ARRAY['pending'::text, 'applied'::text, 'discarded_stale'::text, 'discarded_revoked'::text, 'discarded_invalid'::text, 'not_applicable'::text])` |
| `ai_request_workspace_id_request_key_attempt_no_key` | `UniqueConstraint` | ``workspace_id`, `request_key`, `attempt_no`` |
| `ai_request_applied_ck` | `CheckConstraint` | `(apply_outcome <> 'applied'::text) OR (request_state = 'succeeded'::text)` |
| `ai_request_reserved_ck` | `CheckConstraint` | `(request_state = ANY (ARRAY['queued'::text, 'skipped'::text])) = (reserved_at IS NULL)` |

---

#### Table: `ai_worker_heartbeat`
- **Origin / Declaration:** Declared in [`backend/reconbench_app/db/metadata.py`](file:///c:/Users/jainm/Desktop/reconbench/backend/reconbench_app/db/metadata.py) | Created in [`backend/migrations/versions/0017_ai_assist_ledger.py`](file:///c:/Users/jainm/Desktop/reconbench/backend/migrations/versions/0017_ai_assist_ledger.py)
- **Description:** Global singleton tracking dedicated AI worker process health, active task counts, and heartbeat.

**Columns:**
| Column Name | Type | Nullable | Default | PK | Unique |
|---|---|---|---|---|---|
| `worker_role` | `TEXT` | NO | — | ✓ |  |
| `instance` | `TEXT` | NO | — |  |  |
| `started_at` | `TIMESTAMP` | NO | `now()` |  |  |
| `last_seen_at` | `TIMESTAMP` | NO | `now()` |  |  |

**Foreign Keys:** None.

**Check & Unique Constraints:**
| Constraint Name | Type | Expression / Details |
|---|---|---|
| `ai_worker_heartbeat_role_ck` | `CheckConstraint` | `worker_role = 'ai'::text` |
| `ai_worker_heartbeat_instance_ck` | `CheckConstraint` | `length(instance) BETWEEN 1 AND 200` |

---

#### Table: `ai_line_opinion`
- **Origin / Declaration:** Declared in [`backend/reconbench_app/db/metadata.py`](file:///c:/Users/jainm/Desktop/reconbench/backend/reconbench_app/db/metadata.py) | Created in [`backend/migrations/versions/0017_ai_assist_ledger.py`](file:///c:/Users/jainm/Desktop/reconbench/backend/migrations/versions/0017_ai_assist_ledger.py)
- **Description:** Append-only AI advisory opinions on case line match discrepancies and item classification.

**Columns:**
| Column Name | Type | Nullable | Default | PK | Unique |
|---|---|---|---|---|---|
| `id` | `UUID` | NO | — | ✓ |  |
| `workspace_id` | `UUID` | NO | — |  |  |
| `run_id` | `UUID` | NO | — |  |  |
| `recon_line_result_id` | `UUID` | NO | — |  |  |
| `invoice_line_id` | `UUID` | NO | — |  |  |
| `po_doc_line_id` | `UUID` | NO | — |  |  |
| `ai_request_id` | `UUID` | NO | — |  |  |
| `ai_call_id` | `UUID` | NO | — |  |  |
| `opinion` | `VARCHAR(9)` | NO | — |  |  |
| `reason` | `TEXT` | NO | — |  |  |
| `model` | `TEXT` | NO | — |  |  |
| `prompt_version` | `TEXT` | NO | — |  |  |
| `created_at` | `TIMESTAMP` | NO | `now()` |  |  |

**Foreign Keys:**
| Constraint Name | Local Column(s) | References | On Delete | On Update |
|---|---|---|---|---|
| `ai_line_opinion_po_doc_line_id_fkey` | `po_doc_line_id` | `doc_line`(`id`) | NO ACTION | NO ACTION |
| `ai_line_opinion_recon_line_result_id_fkey` | `recon_line_result_id` | `recon_line_result`(`id`) | NO ACTION | NO ACTION |
| `ai_line_opinion_run_id_fkey` | `run_id` | `recon_run`(`id`) | NO ACTION | NO ACTION |
| `ai_line_opinion_ai_call_id_fkey` | `ai_call_id` | `ai_call_log`(`id`) | NO ACTION | NO ACTION |
| `ai_line_opinion_workspace_id_fkey` | `workspace_id` | `workspace`(`id`) | NO ACTION | NO ACTION |
| `ai_line_opinion_ai_request_id_fkey` | `ai_request_id` | `ai_request`(`id`) | NO ACTION | NO ACTION |
| `ai_line_opinion_invoice_line_id_fkey` | `invoice_line_id` | `doc_line`(`id`) | NO ACTION | NO ACTION |

**Indexes:**
| Index Name | Columns | Unique |
|---|---|---|
| `ai_line_opinion_run_ix` | `run_id` | NO |

**Check & Unique Constraints:**
| Constraint Name | Type | Expression / Details |
|---|---|---|
| `ai_line_opinion_reason_ck` | `CheckConstraint` | `length(reason) BETWEEN 1 AND 300` |
| `ai_line_opinion_lines_ck` | `CheckConstraint` | `invoice_line_id <> po_doc_line_id` |
| `ai_line_opinion_workspace_id_recon_line_result_id_key` | `UniqueConstraint` | ``workspace_id`, `recon_line_result_id`` |

---

#### Table: `consensus_run`
- **Origin / Declaration:** Declared in [`backend/reconbench_app/db/metadata.py`](file:///c:/Users/jainm/Desktop/reconbench/backend/reconbench_app/db/metadata.py) | Created in [`backend/migrations/versions/0021_consensus.py`](file:///c:/Users/jainm/Desktop/reconbench/backend/migrations/versions/0021_consensus.py)
- **Description:** Dark consensus benchmark executions comparing multiple readers (rules OCR vs vision LLM) across fields.

**Columns:**
| Column Name | Type | Nullable | Default | PK | Unique |
|---|---|---|---|---|---|
| `id` | `UUID` | NO | — | ✓ |  |
| `workspace_id` | `UUID` | NO | — |  |  |
| `document_version_id` | `UUID` | NO | — |  |  |
| `ai_request_id` | `UUID` | NO | — |  |  |
| `ai_call_id` | `UUID` | NO | — |  |  |
| `consensus_version` | `TEXT` | NO | — |  |  |
| `status` | `TEXT` | NO | `'queued'` |  |  |
| `summary` | `JSONB` | YES | — |  |  |
| `error_code` | `TEXT` | YES | — |  |  |
| `result_version_id` | `UUID` | YES | — |  |  |
| `created_at` | `TIMESTAMP` | NO | `now()` |  |  |
| `finished_at` | `TIMESTAMP` | YES | — |  |  |

**Foreign Keys:**
| Constraint Name | Local Column(s) | References | On Delete | On Update |
|---|---|---|---|---|
| `consensus_run_document_version_id_fkey` | `document_version_id` | `document_version`(`id`) | NO ACTION | NO ACTION |
| `consensus_run_result_version_id_fkey` | `result_version_id` | `document_version`(`id`) | NO ACTION | NO ACTION |
| `consensus_run_ai_request_id_fkey` | `ai_request_id` | `ai_request`(`id`) | NO ACTION | NO ACTION |
| `consensus_run_ai_call_id_fkey` | `ai_call_id` | `ai_call_log`(`id`) | NO ACTION | NO ACTION |
| `consensus_run_workspace_id_fkey` | `workspace_id` | `workspace`(`id`) | NO ACTION | NO ACTION |

**Indexes:**
| Index Name | Columns | Unique |
|---|---|---|
| `consensus_run_version_ix` | `workspace_id`, `document_version_id`, `created_at` | NO |

**Check & Unique Constraints:**
| Constraint Name | Type | Expression / Details |
|---|---|---|
| `consensus_run_error_ck` | `CheckConstraint` | `(status = 'failed'::text) = (error_code IS NOT NULL)` |
| `consensus_run_finished_ck` | `CheckConstraint` | `(status = 'queued'::text) = (finished_at IS NULL)` |
| `consensus_run_summary_ck` | `CheckConstraint` | `(status = 'succeeded'::text) = (summary IS NOT NULL)` |
| `consensus_run_workspace_request_key` | `UniqueConstraint` | ``workspace_id`, `ai_request_id`` |
| `consensus_run_status_ck` | `CheckConstraint` | `status = ANY (ARRAY['queued'::text, 'succeeded'::text, 'stale'::text, 'failed'::text])` |

---

#### Table: `consensus_decision`
- **Origin / Declaration:** Declared in [`backend/reconbench_app/db/metadata.py`](file:///c:/Users/jainm/Desktop/reconbench/backend/reconbench_app/db/metadata.py) | Created in [`backend/migrations/versions/0021_consensus.py`](file:///c:/Users/jainm/Desktop/reconbench/backend/migrations/versions/0021_consensus.py)
- **Description:** Field-level consensus determinations recording agreement or arbitrator decisions between readers.

**Columns:**
| Column Name | Type | Nullable | Default | PK | Unique |
|---|---|---|---|---|---|
| `id` | `UUID` | NO | — | ✓ |  |
| `workspace_id` | `UUID` | NO | — |  |  |
| `consensus_run_id` | `UUID` | NO | — |  |  |
| `document_version_id` | `UUID` | NO | — |  |  |
| `field_key` | `TEXT` | NO | — |  |  |
| `scope` | `TEXT` | NO | — |  |  |
| `line_no` | `INTEGER` | YES | — |  |  |
| `field_name` | `TEXT` | NO | — |  |  |
| `field_type` | `TEXT` | YES | — |  |  |
| `trust_level` | `TEXT` | NO | — |  |  |
| `decision_rule` | `TEXT` | NO | — |  |  |
| `reason` | `TEXT` | NO | — |  |  |
| `readings` | `JSONB` | NO | — |  |  |
| `supporting` | `ARRAY` | NO | `'{}'::text[]` |  |  |
| `crop` | `JSONB` | YES | — |  |  |
| `failed_validators` | `ARRAY` | NO | `'{}'::text[]` |  |  |
| `auto_verified` | `BOOLEAN` | NO | `false` |  |  |
| `reopened` | `BOOLEAN` | NO | `false` |  |  |
| `created_at` | `TIMESTAMP` | NO | `now()` |  |  |

**Foreign Keys:**
| Constraint Name | Local Column(s) | References | On Delete | On Update |
|---|---|---|---|---|
| `consensus_decision_document_version_id_fkey` | `document_version_id` | `document_version`(`id`) | NO ACTION | NO ACTION |
| `consensus_decision_workspace_id_fkey` | `workspace_id` | `workspace`(`id`) | NO ACTION | NO ACTION |
| `consensus_decision_consensus_run_id_fkey` | `consensus_run_id` | `consensus_run`(`id`) | NO ACTION | NO ACTION |

**Indexes:**
| Index Name | Columns | Unique |
|---|---|---|
| `consensus_decision_run_ix` | `workspace_id`, `consensus_run_id` | NO |

**Check & Unique Constraints:**
| Constraint Name | Type | Expression / Details |
|---|---|---|
| `consensus_decision_trust_level_ck` | `CheckConstraint` | `trust_level = ANY (ARRAY['l0'::text, 'l1'::text, 'l2'::text, 'l3'::text, 'rejected'::text])` |
| `consensus_decision_rule_ck` | `CheckConstraint` | `decision_rule = ANY (ARRAY['existing'::text, 'd42'::text, 'single'::text, 'conflict'::text, 'reopen'::text, 'excluded'::text, 'vision_only'::text])` |
| `consensus_decision_scope_ck` | `CheckConstraint` | `(scope = 'header'::text AND line_no IS NULL) OR (scope = 'line'::text AND line_no >= 1)` |
| `consensus_decision_field_type_ck` | `CheckConstraint` | `field_type IS NULL OR field_type = ANY (ARRAY['doc_no'::text, 'doc_date'::text, 'gstin'::text, 'amount'::text, 'reference'::text, 'line_amount'::text, 'line_quantity'::text, 'line_rate'::text])` |
| `consensus_decision_run_field_key` | `UniqueConstraint` | ``workspace_id`, `consensus_run_id`, `field_key`` |

---

#### Table: `ai_provider_config`
- **Origin / Declaration:** Declared in [`backend/reconbench_app/db/metadata.py`](file:///c:/Users/jainm/Desktop/reconbench/backend/reconbench_app/db/metadata.py) | Created in [`backend/migrations/versions/0026_ai_providers.py`](file:///c:/Users/jainm/Desktop/reconbench/backend/migrations/versions/0026_ai_providers.py)
- **Description:** Provider-specific connection endpoints, circuit breakers, credentials, and quota configurations.

**Columns:**
| Column Name | Type | Nullable | Default | PK | Unique |
|---|---|---|---|---|---|
| `id` | `UUID` | NO | — | ✓ |  |
| `workspace_id` | `UUID` | NO | — |  |  |
| `provider` | `VARCHAR(6)` | NO | — |  |  |
| `enabled` | `BOOLEAN` | NO | `false` |  |  |
| `model` | `TEXT` | YES | — |  |  |
| `base_url` | `TEXT` | YES | — |  |  |
| `key_secret_id` | `UUID` | YES | — |  |  |
| `limits` | `JSONB` | NO | `'{}'::jsonb` |  |  |
| `last_test_at` | `TIMESTAMP` | YES | — |  |  |
| `last_test_ok` | `BOOLEAN` | YES | — |  |  |
| `last_health_at` | `TIMESTAMP` | YES | — |  |  |
| `last_health_ok` | `BOOLEAN` | YES | — |  |  |
| `version` | `INTEGER` | NO | `1` |  |  |
| `updated_by` | `UUID` | YES | — |  |  |
| `updated_at` | `TIMESTAMP` | NO | `now()` |  |  |
| `connected_at` | `TIMESTAMP` | YES | — |  |  |
| `last_error_code` | `TEXT` | YES | — |  |  |
| `last_error_at` | `TIMESTAMP` | YES | — |  |  |
| `key_rotated_at` | `TIMESTAMP` | YES | — |  |  |
| `consent_fingerprint` | `TEXT` | YES | — |  |  |
| `consent_accepted_by` | `UUID` | YES | — |  |  |
| `consent_accepted_at` | `TIMESTAMP` | YES | — |  |  |
| `monthly_cost_cap_inr` | `DOMAIN` | YES | — |  |  |
| `cap_warn_pct` | `SMALLINT` | NO | `80` |  |  |
| `doc_cost_flag_inr` | `DOMAIN` | YES | — |  |  |
| `auto_verify_field_types` | `ARRAY` | NO | `'{}'::text[]` |  |  |
| `apply_mode` | `VARCHAR(7)` | NO | `'suggest'::ai_apply_mode` |  |  |
| `breaker_state` | `TEXT` | NO | `'closed'::text` |  |  |
| `breaker_changed_at` | `TIMESTAMP` | YES | — |  |  |
| `key_tier` | `TEXT` | NO | `'free'::text` |  |  |
| `pending_key_secret_id` | `UUID` | YES | — |  |  |
| `supports_vision` | `BOOLEAN` | YES | — |  |  |
| `supports_json_schema` | `BOOLEAN` | YES | — |  |  |
| `context_window` | `INTEGER` | YES | — |  |  |

**Foreign Keys:**
| Constraint Name | Local Column(s) | References | On Delete | On Update |
|---|---|---|---|---|
| `ai_provider_config_workspace_id_fkey` | `workspace_id` | `workspace`(`id`) | NO ACTION | NO ACTION |
| `ai_provider_config_key_secret_id_fkey` | `key_secret_id` | `secret`(`id`) | NO ACTION | NO ACTION |
| `ai_provider_config_updated_by_fkey` | `updated_by` | `app_user`(`id`) | NO ACTION | NO ACTION |
| `ai_provider_config_consent_accepted_by_fkey` | `consent_accepted_by` | `app_user`(`id`) | NO ACTION | NO ACTION |
| `ai_provider_config_pending_key_secret_id_fkey` | `pending_key_secret_id` | `secret`(`id`) | NO ACTION | NO ACTION |

**Check & Unique Constraints:**
| Constraint Name | Type | Expression / Details |
|---|---|---|
| `ai_provider_config_cap_warn_ck` | `CheckConstraint` | `cap_warn_pct >= 1 AND cap_warn_pct <= 100` |
| `ai_provider_config_doc_flag_ck` | `CheckConstraint` | `doc_cost_flag_inr IS NULL OR doc_cost_flag_inr >= 0::numeric` |
| `ai_provider_config_auto_verify_ck` | `CheckConstraint` | `auto_verify_field_types <@ ARRAY['doc_date'::text, 'doc_no'::text, 'gstin'::text, 'line_amount'::text, 'reference'::text] AND cardinality(auto_verify_field_types) <= 5` |
| `ai_provider_config_breaker_ck` | `CheckConstraint` | `breaker_state = ANY (ARRAY['closed'::text, 'open'::text])` |
| `ai_provider_config_base_url_ck` | `CheckConstraint` | `provider = 'vllm'::ai_provider OR base_url IS NULL` |
| `ai_provider_config_key_tier_ck` | `CheckConstraint` | `key_tier = ANY (ARRAY['free'::text, 'paid'::text])` |
| `ai_provider_config_key_tier_provider_ck` | `CheckConstraint` | `provider = 'gemini'::ai_provider OR key_tier = 'free'::text` |
| `ai_provider_config_model_ck` | `CheckConstraint` | `model IS NULL OR length(model) >= 1 AND length(model) <= 128` |
| `ai_provider_config_pending_key_ck` | `CheckConstraint` | `pending_key_secret_id IS NULL OR pending_key_secret_id IS DISTINCT FROM key_secret_id` |
| `ai_provider_config_base_url_len_ck` | `CheckConstraint` | `base_url IS NULL OR length(base_url) >= 1 AND length(base_url) <= 512` |
| `ai_provider_config_limits_ck` | `CheckConstraint` | `jsonb_typeof(limits) = 'object'::text` |
| `ai_provider_config_version_ck` | `CheckConstraint` | `version >= 1` |
| `ai_provider_config_context_window_ck` | `CheckConstraint` | `context_window IS NULL OR context_window > 0` |
| `ai_provider_config_error_code_ck` | `CheckConstraint` | `last_error_code IS NULL OR length(last_error_code) >= 1 AND length(last_error_code) <= 64` |
| `ai_provider_config_consent_ck` | `CheckConstraint` | `(consent_fingerprint IS NULL) = (consent_accepted_at IS NULL) AND (consent_accepted_at IS NULL) = (consent_accepted_by IS NULL)` |
| `ai_provider_config_consent_len_ck` | `CheckConstraint` | `consent_fingerprint IS NULL OR length(consent_fingerprint) >= 1 AND length(consent_fingerprint) <= 128` |
| `ai_provider_config_cap_ck` | `CheckConstraint` | `monthly_cost_cap_inr IS NULL OR monthly_cost_cap_inr >= 0::numeric` |
| `ai_provider_config_workspace_provider_key` | `UniqueConstraint` | ``workspace_id`, `provider`` |

---

#### Table: `reader_comparison`
- **Origin / Declaration:** Declared in [`backend/reconbench_app/db/metadata.py`](file:///c:/Users/jainm/Desktop/reconbench/backend/reconbench_app/db/metadata.py) | Created in [`backend/migrations/versions/0027_reader_comparison.py`](file:///c:/Users/jainm/Desktop/reconbench/backend/migrations/versions/0027_reader_comparison.py)
- **Description:** Shadow evaluation records comparing raw extractions between vision readers and OCR rule extractors.

**Columns:**
| Column Name | Type | Nullable | Default | PK | Unique |
|---|---|---|---|---|---|
| `id` | `UUID` | NO | — | ✓ |  |
| `workspace_id` | `UUID` | NO | — |  |  |
| `document_version_id` | `UUID` | NO | — |  |  |
| `ai_request_id` | `UUID` | NO | — |  |  |
| `provider` | `VARCHAR(6)` | NO | — |  |  |
| `model` | `TEXT` | NO | — |  |  |
| `prompt_version` | `TEXT` | NO | — |  |  |
| `schema_version` | `TEXT` | NO | — |  |  |
| `reader_params_digest` | `TEXT` | NO | — |  |  |
| `counts` | `JSONB` | NO | — |  |  |
| `labels` | `JSONB` | NO | — |  |  |
| `created_at` | `TIMESTAMP` | NO | `now()` |  |  |

**Foreign Keys:**
| Constraint Name | Local Column(s) | References | On Delete | On Update |
|---|---|---|---|---|
| `reader_comparison_workspace_id_fkey` | `workspace_id` | `workspace`(`id`) | NO ACTION | NO ACTION |
| `reader_comparison_document_version_id_fkey` | `document_version_id` | `document_version`(`id`) | NO ACTION | NO ACTION |
| `reader_comparison_ai_request_id_fkey` | `ai_request_id` | `ai_request`(`id`) | NO ACTION | NO ACTION |

**Indexes:**
| Index Name | Columns | Unique |
|---|---|---|
| `reader_comparison_created_ix` | `workspace_id`, `created_at` | NO |

**Check & Unique Constraints:**
| Constraint Name | Type | Expression / Details |
|---|---|---|
| `reader_comparison_digest_ck` | `CheckConstraint` | `reader_params_digest ~ '^[0-9a-f]{64}$'::text` |
| `reader_comparison_counts_ck` | `CheckConstraint` | `jsonb_typeof(counts) = 'object'::text` |
| `reader_comparison_text_len_ck` | `CheckConstraint` | `length(model) >= 1 AND length(model) <= 200 AND length(prompt_version) >= 1 AND length(prompt_version) <= 64 AND length(schema_version) >= 1 AND length(schema_version) <= 64` |
| `reader_comparison_labels_ck` | `CheckConstraint` | `jsonb_typeof(labels) = 'array'::text` |
| `reader_comparison_request_key` | `UniqueConstraint` | ``workspace_id`, `ai_request_id`` |

---

#### Table: `ai_endpoint_allow`
- **Origin / Declaration:** Declared in [`backend/reconbench_app/db/metadata.py`](file:///c:/Users/jainm/Desktop/reconbench/backend/reconbench_app/db/metadata.py) | Created in [`backend/migrations/versions/0028_provider_connections.py`](file:///c:/Users/jainm/Desktop/reconbench/backend/migrations/versions/0028_provider_connections.py)
- **Description:** Security whitelist of approved network endpoints permitted for outbound AI model calls.

**Columns:**
| Column Name | Type | Nullable | Default | PK | Unique |
|---|---|---|---|---|---|
| `id` | `UUID` | NO | — | ✓ |  |
| `workspace_id` | `UUID` | NO | — |  |  |
| `url` | `TEXT` | NO | — |  |  |
| `action` | `TEXT` | NO | — |  |  |
| `added_by` | `UUID` | YES | — |  |  |
| `added_at` | `TIMESTAMP` | NO | `now()` |  |  |

**Foreign Keys:**
| Constraint Name | Local Column(s) | References | On Delete | On Update |
|---|---|---|---|---|
| `ai_endpoint_allow_added_by_fkey` | `added_by` | `app_user`(`id`) | NO ACTION | NO ACTION |
| `ai_endpoint_allow_workspace_id_fkey` | `workspace_id` | `workspace`(`id`) | NO ACTION | NO ACTION |

**Indexes:**
| Index Name | Columns | Unique |
|---|---|---|
| `ai_endpoint_allow_url_ix` | `workspace_id`, `url`, `added_at` | NO |

**Check & Unique Constraints:**
| Constraint Name | Type | Expression / Details |
|---|---|---|
| `ai_endpoint_allow_url_ck` | `CheckConstraint` | `length(url) >= 1 AND length(url) <= 512` |
| `ai_endpoint_allow_action_ck` | `CheckConstraint` | `action = ANY (ARRAY['add'::text, 'remove'::text])` |

---

#### Table: `provider_measurement`
- **Origin / Declaration:** Declared in [`backend/reconbench_app/db/metadata.py`](file:///c:/Users/jainm/Desktop/reconbench/backend/reconbench_app/db/metadata.py) | Created in [`backend/migrations/versions/0028_provider_connections.py`](file:///c:/Users/jainm/Desktop/reconbench/backend/migrations/versions/0028_provider_connections.py)
- **Description:** Historical extraction accuracy and latency telemetry measured per AI provider and model.

**Columns:**
| Column Name | Type | Nullable | Default | PK | Unique |
|---|---|---|---|---|---|
| `id` | `UUID` | NO | — | ✓ |  |
| `workspace_id` | `UUID` | NO | — |  |  |
| `provider` | `VARCHAR(6)` | NO | — |  |  |
| `field_type` | `TEXT` | NO | — |  |  |
| `split` | `TEXT` | NO | — |  |  |
| `n` | `INTEGER` | NO | — |  |  |
| `correct` | `INTEGER` | NO | — |  |  |
| `wrong` | `INTEGER` | NO | — |  |  |
| `lower_bound` | `DOMAIN` | YES | — |  |  |
| `report_hash` | `TEXT` | NO | — |  |  |
| `epoch` | `TEXT` | YES | — |  |  |
| `measured_on` | `DATE` | NO | — |  |  |
| `imported_by` | `UUID` | YES | — |  |  |
| `imported_at` | `TIMESTAMP` | NO | `now()` |  |  |

**Foreign Keys:**
| Constraint Name | Local Column(s) | References | On Delete | On Update |
|---|---|---|---|---|
| `provider_measurement_imported_by_fkey` | `imported_by` | `app_user`(`id`) | NO ACTION | NO ACTION |
| `provider_measurement_workspace_id_fkey` | `workspace_id` | `workspace`(`id`) | NO ACTION | NO ACTION |

**Indexes:**
| Index Name | Columns | Unique |
|---|---|---|
| `provider_measurement_lookup_ix` | `workspace_id`, `provider`, `field_type`, `measured_on` | NO |

**Check & Unique Constraints:**
| Constraint Name | Type | Expression / Details |
|---|---|---|
| `provider_measurement_counts_ck` | `CheckConstraint` | `n >= 0 AND correct >= 0 AND wrong >= 0 AND (correct + wrong) <= n` |
| `provider_measurement_field_ck` | `CheckConstraint` | `length(field_type) >= 1 AND length(field_type) <= 64` |
| `provider_measurement_hash_ck` | `CheckConstraint` | `report_hash ~ '^[0-9a-f]{12,64}$'::text` |
| `provider_measurement_epoch_ck` | `CheckConstraint` | `epoch IS NULL OR length(epoch) >= 1 AND length(epoch) <= 128` |
| `provider_measurement_split_ck` | `CheckConstraint` | `split = ANY (ARRAY['dev'::text, 'heldout'::text])` |

---

## 5. Database Views

ReconBench defines 4 analytical and query-acceleration views created in migration `0013_views_functions.py` (updated in `0018_kpi_summary_undated.py`):

### 1. `v_case_current`
- **Purpose:** Provides a denormalized live view of the active reconciliation case for every invoice, calculating real-time staleness (`is_stale`) against newer vendor edits, PO revisions, or active config changes.
- **Underlying Relations:** `case_current cc` JOIN `recon_case c` JOIN `recon_run r` LEFT JOIN `vendor vn` LEFT JOIN `config_active ca` LEFT JOIN `document p`.
- **Staleness Logic:** Evaluates `(vn.input_seq > c.vendor_seq) OR (p.input_seq > po_seq) OR (r.config_version_id != ca.config_version_id)`.

### 2. `v_vendor_link_health`
- **Purpose:** Aggregates link health metrics per vendor for the Mapping screen (counts of POs, GRNs, Invoices, confirmed links, suggested links, unlinked documents, and orphan POs).
- **Underlying Relations:** `document d` LEFT JOIN `vendor v` LEFT JOIN `link_current lc` JOIN `link lk`.

### 3. `v_grni_now`
- **Purpose:** Real-time calculation of Goods Received Not Invoiced (GRNI) exposure per PO line, multiplying open unbilled quantity (`grni_qty`) by unit rate (`po_rate`).
- **Underlying Relations:** `po_line_ledger g` JOIN `document d` on `d.id = g.po_document_id`.

### 4. `v_run_summary`
- **Purpose:** Aggregates status counts (duplicate, unlinked, needs_review, exception, pending, matched_flags, matched) and rupee exposure totals (`invoiced_taxable`, `payable_taxable`, `at_risk`, `at_risk_gst`, `blocked_value`) per reconciliation run.
- **Underlying Relations:** `recon_run r` LEFT JOIN `recon_case c` on `c.run_id = r.id`.

---

## 6. Relational Architecture & Entity Relationships

Because ReconBench uses pure **SQLAlchemy Core** (`sa.Table`) rather than an ORM layer with `relationship()` attributes, entity relationships are enforced strictly at the database engine level via 180 Foreign Key constraints. Relationships fall into four main categories:

### 6.1 Multi-Tenant Workspace Roots (One-to-Many)
Almost every entity in the database is directly owned by a tenant workspace (`workspace_id REFERENCES workspace(id)`):
- `workspace ||--o{ app_user : "has members"`
- `workspace ||--o{ batch : "owns"`
- `workspace ||--o{ vendor : "maintains vendors"`
- `workspace ||--o{ document : "manages documents"`
- `workspace ||--o{ recon_run : "executes runs"`
- `workspace ||--o{ config_version : "versions rules"`
- `workspace ||--o{ audit_log : "records audit trail"`
- `workspace ||--o{ export_file : "generates exports"`
- `workspace ||--o{ secret : "holds sealed keys"`
- `workspace ||--o{ ai_setting : "configures AI"`

### 6.2 Primary Parent-Child Hierarchies (One-to-Many)
- **Ingestion & Files:** `batch ||--o{ source_file : "groups uploads"`
- **ZIP Expansion:** `source_file ||--o{ source_file : "parent archive contains extracted files"` (`parent_file_id`)
- **Document Revisions:** `document ||--|{ document_version : "revision history"` (`document_id`)
- **Document Lines:** `document_version ||--|{ doc_line : "itemized lines"` (`document_version_id`)
- **Document Text:** `document_version ||--o{ document_text : "per-page text"` (`document_version_id`)
- **Field Evidence:** `document_version ||--o{ field_evidence : "header OCR evidence"` (`document_version_id`), and `doc_line ||--o{ field_evidence : "line item OCR evidence"` (`doc_line_id`)
- **Page Images:** `document_version ||--o{ document_page_image : "rendered pages"` (`document_version_id`)
- **Document Warnings:** `document ||--o{ document_warning : "validation warnings"` (`document_id`)
- **Vendor Registrations & Aliases:** `vendor ||--o{ vendor_gstin : "GSTINs"` and `vendor ||--o{ vendor_alias : "aliases"`
- **PO Ledgers & Entries:** `document ||--o{ po_line_ledger : "PO lines"` (`po_document_id`) and `po_line_ledger ||--o{ ledger_entry : "accounting events"` (`po_line_ledger_id`)
- **Reconciliation Results:** `recon_run ||--|{ recon_case : "evaluates invoices"` (`run_id`) and `recon_case ||--|{ recon_line_result : "line verdicts"` (`case_id`)
- **Case Review Trail:** `recon_case ||--o{ case_action : "reviewer actions"` (`case_id`)
- **Consensus Pipeline:** `document_version ||--o{ consensus_run : "consensus benchmarks"` and `consensus_run ||--o{ consensus_decision : "field decisions"`
- **AI Requests & Opinions:** `ai_request ||--o{ ai_line_opinion : "line advice"` (`ai_request_id`) and `recon_case ||--o{ ai_line_opinion : "case opinions"` (`case_id`)

### 6.3 Association & Many-to-Many Bridge Tables
- `link`: Relates two documents (`from_document_id REFERENCES document(id)` and `to_document_id REFERENCES document(id)`), establishing M:N relationships between Invoices, POs, and GRNs.
- `run_manifest`: Bridges `recon_run` to all immutable `document_version` and `config_version` instances frozen in that run.
- `vendor_merge_suggestion`: Bridges two vendor records (`vendor_a_id` and `vendor_b_id`) awaiting merge resolution.
- `reader_comparison`: Bridges `document_version` with comparative extractions from two AI readers.

### 6.4 Circular & Special Foreign Key Pointers
- **Document Head Pointer:** `document.current_version_id -> document_version.id`, while `document_version.document_id -> document.id`. This circular FK guarantees every version belongs to a document, while the document maintains a pointer to its active version.
- **Current Link Pointer:** `link_current.current_link_id -> link.id`, while `link` points to `document`.
- **Current Case Pointer:** `case_current.case_id -> recon_case.id`, pointing to the active evaluation.
- **Self-Referential Vendor Merge:** `vendor.merged_into -> vendor.id`, allowing soft merges with cycle prevention (`merged_into <> id`).

---

## 7. Comprehensive Mermaid ER Diagram

```mermaid
erDiagram
  workspace ||--o{ app_user : "has members"
  workspace ||--o{ batch : "owns"
  workspace ||--o{ vendor : "maintains"
  workspace ||--o{ document : "tracks"
  workspace ||--o{ recon_run : "runs"
  workspace ||--o{ config_version : "configures"
  workspace ||--o{ export_file : "exports"
  workspace ||--o{ audit_log : "audits"
  workspace ||--o{ secret : "secures"
  workspace ||--o{ ai_setting : "AI config"
  workspace ||--o{ ai_request : "AI jobs"
  
  app_user ||--o{ session : "authenticates"
  app_user ||--o{ case_action : "decides"
  app_user ||--o{ audit_log : "authors"
  
  batch ||--o{ source_file : "groups"
  source_file ||--o{ source_file : "extracts ZIP"
  source_file ||--o{ document_version : "parses into"
  source_file ||--o{ document_warning : "reports"
  
  vendor ||--o{ vendor_gstin : "registers"
  vendor ||--o{ vendor_alias : "aliases"
  vendor ||--o| vendor : "merged into"
  vendor ||--o{ vendor_merge_suggestion : "side A"
  vendor ||--o{ vendor_merge_suggestion : "side B"
  vendor ||--o{ document : "supplies"
  
  document ||--|{ document_version : "versions"
  document ||--o{ document_warning : "warns"
  document ||--o{ link : "links from"
  document ||--o{ link : "links to"
  document ||--o{ link_current : "current link"
  document ||--o{ po_line_ledger : "PO ledgers"
  document ||--o{ case_current : "current case"
  document ||--o{ duplicate_hold : "held duplicates"
  
  document_version ||--|{ doc_line : "contains"
  document_version ||--o{ document_text : "page text"
  document_version ||--o{ field_evidence : "header evidence"
  doc_line ||--o{ field_evidence : "line evidence"
  document_version ||--o{ document_page_image : "page renders"
  document_version ||--o{ document_identity : "fingerprints"
  document_version ||--o{ consensus_run : "consensus tests"
  document_version ||--o{ reader_comparison : "shadow reads"
  
  consensus_run ||--o{ consensus_decision : "decides field"
  
  po_line_ledger ||--o{ ledger_entry : "entry history"
  doc_line ||--o{ ledger_entry : "backed by line"
  
  config_version ||--o{ config_active : "active pointer"
  config_version ||--o{ recon_run : "rules snapshot"
  
  recon_run ||--|{ recon_case : "generates"
  recon_run ||--|{ run_manifest : "locks inputs"
  recon_run ||--o{ export_file : "exports to"
  
  recon_case ||--|{ recon_line_result : "line results"
  recon_case ||--o{ case_current : "latest pointer"
  recon_case ||--o{ case_action : "user actions"
  recon_case ||--o{ ai_line_opinion : "advises"
  doc_line ||--o{ recon_line_result : "invoiced line"
  
  ai_setting ||--o{ ai_provider_config : "provider cards"
  ai_provider_config ||--o{ provider_measurement : "accuracy history"
  ai_request ||--o{ ai_call_log : "logged calls"
  ai_request ||--o{ ai_line_opinion : "emits opinion"
```

---

## 8. Migration Status & Schema Drift Verification

### 8.1 Alembic Migration Head
- **Latest Revision:** `0037` (`0037_serial_diff_reason.py`)
- **Migration History:** Single forward-only linear chain without branching or merge heads (`0001` -> `0002` -> ... -> `0037`).
- **Migration Technique:** Migrations execute exact SQL blocks with idempotent DDL guards (`CREATE TABLE`, `ALTER TABLE ADD COLUMN`, `CREATE INDEX IF NOT EXISTS`).

### 8.2 Parity Analysis (Models vs Migrations)
- **Tables in Metadata without Migration:** `0` (None). All 54 tables declared in `metadata.py` have corresponding `CREATE TABLE` statements in migrations 0001–0037.
- **Tables in Migrations without Metadata:** `0` (None). No orphan tables exist in migration files.
- **Columns Parity:** All 880 columns match between `metadata.py` and the migration chain.

### 8.3 Catalog-Only Schema Objects
The following PostgreSQL objects exist in migrations and `schema_contract.json` but are not represented as `sa.Table` structures in `metadata.py`:
1. **Sequence:** `audit_log_seq` (monotonically increasing BigInt sequence for hash-chain ordering).
2. **Views:** 4 views (`v_case_current`, `v_vendor_link_health`, `v_grni_now`, `v_run_summary`).
3. **PostgreSQL Extensions:** `pg_trgm` (used for fuzzy vendor name and line description similarity).
4. **Immutability Triggers:** `forbid_mutation()` trigger attached to 12 append-only tables to prevent `UPDATE` or `DELETE` statements.
5. **Audit Chain Trigger:** `audit_log_chain()` trigger computing the SHA-256 HMAC hash chain on `audit_log`.

---

## 9. Architectural Invariants, Security & Anomaly Notes

### 9.1 Append-Only Immutability Enforcement
To satisfy strict accounting and audit requirements (TRD D7, TR-DAT-4), 12 tables in the schema are declared **append-only**. Migration `0014_immutability_roles.py` and `0015_role_defaults_append_only.py` attach a `BEFORE UPDATE OR DELETE OR TRUNCATE` trigger executing `forbid_mutation()` on:
1. `document_version`
2. `doc_line`
3. `field_evidence`
4. `link`
5. `config_version`
6. `recon_case`
7. `recon_line_result`
8. `run_manifest`
9. `case_action`
10. `audit_log`
11. `ai_line_opinion` (added in 0017)
12. `consensus_decision` (added in 0021)

The application role (`reconbench_app`) has its `UPDATE, DELETE, TRUNCATE` privileges explicitly revoked on these tables.

### 9.2 Workspace Tenant Isolation
- **Tenant-Scoped Tables (51 tables):** Carry `workspace_id NOT NULL REFERENCES workspace(id)`. Every secondary unique index starts with `workspace_id` to ensure strict tenant partitioning.
- **Global Singleton Tables (3 tables):** Deliberately lack `workspace_id`:
  - `workspace`: The root tenant table itself.
  - `worker_control`: Global operational singleton controlling worker drain/maintenance pauses across all processes.
  - `ai_worker_heartbeat`: Global singleton tracking the background AI worker process status.

### 9.3 Circular Foreign Key Cycle
- `document.current_version_id` references `document_version.id`, while `document_version.document_id` references `document.id`.
- **Resolution:** When bootstrapping or running Alembic comparisons, `document.current_version_id` is declared `nullable=True` with `use_alter=True` in SQLAlchemy so initial document inserts can precede version insertion.

### 9.4 Soft Deletion Pattern
Business documents and uploads are never deleted during normal operations. `document.withdrawn_at`, `source_file.withdrawn_at`, and `batch.withdrawn_at` mark records as soft-deleted while preserving complete historical auditability. Only scheduled retention purge jobs remove physical files.

### 9.5 Optimistic Concurrency Control
Mutable entities carry an integer `version` column (`server_default=1`). API update endpoints require an HTTP `If-Match` header matching the current version and execute atomic conditional updates (`WHERE id = :id AND version = :version`), preventing lost updates under concurrent AP user edits.

### 9.6 Foreign Key Indexing Observations
While primary foreign keys are indexed, many foreign keys are indexed as the secondary column in a composite index prefixed by `workspace_id` (e.g. `(workspace_id, vendor_id)` on `document`). This is intentional: PostgreSQL B-tree index prefixes satisfy workspace-scoped lookups, while standalone single-column indexes on the foreign key alone are omitted to minimize index maintenance overhead.
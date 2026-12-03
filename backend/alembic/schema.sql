BEGIN;

CREATE EXTENSION IF NOT EXISTS pgcrypto;

CREATE TABLE cases (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    access_token_hash BYTEA NOT NULL,
    status TEXT NOT NULL DEFAULT 'created'
        CHECK (status IN (
            'created', 'processing', 'needs_review', 'needs_followup',
            'confirmed', 'ready', 'closed'
        )),
    reporter_role TEXT NOT NULL DEFAULT 'victim'
        CHECK (reporter_role IN ('victim', 'helper')),
    victim_profile JSONB NOT NULL DEFAULT '{}'::jsonb,
    helper_info JSONB,
    incident_summary TEXT,
    incident_at TIMESTAMPTZ,
    urgent_score SMALLINT NOT NULL DEFAULT 0
        CHECK (urgent_score BETWEEN 0 AND 100),
    consent_version TEXT NOT NULL,
    consented_at TIMESTAMPTZ NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    expires_at TIMESTAMPTZ NOT NULL,
    CHECK (reporter_role = 'helper' OR helper_info IS NULL),
    CHECK (expires_at > created_at)
);

CREATE INDEX ix_cases_triage
    ON cases (urgent_score DESC, incident_at, created_at)
    WHERE status NOT IN ('closed');
CREATE INDEX ix_cases_expiry ON cases (expires_at);

CREATE TABLE evidence (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    case_id UUID NOT NULL REFERENCES cases(id) ON DELETE CASCADE,
    evidence_type TEXT NOT NULL
        CHECK (evidence_type IN ('image', 'text')),
    original_filename TEXT,
    mime_type TEXT NOT NULL,
    size_bytes INTEGER NOT NULL CHECK (size_bytes >= 0 AND size_bytes <= 5242880),
    sha256 BYTEA NOT NULL,
    storage_key TEXT,
    content_text TEXT,
    processing_status TEXT NOT NULL DEFAULT 'pending'
        CHECK (processing_status IN ('pending', 'processing', 'processed', 'failed')),
    error_code TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    reader_notes JSONB NOT NULL DEFAULT '[]'::jsonb,
    CHECK (
        (evidence_type = 'image' AND storage_key IS NOT NULL AND content_text IS NULL)
        OR
        (evidence_type = 'text' AND storage_key IS NULL AND content_text IS NOT NULL)
    ),
    UNIQUE (case_id, sha256)
);

CREATE INDEX ix_evidence_case ON evidence (case_id, created_at);

CREATE TABLE extracted_fields (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    case_id UUID NOT NULL REFERENCES cases(id) ON DELETE CASCADE,
    evidence_id UUID REFERENCES evidence(id) ON DELETE CASCADE,
    field_key TEXT NOT NULL,
    raw_value JSONB NOT NULL,
    confidence NUMERIC(4, 3) CHECK (confidence BETWEEN 0 AND 1),
    status TEXT NOT NULL DEFAULT 'extracted'
        CHECK (status IN ('extracted', 'confirmed', 'rejected', 'conflict')),
    confirmed_value JSONB,
    confirmed_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    version INTEGER NOT NULL DEFAULT 1 CHECK (version > 0),
    CHECK (
        (status = 'confirmed' AND confirmed_value IS NOT NULL AND confirmed_at IS NOT NULL)
        OR status <> 'confirmed'
    )
);

CREATE INDEX ix_extracted_fields_case_status
    ON extracted_fields (case_id, status, field_key);

CREATE TABLE entities (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    entity_type TEXT NOT NULL
        CHECK (entity_type IN ('bank_account', 'phone', 'url')),
    fingerprint BYTEA NOT NULL,
    masked_value TEXT NOT NULL,
    metadata JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (entity_type, fingerprint)
);

CREATE TABLE transactions (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    case_id UUID NOT NULL REFERENCES cases(id) ON DELETE CASCADE,
    evidence_id UUID REFERENCES evidence(id) ON DELETE SET NULL,
    counterparty_entity_id UUID REFERENCES entities(id) ON DELETE SET NULL,
    direction TEXT NOT NULL CHECK (direction IN ('outgoing', 'incoming')),
    amount_vnd BIGINT NOT NULL CHECK (amount_vnd > 0),
    occurred_at TIMESTAMPTZ NOT NULL,
    transaction_code TEXT,
    transaction_code_evidence_id UUID REFERENCES evidence(id) ON DELETE SET NULL,
    suggested_transaction_code TEXT,
    bank_name TEXT,
    counterparty_name TEXT,
    is_confirmed BOOLEAN NOT NULL DEFAULT false,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    version INTEGER NOT NULL DEFAULT 1 CHECK (version > 0)
);

CREATE INDEX ix_transactions_case_time
    ON transactions (case_id, occurred_at);
CREATE INDEX ix_transactions_counterparty
    ON transactions (counterparty_entity_id)
    WHERE counterparty_entity_id IS NOT NULL;

CREATE TABLE followup_questions (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    case_id UUID NOT NULL REFERENCES cases(id) ON DELETE CASCADE,
    sequence_no SMALLINT NOT NULL CHECK (sequence_no BETWEEN 1 AND 3),
    question TEXT NOT NULL,
    reason TEXT NOT NULL,
    answer JSONB,
    status TEXT NOT NULL DEFAULT 'pending'
        CHECK (status IN ('pending', 'answered', 'skipped')),
    answered_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    target_field TEXT
        CHECK (target_field IN (
            'amount_vnd', 'occurred_at', 'transaction_code', 'bank_name',
            'counterparty_account', 'direction', 'role'
        )),
    target_transaction_ids JSONB NOT NULL DEFAULT '[]'::jsonb
        CHECK (jsonb_typeof(target_transaction_ids) = 'array'),
    gap_code TEXT,
    allow_upload BOOLEAN NOT NULL DEFAULT false,
    written_by TEXT NOT NULL DEFAULT 'rules'
        CHECK (written_by IN ('ai', 'rules')),
    UNIQUE (case_id, sequence_no)
);

CREATE TABLE action_items (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    case_id UUID NOT NULL REFERENCES cases(id) ON DELETE CASCADE,
    rule_code TEXT NOT NULL,
    title TEXT NOT NULL,
    instructions TEXT NOT NULL,
    priority SMALLINT NOT NULL DEFAULT 0,
    due_at TIMESTAMPTZ,
    status TEXT NOT NULL DEFAULT 'pending'
        CHECK (status IN ('pending', 'done', 'skipped')),
    completed_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    version INTEGER NOT NULL DEFAULT 1 CHECK (version > 0),
    sources JSONB NOT NULL DEFAULT '[]'::jsonb,
    UNIQUE (case_id, rule_code)
);

CREATE INDEX ix_action_items_case_status
    ON action_items (case_id, status, priority DESC);

CREATE TABLE generated_documents (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    case_id UUID NOT NULL REFERENCES cases(id) ON DELETE CASCADE,
    document_type TEXT NOT NULL
        CHECK (document_type IN ('trace_request', 'statement', 'evidence_index')),
    bank_name TEXT,
    storage_key TEXT NOT NULL,
    input_snapshot JSONB NOT NULL,
    snapshot_sha256 BYTEA NOT NULL CONSTRAINT ck_generated_documents_snapshot_sha256
        CHECK (octet_length(snapshot_sha256) = 32),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX ix_generated_documents_case
    ON generated_documents (case_id, document_type);
CREATE UNIQUE INDEX ux_generated_documents_snapshot
    ON generated_documents (case_id, document_type, COALESCE(bank_name, ''), snapshot_sha256);

CREATE TABLE case_entities (
    case_id UUID NOT NULL REFERENCES cases(id) ON DELETE CASCADE,
    entity_id UUID NOT NULL REFERENCES entities(id) ON DELETE CASCADE,
    role TEXT NOT NULL
        CHECK (role IN ('recipient', 'sender', 'contact', 'mentioned')),
    source_type TEXT NOT NULL
        CHECK (source_type IN ('transaction', 'evidence', 'confirmed_field')),
    first_seen_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (case_id, entity_id, role)
);

CREATE INDEX ix_case_entities_entity ON case_entities (entity_id, case_id);

CREATE TABLE risk_flags (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    entity_id UUID NOT NULL REFERENCES entities(id) ON DELETE CASCADE,
    risk_level TEXT NOT NULL
        CHECK (risk_level IN ('low', 'medium', 'high')),
    reason_codes JSONB NOT NULL DEFAULT '[]'::jsonb,
    supporting_case_count INTEGER NOT NULL DEFAULT 0
        CHECK (supporting_case_count >= 0),
    status TEXT NOT NULL DEFAULT 'pending'
        CHECK (status IN ('pending', 'approved', 'rejected', 'revoked')),
    approved_by TEXT,
    approved_at TIMESTAMPTZ,
    expires_at TIMESTAMPTZ,
    review_note TEXT,
    reviewed_by TEXT,
    reviewed_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    version INTEGER NOT NULL DEFAULT 1 CHECK (version > 0),
    CHECK (
        (status = 'approved' AND approved_by IS NOT NULL AND approved_at IS NOT NULL)
        OR status <> 'approved'
    )
);

CREATE INDEX ix_risk_flags_public_lookup
    ON risk_flags (entity_id, approved_at DESC)
    WHERE status = 'approved';

CREATE TABLE appeals (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    risk_flag_id UUID NOT NULL REFERENCES risk_flags(id) ON DELETE CASCADE,
    receipt TEXT NOT NULL CONSTRAINT ck_appeals_receipt
        CHECK (receipt ~ '^GV-APL-[A-Z0-9]{6,12}$'),
    contact_email TEXT NOT NULL CONSTRAINT ck_appeals_contact_email
        CHECK (char_length(contact_email) BETWEEN 3 AND 254),
    statement TEXT NOT NULL CONSTRAINT ck_appeals_statement
        CHECK (char_length(statement) BETWEEN 20 AND 5000),
    status TEXT NOT NULL DEFAULT 'open'
        CHECK (status IN ('open', 'resolved', 'rejected')),
    resolution_note TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    resolved_at TIMESTAMPTZ,
    version INTEGER NOT NULL DEFAULT 1 CHECK (version > 0),
    CONSTRAINT ck_appeals_resolution_state
        CHECK ((status = 'open') = (resolved_at IS NULL))
);

CREATE UNIQUE INDEX ux_appeals_receipt ON appeals (receipt);
CREATE INDEX ix_appeals_status_created
    ON appeals (status, created_at);
CREATE INDEX ix_appeals_risk_flag ON appeals (risk_flag_id);

CREATE TABLE idempotency_keys (
    scope_hash BYTEA PRIMARY KEY CONSTRAINT ck_idempotency_keys_scope_hash
        CHECK (octet_length(scope_hash) = 32),
    request_hash BYTEA NOT NULL CONSTRAINT ck_idempotency_keys_request_hash
        CHECK (octet_length(request_hash) = 32),
    response_status SMALLINT NOT NULL CONSTRAINT ck_idempotency_keys_status
        CHECK (response_status BETWEEN 200 AND 599),
    response_body JSONB NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    expires_at TIMESTAMPTZ NOT NULL,
    CONSTRAINT ck_idempotency_keys_expiry CHECK (expires_at > created_at)
);

CREATE INDEX ix_idempotency_keys_expiry ON idempotency_keys (expires_at);

CREATE FUNCTION touch_row_version() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    NEW.version := OLD.version + 1;
    NEW.updated_at := now();
    RETURN NEW;
END;
$$;

CREATE TRIGGER trg_extracted_fields_version
    BEFORE UPDATE ON extracted_fields
    FOR EACH ROW EXECUTE FUNCTION touch_row_version();
CREATE TRIGGER trg_transactions_version
    BEFORE UPDATE ON transactions
    FOR EACH ROW EXECUTE FUNCTION touch_row_version();
CREATE TRIGGER trg_action_items_version
    BEFORE UPDATE ON action_items
    FOR EACH ROW EXECUTE FUNCTION touch_row_version();
CREATE TRIGGER trg_risk_flags_version
    BEFORE UPDATE ON risk_flags
    FOR EACH ROW EXECUTE FUNCTION touch_row_version();
CREATE TRIGGER trg_appeals_version
    BEFORE UPDATE ON appeals
    FOR EACH ROW EXECUTE FUNCTION touch_row_version();

COMMIT;

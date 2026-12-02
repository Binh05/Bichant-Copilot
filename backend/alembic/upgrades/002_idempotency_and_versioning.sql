BEGIN;

ALTER TABLE extracted_fields
    ADD COLUMN IF NOT EXISTS version INTEGER NOT NULL DEFAULT 1 CHECK (version > 0);
ALTER TABLE transactions
    ADD COLUMN IF NOT EXISTS version INTEGER NOT NULL DEFAULT 1 CHECK (version > 0);
ALTER TABLE action_items
    ADD COLUMN IF NOT EXISTS version INTEGER NOT NULL DEFAULT 1 CHECK (version > 0);

ALTER TABLE risk_flags
    ADD COLUMN IF NOT EXISTS review_note TEXT,
    ADD COLUMN IF NOT EXISTS reviewed_by TEXT,
    ADD COLUMN IF NOT EXISTS reviewed_at TIMESTAMPTZ,
    ADD COLUMN IF NOT EXISTS version INTEGER NOT NULL DEFAULT 1 CHECK (version > 0);

ALTER TABLE appeals
    ADD COLUMN IF NOT EXISTS receipt TEXT,
    ADD COLUMN IF NOT EXISTS updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    ADD COLUMN IF NOT EXISTS version INTEGER NOT NULL DEFAULT 1 CHECK (version > 0);

UPDATE appeals
SET receipt = 'GV-APL-' || upper(substr(md5(random()::text || id::text), 1, 8))
WHERE receipt IS NULL;

ALTER TABLE appeals ALTER COLUMN receipt SET NOT NULL;

CREATE UNIQUE INDEX IF NOT EXISTS ux_appeals_receipt ON appeals (receipt);
CREATE INDEX IF NOT EXISTS ix_appeals_risk_flag ON appeals (risk_flag_id);

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint
        WHERE conname = 'ck_appeals_receipt' AND conrelid = 'appeals'::regclass
    ) THEN
        ALTER TABLE appeals ADD CONSTRAINT ck_appeals_receipt
            CHECK (receipt ~ '^GV-APL-[A-Z0-9]{6,12}$') NOT VALID;
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint
        WHERE conname = 'ck_appeals_contact_email' AND conrelid = 'appeals'::regclass
    ) THEN
        ALTER TABLE appeals ADD CONSTRAINT ck_appeals_contact_email
            CHECK (char_length(contact_email) BETWEEN 3 AND 254) NOT VALID;
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint
        WHERE conname = 'ck_appeals_statement' AND conrelid = 'appeals'::regclass
    ) THEN
        ALTER TABLE appeals ADD CONSTRAINT ck_appeals_statement
            CHECK (char_length(statement) BETWEEN 20 AND 5000) NOT VALID;
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint
        WHERE conname = 'ck_appeals_resolution_state' AND conrelid = 'appeals'::regclass
    ) THEN
        ALTER TABLE appeals ADD CONSTRAINT ck_appeals_resolution_state
            CHECK ((status = 'open') = (resolved_at IS NULL)) NOT VALID;
    END IF;
END
$$;

ALTER TABLE generated_documents
    ADD COLUMN IF NOT EXISTS snapshot_sha256 BYTEA;

UPDATE generated_documents
SET snapshot_sha256 = sha256(convert_to(input_snapshot::text || id::text, 'UTF8'))
WHERE snapshot_sha256 IS NULL;

ALTER TABLE generated_documents ALTER COLUMN snapshot_sha256 SET NOT NULL;

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint
        WHERE conname = 'ck_generated_documents_snapshot_sha256'
            AND conrelid = 'generated_documents'::regclass
    ) THEN
        ALTER TABLE generated_documents ADD CONSTRAINT ck_generated_documents_snapshot_sha256
            CHECK (octet_length(snapshot_sha256) = 32);
    END IF;
END
$$;

CREATE UNIQUE INDEX IF NOT EXISTS ux_generated_documents_snapshot
    ON generated_documents (case_id, document_type, COALESCE(bank_name, ''), snapshot_sha256);

CREATE TABLE IF NOT EXISTS idempotency_keys (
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

CREATE INDEX IF NOT EXISTS ix_idempotency_keys_expiry ON idempotency_keys (expires_at);

CREATE OR REPLACE FUNCTION touch_row_version() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    NEW.version := OLD.version + 1;
    NEW.updated_at := now();
    RETURN NEW;
END;
$$;

DROP TRIGGER IF EXISTS trg_extracted_fields_version ON extracted_fields;
CREATE TRIGGER trg_extracted_fields_version
    BEFORE UPDATE ON extracted_fields
    FOR EACH ROW EXECUTE FUNCTION touch_row_version();
DROP TRIGGER IF EXISTS trg_transactions_version ON transactions;
CREATE TRIGGER trg_transactions_version
    BEFORE UPDATE ON transactions
    FOR EACH ROW EXECUTE FUNCTION touch_row_version();
DROP TRIGGER IF EXISTS trg_action_items_version ON action_items;
CREATE TRIGGER trg_action_items_version
    BEFORE UPDATE ON action_items
    FOR EACH ROW EXECUTE FUNCTION touch_row_version();
DROP TRIGGER IF EXISTS trg_risk_flags_version ON risk_flags;
CREATE TRIGGER trg_risk_flags_version
    BEFORE UPDATE ON risk_flags
    FOR EACH ROW EXECUTE FUNCTION touch_row_version();
DROP TRIGGER IF EXISTS trg_appeals_version ON appeals;
CREATE TRIGGER trg_appeals_version
    BEFORE UPDATE ON appeals
    FOR EACH ROW EXECUTE FUNCTION touch_row_version();

COMMIT;

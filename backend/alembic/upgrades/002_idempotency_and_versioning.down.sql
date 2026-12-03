BEGIN;

DROP TRIGGER IF EXISTS trg_appeals_version ON appeals;
DROP TRIGGER IF EXISTS trg_risk_flags_version ON risk_flags;
DROP TRIGGER IF EXISTS trg_action_items_version ON action_items;
DROP TRIGGER IF EXISTS trg_transactions_version ON transactions;
DROP TRIGGER IF EXISTS trg_extracted_fields_version ON extracted_fields;
DROP FUNCTION IF EXISTS touch_row_version();

DROP TABLE IF EXISTS idempotency_keys;

DROP INDEX IF EXISTS ux_generated_documents_snapshot;
ALTER TABLE generated_documents
    DROP CONSTRAINT IF EXISTS ck_generated_documents_snapshot_sha256,
    DROP COLUMN IF EXISTS snapshot_sha256;

DROP INDEX IF EXISTS ix_appeals_risk_flag;
DROP INDEX IF EXISTS ux_appeals_receipt;
ALTER TABLE appeals
    DROP CONSTRAINT IF EXISTS ck_appeals_resolution_state,
    DROP CONSTRAINT IF EXISTS ck_appeals_statement,
    DROP CONSTRAINT IF EXISTS ck_appeals_contact_email,
    DROP CONSTRAINT IF EXISTS ck_appeals_receipt,
    DROP COLUMN IF EXISTS version,
    DROP COLUMN IF EXISTS updated_at,
    DROP COLUMN IF EXISTS receipt;

ALTER TABLE risk_flags
    DROP COLUMN IF EXISTS version,
    DROP COLUMN IF EXISTS reviewed_at,
    DROP COLUMN IF EXISTS reviewed_by,
    DROP COLUMN IF EXISTS review_note;

ALTER TABLE action_items DROP COLUMN IF EXISTS version;
ALTER TABLE transactions DROP COLUMN IF EXISTS version;
ALTER TABLE extracted_fields DROP COLUMN IF EXISTS version;

COMMIT;

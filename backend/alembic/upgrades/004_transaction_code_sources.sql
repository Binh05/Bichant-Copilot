BEGIN;

ALTER TABLE transactions
    ADD COLUMN IF NOT EXISTS transaction_code_evidence_id UUID REFERENCES evidence(id) ON DELETE SET NULL,
    ADD COLUMN IF NOT EXISTS suggested_transaction_code TEXT;

COMMIT;

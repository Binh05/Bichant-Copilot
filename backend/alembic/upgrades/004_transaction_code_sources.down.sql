BEGIN;

ALTER TABLE transactions
    DROP COLUMN IF EXISTS suggested_transaction_code,
    DROP COLUMN IF EXISTS transaction_code_evidence_id;

COMMIT;

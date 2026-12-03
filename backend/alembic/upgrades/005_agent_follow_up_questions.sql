BEGIN;
ALTER TABLE followup_questions
    ADD COLUMN IF NOT EXISTS target_field TEXT
        CHECK (target_field IN (
            'amount_vnd', 'occurred_at', 'transaction_code', 'bank_name',
            'counterparty_account', 'direction', 'role'
        )),
    ADD COLUMN IF NOT EXISTS target_transaction_ids JSONB NOT NULL DEFAULT '[]'::jsonb
        CHECK (jsonb_typeof(target_transaction_ids) = 'array'),
    ADD COLUMN IF NOT EXISTS gap_code TEXT,
    ADD COLUMN IF NOT EXISTS allow_upload BOOLEAN NOT NULL DEFAULT false,
    ADD COLUMN IF NOT EXISTS written_by TEXT NOT NULL DEFAULT 'rules'
        CHECK (written_by IN ('ai', 'rules'));
COMMIT;

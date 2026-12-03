BEGIN;
ALTER TABLE followup_questions
    DROP COLUMN IF EXISTS written_by,
    DROP COLUMN IF EXISTS allow_upload,
    DROP COLUMN IF EXISTS gap_code,
    DROP COLUMN IF EXISTS target_transaction_ids,
    DROP COLUMN IF EXISTS target_field;
COMMIT;

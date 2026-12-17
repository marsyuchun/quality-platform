ALTER TABLE qd_workitem ADD COLUMN first_synced_at BIGINT;
ALTER TABLE qd_workitem ADD COLUMN updated_at BIGINT;
ALTER TABLE qd_workitem ADD COLUMN priority TEXT;
ALTER TABLE qd_workitem ADD COLUMN test_submission_date DATE;

ALTER TABLE qd_job ADD COLUMN updated_after VARCHAR(40) NOT NULL DEFAULT 'LAST_7_DAYS';

ALTER TABLE qd_workitem ADD COLUMN frontend_developer TEXT;
ALTER TABLE qd_workitem ADD COLUMN backend_developer TEXT;
ALTER TABLE qd_workitem ADD COLUMN test_owner TEXT;
ALTER TABLE qd_workitem ADD COLUMN planned_finish DATE;
CREATE INDEX idx_workitem_planned_finish ON qd_workitem(project_id, category, planned_finish);

-- Existing baselines predate the searchable fields. Use the normal per-project backfill on the next run.
UPDATE qd_project SET requirement_fields_version = requirement_fields_version + 1
WHERE id IN (SELECT project_id FROM qd_checkpoint WHERE data_type = 'REQUIREMENT');

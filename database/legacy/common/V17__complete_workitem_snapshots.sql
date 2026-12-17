ALTER TABLE qd_workitem ADD COLUMN raw_fields_json LONGTEXT;

-- Existing requirement baselines only collected configured fields, not complete details.
UPDATE qd_project SET requirement_fields_version = requirement_fields_version + 1
WHERE id IN (SELECT project_id FROM qd_checkpoint WHERE data_type = 'REQUIREMENT');

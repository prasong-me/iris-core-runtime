-- Candidate DDL for review and isolated tests only. No automatic migration.
-- Use a non-exposed schema; do not add it to Data API exposed schemas.
CREATE SCHEMA iris_runtime_private;
REVOKE ALL ON SCHEMA iris_runtime_private FROM PUBLIC, anon, authenticated, service_role;
CREATE TABLE iris_runtime_private.event_logbooks (
  scope_id text NOT NULL CHECK (char_length(scope_id) BETWEEN 1 AND 160),
  job_id text NOT NULL CHECK (char_length(job_id) BETWEEN 1 AND 160),
  snapshot bytea NOT NULL CHECK (octet_length(snapshot) BETWEEN 1 AND 8388608),
  snapshot_sha256 text NOT NULL CHECK (snapshot_sha256 ~ '^[0-9a-f]{64}$'),
  revision bigint NOT NULL CHECK (revision > 0),
  PRIMARY KEY (scope_id, job_id)
);
ALTER TABLE iris_runtime_private.event_logbooks ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON TABLE iris_runtime_private.event_logbooks FROM PUBLIC, anon, authenticated, service_role;
-- Only the separately authorized existing database backend role may get access.
-- No HTTP/Data API grant, no secret, no production permission change in this candidate.

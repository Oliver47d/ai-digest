-- Portable storage schema. Apply explicitly to your own empty PostgreSQL database.
-- Does not contain production data, identities, credentials or resource IDs.
BEGIN;
CREATE TABLE intel_candidates (
  _id text PRIMARY KEY,
  record jsonb NOT NULL,
  create_time timestamptz NOT NULL DEFAULT now(),
  update_time timestamptz NOT NULL DEFAULT now(),
  CHECK (record ? 'tenant' AND record ? 'candidate_key')
);
CREATE UNIQUE INDEX candidate_identity ON intel_candidates ((record->>'tenant'), (record->>'candidate_key'));
CREATE INDEX candidate_status ON intel_candidates ((record->>'tenant'), (record->>'status'));
CREATE INDEX candidate_item ON intel_candidates ((record->>'tenant'), (record->>'item_id'), (record->>'revision'));

CREATE TABLE intel_frozen (
  _id text PRIMARY KEY,
  record jsonb NOT NULL,
  create_time timestamptz NOT NULL DEFAULT now(),
  update_time timestamptz NOT NULL DEFAULT now(),
  CHECK (record ? 'tenant' AND record ? 'entry_key')
);
CREATE UNIQUE INDEX frozen_identity ON intel_frozen ((record->>'tenant'), (record->>'entry_key'));
CREATE INDEX frozen_library ON intel_frozen ((record->>'tenant'), (record->>'status'), (record->>'record_type'), (record->>'date'));
CREATE INDEX frozen_detail ON intel_frozen ((record->>'tenant'), (record->>'item_id'), (record->>'published_at'));
CREATE INDEX frozen_batch ON intel_frozen ((record->>'tenant'), (record->>'publication_id'), (record->>'status'));
CREATE INDEX frozen_boards ON intel_frozen ((record->>'tenant'), (record->>'board_id'), (record->>'status'), (record->>'date'), (record->>'published_at'));

CREATE TABLE intel_runs (
  _id text PRIMARY KEY,
  record jsonb NOT NULL,
  create_time timestamptz NOT NULL DEFAULT now(),
  update_time timestamptz NOT NULL DEFAULT now(),
  CHECK (record ? 'tenant' AND record ? 'run_id')
);
CREATE UNIQUE INDEX run_identity ON intel_runs ((record->>'tenant'), (record->>'run_id'));
CREATE INDEX run_recent ON intel_runs ((record->>'tenant'), (record->>'record_type'), (record->>'observed_at'));
CREATE INDEX run_board ON intel_runs ((record->>'tenant'), (record->>'board_id'), (record->>'date'), (record->>'observed_at'));

CREATE TABLE intel_sources (
  _id text PRIMARY KEY,
  record jsonb NOT NULL,
  create_time timestamptz NOT NULL DEFAULT now(),
  update_time timestamptz NOT NULL DEFAULT now(),
  CHECK (record ? 'tenant' AND record ? 'source_id')
);
CREATE UNIQUE INDEX source_identity ON intel_sources ((record->>'tenant'), (record->>'source_id'));
CREATE INDEX source_core ON intel_sources ((record->>'tenant'), (record->>'core_daily'), (record->>'health'));
COMMIT;

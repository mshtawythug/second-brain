-- A claim survives deletion and replacement of the document UUID.
-- Keep pending operations separate from proven synchronized generations.
CREATE TABLE IF NOT EXISTS mirror_publications (
    operation_id uuid PRIMARY KEY,
    document_id uuid NOT NULL UNIQUE,
    previous_id uuid UNIQUE,
    path_hash text NOT NULL UNIQUE CHECK (length(path_hash) = 64),
    prior_hash text CHECK (length(prior_hash) = 64),
    target_hash text CHECK (length(target_hash) = 64),
    row_hash text NOT NULL CHECK (length(row_hash) = 64),
    protocol smallint NOT NULL DEFAULT 1 CHECK (protocol = 1)
);

CREATE TABLE IF NOT EXISTS mirror_baselines (
    document_id uuid PRIMARY KEY,
    path_hash text NOT NULL CHECK (length(path_hash) = 64),
    file_hash text NOT NULL CHECK (length(file_hash) = 64),
    row_hash text NOT NULL CHECK (length(row_hash) = 64)
);

COMMENT ON TABLE mirror_publications IS 'brain mirror publications v1';
COMMENT ON TABLE mirror_baselines IS 'brain mirror baselines v1';

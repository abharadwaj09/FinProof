BEGIN;

CREATE TABLE alembic_version (
    version_num VARCHAR(32) NOT NULL,
    CONSTRAINT alembic_version_pkc PRIMARY KEY (version_num)
);

-- Running upgrade  -> 3a9dadd9c171

CREATE TABLE documents (
    document_id VARCHAR NOT NULL,
    filename VARCHAR NOT NULL,
    company VARCHAR NOT NULL,
    PRIMARY KEY (document_id)
);

CREATE TABLE query_traces (
    trace_id VARCHAR NOT NULL,
    question VARCHAR NOT NULL,
    result JSON NOT NULL,
    PRIMARY KEY (trace_id)
);

CREATE TABLE facts (
    fact_id VARCHAR NOT NULL,
    document_id VARCHAR NOT NULL,
    company VARCHAR NOT NULL,
    metric_raw VARCHAR NOT NULL,
    metric_normalized VARCHAR NOT NULL,
    value VARCHAR NOT NULL,
    raw_text VARCHAR NOT NULL,
    scale BIGINT NOT NULL,
    currency VARCHAR,
    fact_type VARCHAR(9) NOT NULL,
    period VARCHAR NOT NULL,
    period_start_date DATE,
    period_end_date DATE NOT NULL,
    period_type VARCHAR NOT NULL,
    scope VARCHAR NOT NULL,
    reporting_basis VARCHAR NOT NULL,
    restated BOOLEAN NOT NULL,
    pdf_page_index INTEGER NOT NULL,
    printed_page_number INTEGER,
    table_id VARCHAR,
    row INTEGER,
    col INTEGER,
    bbox JSON NOT NULL,
    extraction_method VARCHAR NOT NULL,
    extraction_confidence FLOAT NOT NULL,
    PRIMARY KEY (fact_id),
    CHECK (extraction_confidence BETWEEN 0 AND 1),
    CHECK (pdf_page_index >= 0),
    FOREIGN KEY(document_id) REFERENCES documents (document_id),
    CONSTRAINT fact_type CHECK (fact_type IN ('monetary', 'percent', 'ratio', 'per_share', 'count'))
);

CREATE INDEX ix_facts_document_id ON facts (document_id);

CREATE TABLE fact_relations (
    source_id VARCHAR NOT NULL,
    target_id VARCHAR NOT NULL,
    relation VARCHAR NOT NULL,
    PRIMARY KEY (source_id, target_id, relation),
    FOREIGN KEY(source_id) REFERENCES facts (fact_id),
    FOREIGN KEY(target_id) REFERENCES facts (fact_id)
);

INSERT INTO alembic_version (version_num) VALUES ('3a9dadd9c171') RETURNING alembic_version.version_num;

-- Running upgrade 3a9dadd9c171 -> 01062329fe4f

ALTER TABLE documents ADD COLUMN session_hash VARCHAR;

ALTER TABLE documents ADD COLUMN sha256 VARCHAR;

ALTER TABLE documents ADD COLUMN status VARCHAR DEFAULT 'queued' NOT NULL;

ALTER TABLE documents ADD COLUMN progress INTEGER DEFAULT '0' NOT NULL;

ALTER TABLE documents ADD COLUMN error VARCHAR;

ALTER TABLE documents ADD COLUMN page_count INTEGER;

ALTER TABLE documents ADD COLUMN page_text JSON;

CREATE UNIQUE INDEX uq_session_pdf ON documents (session_hash, sha256);

ALTER TABLE query_traces ADD COLUMN document_id VARCHAR;

CREATE INDEX ix_query_traces_document_id ON query_traces (document_id);

UPDATE alembic_version SET version_num='01062329fe4f' WHERE alembic_version.version_num = '3a9dadd9c171';

-- Running upgrade 01062329fe4f -> ab2233445566

ALTER TABLE documents ADD COLUMN statements JSON;

ALTER TABLE facts ALTER COLUMN metric_normalized DROP NOT NULL;

ALTER TABLE facts ALTER COLUMN period_end_date DROP NOT NULL;

UPDATE alembic_version SET version_num='ab2233445566' WHERE alembic_version.version_num = '01062329fe4f';

-- Running upgrade ab2233445566 -> ba042b22f311

ALTER TABLE facts ADD COLUMN statement VARCHAR;

ALTER TABLE facts ADD COLUMN section VARCHAR;

UPDATE alembic_version SET version_num='ba042b22f311' WHERE alembic_version.version_num = 'ab2233445566';

-- Running upgrade ba042b22f311 -> c092bb713dd0

ALTER TABLE documents ENABLE ROW LEVEL SECURITY;

ALTER TABLE facts ENABLE ROW LEVEL SECURITY;

ALTER TABLE fact_relations ENABLE ROW LEVEL SECURITY;

ALTER TABLE query_traces ENABLE ROW LEVEL SECURITY;

ALTER TABLE alembic_version ENABLE ROW LEVEL SECURITY;

UPDATE alembic_version SET version_num='c092bb713dd0' WHERE alembic_version.version_num = 'ba042b22f311';

COMMIT;


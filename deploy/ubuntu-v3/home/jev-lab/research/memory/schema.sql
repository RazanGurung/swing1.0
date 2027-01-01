PRAGMA foreign_keys = ON;
PRAGMA journal_mode = WAL;

CREATE TABLE IF NOT EXISTS hypotheses (
    id INTEGER PRIMARY KEY,
    title TEXT NOT NULL,
    hypothesis TEXT NOT NULL,
    rationale TEXT NOT NULL,
    falsification_criteria TEXT NOT NULL,
    model TEXT,
    prompt_version TEXT,
    status TEXT NOT NULL DEFAULT 'proposed'
        CHECK (status IN (
            'proposed',
            'testing',
            'supported',
            'rejected',
            'inconclusive',
            'retired'
        )),
    created_at TEXT NOT NULL DEFAULT (
        strftime('%Y-%m-%dT%H:%M:%fZ', 'now')
    )
);

CREATE TABLE IF NOT EXISTS evidence (
    id INTEGER PRIMARY KEY,
    source TEXT NOT NULL,
    source_reference TEXT NOT NULL,
    symbol TEXT,
    timeframe TEXT,
    observed_at TEXT NOT NULL,
    available_at TEXT NOT NULL,
    data_json TEXT NOT NULL CHECK (json_valid(data_json)),
    created_at TEXT NOT NULL DEFAULT (
        strftime('%Y-%m-%dT%H:%M:%fZ', 'now')
    )
);

CREATE TABLE IF NOT EXISTS experiments (
    id INTEGER PRIMARY KEY,
    hypothesis_id INTEGER NOT NULL,
    methodology TEXT NOT NULL,
    methodology_version TEXT NOT NULL,
    dataset_reference TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending'
        CHECK (status IN (
            'pending',
            'running',
            'completed',
            'failed'
        )),
    metrics_json TEXT CHECK (
        metrics_json IS NULL OR json_valid(metrics_json)
    ),
    limitations TEXT,
    created_at TEXT NOT NULL DEFAULT (
        strftime('%Y-%m-%dT%H:%M:%fZ', 'now')
    ),
    FOREIGN KEY (hypothesis_id) REFERENCES hypotheses(id)
);

CREATE TABLE IF NOT EXISTS experiment_evidence (
    experiment_id INTEGER NOT NULL,
    evidence_id INTEGER NOT NULL,
    role TEXT NOT NULL CHECK (
        role IN ('supporting', 'contradictory', 'context')
    ),
    PRIMARY KEY (experiment_id, evidence_id, role),
    FOREIGN KEY (experiment_id) REFERENCES experiments(id),
    FOREIGN KEY (evidence_id) REFERENCES evidence(id)
);

CREATE TABLE IF NOT EXISTS findings (
    id INTEGER PRIMARY KEY,
    experiment_id INTEGER NOT NULL,
    conclusion TEXT NOT NULL,
    validation_status TEXT NOT NULL DEFAULT 'unreviewed'
        CHECK (validation_status IN (
            'unreviewed',
            'supported',
            'contradicted',
            'inconclusive'
        )),
    limitations TEXT NOT NULL,
    future_research TEXT,
    created_at TEXT NOT NULL DEFAULT (
        strftime('%Y-%m-%dT%H:%M:%fZ', 'now')
    ),
    FOREIGN KEY (experiment_id) REFERENCES experiments(id)
);

CREATE TABLE IF NOT EXISTS model_evaluations (
    id INTEGER PRIMARY KEY,
    run_id TEXT NOT NULL,
    benchmark_version TEXT NOT NULL,
    model TEXT NOT NULL,
    case_id TEXT NOT NULL,
    evidence_json TEXT CHECK (
        evidence_json IS NULL OR json_valid(evidence_json)
    ),
    expected_answer TEXT,
    response_json TEXT CHECK (
        response_json IS NULL OR json_valid(response_json)
    ),
    passed INTEGER CHECK (passed IN (0, 1)),
    error TEXT,
    duration_seconds REAL,
    created_at TEXT NOT NULL DEFAULT (
        strftime('%Y-%m-%dT%H:%M:%fZ', 'now')
    ),
    UNIQUE (run_id, model, case_id)
);

CREATE INDEX IF NOT EXISTS idx_hypothesis_status
ON hypotheses(status);

CREATE INDEX IF NOT EXISTS idx_evidence_market
ON evidence(symbol, timeframe, observed_at);

CREATE INDEX IF NOT EXISTS idx_experiment_hypothesis
ON experiments(hypothesis_id);

CREATE INDEX IF NOT EXISTS idx_finding_experiment
ON findings(experiment_id);

PRAGMA user_version = 1;

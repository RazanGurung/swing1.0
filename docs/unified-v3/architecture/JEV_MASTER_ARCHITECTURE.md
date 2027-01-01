# JEV master architecture

Three diagrams are kept apart on purpose. Only the first is a statement of intent.

## 1. Intended architecture (target)

```mermaid
flowchart TD
    A[Live and Historical Market Data] --> B[Shared Data Collection and Storage]
    B --> C[AI Research and Hypotheses]
    B --> D[Specialist Agents]
    B --> E[Market Regime Intelligence]
    C --> F[Knowledge and Research Memory]
    D --> G[Model Evaluation and Rehabilitation]
    G --> H[Dynamic Model Weighting]
    D --> I[JEV Central Brain - Fusion]
    H --> I
    E --> I
    F --> I
    J[LLM Reasoning] -.-> I
    I --> K[Trade Economics] --> L[Risk and Capital] --> M[Leverage Intelligence] --> N[Entry and Exit]
    N --> O{Final Decision}
    O -->|Long or Short| P[JEV Paper Trading]
    O -->|No Trade| Q[Rejected Opportunity Tracking]
    P --> R[Independent Decision Evaluation]
    Q --> R
    B --> S[Original Central Benchmark] --> T[Benchmark Portfolio] --> R
    R --> U[Investigate] --> W[Research Questions] --> X[Generate Corrections] --> Y[Historical Replay] --> Z[Prospective Shadow] --> AA{Independent Validation}
    AA -->|Failed| U
    AA -->|Insufficient| Z
    AA -->|Passed| AB[Promotion and Rollback]
    AB --> D
    AB --> F
    AB --> I
```

## 2. Source-confirmed architecture (this release)

Derived by reading the repository, not by running it. Solid = a reader or writer exists in source. Dotted = **no consumer was found**. Grey = not traced to a conclusion.
Where the code differs from the intended sequence it is drawn as the code does it: risk, execution and economics are *inputs to* Fusion, not stages after it, and Fusion prices all of 1x-20x itself.

```mermaid
flowchart TD
    Data[Market archive] --> Spec[Specialists]
    Data -.-> Reg[Regime]
    Spec --> Rehab[Rehabilitation] --> Wt[Dynamic Weighting]
    Hyp[Hypotheses] --> Know[Knowledge Policy - what Fusion reads]
    Prom0[Promotion controller] --> Find[Promotion findings - not policy]
    Find -. unconfirmed transfer .-> Know
    Spec --> Fus[JEV Central Brain / Fusion]
    Wt --> Fus
    Reg --> Fus
    Know --> Fus
    Rehab --> Fus
    Risk[Risk engine] --> Fus
    Exec[Entry & Exit engine] --> Fus
    Econ[Trade Economics, default off] --> Fus
    Fus --> Paper[Paper portfolio]
    Fus --> Rej[Rejected opportunities]
    Paper --> DE[Decision Evaluation]
    Rej --> DE
    Cen[Original Central benchmark] --> DE
    DE --> Q[Research questions] --> Corr[Corrections] -. not traced .-> Replay[Historical replay] -. not traced .-> Shadow[Shadow] --> Val[Validation] --> Prom[Promotion / rollback] --> Fus
    DE -. switch off by default .-> Rehab
    Lev[Leverage exploration] -.-x Fus
    LLM[LLM reasoning] -.-x Fus
    Econ -.-x Risk
```

## 3. Runtime-confirmed architecture

**Not drawn as a static diagram.** A reconciliation against deployed Ubuntu was performed on 2027-01-01 (see `CODEX_HANDOFF.md`). The dashboard's "Actual system" view derives this layer live; a frozen drawing would go stale.

**Formerly:** It requires production evidence from Ubuntu (Fusion's per-decision engine-usage rows, publication timestamps, scheduler state). The dashboard derives the runtime layer live from publications; this document does not freeze it. Codex supplies the evidence in `CODEX_HANDOFF.md`.

## What the source audit found that the intended diagram does not show
- Fusion itself prices every alternative from NO TRADE through 20x and records why each was rejected (`pipeline.py`). Leverage exploration is a parallel research engine; no Fusion module references it.
- The risk engine can only *lower* Fusion's leverage cap. It is an input, not a later stage.
- Trade economics exists inside Fusion's expected-value stage as optional parameters that are off unless supplied.
- The LLM reasoning layer is advisory and is not referenced by the decision path.
- Specialist feedback into rehabilitation exists in this branch but is off unless an operator flag file exists; the deployed rehabilitation release does not contain it.
- Fusion's Knowledge Policy (a separate store Fusion reads) and the promotion controller's retained findings are two different things; the transfer between them is unconfirmed.

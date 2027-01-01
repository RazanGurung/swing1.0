# Scanner Operator Screenshot Review — October 19, 2026

The operator verified the updated Opportunity Scanner live on `127.0.0.1:5001` and supplied screenshots taken at 15:53:23, 15:53:37, 15:53:47, and 15:53:55 PDT. This review documents the verified real-time operation of the weekly CVD baseline trajectory engine, the elimination of false opposing divergences on bottom reversals, and the orderflow friction watchdog guards.

---

## 1. DRAM: Elimination of False Bear Divergence on Net Delta Recovery (15:53:55 PDT)

At 15:53:55 PDT, DRAM trades at **$48.557**, up **+3.69% 24h** and **+4.47% WoW**.
It is classified as **`LONG CANDIDATE • BOTTOM REV`** with intensity **79 / 100** and zero warning tags.

### 1.1 Before vs. After Behavior
- **Prior Flawed Behavior (3:03 PM PDT)**:
  - The naive divergence formula checked `currCvd < 0 && isHigherPrice`.
  - Because current week delta was `-87.99k` (nominally negative), the engine slapped DRAM with a red warning: `MIXED · opposing weekly CVD bear divergence` and demoted it from Long Candidate to `WATCH`.
- **Verified Behavior (3:53 PM PDT)**:
  - Previous closed week CVD was **`-826.42k`** (extreme distribution).
  - Current week CVD is **`-87.99k`**, representing a **`+738.43k` net volume delta recovery**.
  - With baseline trajectory logic, the engine recognizes that delta improved dramatically rather than deteriorating (`currCvd > prevCvd`), evaluating `isBearDiv = false`.
  - DRAM is cleanly restored to **`LONG CANDIDATE` (79 / 100)** without any contradictory warning labels.

### 1.2 Telemetry & Factor Breakdown
- **Signal**: `-41% ATH (+3.7%)`
- **Guidance**: *"Watch for a sustained rebound from the lower range."*
- **Sub-Factor Scores**:
  - **VWAP**: 82 (price $48.557 testing 7D rolling VWAP $48.832, -0.6% below)
  - **Volume Profile**: 65 (POC $48.95, VAL $44.817)
  - **Volume**: 60 ($112.04M 24h volume, $71.41M OI, 1.57x turnover)
  - **CVD**: 57 (90D oscillator -0.421, weekly CVD -87.99k vs. -826.42k prev, divergence clear)
  - **Price Extension**: 35 (18% from low)

---

## 2. ZEC: Prevention of False Whipsaw into Short Candidate (15:53:23 PDT)

At 15:53:23 PDT, ZEC trades at **$1,152.2**, up **+2.77% 24h**.
It is classified as **`NO BIAS WATCH`** with intensity **74 / 100**.

### 2.1 Before vs. After Behavior
- **Prior Flawed Behavior (3:11 PM PDT)**:
  - Prior week CVD was `-125.85k`, and current week CVD was `-12.88k` (net delta improved by **`+112.97k`**).
  - The naive check falsely flagged `isBearDiv = true`, immediately whipsawing ZEC from an 80-point long into the **#1 Short Candidate (90 / 100)** with `CVD SHORT • Weekly bear div (+0.6% WoW)`.
- **Verified Behavior (3:53 PM PDT)**:
  - The upgraded baseline trajectory comparison correctly evaluates `isBearDiv = false` because delta is recovering upward toward zero rather than expanding downward.
  - ZEC is stripped of fake short bias and held neutrally in **`NO BIAS WATCH (74)`**.

---

## 3. MU: Genuine Divergence with Live Orderflow Watchdog Protection (15:53:47 PDT)

At 15:53:47 PDT, MU trades at **$907.95**, up **+3.25% 24h** and **+2.98% WoW**.
It is classified as **`SHORT WATCH • CVD SHORT`** with intensity **75 / 100**.

### 3.1 Genuine Weekly Bear Divergence Qualification
- Prior week CVD was **`+915.36`** (positive net buyer flow).
- Current week CVD collapsed to **`-2.98k`** (flipped net negative) while price advanced **`+2.98% WoW`**.
- Because delta deteriorated below positive baseline (`currCvd < 0`), the engine correctly flags `Weekly bear divergence candidate`.

### 3.2 Watchdog Friction Intervention
Rather than blindly promoting MU into a top Short Candidate, the live orderflow watchdog intervened:
- **Taker Order Flow**: `$46.97k buys vs. $12.64k sells` (aggressive buyer-dominated flow across 43 trades).
- **Copilot Pressure**: Detected active buyer absorption (`BUY • 83% conviction`).
- **Score Adjustment**: Applied a **`-10 intensity`** friction penalty and displayed:
  - Status: **`SHORT WATCH`** (held back from active execution)
  - Warning: `⚠️ Buy friction (83%)`
  - Tag: `MIXED · opposing Copilot pressure`
  - Guidance: *"Watch for rejection after a weekly CVD divergence candidate."*
This validates live trade safety: the system prevents shorting directly into an aggressive buyer wall until friction clears.

---

## 4. SKHX: Clean Bottom Reversal & Drawer Factor Alignment (15:53:37 PDT)

At 15:53:37 PDT, SKHX trades at **$968.36**, up **+5.35% 24h** and **+6.69% WoW**.
It is classified as **`LONG CANDIDATE • BOTTOM REV`** with intensity **81 / 100**.

### 4.1 Drawer Text Suppression
- Weekly CVD is positive and expanding: **`+37.87k`** vs. **`-219.12k` prev**.
- 90D CVD oscillator is `-0.564` (reflecting multi-month structural discount).
- The drawer detail guard in `scanner-detail.js` correctly suppressed the contradictory legacy string `"Bearish reversal candidate"` against 24h price, keeping the factor telemetry (CVD score 75) clean and unconflicted on a Long setup.

---

## 5. Architectural Parity Summary

| Component | Status | Verification Detail |
|---|---|---|
| **Go Backend** (`cvd_weekly.go`) | **Verified** | `TestComputeWeeklyCVDDeltaRecoveryDoesNotTriggerBearDivergence` passed; live `/api/cvd-scan` outputs verified. |
| **JavaScript Engine** (`scanner-service.js`) | **Verified** | 105/105 `scanner-service.test.js` tests passed; 19/19 `scanner-accuracy.test.js` tests passed. |
| **Python Model** (`scanner_model.py`) | **Verified** | 85/85 tests passed; 5,000 Monte Carlo simulation runs confirmed 100% agreement. |
| **Live UI Drawer** (`scanner-detail.js`) | **Verified** | Verified live on port 5001 across DRAM, ZEC, MU, and SKHX. |

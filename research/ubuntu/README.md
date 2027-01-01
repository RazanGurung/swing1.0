# Ubuntu research services

Recovered from the running Ubuntu server at the same base revision as the Windows web project (e25fdc9). This directory contains service **source**, not a running installation. Paths below this directory mirror paths under the Ubuntu service user's home. The web application itself lives at ~/jev-lab/jev.

| Directory | Responsibility |
| --- | --- |
| trackb-ml, trackb-structure | Directional and structural forecasts |
| track-b-validation | Independent validation source only |
| market-archive, jev-lab/history | Data capture and candle recovery |
| paper-lab, central-lab, paper-feed | Paper execution, Central decisions, funding and mark collection |
| hypothesis-lab, knowledge-lab | Independent hypothesis testing and shadow evaluation |
| evaluation-lab, ml-evaluation, analytical-evaluation | Independent performance measurement |
| jev-lab/registry-ops | Registry deployment checks and timer recovery |

The current dashboard source lives in web/src/research-lab. The presentation adapter in central-lab/display.py adds optional read-only summaries to the authenticated paper response. The Go server also serves the tracked web/dist build. Build and test the web application from Windows before deploying it. Keep deployment separate from research service installation.

This source snapshot omits databases, candles, logs, credentials, fitted artifacts, validation locks, service state, generated origin ledgers and old one-off deployment helpers. Some directories intentionally contain pinned code copies used by independent evaluators. Ubuntu service paths and Linux sandbox tools are required to run the workers. Some per-service notes describe previous deployment steps rather than a clean installation. Do not run installation scripts against a live server as part of a web build.

The optional archived forecasts belong in research/registry/historical/origins on the target host. Retain the deployed copy during updates. A fresh checkout needs a separate verified copy of those files for the full historical registry and activation checks. No GitHub credentials are needed on the server for deployment by SSH.

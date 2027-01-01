# Codex handoff: architecture alignment

Branch `feature/jev-architecture-alignment`, created from `release/jev-central-brain-v3` (`da004b7`). Local only: not pushed, merged or deployed. **Testing was frozen for this assignment; nothing below has been run through the test suites.** The bundle compiles (`node build.mjs`, output restored) and the new page renders without errors against the repository fixtures in a one-off script. That is all that was executed.

## What changed (frontend and docs only)
| File | Change |
|---|---|
| `web/src/research-lab/architecture.js` | new: component and connection model, status derivation (pure) |
| `web/src/research-lab/pages-workflow.js` | new: Live Intelligence Workflow page, inspector, decision journey, controller helper |
| `web/src/research-lab/nav.js` | twelve sections replace eight; every previous page id kept; `wf_workflow` added |
| `web/src/research-lab/pages.js` | registers `wf_workflow` |
| `web/src/research-lab/research-lab.js` | click and change handlers for `data-rl-wf`, `data-rl-wf-find`, `data-rl-wf-decision` (UI state only) |
| `web/src/research-lab/pages-unified.js` | Executive page links to the workflow |
| `web/styles.css` | workflow styles, responsive and reduced-motion-safe (no animation) |
| `web/src/research-lab/__tests__/` | group-name assertions updated (`nav-controller`, `pages`, `pages-central-brain`); new `pages-workflow.test.js` **written, not run** |
| `docs/unified-v3/architecture/` | this folder |

No Go, Python, route, policy, migration, schedule or Ubuntu change. `deploy/releases/route-inventory-v3.json` is unchanged, so the route-inventory contract is unaffected. No new dependency.

## Compatibility
Every one of the 141 previous page ids is still reachable (142 now, including `wf_workflow`). Deep links by page id work. Anything that referenced the old group *names* (for example a saved "collapsed group" preference keyed by `'05 Research & Development'`) will simply not match and default to expanded.

## Later verification (when the freeze lifts)
1. Frontend suite: the three edited nav tests and `pages-workflow.test.js` must pass; expect further nav-name assertions in other suites to need the same one-line update.
2. Real browser at 1440 px and at an iPhone width through Tailscale: below 900 px the SVG is hidden and the department cards show; check the inspector, filters, zoom, and the decision selector.
3. Against Ubuntu's real publications: confirm that `weighting`, `regime`, `rehabilitation`, `risk` and `execution` show CONSUMPTION_CONFIRMED and that `knowledge` shows CONFIGURED (fails open) as the fixtures do; confirm no component shows HEALTHY_IDLE when its publication is past its window.

## Production evidence needed from you
- Fusion `contributions` publication with `engines` rows on the deployed build (this is the only consumption evidence the workflow accepts).
- Timer and service state per engine, if you want RUNNING / SCHEDULED / FAILED to be representable (requires a publication; see `OBSERVABILITY_GAPS.md`).
- Whether `specialist_feedback.enabled` exists in the rehabilitation `configuration/` directory.
- A check of the "not traced" connections in `INTEGRATION_GAPS.md` against the deployed code.

## Not done in this assignment, stated plainly
- Dedicated landing pages for Market Data, AI Research lifecycle, Specialist profiles, Knowledge & Skills lifecycle and Independent Verification comparison. Those sections reuse the existing pages; the lifecycle and profile views described in the brief are not built.
- The twelve-section Executive Overview rebuild (A to F). The existing Executive page is kept and now links to the workflow.
- Decision journey stages 8 and 9 (correction, learning) are NOT_RECORDED per decision because no publication links them.
- No read-only architecture API routes: the model is derived client-side from existing publications, so none were needed. If you prefer a server-side aggregate, it would need a route-inventory v4.
- The runtime-confirmed architecture diagram.
- Running / connected / contributing / improving for specialists individually (only the family level exists).

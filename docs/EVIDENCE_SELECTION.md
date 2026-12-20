# Evidence release review

Review base febff51 (review/verified-exports) includes the pricing fixes beyond c3e9717 (release/research-workspace). Main was 10eb1a5. The owner previously confirmed that clean source for Oracle. Image, launcher, mounts, CPU, driver, owner mapping and external hooks remain unverified. No new migration or entitlement change here. Review the inherited billing changes in [BILLING.md](BILLING.md) before crossing from main.

| Item | Disposition and verification |
| --- | --- |
| 2–5 | Fixed in components/Evidence.tsx, ResultsView.tsx, python-api/app.py and evidence.py. Frozen edge IDs plus run fingerprint, complete filtered order, checked rows ignoring filters, separate persisted version and owner-scoped compare-and-save. test_release_view.py test_view and test_measurements_and_snapshot_conflicts, scripts/evidence-browser.cjs. Older snapshots retain stored fields only. Missing structures never borrow the parent's structure. |
| 6 | Fixed in cohort_export. Canonical isomeric SMILES and numeric nM in Cohort, individual raw fields and cited decisions. Invalid or incompatible selections block export. Deselect them to include exclusion reasons in the manifest. |
| 7 | Preserved. test_original_schema compares complete cell values and types on frozen input with enrichment offline. Eight sheets, 12 compounds, 12 activity records and 12 relations. No Activity Evidence additions here. Historical 16-column default. CSV, GraphML and old workbook checked independently before and after edits. No real customer files used. |
| 8 | Fixed in api/scigraph.py and ResultsView SourceCoverage. test_deadline_retains_completed_graph_and_coverage covers two hop numbers. Unknown connector outcomes remain unknown. A returned record is not a claim of complete coverage. |
| 9 | Existing app/page.tsx chooser extended via identity_options for named parent-linked forms and stereo prefixes. test_identity_lookup, test_identity_second_page_and_partial and test_evidence.py cover source candidates, salts, stereo, cap, aliases and context. Bounded lookup can miss alternatives. Verify exact IDs. Existing pathway links are mappings only. Patent cross-references establish neither families nor legal status. |
| 10–12 | Retain existing two-hop film, viewers, task presets, price catalogue and owner gate. No curated sample. scripts/check-evidence.sh, scripts/pricing-browser.cjs, python-api/tests/test_workspace.py and [owner guide](ACADEMY_OWNER.md). Jobs describe one process. Pilot stays off. No live checkout or recovery. |
| 13 | Plain Next dev returned 404 on GET evidence and pathways and POST compound-view and measurements.xlsx under /api/search/{id}. Use FastAPI with the compiled UI. |
| 14 | Local tests only. Hosted CI, real providers, external deployment hooks and Oracle recovery require separate checks. |

## Local verification and owner release

Run from a clean checkout of the chosen commit. Build on the intended CPU. For staging use only isolated test storage and dummy provider settings. No customer files or production services.

```sh
rev=$(git rev-parse HEAD)
image=chemistry-verified:$(git rev-parse --short=12 HEAD)
docker build --build-arg SOURCE_REVISION="$rev" -t "$image" .
sh scripts/check-evidence.sh "$image"
docker run --rm -p 127.0.0.1:11079:10000 -e BILLING_DRIVER=sqlite -e SEARCH_DB=/tmp/runs.db -e BILLING_DB=/tmp/billing.db "$image"
```

Open http://127.0.0.1:11079/ for public pages. Research requires staging sign-in and owned runs. For offline browser QA use scripts/fixture-evidence.py only in a disposable network-none container with the exact temporary paths it checks and PYTHONPATH=/app/python-api:/app/api. Run scripts/evidence-browser.cjs with mounted Playwright core and headless browser as in BILLING.md, sharing that isolated network namespace. Never expose the fixture port. To run test_original_schema, put git show 10eb1a5:api/enrich_exports.py into a temporary legacy_export.py on the test PYTHONPATH. Repeat with febff51.

1. Owner only, after review. Inspect external hooks before merge. Build again from the approved merged SHA. Verify image ID, revision label and architecture. If transferring offline, docker save -o chemistry.tar "$image" and docker load -i chemistry.tar on the matching host. Verify file checksum and loaded ID. A merge does not replace the running container.
2. Record previous immutable image ID, launcher, mount sources and destinations, ports and network privately. Pause writes and drain jobs. Back up SEARCH_DB, exports and other mounted data consistently while stopped. Separately back up billing using a provider snapshot or pg_dump for Postgres or a cold SQLite copy with sidecars. Test restore on isolated copies with the previous and new images.
3. Preserve existing runtime settings, proxy and mounts. Change only the app image in the actual launcher. For Compose use docker compose up -d --no-deps --force-recreate SERVICE after pinning its image. For docker run retain the stopped old container and use the recorded options with the new image. Never delete volumes. Check /api/health, sign-in, a historical run, saved snapshot, full download and balances before resuming writes.
4. For rollback stop writes again and snapshot newer state. Recreate with the recorded old image and compatible mounts. Keep additive columns. If old billing logic cannot handle new writes, freeze checkout and reconcile on copies before switching. Never overwrite newer orders, credits or research with a stale backup.

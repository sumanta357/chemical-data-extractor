# Research workspace audit fixes

This review starts at `review/verified-exports` (`a3dfdd4`). It makes no pricing, quota, port, entry point, mount or provider changes. Keep the pilot disabled. The last owner-confirmed source for Oracle was `10eb1a5`. Verify the actual running image, driver and mounts privately before replacing it.

## What changed and what to check

| Audit items | Implementation and acceptance checks |
| --- | --- |
| 1–2 · Credits | `billing_store.finalize_search` uses one locked transaction for the reservation, use counter and usage event. Only an original allowance whose start precedes the reservation is charged. A later purchase keeps its quota. The search store persists the initial billable outcome before settlement. Failed, interrupted and partial workbook jobs release the reservation and preserve ownership. See `test_audit.py` and `scripts/check-postgres.sh`. |
| 3, 15 · Refunds and orders | `routes_billing.webhook` retains processed refund IDs. Only cumulative INR matching the original charge triggers full-refund handling. A prior full refund prevents late activation. Replay is idempotent. Reconciliation checks at most five unconfirmed orders from the last 24 hours, oldest first within that group. Account shows recent payments, queued access, refund totals, consumed, reserved and returned searches. The academic check classifies a domain. It cannot prove mailbox control. |
| 4–6, 10–11 · Measurements | `api/measurement_score.py` supplies the Overview, graph and workbook score policy. A bound, conflicting relation or unresolved modern ChEMBL qualifier cannot supply an exact score. Old records with no relation column retain legacy interpretation. Recorded values stay in the source data. Summary scores are descriptive and can mix conditions. Use Evidence to compare a single assay, species, endpoint and measurement context. |
| | ChEMBL observations use MEASURED_ACTIVITY. The historical Inhibitor Activities sheet retains its name. Check its Relation Type column. A cell response cannot by itself establish direct binding. Recorded isomeric SMILES take precedence. An ambiguous alias no longer selects whichever compound arrived last. Incomplete reported fields can display standardized values with a warning and cannot silently qualify for QSAR. |
| 7–8 · Files | `app._build_workbook` stages output under the run directory and checks the process exit, ZIP, sheets, graph row counts and Activity Evidence width before publication. New charged completions require the graph and a valid workbook. A graph without a workbook is partial. The owning researcher can retry above the results while the CSVs remain available. No additional search credit is charged. Retry can still query property and citation services and does not update a previous archive. Existing workbooks are never overwritten. Cleanup skips live jobs, transfers and rebuilds. Admission pauses when cleanup cannot reduce usage below the cap. |
| 9, 12–14 · Research UI | `clean_query_terms` preserves chemical punctuation. Identity retries never start a search. History pages are owner-scoped, including older retained runs after restart. Unsaved Evidence survives switching to History and back in the same tab. Switching runs, sign-out or reload discards in-memory drafts. Save before leaving a run. Empty target responses and patent retrieval failures have distinct messages. |
| 16–18 · Privacy and responsiveness | General AI prompts give methods help. Optional Evidence analysis previews the user message for 1–10 cited checks, including hidden selections. Only a deliberate send passes those fields to the configured external provider. Notes, projects and SMILES are excluded from the field list. Inspect free-text identifiers before sending. Verify model statements against the citations. The runner suppresses raw internal diagnostics and omits the query from launch logs. Private research files, history and backups still contain sensitive provenance. Evidence and receipts load on first use. The process caches up to 192 file digests by file identity, size and timestamps. Changed files invalidate the cache. A digest verifies saved bytes only. |

## Data and reconciliation

- Use the existing single-process Docker/FastAPI runtime. The jobs view and live-file guards are process-local. Never run two writers against the same search state. Keep the existing Supabase, Neon and Razorpay environment and owner UID. See [owner access](ACADEMY_OWNER.md).
- Startup adds a nullable `searches.charge_search` column to the separate SQLite SEARCH_DB, plus `refund_events` and an index in the billing store. No row or workbook conversion. In `search_owners.counted`, 0 reserves, 1 settles and -1 releases. Search reservations are checked against durable terminal history at startup and during periodic cleanup. An interruption becomes failed under the existing single-process startup policy.
- Historical completed reservations without a recorded billing decision and ownership rows without a durable run need operator review. Compare the run, payment period and usage event on a private copy before any adjustment. Never mass-debit or delete owners. Partial, unmatched, non-INR or inconsistent refunds, older orders, and Single Search AI credits already carried into another purchase need manual reconciliation. Keep later paid access intact. No automated deduction of unattributable carried messages.
- The existing driver contract applies. Explicit SQLite wins. Auto with DATABASE_URL uses PostgreSQL. Stop and investigate if the configured driver cannot connect. Do not redirect it to an empty store.
- Default workbook timeout is 1,800 seconds via `ENRICH_TIMEOUT_SECONDS`. This is separate from the engine deadline. Check one active job with the actual workload before raising concurrency on a one-core host. Allow space for temporary graph copies and workbooks. Local file retention and archived availability differ.

## Offline checks

Run from the repository root on a clean revision. Use only a disposable test environment with no live credentials. CI loads the frozen exporter from the historical commit. The browser fixture requires container loopback and disposable SQLite paths. The isolated pilot test uses seven searches for testing only.

~~~sh
rev=$(git rev-parse HEAD)
image="chemistry-review:$rev"
docker build --build-arg SOURCE_REVISION="$rev" -t "$image" .
sh scripts/check-evidence.sh "$image"
sh scripts/check-postgres.sh "$image"
# Provide an isolated copy of Playwright core 1.52.0 for the pinned browser image
sh scripts/check-browser.sh "$image" "$PLAYWRIGHT_CORE_DIR" "$QA_OUTPUT_DIR"
~~~

See `.github/workflows/research.yml` for Python test dependencies and the mandatory baseline comparison. The full workbook contract uses a frozen 12-compound, 12-activity, 12-relation test, plus separate owner-scoped tests for historical file bytes, filtered, selected, saved and cohort downloads. No new Activity Evidence columns.

## Owner-run change and rollback

1. Check deployment hooks first. `render.yaml` declares autoDeploy. External integrations are unknown. A review image is disposable. After review and merge build a new image from the exact approved merged commit on the intended architecture. Record the source SHA, local image ID and, if published separately, the registry digest.
2. Privately record the actual container, image ID, mounts, network, runtime settings source, health check, restart policy and port mapping. Keep the old image locally. Do not print environment values or put credentials into build arguments. Actual Oracle paths, launcher and CPU architecture are unverified.
3. Drain jobs, pause new writes and coordinate payment-event reconciliation. Back up the separate SEARCH_DB with SQLite backup or a consistent cold copy including WAL state. Back up export directories and archives. Back up the actual billing database independently, using a PostgreSQL snapshot or consistent dump when applicable. Protect backups like user data.
4. Rehearse recovery on an isolated copy. Start one candidate against the copy. Check user, owner, order and usage counts, a private run, its annotations, the full workbook and a shortlist. Confirm that a second account cannot see the private records. Keep provider traffic disabled on copies.
5. For a checkout build, verify the approved SHA in a clean checkout, then use the build command above with a release tag. For registry pulls use the separately published immutable digest. For offline transfer use `docker save -o chemistry.tar "$image"` on the architecture-compatible builder and `docker load -i chemistry.tar` on the destination. Verify the revision label and platform. A Git merge alone does not replace a container.
6. Use your original launcher to replace only the app, preserving the exact runtime configuration and mounts. Do not delete volumes. Check /api/health, signed-in History, a prior download, a new partial or completed run, quotas, payment records and owner-only access before reopening writes.
7. On failure stop new writes and preserve a second consistent backup of current state. Recreate the prior image with unchanged mounts. Leave additive columns and tables in place. Older images lack the fixed billing and refund behavior. Keep purchases and affected jobs paused until the two stores and new webhook events are reconciled. If restoring older data, replay or reconcile intervening writes on a copy first. Never overwrite newer customer records with an old backup.

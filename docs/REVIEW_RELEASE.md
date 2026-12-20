# Workspace export review

Historical report for the export change. The later pricing release adds a billing column and changes paid expiry. Follow [current billing notes](BILLING.md) before upgrading.

Base c3e9717300514eb855f50f26ea4c3d0660c67ebd was six commits ahead of main 10eb1a5bfc7d3f481d28c859ae7bb091d895e84d when checked. Owner previously confirmed the latter clean build and reported no change. Running image, CPU, driver and owner remain independently unverified. This patch applies to the workspace branch. Review its six preceding commits separately before considering main. No draft branch merge, data migration, account creation or activation of pricing is required for this patch.

## Evidence matrix

| Area | Status and evidence |
| --- | --- |
| Overview and Files | Verified working with fixtures. ResultsView.tsx CompoundTable sends all sorted UIDs from the filtered result. Only rendering is paged. decision.py removes the eight-row preview limit here. POST /api/search/{id}/compound-view in app.py verifies a completed owned run and the complete ID set. evidence.py writes 13 public table fields as compound-view.xlsx. No signed-link or guest reuse. Existing file downloads check ownership or signed URLs. There is no extra plan filter on decision-intel or a second charge for viewing saved data. The table covers scored compounds, not every graph node. Summary medians may mix contexts. Use Evidence for comparisons. |
| Full workbook | Verified working on the frozen fixture in test_release_view.py. Original exporter from 10eb1a5 and candidate each produced eight sheets, 12 compounds, 12 activity records and 12 All Relations rows. Compared every cell including headers and types, with remote enrichment and images stubbed out. The workspace had extended Activity Evidence from 16 to 25 columns. Restored 16 by default. Extra provenance remains in Evidence and separate downloads. Original bytes downloaded unchanged before and after sorting, filters and private save. test_evidence.py independently verifies one compound and two activities and relations, citation, literal text and two accounts. No historical customer files used. |
| Identity | Partial. app/page.tsx and POST /api/identity-options check exact ChEMBL names and synonyms among up to 25 candidates per type before submitting. Stable IDs, available species, parent and SMILES distinguish choices. No jobs or credits in lookup. A failed lookup allows retry or a disclosed original search. Tests cover stereo alternatives, two species, IDs, empty and failed results. This is not universal entity resolution. Other sources, broad fuzzy matches, aliases beyond that window and direct API searches may still be ambiguous. |
| Source coverage | Partial. scigraph.py reports ChEMBL zero, unavailable, capped and interrupted page outcomes through existing first-hop events, evidence.coverage, SourceCoverage and run receipts. Missing legacy events stay unknown. Some connectors still return undifferentiated empty results. A checked result can be cached. No fresh provider counts verified. |
| Evidence, QSAR and structures | Verified working with test_workspace.py and test_evidence.py. Mixed assays and censored values excluded from exact cohorts, compatible concentrations normalized, original bounds retained. Manifest now includes source and citation when supplied. Structure cap and late aliases covered. Shortlist and cohort remain separate from the full workbook. |
| Pathways, patents, notes and history | Verified fixture APIs and classification in test_release_view.py, test_workspace.py and test_startup_recovery.py. Original graph IDs and species, annotation ownership, receipt checksums and incomplete jobs. A checksum checks a saved file only. Task presets, graph interactions, filters and keyboard layout present but unverified visually. No additional duplicate action established. |
| Public sample and film | Deliberately retired the curated cell data, both endpoints, card and resource links. There was no authentic Protein export provenance. Keep real searches and the video. MP4, WebM and poster decoded offline. 25 captions and transcript cover Aspirin Ligand and Tubulin Protein at two hops and separate human EGFR. Recording predates the chooser and may show former controls. No instruction requires the retired sample. Browser playback and visual shot matching unverified. |
| Academy | Verified API fixtures for anonymous, wrong UID, unverified, password, recovery, revoked session, unset owner, redaction and paging. See ACADEMY_OWNER.md. UI and live ownership unverified. |
| Billing | Verified fixture tests in test_billing.py for plans, quota, capture, replay, pilot opt-in, cap, expiry and preservation of paid access. Removed unsupported seats, batch/API and shared space copy. No price or entitlement changes. PILOT_STOREFRONT remains off by default. |
| Recovery | Partial. AccountPanel and reset-password now handle repeat requests neutrally, require a successful PKCE recovery event and sign out locally after updating. scripts/check-review.cjs uses fixture hooks. Provider delivery, redirects and multi-tab behavior need a disposable staging project. No emails sent. |

## Repeat checks

Run the existing workflow test command on a clean test machine with no service secrets. For the legacy comparison make the trusted original module available as legacy_export.py on PYTHONPATH. Without it that one comparison skips. Use a fresh disposable directory outside the build context.

```sh
fixture=$(mktemp -d)
git show 10eb1a5bfc7d3f481d28c859ae7bb091d895e84d:api/enrich_exports.py > "$fixture/legacy_export.py"
PYTHONPATH="$fixture:python-api:python-api/tests:api" python -m pytest python-api/tests -q
node scripts/check-review.cjs
```

Node checks need the existing lockfile dependencies. They exercise component logic without a DOM. Verify mobile and desktop, actual downloads, focus, long-table memory, authenticated staging and external providers before release.

## Owner-run build and rollback

GitHub workflow is PR or manual CI. render.yaml contains autoDeploy true. A connected Render service or external deployment webhook cannot be excluded. Check integrations before pushing or approving. No merge automatically guarantees a published image. Existing Dockerfile entry point, PORT default 10000, /api/health and mounts are unchanged. Actual supervisor, port mappings and host directories unknown.

1. Privately record the app container name, image ID, CPU, launch configuration and mounts. Avoid printing environment, secrets or URLs. Use **docker inspect --format '{{.Image}}' APP_CONTAINER** and **docker image inspect --format '{{.Architecture}}' OLD_IMAGE_ID**. Keep the old image locally. Confirm a correct source revision separately if its OCI label is absent.
2. Drain writes and jobs. Back up the billing store and search state at a consistent cutover. BILLING_DRIVER auto selects PostgreSQL with DATABASE_URL, explicit SQLite overrides it. Never change drivers to work around an outage. For Neon use a protected provider snapshot or pg_dump -Fc with private service configuration, restore via pg_restore --exit-on-error to a fresh isolated destination. For SQLite use the backup API for BILLING_DB when active and separately SEARCH_DB. Preserve indexes and account IDs. Copy exports, workspace and other mounted state with ownership intact. Include external objects where configured. Encrypt backups. Test restoration without production network or keys. Compare accounts, credits, orders, usage, owner links, annotations, shortlist and run counts, workbook checksums and reopening. Never attach a search copy to a different billing identity set.
3. Build only after verifying a clean checkout of the approved merged main SHA. On the target machine for a native build, or matching CPU build host, use the commands below. Keep local review images separate. If the current launcher pulls from a registry, wait for an authorized publisher and verify the revision on the pulled digest. No registry or publishing workflow is assumed.

```sh
sha=$(git rev-parse HEAD)
test "$sha" = "APPROVED_FULL_SHA" && test -z "$(git status --porcelain)" || exit 1
im="chemistry:release-$sha"
docker build --build-arg SOURCE_REVISION="$sha" -t "$im" .
docker image inspect --format '{{.Id}} {{.Architecture}} {{index .Config.Labels "org.opencontainers.image.revision"}}' "$im"
sh scripts/check-evidence.sh "$im"
# Optional transfer from a matching CPU build host
docker save "$im" -o chemistry.tar
sha256sum chemistry.tar > chemistry.tar.sha256
# After private transfer, verify on the destination
sha256sum -c chemistry.tar.sha256 && docker load -i chemistry.tar
# Alternative only with an authorized published digest
docker pull REGISTRY/REPOSITORY@sha256:APPROVED_DIGEST
```

4. Recheck the loaded image ID, architecture and revision. Use the same supervisor and settings. Compose users change only the image and run **docker compose up -d --no-deps --no-build --pull never --force-recreate SERVICE** using the original project. For docker run stop and rename the old container and replay its original launch command with only the image changed. Never delete volumes. Verify health, login, ordinary user denial on Academy, a previous run and both workbook types before resuming writes.
5. If unhealthy, drain writes again, retain a second snapshot, stop the candidate and restore the old image with identical mounts. Prefer keeping compatible updated data. Never overwrite newer writes with an old backup. If incompatible, reconcile the delta on isolated copies, including post-cutover orders, credits and saved research, before reopening. Production restore and Oracle sizing remain operator checks.

## Deliberately outside this patch

Pathway enrichment requires a background universe and statistical validation. Patent family and status require licensed jurisdiction-specific data. Shared workspaces require tenant authorization and auditing. Batch API requires scoped keys, rate limits and metering. Alerts require consent and change tracking.

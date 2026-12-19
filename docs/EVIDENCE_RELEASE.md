# Evidence release and owner-run Oracle upgrade

## Provenance and review boundary

The owner confirmed a clean manual Docker build of the 18 December main revision 10eb1a5bfc7d3f481d28c859ae7bb091d895e84d. The saved PR base and GitHub history agree. This is operator provenance. No Oracle inspection, registry attestation, deployment, release or source tag was available. No Oracle credentials are required. The server has one CPU, 2 GB RAM, swap and 50 GB disk per owner. Architecture, available disk, actual mounts, environment file, supervisor, container name, network, restart policy and registry are unknown.

At review start main was identical, so there are zero additional main commits. Compare main again just before approval. Stop and retest any intervening changes. Draft 85330cb06beda9cf96f44fe4a818e03ffe8fcea9 is six commits and 44 paths ahead. Reused selected structure calculations, conformers, SVG, similarity, Europe PMC, UI styles and tests. Replaced raw SAR aggregation with source records. Excluded preview compose, guest mode, invitation codes, admin, unrelated Windows changes, storage relocation, migration SQL, backup scripts, preview CI and non-scientific redesign. Neither guest preview nor review codes are introduced. No automated Oracle deployment per owner. No workflow on this main publishes images. **render.yaml declares autoDeploy true**. Before pushing or merging confirm there is no connected Render blueprint or external branch/preview webhook with production credentials. GitHub alone cannot prove that. Do not approve if a live deployment could fire.

## What exists

| Area | Production and current main | Release delta and limits |
|---|---|---|
| Search, graph, filters | Multi-hop Python engine, graph and target/pChEMBL filters, activity and property tables | Distinct ChEMBL activity IDs retained per molecule. The upstream query, paging, entity resolution, graph pruning and source availability still limit coverage. No retrospective recovery of discarded assays. |
| History and storage | SQLite SEARCH_DB, export directory, workspace, optional GCS, recent terminal jobs restored, owner lookup in billing store | One new SQLite table private_evidence created on first use with owner/run key. Signed-in saves replace that run’s snapshot. It contains notes and selected data beyond file expiry. Establish retention, deletion and backup access policy before collecting confidential data. Do not share this database between different account stores. |
| Exports | CSV, graph and full enriched Excel, signed links, optional enrichment and image controls | Original file names, sheets and entitlement checks remain. Appended provenance columns to Activity Evidence. Shortlist and public example are independent downloads. No re-export of hidden full sheets. |
| AI | Server-side analyst and provider-dependent quota | Unchanged. Provider, production quotas and credentials not tested. |
| Auth and academic | Supabase session verification, academic verification and purchase gates | Same account backend. Search fails closed on account errors. Private views require a positive owner match. Custom HTTP export directories must be fresh direct children to avoid collisions. Legacy saved directories stay readable. |
| Billing | Razorpay checkout, webhook, status/reconcile, six offers, SQLite or Postgres accounts | Optional storefront and cap fixed in each purchased pilot ID. No live payments. Legacy plans stay readable. No automated renewal for pilot. |
| Infrastructure | Static Next export and Python FastAPI in one image, port 10000 or PORT, /api/health endpoint | Entry point and health URL unchanged. No Docker HEALTHCHECK in baseline. Node 22 build stage matches locked Supabase engine requirement. Static build uses one worker. Runtime adds RDKit and system libraries. Revision label is build metadata only. |

A historical source-status file reports 19 configured sources. This is not current reachability. Earlier public aspirin runs yielded structures and publication/patent records but no comparable assay groups. The 15 Europe PMC hits were from the draft preview. Current release tests use fixtures, including ChEMBL pages. No claim of live results for each connector or coverage of all targets.

## Scientific interpretation

Choose a candidate by source ID and isomeric SMILES. Exact canonical structures share a visualization, with aliases and source IDs retained. Assay records remain separate by source. No salt stripping, stereoisomer inference, generic name resolution or parent inference. Missing stereochemistry remains unspecified. The aspirin exception checks the structure against [CID 2244](https://pubchem.ncbi.nlm.nih.gov/compound/2244). An absent match keeps the other records available. Up to 40 unique valid structures, 500 SMILES characters and 100 atoms. Late aliases map back to accepted structures even after the cap. Direct target counts are graph coverage only. Comparison uses radius 2 Morgan fingerprints and Tanimoto on the retained set. The ETKDGv3 conformer is generated geometry, unsuitable as a docking pose. ADMET is a rule screen using calculated descriptors, Veber bounds, approximate Clark logBB, motifs and Brenk alerts. No validated pharmacokinetics, clinical decision or efficacy inference. Only clicking Search Europe PMC sends the query to that provider. Avoid confidential terms.

Use Assays to select compound, target with organism, and class. Compare matching protocols and endpoints only. Binding and functional use ChEMBL B and F, explicit cell formats take precedence. No inference from the endpoint alone. Preserve raw value, qualifier, unit and standard fields. For compatible concentrations multiply M, mM, µM, nM or pM by 1e9, 1e6, 1e3, 1 or 1e-3 respectively. Censored values remain bounds. Missing means unknown, including blank citations on old runs. One private selection per run, up to 500 measurements. The receipt records available parameters, run start, elapsed time, file observation time, counts and local SHA-256 hashes. A hash checks file integrity only.

Sample attribution follows [Laisne, Michallet and Lafanechère, Cancers 2021, Fig. 3B](https://doi.org/10.3390/cancers13205226), selected facts reformatted with attribution for display and Excel under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). [4O2B](https://doi.org/10.2210/pdb4O2B/pdb) is a structural reference only, see [archive use policy](https://www.rcsb.org/pages/usage-policy). No figures, abstracts, structures or third-party datasets copied. Rights for broader commercial redistribution of each connected database still need separate review.

## Manual deployment only

First identify the running image and CPU. Never paste a complete inspect, compose expansion, environment or secrets in issues. Preserve these settings privately.

```sh
APP=replace_with_existing_container
OLD=$(docker inspect -f '{{.Image}}' "$APP")
docker inspect -f '{{.Config.Image}} {{.HostConfig.NetworkMode}} {{.HostConfig.RestartPolicy.Name}} {{json .HostConfig.PortBindings}}' "$APP"
docker inspect -f '{{range .Mounts}}{{println .Type .Name .Source .Destination}}{{end}}' "$APP"
docker image inspect -f '{{.Os}}/{{.Architecture}} {{json .RepoDigests}}' "$OLD"
docker info --format '{{.Architecture}}'
df -h
docker system df
docker tag "$OLD" "chemistry:rollback-$(date +%Y%m%d-%H%M%S)"
```

Use linux/arm64 for aarch64 or linux/amd64 for x86_64 only after confirming native platform. No registry publication workflow found. A manual build from GitHub fits the reported setup best. A deploy-by-pull or save/load path cannot be distinguished from an image tag alone.

### After approval and merge

Use a fresh checkout on the build machine. Set MERGED to the exact approved merged main SHA from GitHub, never the PR tip. Set PLATFORM from the previous check. Build natively on that architecture or use an already configured cross-builder. On 2 GB prefer building elsewhere and transferring. Avoid running heavy builds beside the live process.

```sh
set -eu
: "${MERGED:?set merged main SHA}" "${PLATFORM:?set verified linux platform}"
git clone https://github.com/sumanta357/chemical-data-extractor.git chemistry-approved
cd chemistry-approved
git fetch origin main
test "$(git rev-parse origin/main)" = "$MERGED"
git switch --detach "$MERGED"
test -z "$(git status --porcelain)"
IMAGE="chemistry:release-$MERGED"
docker build --platform "$PLATFORM" --build-arg SOURCE_REVISION="$MERGED" -t "$IMAGE" .
docker image inspect -f '{{.Id}} {{.Os}}/{{.Architecture}} {{index .Config.Labels "org.opencontainers.image.revision"}}' "$IMAGE"
sh scripts/check-evidence.sh "$IMAGE"
```

The smoke test uses Docker, Python 3, curl, loopback port 11078 and a new disposable test volume. Run it on staging. Tags can move. Record the image ID and registry digest if available. Base and pip versions can drift between builds. Promote the tested artifact. For transfer without a registry run on the builder, then transfer both files by your approved private channel.

```sh
docker save -o chemistry.tar "$IMAGE"
sha256sum chemistry.tar > chemistry.tar.sha256
# On the target, with both files present
sha256sum -c chemistry.tar.sha256
docker load -i chemistry.tar
docker image inspect "chemistry:release-$MERGED" --format '{{.Id}} {{.Architecture}} {{index .Config.Labels "org.opencontainers.image.revision"}}'
```

For an authorized registry only, set REPOSITORY to the actual registry/repository. No registry credentials belong in the build.

```sh
docker tag "$IMAGE" "$REPOSITORY:release-$MERGED"
docker push "$REPOSITORY:release-$MERGED"
# Record the returned sha256 digest, then on Oracle
docker pull "$REPOSITORY@$DIGEST"
docker image inspect "$REPOSITORY@$DIGEST" --format '{{.Id}} {{.Architecture}} {{index .Config.Labels "org.opencontainers.image.revision"}}'
```

### State, replacement and rollback

1. Record the original launch command or Compose project/service/files, image ID, mounts, user, network aliases, port mapping, environment source, limits, restart policy and health probe. Keep domain and proxy untouched. Resolve actual SEARCH_DB, BILLING_DB or external database, WORKSPACE_DIR and EXPORTS_DIR privately. Defaults under /tmp may be container-local. **Do not remove or replace an unmounted stateful container until its state has been copied and restored successfully.**
2. Drain writes and jobs, including billing callbacks. Take a consistent encrypted backup with restricted access of all state, exports, signing configuration, account database and any bucket versions. For mounted SQLite use the SQLite backup API on each resolved database or cold-copy databases with associated WAL/SHM after stopping writers. For unmounted paths use docker cp from the stopped container. For external PostgreSQL use the provider snapshot/restore or pg_dump and a separate restore database. Do not use a live production DB, keys or bucket in a rehearsal.
3. Restore into separate locations. Check SQLite integrity, representative account IDs, payment counts, history and workbook hashes. Start the new image against only copied state, check owner access and a denied second user, reopen a run and its downloads, save a shortlist and recreate again. Prove the old image can reopen a separate copy too. Preserve identical container paths. Do not proceed if any check fails.
4. Record a final consistent backup at cutover. Use the original supervisor. With existing Compose set only the app image to the verified local tag or digest and run docker compose up -d --no-deps --no-build --force-recreate SERVICE using the existing project and files. For docker run, stop the old container and rename it for rollback, then replay the verified original command with the same name and flags and only the image changed. Exact service and flags are unknown. Never remove volumes or prune.
5. Check the existing host mapping and /api/health, logs, CPU/RAM, disk, sign-in, history, existing downloads, new search, billing balances and default storefront. Confirm no pilot listing and no invitation endpoint before reopening writes.
6. On failure freeze writes again and preserve a separate post-upgrade snapshot. Switch back to the recorded old image with the same current mounts if compatible. The added table can stay. If a pilot has sold, old code does not recognize its ID. Prefer storefront disablement or forward fix. If restoration is necessary, replay and reconcile newer owners, queries, notes, exports, orders, payments and webhooks by identifier from the post-upgrade snapshot before reopening. Never blindly replace current records with an older snapshot.

Future work outside release scope includes batch searches, team workspaces, alerts, docking and MD.

## Optional pilot and local verification

Production default is PILOT_STOREFRONT=0. Existing offers and customer records remain. For a staging checkout use isolated account and payment fixtures only. Set PILOT_STOREFRONT=1 and LAB_PILOT_SEARCHES to an explicit integer 1–9999 in the existing environment source. Recreate only the app service. Verify GET /api/billing/plans and rendered checkout text before allowing any sale. Blank, zero and invalid caps withhold the pilot. In pilot mode new orders for older offers are blocked. Existing purchases are resolved against the stored plan ID independently of the visible catalogue. The pilot ID embeds its cap so a changed cap invalidates a stale checkout request but preserves pending orders. Set PILOT_STOREFRONT=0 and recreate to revert the storefront. Keep this code while any pilot orders or periods exist. Never remove records as part of a switch.

- Free retains 3 searches per 30 days and the example. Single retains one non-expiring search at ₹49. Lab Pilot costs ₹2,999 once for 30 days for one account, with no automatic renewal or included AI messages. Includes comparison, private shortlist and cited Excel. Founder arranges one onboarding call manually. Record contact and call completion outside the app. Signed-in evidence access is also available to existing researchers. Do not describe it as pilot-exclusive.
- Suggested initial ceiling is **20 searches per pilot**, deliberately not a default. On one local Docker CPU, parsing 40 synthetic structures plus 500 assay rows and making the Excel snapshot took 2.92 process CPU seconds and ~126 MiB peak RSS. At 20 sessions this adds around 58 CPU seconds if performed once per run. An earlier one-hop aspirin preview took 105.8 seconds wall time, about 35 minutes for 20 runs under comparable conditions. This is not a load test. Multi-hop live workloads, AI costs and human time are unmeasured. At an assumed ₹1,000 per hour, 30 minutes onboarding plus 30 minutes support costs ₹1,000, leaving ₹1,999 before taxes, payment fees, compute and overhead. Start with a small cohort. Time actual calls, measure wall time/CPU/peak RSS, storage and queue latency by depth on staging, then approve or reduce the cap. Keep the pilot off until validated.
- Run the Python suite from python-api with PYTHONPATH=.:../api:tests python -m pytest tests -q in a disposable, credential-free environment with requirements, httpx and pytest installed. Unit tests expect MAX_SEARCH_SECONDS unset (source default 3000). Docker deliberately sets 0. Test the actual unmodified image separately using sh scripts/check-evidence.sh IMAGE from the repository root.
- Test fixtures cover two local principals, copied SQLite backup and restore, signed-out sample, missing and mixed assay metadata, stereochemistry, aliases beyond the cap, duplicate activity rows, workbook counts, signature/checkout logic, price mismatch and replay, legacy plan preservation and expiry. No real Supabase, Razorpay, GCS, Postgres, production history or Oracle tests. Check concurrent checkout and search races before selling. Existing payment, subscription and usage writes are not one atomic ledger. Reconcile interruptions and pending orders manually. Independent review of source licensing, data retention, authentication and disaster recovery remains required.

## Researcher review follow-up

Select Protein and enter a gene symbol or an exact ChEMBL target ID. EGFR can match multiple organisms and protein complexes. Check target ID and organism before filtering by class, assay ID and endpoint. The connector checks nested component synonyms, starts with a 20-record page, continues to the previous 3,000-record per-target ceiling and retains fetched pages within its time budget. Incomplete source coverage is shown where detected. No rows does not imply inactivity. Only finite numeric compound-to-target, protein or gene records enter the comparison. Text-only annotations remain in the source data. Prior private snapshots stay downloadable if the row list changes.

Optional LOCAL_ASSAY_PROPERTIES=1 avoids serial external name and descriptor requests for supported ChEMBL assay structures with SMILES and placeholder ligand names. Formula, mass, InChIKey, polar surface area and bond/donor/acceptor counts are calculated locally using RDKit and labelled in the Compounds source column. PubChem XLogP, names, CID and other enrichment-only fields may be absent. Keep the default 0 for the original enrichment path. No graph records or workbook sheets are removed by this setting. The local low-memory test uses 1, disables structure image enrichment and allows one concurrent run. These settings are not baked into the image. AI status indicates provider configuration only. A configured key still requires a successful provider response.

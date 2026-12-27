# Research workspace upgrade

This branch follows the owner-confirmed 10eb1a5 production source through the reviewed d96988e PR #3 code. No merge of PR #2. Compare all three heads before release. Reuse the existing single-process Docker service and mounts. Leave PILOT_STOREFRONT disabled and the pilot allowance blank. The public walkthrough uses recorded public searches. Never enable guest labs or review rooms.

## Research use

Select an optional task preset. Advanced sets the hop count. A two-hop search follows edges out from direct neighbors and can be incomplete. Submitting sends your query to external sources. The literature button separately sends the term to Europe PMC. The configured AI asks before sending a prompt and the displayed query context. Do not include confidential information. No run notes are attached automatically.

- Overview has one sortable compound table. Select a name for its full detail. Graph filters use the original target and min_pchembl parameters. Evidence is independent and retains qualified measurements. Confirm exact identifiers and species against the source. Structures exposes salts, aliases, stereochemistry and screening limits. A generated structure is not a validated pose.
- Evidence shows raw values, units, relation, basis, format and record references. Only compatible concentrations convert to nM. Rows can be incomplete and matching endpoints alone do not prove comparability. Save a private selection to download it separately. The original enriched_data.xlsx retains all entitled sheets and relations.
- Build QSAR dataset applies the same evidence view. Select one target, organism, class, assay ID, endpoint, format and assay organism combination. The server rejects mixed keys, non-exact bounds, unavailable format/structure/citation and incompatible measurements. Inspect missing assay organism and original protocol manually. The separate workbook lists included measurements, source citations and a manifest for numeric assay candidates. Repeated isomeric structures are flagged across the retrieved set. No stripping salts, removing stereochemistry, averaging replicates or training a model. Original CSV records are referenced by one-based edge data index. Additional text-only annotations stay in the full run.
- Pathways lists graph associations from nodes.csv and edges.csv, not overrepresentation, direction of effect or enrichment. A missing mapping is inconclusive. Patents filters the loaded register only. A publication or search link is not a legal-status or freedom-to-operate determination.
- Run details opens a private note, project and downloadable JSON receipt. Filter recent History by project. The receipt records the original query, run time, parsed CSV counts without headers and local hashes. Its creation time is separate from retrieval. A hash verifies a file and cannot reproduce a changing live database. A missing connector event is unknown. A returned empty list from a connector may have masked an upstream error. Older truncated logs cannot be reconstructed.

## Owner setup

1. Use an isolated staging Supabase project first. Create or invite one named owner in Supabase Auth. Confirm the email, set a private password using its secure setup/reset flow and sign in normally with email and password. Sign out of recovery before signing in. Do not place passwords or service-role keys in the application.
2. Set ACADEMY_OWNER_SUB to the exact immutable user UUID in the server runtime environment only. Absent or malformed disables all admin data. Changing email, plan or signup metadata grants no access. The previous shared admin token is ignored. Remove obsolete tokens from the environment. If MFA has been enrolled and your client supports completing an AAL2 challenge, set ACADEMY_REQUIRE_MFA=1 and verify a new password session. This release does not implement factor enrollment or challenge UI. Otherwise this setting will lock out the owner.
3. Open Academy Dashboard from Search. All Users shows registered local billing profiles, including Free and expired records. A person who registered at the identity provider but never reached the local application may have no record. A missing payment is unavailable. The page does not advance expired windows. Academic reuses the existing directory. Jobs defaults to active, polls every 15 seconds and includes the current process plus recently restored entries only. Missing historical start times remain unavailable. A restart marks unfinished jobs interrupted. No administrative writes, bulk export or raw research data.
4. Verify that a non-owner, guest, expired token, unset UUID and legacy shared token cannot read any admin endpoint. Check no-store headers, logs, session revocation and account switching. Repeat provisioning manually with the actual production identity only after staging approval. To remove access clear the UUID and revoke sessions in Supabase.

## Operations

Use [the release and rollback guide](EVIDENCE_RELEASE.md). New additive SQLite migration 001_annotations.sql creates owner/run notes and project index at startup alongside SEARCH_DB. Back up this file, billing state, object storage and export files together. Notes are private persistent data. Define retention and erasure policy before selling. No data path changes. MAX_ACTIVE_JOBS caps queued plus running in one process (default 6). MAX_CONCURRENT_SEARCHES limits executing jobs separately. Start staging at 1 on a one-core host. Docker still uses MAX_SEARCH_SECONDS=0 and an idle watchdog. Validate the effective settings in /api/health. Timeouts at source level and whole-run deadlines differ. AI allows one simultaneous provider request per account in this process with a conditional database charge after a usable answer. Multiple workers would need shared reservations. Search ownership and run storage may be separate databases. Check orphaned reservations after interrupted writes.

Use scripts/check-evidence.sh against the exact built image. Check both old and new exports, private notes, receipt accuracy and denial cases on a restored copy. Never copy a running SQLite main file by itself. Quiesce writes and use SQLite backup or a cold copy including sidecars. For PostgreSQL use a consistent provider snapshot or dump. Verify restoration and integrity before replacement. Do not assume /data or any particular Compose service. Keep both old image and latest write snapshot for rollback. If new writes exist, roll back the compatible application first. Never overwrite the only current state with a pre-upgrade snapshot. Reconcile newer writes on a copy before any destructive restore.

No registry publication is implied by a merge. Review render.yaml autoDeploy and any external hooks before approval. The supplied GitHub checks have read-only permissions and no publishing or deployment step.

## Homepage recording and review

The Getting started section in app/page.tsx uses native video controls, MP4 with a WebM fallback, English WebVTT, a JPEG poster and a timed text transcript from public/walkthrough. The transcript doubles as the shot list. No autoplay, login or analytics. Recording used a local review build, disposable identities and public queries. Browser keyframes were edited with animated focus, zoom and captions. Search waits are compressed. Screen data reflects the recorded retrieval only. The player itself and later source-status and empty-state wording changes postdate capture.

1. Ligand → Aspirin → Advanced → 2 hops → Run. Check the compound reference, Evidence and Network. Open Files for the full workbook.
2. Protein → Tubulin → Advanced → 2 hops → Run. Inspect coverage and the returned evidence. Use only like-for-like records for comparison. Where needed the separate saved human EGFR example demonstrates a cited selection. Do not attribute EGFR values to tubulin.

Smoke-test both codecs, captions, transcript and the search form with media blocked. Check source terms and public redistribution of recorded excerpts before launch. Existing storage maintenance may prune old search rows after 30 days and evict exports under pressure. Project labels and receipts do not pin files. Audit retention and backup requirements before indexing historical runs. The earlier PR #3 inventory in EVIDENCE_RELEASE.md describes the starting point. This branch changes AI admission, metering and the owner gate as described above.

## Small-host validation

For review we used one worker, LOCAL_ASSAY_PROPERTIES=1 and SEARCH_ENRICH_IMAGES=0. The opt-in RDKit path now covers named BindingDB ligand placeholders with existing usable SMILES as well as the prior ChEMBL path. Keep these settings explicit. Local descriptors are calculated, not PubChem observations. Check descriptor_source. Extra PubChem metadata, names, thumbnail images and XLogP may be absent. The input SMILES, compounds and relation rows stay in the export. Defaults remain unchanged. Two-hop expansion can yield thousands of unrelated or indirect rows. Prefer an exact target identifier. Do not treat molecular similarity, a matched name or an indirect edge as evidence of efficacy.

BindingDB bounds embedded in a value appear separately in Evidence. The untouched string remains in the Standard value column. Missing endpoints are no longer assigned IC50 during import. Historical rows written by previous versions may carry defaults. Verify the original assay, units, relation, species and protocol before use. A run with no source entities now stops without emitting a synthetic PubChem compound or counting a successful search.

### Large target searches on one CPU

For a low-memory deployment, add these settings to the existing runtime environment file. Preserve your existing database settings, ports and volume mounts. The defaults for existing installs are unchanged.

```env
MAX_CONCURRENT_SEARCHES=1
LOCAL_ASSAY_PROPERTIES=1
SEARCH_ENRICH_IMAGES=0
OPENBLAS_NUM_THREADS=1
OMP_NUM_THREADS=1
MKL_NUM_THREADS=1
NUMEXPR_NUM_THREADS=1
CHEMBL_ACTIVITY_LIMIT=10000
```

Use one worker process. The concurrency limit is per process. Allow memory for Ubuntu, Docker and the proxy outside the app. A container test with a 2 GiB limit does not guarantee that much free RAM on a 2 GB VM. Check peak use with a public test case before accepting simultaneous users.

The activity limit controls the number of ChEMBL rows requested per exact Protein ID. The default is 3,000, configurable from 1 through 10,000. Broad target searches retain their existing limits. Large runs take more time and storage. An exact target lookup has a six-minute connector budget, including retries, within any shorter whole-job limit. A page gap or a reached cap leaves the retrieved rows available and marks coverage partial. The count is measurements, not unique compounds. Four hops is a maximum. Expansion ends when no eligible next identifiers remain. The per-hop shortlist stays at ten candidates.

The local descriptor setting uses RDKit for eligible recorded structures. It can leave optional PubChem fields blank. Disabling images omits workbook thumbnails. Neither option changes the eight-sheet workbook layout. Use Run details to inspect unavailable sources and checks with zero matches separately. A patent search link alone does not count as a document.

For a manual check use Protein, exact ID `CHEMBL2095182`, Advanced, 4 hops. Check page counts, per-hop query type, compound processing, graph save and Excel stages. Reopen the full workbook, compare Compounds to compound nodes and All Relations to edges.csv. The 16-column Activity Evidence sheet preserves separate measurements. Trace ChEMBL activity IDs and raw fields in edges.csv. Counts can change as sources update.

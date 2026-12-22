# Research output changes

The original generated workbook, CSVs, graph files, storage, accounts and purchasing rules are unchanged. No database migration or new runtime settings are required. The six download scopes are listed in [Resources](../app/resources/page.tsx) and the [export guide](tutorial/export-formats.md).

## Reading the results

- Run completion describes execution. Inspect **Run details** for recorded connector outcomes, missing coverage, full graph counts, the receipt and run notes. The JSON receipt verifies saved file bytes. Future retrievals can differ.
- Overview, Network and Patents share graph filters. **Evidence** works on the original numeric target measurements. Explicitly transfer a compatible target or filter independently. Selecting a task changes the starting view. Checks survive filtering and switching views for that run.
- The compound table is the log-activity subset. Bounds and unscored records remain available in Evidence or the full graph. A single observed score can appear on its own. Multi-row summaries require matching compound, target, organism, assay organism, assay, format, source, class, endpoint and equality. Verify the source protocol before comparing. Repeated rows do not establish independent replication.
- **Checked rows** includes hidden checks. **Saved shortlist** uses the last owner-scoped snapshot, including its notes. Save replaces one snapshot for this run. Existing selections are remapped across attribution display changes only when both CSV checksums and the remaining measurement fields match.
- Grouping uses direction and relation in the rendered graph only. Node relationships, their record numbers and the original downloads remain individual. Grouped counts cover the displayed graph subset.

## Compatibility notes

The filtered compound workbook replaces the unsupported Grade column with Known assay IDs. Measurements counts rows. Missing or mixed summaries are blank. The decision response keeps legacy grade and preference fields null, returns counts and a source-order example instead of a best target. The assay response reports recorded source information. The graph adds record and family fields. Consumers should distinguish missing metadata from a numeric zero.

The full enriched_data.xlsx is produced by the unchanged legacy exporter. Historical sheet headings do not establish inhibition or mechanism. Consult Relation Type, the source record and Activity Evidence.

## Local checks

Use the normal Docker build with SOURCE_REVISION set to the checkout SHA. The offline scripts in scripts/check-browser.sh exercise synthetic Ligand and Protein runs, selection, saving and downloads. scripts/check-evidence.sh covers startup and copied state. scripts/check-postgres.sh requires a disposable local Postgres instance. Use the repository's existing test harness for the full Python suite and scripts/check-review.cjs for component checks. Use no live credentials.

# 1. Choose a workbook

## Full research workbook

Open **Files** or use the full workbook shortcut. The filename is **enriched_data.xlsx**. This is the full retrieved run under your plan. Filters, a shortlist and a QSAR export do not modify it. Check the actual sheet names and data rows in your file. Some sheets can be empty or unavailable.

| Sheet | What to check |
| --- | --- |
| Summary | Totals and run context |
| Compounds | Source IDs, SMILES and properties. Images depend on settings. |
| Inhibitor Activities | Activity records and supplied endpoint information |
| Activity Evidence | Measurement, assay and source fields where supplied |
| Publications | Linked references and available publication metadata |
| PDB Structures | Retrieved structure records and identifiers |
| All Relations | Graph links, including indirect and non-activity edges |
| Patents | Retrieved patent records and document links |

The graph workbook ending in **_Knowledge_Graph.xlsx** is a separate engine export. Use the enriched workbook above when checking activity evidence and network coverage together.

## Why counts can differ

A relation can describe a publication, structure or pathway. Only numeric compound-to-target measurements qualify for the Evidence table. An activity annotation without a usable numeric value stays in the full data.

For example, one two-hop Tubulin run had 171 compounds, 262 relations and 175 activity records. Evidence displayed 174 numeric measurements. One annotation was outside that table. These are observed counts for one retrieval with partial source coverage. Future queries may differ.

> Save the original workbook before sorting or editing. If an export is missing, check Files, plan access and source warnings. Reopen the run as its owner. History may outlast the files.

# 2. Selected evidence and receipts

## Private shortlist

In Evidence, **All records** uses Evidence filters only. **Matching measurements · Excel** follows that order across pages. **Select all matching** adds to earlier checks. **Checked rows · Excel** includes every check in table sort order, even hidden rows, without saving. Clear selection resets the checks. Direct downloads allow up to 1,048,575 rows. Save up to 10,000 measurements per run under Private shortlists. Opening a project shows the saved rows and notes. Only Download saved Excel creates a file. The QSAR cohort limit is 500.

Check structure status against the compound ID. Missing and invalid structures stay visible in general exports. The Cohort sheet includes canonical isomeric SMILES and numeric nM values alongside the original measurement. Review the manifest for exclusions and repeats.

Check the rows in Evidence. Use **Selected only** to confirm the count across filters. Enter a project and save. **Saved shortlist · Excel** exports the saved snapshot. Unsaved edits do not update that snapshot. A new save replaces the prior selection for the run.

| Sheet | Purpose |
| --- | --- |
| Shortlist | Selected rows, identities, measurements and source information |
| Citations | Source references where available. Check missing publication IDs. |
| Project | Project context and private notes. Inspect before distribution. |
| Receipt | Run information and available file checksums |

## QSAR cohort

Use **Build QSAR dataset** and select eligible rows from the same assay group. Check structure, organism, format, qualifier and source. Then choose **Export cohort + manifest**. A row marked Repeated requires review. Distinct salts or stereoisomers may matter.

- **Cohort** contains the accepted selection. **Selection manifest** records the candidate set, inclusion decisions and reasons where applicable.
- **Citations**, **Project** and **Receipt** accompany the selection. Review metadata before sharing.
- For the worked EGFR example the manifest had 18 candidates. Two rows were included, with two citations. The full workbook still had 20 activity records.

## Run record

Expand **Run details**, then locate **Research notebook**. Choose **Download run receipt · JSON**. Save the query parameters, timestamps, raw row counts and available SHA-256 hashes alongside the files. A matching hash verifies the file bytes. It cannot recreate a past database response.

# 3. Join graph and assay data

## nodes.csv

Each entity has a run-local join key. Preserve identifiers as text to avoid spreadsheet conversion. The available columns depend on the returned data.

| Field | Interpretation |
| --- | --- |
| uid:ID | Entity key referenced by edge endpoints |
| name, :LABEL | Display name and entity type |
| smiles, formula | Supplied or derived chemistry where available |
| molecular_weight | Check the structure and descriptor source |
| descriptor_source | Local RDKit calculations may use ChEMBL or BindingDB SMILES |
| pchembl_value | Context-dependent activity field. Avoid pooling assays. |

## edges.csv

Join **:START_ID** and **:END_ID** separately to **uid:ID**. Preserve the direction and **:TYPE**. Inspect both endpoints because a compound need not be first. Check unmatched keys and repeated rows before aggregating.

| Field group | How to interpret it |
| --- | --- |
| activity_type, activity_value, units | Standardized or legacy endpoint fields. Check the original source. |
| raw_type, raw_value, raw_relation, raw_units | Original measurement where supplied. Preserve bounds and original units. |
| assay_id, assay_type, assay_format | Protocol grouping, assay class and format |
| organism, assay_organism | Target and assay organism can differ |
| activity_id, document | Source activity and document identifiers where supplied |

**Edge record** in selected evidence counts data records starting at one, excluding the header. Use the unmodified CSV in its original order. Parse CSV quoting before counting rows. Blank fields mean unavailable information.

# 4. Other export formats

Open **Files** to check which exports this run provides. A view can display a subset of the graph. Use the original node and relationship files for coverage checks.

| Format | Use |
| --- | --- |
| graph.graphml | Import nodes, edges and attributes into a network viewer such as Cytoscape or Gephi. |
| graph.cyjs | Use Cytoscape element JSON for a compatible viewer. |
| neo4j_import.cypher | Review the import statements before using an empty test database. Repeated creation can duplicate records. |
| graph.ttl | Read subject, predicate and object triples with an RDF tool. |
| nodes.parquet and edges.parquet | Query columnar tables with DuckDB or another compatible reader. |
| rdf_graph.json and triples.json | Inspect graph dictionaries or triples in analysis code. |
| vector_index_metadata.json | Inspect indexing metadata. This file alone is not a trained model. |
| search_library.json | Review available search context. Live retrieval can change. |

## Filtered compounds · Excel

In Overview, sort the Compound table. Filtered compounds · Excel saves every filtered scored compound in that order, including rows below Show more. Blank properties remain blank. This separate workbook excludes private notes and does not change the original file.

## Open a network outside the workspace

Use **Copy Cytoscape link** when available, then import a network from a URL in Cytoscape. A signed link grants access to its file until expiry. Keep it private and obtain a fresh link if it expires. For longer-term use, save the network file locally.

## Before sharing an export

1. Check the run ID and record the retrieval date. Keep an untouched copy and record your exclusion rules.
2. Review any project notes and query text. Remove confidential information from the copy you share.
3. Check original citations, source licences and permitted reuse. A downloaded record does not grant redistribution rights.
4. Archive files promptly. Local cleanup normally targets files after 24 hours. Storage limits may remove them sooner.

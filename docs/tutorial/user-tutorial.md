# 1. Start with a question

Open **Search**. The workspace uses one query and a set of task presets. Switch tasks on a completed run to inspect different aspects of the same data. Check the run title before interpreting what you see.

## Explore without signing in

Watch the captioned walkthrough in Resources. It shows Aspirin and Tubulin searches and a separate EGFR comparison. A completed search is required for your own workbook.

## Choose a starting point

| Task | Start with | Inspect first |
| --- | --- | --- |
| Explore | Aspirin in Ligand mode | Structure, source IDs and connections |
| Find molecules | Protein name or ChEMBL target ID | Target, organism and assay context |
| Build QSAR dataset | A run with numeric activity data | Cohort eligibility and repeated structures |
| Explore pathways | A protein accession or pathway identifier | Mapped IDs, species and neighbours |
| Find patents | A compound or publication number | Published document and original source |

## Account and usage

Sign in to run a metered search and save private selections. Open Pricing to compare available plans. The account panel shows usage. Paid access ends after 30 days without automatic renewal, except Single Search which has no expiry. Check the displayed terms before paying. An academic verification request is separate from buying a plan. If a payment is pending, check its status before trying again.

> Use public identifiers. A search sends your query to external data providers. The walkthrough on Resources uses public examples with shortened waits.

# 2. Run a search and check identity

## Example A · Aspirin

1. Select **Ligand**, enter **Aspirin** and open **Advanced**.
2. Start with one hop for direct neighbours. Choose two hops to follow links from those neighbours, as in the video. Extra hops can add distant, unrelated evidence and take substantially longer.
3. Select **Run search**. Wait for the run to finish. While queued, let the existing job proceed. Starting again may create another search.
4. In **Overview**, check the query matches. Sort the compounds and select a name to inspect identifiers, measured properties and links.
5. Open **Structures**. For Aspirin, check the molecular structure against CHEMBL25. Treat a name as a starting point. Keep salts, parents and stereoisomers separate.
6. Open **Evidence**, then **Network**. Inspect a node and its neighbours. A connection alone cannot establish biochemical activity.

## Confirm identity when prompted

A name can match several structures or species. Compare ChEMBL IDs and available accessions, species, parent IDs and structures. Checking identities again does not spend a credit. Choose a specific result to start one search. A partial candidate list cannot exclude other identities. The recorded walkthrough predates this step.

## Example B · Tubulin

Select **Protein**, enter **Tubulin** and choose two hops. Open **Evidence** and choose a target and organism when multiple identities appear. Check the accession, chain and species. A label of **Species unavailable** leaves the organism unresolved. Try a narrower identifier if the available records cannot answer your question.

## Read coverage before drawing conclusions

Use **Filtered compounds · Excel** in Overview for all filtered scored compounds in table order. The full workbook remains separate.

Expand **Run details** for recorded connector outcomes and available warnings. A returned record does not establish complete retrieval. Distinguish an explicit zero result from a timeout, unavailable service, skipped connector or unknown status. A connector can also return no rows without confirming whether its upstream lookup succeeded.

The recorded Tubulin search had incomplete ChEMBL coverage. The comparison at the end of the walkthrough uses a separate human EGFR run. You may see different records on another date.

# 3. Decide which rows belong together

## Inspect the measurements

Open **Evidence**. The assay table has its own filters. Use the optional target transfer to bring over an Overview target. The full matrix separates fields for inspection. Inspect compound identity, target, organism, assay ID, class, format, assay organism, endpoint, qualifier, original unit, source and citation. Scroll sideways for the remaining columns. A dash means the value is unavailable.

- Separate binding from functional and cell-based measurements. Leave unclassified rows unresolved until you can check the protocol.
- Compare within the same assay and endpoint. Different protein constructs, cell lines, concentrations and incubation conditions may alter interpretation.
- Preserve bounds. A result below 10 nM is not an exact value of 10 nM. Do not assume that a missing qualifier means equality.
- Compatible concentrations convert to nM. Multiply M by 1,000,000,000, mM by 1,000,000, µM by 1,000 and divide pM by 1,000. Keep original units and check the reported or standardized basis.

## Worked comparison · human EGFR

In a Protein search for **CHEMBL203**, check that the returned target is human epidermal growth factor receptor. If available, filter to binding assay **CHEMBL674637** and endpoint **IC50**. Inspect the linked document and activity identifiers. In the recorded example two exact measurements were 0.041 and 0.170 µM, equivalent to 41 and 170 nM. This example does not rank other assays or establish clinical efficacy.

## Save a private shortlist

1. Tick individual measurements or use **Select all matching** across every page. **Checked rows · Excel** includes hidden checks without saving. **Matching measurements · Excel** follows the current Evidence filters and sort, even in Selected only. Select **Selected only** to review the selection across filters.
2. Select up to 10,000 measurements for a saved shortlist or 500 for a QSAR cohort. Enter a project label and optional private notes. Select **Save shortlist**. A new save replaces the previous selection for that run. Save a local copy first if you need both versions.
3. Select **Saved shortlist · Excel**. Check Shortlist and Citations against the chosen source records. Inspect Project and Receipt before sharing the file.

# 4. Build a dataset or inspect the graph

## Curate a QSAR cohort

Choose **Build QSAR dataset**. In Evidence, narrow the table to one target, species, assay and endpoint. Review the structure for each candidate and check missing metadata. Select exact, eligible concentrations from one compatible group.

The eligibility check can exclude qualified values, incompatible units, absent structures or missing citations. It cannot validate the entire protocol. Investigate repeated structures as possible replicates, alternate source records or duplicates. The app leaves those decisions to you.

Choose **Export cohort + manifest**. Verify the included records in Cohort. Review the Selection manifest for excluded or unselected candidates and reasons. The manifest covers numeric evidence candidates. Keep the full workbook for other annotations. No model is trained.

## Structures and similarity

Check the reference compound before interpreting similarity. The structure view may be partial. Its limit applies to 40 unique structures, while later aliases for accepted structures can still contribute evidence. Similarity describes structural resemblance. Rule-based ADMET screens and generated conformers require independent validation. A generated conformer is not a docking pose.

## Pathways and patents

Open **Pathways** to inspect available identifiers and graph associations. Check species and mapping before following a source link. An indirect connection is a lead to investigate. This view does not calculate statistical enrichment.

Open **Patents** and filter the retrieved register. Distinguish a publication number from a search shortcut. Follow the original document and check the actual claims. Missing documents may reflect limited coverage. The view cannot establish patent family, legal status or freedom to operate.

# 5. Reopen, verify and share

## Keep an audit trail

Open **Run details** and expand **Research notebook · Methods and files**. Add a private project and research notes, then choose **Save project and notes**. In **History**, filter by project and reopen the run. These notes and a shortlist are separate records.

Choose **Download run receipt · JSON**. Store it with the original files and your selection rules. Match run identifiers, check row counts and verify file checksums before editing. A matching checksum verifies saved bytes. A new live search can return different records.

## Preserve your files

Use **Full research workbook** or open **Files** for the available run exports. Download promptly. Default local cleanup targets files after 24 hours, and storage pressure can shorten availability. History, a note or a receipt does not guarantee continued access. Keep expiring signed links private.

## Optional services

Starting a literature lookup sends the term to Europe PMC. For the AI analyst, review the prompt and query context before confirming. Avoid confidential information. Check each summary against primary evidence. Provider availability and plan limits can restrict these tools.

## Troubleshooting

| Symptom | Next check |
| --- | --- |
| No numeric rows | Inspect source warnings and the full graph. Retry with an exact target ID. |
| A filter hides everything | Choose Clear filters and check Selected only. |
| Cohort export disabled | Check for a mixed group, a missing citation or an ineligible row. |
| Search failed | Read the status and diagnostics. Check the identifier before retrying. |
| Old download unavailable | Reopen History as the same user. If the file expired, use your saved copy. |

Use the header to switch between light and dark themes. Tab to controls and use Enter or Space to activate them. On a narrow screen, focus the assay table and scroll across for citations.

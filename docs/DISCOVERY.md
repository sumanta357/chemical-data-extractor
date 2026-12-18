# Discovery workspace · PR 2

Use the Docker build for the scientific panels. The development Next API is a separate implementation. Only use nonconfidential searches in the guest preview. The preview is isolated on the local machine, with its own database. Production should keep REQUIRE_AUTH=1, PRIVATE_RUNS=1 and LOCAL_LAB_PREVIEW unset.

## Local evaluation

On Linux, from the repository root with Docker running, use a new, isolated volume and loopback listener. Do not use these settings on a public server.

~~~sh
docker build -t chem-preview:review .
docker run --name chem-pr2-lab -d --init -p 127.0.0.1:10002:10000 \
  -e REQUIRE_AUTH=0 -e LOCAL_LAB_PREVIEW=1 -e SEARCH_ENRICH_IMAGES=0 \
  -e MAX_CONCURRENT_SEARCHES=1 -e EXPORTS_DIR=/data/exports \
  -e SEARCH_DB=/data/search.db -e WORKSPACE_DIR=/data/jobs -e BILLING_DB=/data/billing.db \
  -v chem-preview-data:/data chem-preview:review
~~~

Open http://127.0.0.1:10002/ and search for aspirin at depth one. Reopen saved guest runs in History from the same browser. Use docker stop chem-pr2-lab and docker start chem-pr2-lab for subsequent sessions. Never attach this volume to a production deployment.

## Interpreting results

1. Profile groups canonical isomeric SMILES. A graph may contain parent compounds, ions, mixtures or unrelated name matches. Verify identity and identifiers. No tautomer, salt or protonation normalization. Up to 40 structures, 500 SMILES characters and 100 atoms. Data missing a parseable structure is excluded. Descriptors are [RDKit](https://www.rdkit.org/docs/RDKit_Book.html) calculations, including Crippen logP. Lipinski flags are screening thresholds only.
2. Rotate a hydrogen-complete ETKDGv3 conformer with seed 42, or save the vector 2D drawing. Only a single component with at most 70 heavy atoms is supported. No crystal geometry, stereochemical verification or binding pose is implied.
3. ADMET screening combines the [Veber rule](https://pubmed.ncbi.nlm.nih.gov/12036371/), an approximate [Clark](https://pubmed.ncbi.nlm.nih.gov/10430548/) logBB estimate with substituted RDKit descriptors, ester motif recognition, a limited [human anion mass screen](https://pmc.ncbi.nlm.nih.gov/articles/PMC2758117/) and Brenk structural alerts. Carboxylic acid motifs do not establish ionization state. No validated PK, CYP inhibition, clearance, toxicity, dosing or clinical predictions. Avoid extrapolating to mixtures or complex ionizable structures.
4. Compare uses whole-structure radius-2 Morgan bit vectors, 2048 bits, default non-chiral similarity and Tanimoto. The threshold changes the comparison and report. It does not change the exported source graph. SAR groups require two distinct structures with matching target, unit, endpoint and assay. Raw positive values may be censored or use differing conditions. No pooling or activity ranking is implied. Targets are ranked by direct distinct structure count, including gene links. Both panels cap at 100 groups.
5. Literature sends the search term to Europe PMC on request. The first 15 results are title/abstract phrase matches, with a local title, author, journal and DOI filter and RIS export. Confirm author parsing and identifiers before submission. No full texts or automatic claims. The report uses the current selection, including filtered literature. Use browser Print to save a PDF and Save SVG for the vector figure. Attach the notebook CSV hashes to the report.
6. Lab review creates a 24-hour bearer code for a single run snapshot. Anyone holding it can read the query, counts and hashes, post a comment and see prior comments. Display names are not authenticated. There is no read access to source CSVs via the code. Rotating the code retains comments, closing deletes the thread. Expired rooms are purged when a new invitation is issued. Use Refresh to see replies. Only share codes on a trusted channel. Local guests can manage any guest run on this preview machine. This is a shared review, not institutional membership or audited collaboration.

## API and constraints

The owner-scoped FastAPI routes under /api/search/{id} are GET discovery, GET molecule/{index}/svg, GET molecule/{index}/3d, POST papers and POST/DELETE review. Reviewers send POST /api/review with X-Review-Code and either an empty body to read or a JSON author and text to comment. Do not log this header. No AI provider key is required for the new modules. The analyst and account notes still require their own configuration. Source rights, licensed predictive models, named workspace memberships, access logging, source-specific evidence validation, rate limits on expensive calls and a production retention policy are release gates.

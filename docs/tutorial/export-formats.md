# Export Formats Reference

**Chemical Data Extractor v3.2 · what each downloaded file contains**

Every completed search writes up to 15 files. This reference lists what each one
holds and the tool to open it with. Files are removed from the server 24 hours
after the search completes.

---

## 1. `nodes.csv` — the entity table

One row per resolved entity. This is the file to start from.

| Column group | Typical columns | Notes |
| --- | --- | --- |
| Identity | `uid:ID`, `name`, `:LABEL` | `uid:ID` is the primary key used by `edges.csv` |
| Type | `:LABEL` | `COMPOUND`, `PROTEIN`, `STRUCTURE`, `ENZYME` and others |
| Chemistry | `smiles`, `formula`, `molecular_weight` | Enriched from PubChem and ChEMBL after extraction |
| Bioactivity | `bioactivity_summary`, `pchembl_value`, `max_phase` | `pchembl_value` is the potency ranking value; higher is stronger |
| Provenance | cross-references, evidence, synonyms | Which database each fact came from |

Empty cells mean the source database had no value — they are not errors.

---

## 2. `edges.csv` — the relationship table

One row per relationship.

| Column | Meaning |
| --- | --- |
| `:START_ID` | Source node `uid:ID` — join to `nodes.csv` |
| `:END_ID` | Target node `uid:ID` — join to `nodes.csv` |
| `:TYPE` | Relationship type: `INHIBITS`, `BINDS`, `HAS_STRUCTURE`, … |
| `activity_type` | Assay type, e.g. `IC50`, `Ki` |
| `activity_value` | The measured value |
| `units` | Units for that value |
| `pchembl_value` | Normalised potency for the activity |

Joining `edges.csv` to `nodes.csv` on `uid:ID` gives a complete, analysis-ready
table pair.

---

## 3. `<query>_Knowledge_Graph.xlsx` — the workbook

The multi-sheet workbook. It is the most convenient file for most people.

| Sheet | Contents |
| --- | --- |
| Summary | Counts for compounds, activities, publications, patents and structures |
| Compounds | SMILES, formula, weight, identifiers, source, bioactivity, 2D structure image |
| Inhibitor Activities | Compound → target binding values with pChEMBL |
| Publications | DOI, title, authors, journal, year, citation counts |
| PDB Structures | Protein-to-structure mappings |
| All Relations | Every edge, including the patent references that carry them |
| Patents | Patent number, title, assignee, year, **linked compound**, Google Patents link |

---

## 4. `graph.graphml` — the network

The complete graph in GraphML, the standard interchange format for network
tools.

- **Gephi** — open the file directly; nodes and edges are typed automatically.
- **Cytoscape** — import as a network; relations appear as edge attributes.
- **yEd** — import as a graph; edge labels show the relation type.

Use this file whenever the shape of the network is the result you need.

`graph.cyjs` holds the same network as Cytoscape element JSON, which Cytoscape
Desktop, Cytoscape Web and Cytoscape.js read natively. In both files numeric
values such as `pchembl_value` stay numeric, so they can drive visual mappings
and filters instead of arriving as text.

**In the app:** the results workspace has a **Network** tab that renders the
graph with Cytoscape.js — switch between force-directed, concentric, hierarchy,
circle and grid layouts, filter by entity type, hover to isolate a
neighbourhood, click a node for its identifiers, evidence and relationships,
and expand the canvas or save it as a PNG. This is the same node and edge data
as the exports, capped to the highest-ranked entities; the files below hold the
complete graph.

**In Cytoscape desktop:** press **Copy Cytoscape link** in the Network tab (or
**Cytoscape link** beside a GraphML/.cyjs file under **Files**), then paste the
copied URL into **File → Import → Network from URL**. The link is signed and
expires, and it works without signing in to this app — which is what Cytoscape
needs, since its importer sends no cookies.

Every download from the results screen takes the same route: the row mints a
signed link for that one file and follows it. A bare
`/api/exports/<file>?search_id=…` URL — no signature, and not signed in as the
search's owner — answers 404. Search ids are short enough to guess, and exports
are customer data.

**If a download is blocked:** Chrome refuses a file served over `http` from an
`https` page with “can't be downloaded securely”. The engine builds signed links
from `PUBLIC_BASE_URL` when it is set, otherwise from the proxy's
`X-Forwarded-Proto`/`X-Forwarded-Host`. Set `PUBLIC_BASE_URL` to the site's
public origin (for example `https://chemical-data-extractor.onrender.com`) on a
host that does not forward those headers, and restart.

---

## 5. `neo4j_import.cypher` — for Neo4j

A script of `CREATE` statements that rebuilds the graph in Neo4j. Load it into
an empty database from the Neo4j interface or browser. Re-running it duplicates
every node, so clear the database first or use a labelled import.

---

## 6. `graph.ttl` — RDF / linked data

Turtle syntax: triples of subject, predicate and object.

- **Blazegraph** — load into a named graph.
- **Jena / Fuseki** — import into a model.
- **Python** — open directly with any RDF library.

---

## 7. `nodes.parquet` and `edges.parquet` — large graphs

Columnar versions of the two CSV tables. They are much smaller and faster to
query than CSV once a run produces tens of thousands of rows, and they open
directly in DuckDB, Spark, R and Python-based tools.

---

## 8. JSON exports

| File | Contains | Use for |
| --- | --- | --- |
| `rdf_graph.json` | RDF-ready dictionaries | Post-processing in Python |
| `triples.json` | Flat subject–predicate–object triples | Custom graph stores |
| `vector_index_metadata.json` | Metadata for an embedding index | Retrieval and RAG pipelines |
| `search_library.json` | Resolved query terms and routing decisions | Reproducing a search exactly |

---

## 9. `enriched_data.xlsx` and `structure_images/`

Produced by the enrichment stage near the end of a run.

- `enriched_data.xlsx` — compounds with SMILES, molecular properties and
  publication metadata added after extraction, plus a **Patents** sheet listing
  every patent the search surfaced with its Google Patents link (the same rows
  the results screen shows).
- `structure_images/` — one rendered 2D structure image per compound, for
  figures and visual screening.

If a run was started with enrichment disabled, these are absent; that is why a
file list can be shorter than this reference.

---

## 10. Choosing quickly

| If you want to… | Download |
| --- | --- |
| Look at the data in a spreadsheet | `*_Knowledge_Graph.xlsx` |
| Analyse the tables yourself | `nodes.csv`, `edges.csv` |
| Draw the network | `graph.graphml` |
| Load a graph database | `neo4j_import.cypher` |
| Work with linked data | `graph.ttl` |
| Handle a very large result set | `nodes.parquet`, `edges.parquet` |
| Make a figure for a paper | `enriched_data.xlsx`, `structure_images/` |

**Retention:** downloads are deleted from the server 24 hours after the search
finishes. Save anything you need before then.

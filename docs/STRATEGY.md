# Sell an evidence review, not a graph size

## Initial customer and decision

Start with small Indian medicinal chemistry groups and CRO discovery teams preparing a weekly review. Ask the PI or group lead to pay for a pilot. The repeatable job is to decide which claims merit a follow-up experiment, explain the evidence to colleagues and export the exact rows used. Defer regulated submissions, proprietary libraries, clinical recommendations and freedom-to-operate opinions. A search string can disclose an unpublished programme even without an uploaded structure.

The [research data management survey](https://pmc.ncbi.nlm.nih.gov/articles/PMC9933933/) supports investigating sharing and reproducibility friction. It is adjacent evidence from neuroscience, not demand validation for chemistry. No customer interviews, contracts or paid conversion data were available. Treat every price and adoption target here as an experiment.

### What users can already get

| Alternative | Strength | Response and test |
|---|---|---|
| [ChEMBL](https://www.ebi.ac.uk/chembl/) and [PubChem](https://pubchem.ncbi.nlm.nih.gov/compounds/2244) | Public compound identities and curated activity data | Keep accession-level drill-down. Ask whether harmonizing 20 rows and retaining conditions saves 30 minutes over CSV joins. |
| [Open Targets](https://platform.opentargets.org/downloads/evidence_eva/schema) | Evidence aggregation and target–disease scoring | Link to evidence, avoid inventing a universal score. Compare two targets with transparent exclusion reasons. |
| [BioChemGraph](https://www.ebi.ac.uk/about/news/updates-from-data-resources/biochemgraph-data/) | Already connects structures to activity | Integration alone is weak differentiation. Prioritize a scientist's annotated decision and changes since review. |
| [CAS SciFinder](https://www.cas.org/training/lesson/cas-scifinder-faq) | Commercial reference, reaction and patent discovery | Complement licensed searches with researcher-owned review files. Do not promise comparable coverage. |
| [KNIME](https://www.knime.com/knime-analytics-platform) | Open-source workflows and many connectors | Ship a no-setup default workflow with exports that can feed existing pipelines. Measure time to a defensible first table. |

**Scientific proof point.** A real one-hop auto search for aspirin took 215.2 seconds locally. The original files contained 251 entities and 243 relationships. Of these, 200 were patent links, 33 physical interactions and 10 toxicity links. No exported activity value or numeric pChEMBL row supported ranking compounds by potency. The compound CHEMBL25 matched [PubChem CID 2244](https://pubchem.ncbi.nlm.nih.gov/compounds/2244) on formula C9H8O4 and molecular weight 180.16 g/mol. This is a narrow identity sanity check. It does not validate all links, compound forms, target assignment or patents. The search matched multiple entities. Pin identity before comparing assays. Never market the 200 links as 200 relevant patent families.

### Ranked investment

Scores out of five are hypotheses. Value and scientific utility are higher-is-better. Engineering effort and added running cost are lower-is-better.

| Order | Capability | Value | Utility | Effort | Cost | Readiness and decision |
|---|---|---:|---:|---:|---:|---|
| 1 | Run receipt, evidence coverage, private notes and project filter | 5 | 5 | 2 | 1 | Implemented in review build. Count note saves, exports and week-two reuse. |
| 2 | Select exact compound, parent or salt and organism before expansion | 5 | 5 | 3 | 1 | Next. Show ambiguity rather than silently merging compounds. |
| 3 | Assay comparability table and citation trail | 5 | 5 | 4 | 2 | Require target, species, confidence, assay ID, endpoint, relation, units and source record. Separate binding from functional data. |
| 4 | Saved snapshots, scheduled updates and evidence diffs | 5 | 5 | 3 | 2 | Primary renewal test. Compare stable IDs and source versions. Suppress deletions on source outages. |
| 5 | Team reviews with approval and audit trail | 5 | 4 | 4 | 2 | Build after two paying labs request shared review. |
| 6 | Publication SVG, methods appendix and batch API | 4 | 4 | 3 | 2 | Include editable legends, citations, provenance and exclusions. |
| 7 | Unbounded multi-hop, GPU workloads or generic chatbot | 2 | 2 | 5 | 5 | Defer. Require separate capacity economics and validation. |

**Truth policy.** A receipt hashes the downloaded CSVs. It cannot regenerate a third party database at a past date. Add source releases, per-connector success/timeout/zero states, retrieval time, code digest, canonical structures and parameter hashes before claiming reproducibility. Retain raw observations and transformation logs where licenses allow. Validate with a curated set of at least 30 cases including stereoisomers, synonyms, salts, species conflicts, negative controls, patents and censored measurements. Have two scientists adjudicate disagreements. Gate release on zero silent identity conflations in that set and exact replay of deterministic fixture exports. Report counts and uncertainty, avoid claims of population-wide accuracy.

**Rights gate.** ChEMBL lists CC BY-SA 3.0. [PubChem source terms](https://pubchem.ncbi.nlm.nih.gov/rest/source/) vary by contributor. Create a dataset ledger covering version, attribution, permitted commercial display, caching, derivative database terms, export and redistribution. Require a documented decision per source and destination. Keep unreviewed sources out of commercial exports and model prompts. Review the project's own rights too. The README badge alone does not establish a repository license. Obtain legal review before selling access.

## Pricing hypotheses

The public catalogue at review listed Free, Single ₹49, Academic ₹1,999, Starter ₹3,999, Pro ₹7,999 and Team ₹9,999. Team included 3,000 searches and 10,000 AI messages. The code uses Razorpay order verification and webhook processing. A timed entitlement does not demonstrate recurring mandates. No live plan, ledger or price was changed. Grandfather existing paid periods. Do not switch billing until the new meter is reconciled in shadow mode.

| Offer | INR | USD | Proposed entitlement |
|---|---:|---:|---|
| Free | 0 | 0 | 3 credits/month, one-hop only, limited downloads, no background alerts |
| Academic | 499 | 7 | 20 credits/month, verified individual, methods report and citation export |
| Pro | 999 | 15 | 50 credits/month, pinned identities, assay table, 5 monitored searches |
| Team | 4,999 | 69 | 5 seats, 250 pooled credits/month, lab review and shared collections |
| Enterprise | from 300,000/year | from 4,500/year | 20 seats, negotiated caps, SSO, DPA and dedicated support after readiness |
| Academic institution | 90,000/year | 1,350/year | 25 named users, 600 monthly credits, annual invoice, lab onboarding |
| API pilot | 9,999/month | 149/month | 500 credits, two concurrent jobs only on dedicated capacity, metered exports |

USD amounts are separate test prices, not exchange conversions. Taxes extra where applicable. Sell only delivered capabilities. Test the new Academic/Pro offer against the current ₹49 single search with consenting pilot groups. The lower price could reduce revenue per buyer. Compare contribution per activated lab, not checkout count alone.

**Meter proposal.** Reserve 1, 3, 8 or 20 credits for depth 1–4, show cost before submission, cap frontier and stop before unapproved overages. Finalize once per successful job in an atomic ledger keyed by account and job. Release reservations on system failure. No charge for identical authorized cached reruns. AI has a separate monthly spend cap and token budget, no unlimited fallback. Trial add-on ₹299/$5 for 10 credits. Require payment before use. Calibrate using CPU seconds, bytes, third-party limits and actual inference invoices. No wallet is implemented in this release.

**Collections.** Keep Razorpay first. In test mode reconcile order, user, plan, currency, amount and captured status. Test duplicated, delayed and reversed events. Add [Razorpay Subscriptions](https://razorpay.com/subscriptions/) for mandate renewal only after cancellation, grace, refunds and dunning work. Keep manual institutional invoices separate. Do not grant seats on client success alone. Track entitlement changes with immutable event IDs and reconcile daily. International cards require commercial approval. Do not promise access in countries the merchant cannot serve.

## Unit economics and runway

Illustrative monthly INR, before tax. No projections use actual sales. Assume ₹0 eligible compute, ₹600 backup, ₹600 email and monitoring, ₹300 domain and operations, ₹1,000 support tools, ₹2,500 contingency and free usage = ₹5,000 fixed. Add ₹60,000 founder labor for full-cost break-even. Reserve 3% of receipts for processing against [Razorpay domestic pricing](https://razorpay.com/blog/razorpay-payment-gateway-pricing-explained/). Assume ₹3 variable per consumed weighted credit including AI allowance. Measure this assumption before renewal. Average monthly use is 6 Academic, 10 Pro, 50 Team. Excludes enterprise sales, paid acquisition, taxes, refunds, data licensing, institutional procurement, full-time staff and exceptional cloud spend.

| Case | Academic / Pro / Team accounts | Credits | Gross MRR | Cash after fixed and usage | After founder labor |
|---|---|---:|---:|---:|---:|
| Day 30 pilot | 5 / 3 / 0 | 60 | 5,492 | 147 | −59,853 |
| Day 60 | 15 / 10 / 1 | 240 | 22,474 | 16,080 | −43,920 |
| Day 90 | 30 / 20 / 3 | 530 | 49,947 | 41,859 | −18,141 |
| Growth case | 75 / 60 / 8 | 1,450 | 137,357 | 123,886 | 63,886 |

Cash = 0.97 × gross − 3 × credits − 5,000. Pro contribution = ₹939.03, implying 6 Pro accounts for cash break-even or 70 including founder labor. At ₹10 per credit and full Pro consumption, contribution drops to ₹469.03 and 139 Pro accounts are needed for full costs. At day 90, the mix contributes about ₹884 per account, implying 74 similar accounts for full costs. Do not hire against gross revenue. At the one observed 215.2 seconds, one uninterrupted worker can theoretically finish 12,045 such jobs per 30 days. Budget 35% of that, about 4,216, before free users, heavy tails, retries and bursts. This is arithmetic, not a benchmark. A single existing Team account at full usage could consume 71% of that budget. Reprice or isolate before selling several.

## First 90 days

| Window | Product and operational work | Commercial experiment and release gate |
|---|---|---|
| Days 1–30 | Rehearse restore on actual OCI shape. Establish identity and source-rights gold set. Track time to first export, failure by connector, queue p95 and repeat runs with opaque IDs. | Founder interviews 15 researchers and 5 lab heads. Observe a real literature review, recruit five design partners via demo workshops and public methods notebooks. Require 3 paid pilots and 30 minutes saved per review before broadening scope. |
| Days 31–60 | Identity picker, assay table, immutable snapshot diff, opt-in weekly digest. Test mirrored metering and cancellation. | Offer a guided second review seven days later. Target 40% two-week return among activated users, 5% activated-to-paid in 30 days and at least two repeat purchases. Compare paid conversions and churn by cohort. |
| Days 61–90 | Implement tenant memberships, role checks on every object, invitation revocation, reviewer audit, pooled caps and scoped API tokens. Add a paid worker only when justified. | Approach 10 departments and 5 CROs with a sample report and security sheet. Seek 2 lab renewals, 1 annual letter of intent and positive margin after support. No enterprise SLA without recovery drills and redundancy. |

If <20% return after two cohorts of 20 activated users, stop adding connectors and interview non-returners. Activation means a completed search plus export or saved note. Weekly retention means another evidence review in a later week. Monitor 30-day paid churn, support minutes, acquisition cost and contribution payback. Cap paid acquisition at three months of measured contribution. Use existing customer permission for any email. Do not put query strings, compound names or institution emails into marketing analytics.

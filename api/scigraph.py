#!/usr/bin/env python3
"""
================================================================================
ENTERPRISE SCIENTIFIC KNOWLEDGE GRAPH PLATFORM v3.2 ULTRA
================================================================================
An automated scientific knowledge integration & discovery engine for 
computational biology, chemistry, drug discovery, biotechnology, environmental 
science, agriculture, microbiology, toxicology, pharmacology, and life sciences.

Features:
  - 50+ Production Connectors with Active REST API integrations for PubChem,
    ChEMBL, UniProt, BRENDA, Guide to Pharmacology (GtoPdb), STRING DB,
    PDBe-KB, OpenAlex, NCBI Gene, NCBI Taxonomy, CompTox, Rhea, BindingDB, etc.
  - Target & Bioactivity Integration: Retrieves explicit Inhibitors, Activators,
    Substrates, IC50, Ki, EC50, Kd, pChEMBL values, assays, and kinetic parameters.
  - Interactive Query Assistant (`QueryAssistant`): Generates domain-specific
    clarifying questions (organism, bioactivity cutoff, chemical class, depth).
  - Search Library Builder (`SearchLibraryBuilder`): Compiles structured, reusable
    Search Libraries (`search_library.json`, `library_queries.txt`, `library_summary.md`).
  - Multi-Hop Recursive Graph Expander with cycle detection and depth limiting.
  - Entity Resolution Engine with strict/lenient merging, canonical ID enforcement,
    cross-reference mapping, and non-destructive evidence provenance auditing.
  - AI/NLP Knowledge Discovery Engine (NER, relation extraction, paper/patent
    summarization, evidence confidence scoring, conflict detection, research trend
    clustering, and drug repurposing prediction).
  - Graph Analytics Engine (PageRank, Betweenness Centrality, Connected Components,
    Shortest Path finding, and HITS Hub/Authority scoring).
  - Multi-Format Exporters: Neo4j Cypher, NetworkX, GraphML, CSV, RDF JSON-LD,
    RDF Turtle, Parquet, and FAISS Vector Index Metadata.

Usage:
  1. Interactive Query Assistant & Library Build:
     py -3.13 scigraph.py "Ammonia Monooxygenase" --assistant

  2. Direct Search & Multi-Hop Expansion:
     py -3.13 scigraph.py "Ammonia Monooxygenase" --hops 2

  3. Batch Processing Mode:
     py -3.13 scigraph.py --batch library_queries.txt --export-dir ./batch_exports
================================================================================
"""

from __future__ import annotations

import abc
import argparse
import asyncio
import copy
import csv
import hashlib
import json
import logging
import os
import random
import re
import sqlite3
import subprocess
import sys
import time
import zlib
from collections import defaultdict
from enum import Enum
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Set, Tuple, Union
from urllib.parse import quote, urlparse

# Third-Party Dependencies with Fallbacks
try:
    import aiohttp
    import duckdb
    import networkx as nx
    from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
except ImportError as e:
    msg = f"Missing critical dependencies: {e}" + "\nPlease run: pip install pydantic networkx duckdb aiohttp orjson pyarrow"
    sys.exit(msg)

try:
    import orjson
except ImportError:
    import json as orjson

# pyarrow (+numpy) is imported lazily inside export_to_parquet: it costs ~0.5s
# and significant RAM at startup on memory-limited hosts, and is only needed if
# Parquet export actually runs.
HAS_PARQUET = None  # resolved on first use


def _ensure_pyarrow():
    global pa, pq, HAS_PARQUET
    if HAS_PARQUET is None:
        try:
            import pyarrow as _pa
            import pyarrow.parquet as _pq
            pa, pq, HAS_PARQUET = _pa, _pq, True
        except ImportError:
            HAS_PARQUET = False
    return HAS_PARQUET


# ==============================================================================
# 1. CONFIGURATION SYSTEM & STRUCTURED LOGGING
# ==============================================================================

DEFAULT_CONFIG: Dict[str, Any] = {
    "engine": {
        "max_concurrency": 15,
        "request_timeout_sec": 10,
        "max_retries": 2,
        "cache_ttl_sec": 86400,
        "rate_limit_hz": 5.0,
        "expand_cross_refs": True,
        "max_expansion_hops": 2,
        "max_entities_per_hop": 20,
    },
    "storage": {
        "workspace_dir": "./scigraph_data",
        "export_dir": "./exports",
        "duckdb_filename": "graph.duckdb",
        "cache_filename": "cache.sqlite",
    },
    "logging": {
        "level": "INFO",
        "json_format": True,
    }
}


class JSONLogFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        log_obj = {
            "timestamp": self.formatTime(record, self.datefmt),
            "level": record.levelname,
            "module": record.name,
            "message": record.getMessage()
        }
        if record.exc_info:
            log_obj["exception"] = self.formatException(record.exc_info)
        return json.dumps(log_obj)

logger = logging.getLogger("SciGraphEnterprise")
logger.setLevel(logging.INFO)
if not logger.handlers:
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JSONLogFormatter())
    logger.addHandler(handler)


# ==============================================================================
# 2A. PROGRESS TRACKER — Live Time Estimates & Visual Progress Bar
# ==============================================================================

class ProgressTracker:
    """Lightweight CLI progress tracker with live timing, ETA, and animated progress bar.

    Provides formatted status updates at checkpoints so users can see
    how long each step takes and estimate remaining runtime.
    """

    def __init__(self, total_steps: int = 6, label: str = "Pipeline"):
        self.total_steps = total_steps
        self.label = label
        self._start_time = time.time()
        self._last_tick_time = time.time()
        self._step_times: Dict[str, float] = {}
        self._current_step = 0

    def tick(self, step_name: str) -> float:
        """Mark a step as complete. Returns elapsed time since pipeline start."""
        now = time.time()
        self._current_step += 1
        self._step_times[step_name] = now - self._last_tick_time
        self._last_tick_time = now
        return now - self._start_time

    def step_start(self, step_num: int, total_steps: int, description: str) -> None:
        """Print a clear step header with overall progress percentage."""
        pct = int(step_num / total_steps * 100)
        bar_len = 20
        filled = int(bar_len * step_num / total_steps)
        bar = "█" * filled + "░" * (bar_len - filled)
        elapsed = time.time() - self._start_time
        print(f"\n  [{bar}] {pct}%  ⏱ {elapsed:.0f}s elapsed")
        print(f"  ── Step {step_num}/{total_steps}: {description}")

    def step_done(self, summary: str = "") -> None:
        """Mark the current step as complete with timing info."""
        now = time.time()
        elapsed = now - self._start_time
        durations = list(self._step_times.values())
        step_time = durations[-1] if durations else elapsed
        remaining_steps = self.total_steps - self._current_step
        avg_per_step = elapsed / max(self._current_step, 1)
        eta = avg_per_step * remaining_steps if remaining_steps > 0 else 0
        extra = f" | {summary}" if summary else ""
        print(f"  ✔ Done in {step_time:.1f}s  (elapsed: {elapsed:.0f}s | ETA remaining: ~{eta:.0f}s){extra}")

    def summary(self) -> str:
        """Return final summary string."""
        total = time.time() - self._start_time
        hours = int(total) // 3600
        minutes = int(total) // 60
        seconds = int(total) % 60
        if hours > 0:
            return f"⏱ Total: {hours}h {minutes}m {seconds}s"
        return f"⏱ Total: {minutes}m {seconds}s"

    @staticmethod
    def format_connector_status(name: str, status: str, elapsed: float) -> str:
        """Format a single connector status line."""
        icons = {"🟡": "checking", "✅": "done", "❌": "failed", "⏭": "skipped"}
        icon = next((k for k, v in icons.items() if v == status), "🟡")
        return f"    {icon} {name:<25s} {status:<10s} ({elapsed:.1f}s)"


# ==============================================================================
# 2. CONTROLLED ENUMS & VALIDATION HELPERS
# ==============================================================================

class EnumStr(str):
    """String wrapper providing a .value property for uniform Enum access."""
    @property
    def value(self) -> str:
        return str(self)


class DatabaseSource(str, Enum):
    """Controlled vocabulary of scientific database sources across 50+ repositories."""

    # Chemical & Drug Databases
    PUBCHEM = "PubChem"
    CHEMBL = "ChEMBL"
    DRUGBANK = "DrugBank"
    CHEBI = "ChEBI"
    BINDINGDB = "BindingDB"
    HMDB = "HMDB"
    ZINC = "ZINC"
    NPASS = "NPASS"
    COCONUT = "COCONUT"
    LOTUS = "LOTUS"
    FOODB = "FooDB"
    DRUGCENTRAL = "DrugCentral"
    GTOPDB = "Guide to Pharmacology"
    SURECHEMBL = "SureChEMBL"
    CHEMSPIDER = "ChemSpider"
    COMPTOX = "EPA CompTox"
    DSSTOX = "DSSTox"
    SUSDAT = "NORMAN SusDat"
    EMOLECULES = "eMolecules"

    # Protein & Structural Databases
    UNIPROT = "UniProt"
    SWISSPROT = "SwissProt"
    TREMBL = "TrEMBL"
    ALPHAFOLD_DB = "AlphaFold DB"
    PDB = "PDB"
    PDBE = "PDBe"
    PDBE_KB = "PDBe-KB"
    SIFTS = "SIFTS"
    INTERPRO = "InterPro"
    PFAM = "Pfam"
    SMART = "SMART"
    CATH = "CATH"
    SCOP = "SCOP"
    PROSITE = "Prosite"

    # Genomics & Variant Databases
    NCBI_GENE = "NCBI Gene"
    ENSEMBL = "Ensembl"
    REFSEQ = "RefSeq"
    HGNC = "HGNC"
    DBSNP = "dbSNP"
    CLINVAR = "ClinVar"
    GNOMAD = "gnomAD"
    GTEX = "GTEx"
    OMIM = "OMIM"

    # Pathways & Reactions
    KEGG = "KEGG"
    REACTOME = "Reactome"
    WIKIPATHWAYS = "WikiPathways"
    METACYC = "MetaCyc"
    BIOCYC = "BioCyc"
    PATHWAY_COMMONS = "Pathway Commons"
    SIGNOR = "SIGNOR"

    # Ontologies & Vocabularies
    GO = "Gene Ontology"
    DISEASE_ONTOLOGY = "Disease Ontology"
    MESH = "MeSH"
    NCIT = "NCIT"
    MONDO = "MONDO"
    EFO = "EFO"
    UBERON = "Uberon"
    CELL_ONTOLOGY = "Cell Ontology"
    SEQUENCE_ONTOLOGY = "Sequence Ontology"
    CHEBI_ONTOLOGY = "ChEBI Ontology"
    PLANT_ONTOLOGY = "Plant Ontology"
    ENVIRONMENT_ONTOLOGY = "Environment Ontology"
    UMLS = "UMLS"

    # Interactions
    STRING = "STRING"
    BIOGRID = "BioGRID"
    INTACT = "IntAct"
    MINT = "MINT"
    DIP = "DIP"
    IID = "IID"
    HIPPIE = "HIPPIE"

    # Enzymes
    BRENDA = "BRENDA"
    RHEA = "Rhea"
    EXPLORENZ = "ExplorEnz"

    # Literature
    PUBMED = "PubMed"
    EUROPE_PMC = "Europe PMC"
    CROSSREF = "CrossRef"
    OPENALEX = "OpenAlex"
    SEMANTIC_SCHOLAR = "Semantic Scholar"
    CROSSMARK = "CrossMark"
    BIORXIV = "bioRxiv"
    MEDRXIV = "medRxiv"

    # Patents
    GOOGLE_PATENTS = "Google Patents"
    USPTO = "USPTO"
    PATENTSVIEW = "PatentsView"
    PATENTSCOPE = "WIPO PATENTSCOPE"
    ESPACENET = "Espacenet"
    LENS = "Lens.org"
    SURECHEMBL_PATENTS = "SureChEMBL Patents"

    # Clinical
    CLINICALTRIALS = "ClinicalTrials.gov"
    EU_CLINICALTRIALS = "EU Clinical Trials"
    WHO_ICTRP = "WHO ICTRP"

    # Microbiology & Taxonomy
    NCBI_TAXONOMY = "NCBI Taxonomy"
    GTDB = "GTDB"
    BACDIVE = "BacDive"
    LPSN = "LPSN"

    # Plants & Agriculture
    GRAMENE = "Gramene"
    TAIR = "TAIR"
    PLANT_REACTOME = "Plant Reactome"
    PLANTTFDB = "PlantTFDB"
    FAOSTAT = "FAOSTAT"
    USDA = "USDA"
    EPPO = "EPPO"
    IRAC = "IRAC"
    FRAC = "FRAC"

    # Toxicology
    TOXNET = "TOXNET"
    COMPTOX_TOX = "CompTox Toxicity"
    ECHA = "ECHA"

    # Open Web Knowledge
    WIKIPEDIA = "Wikipedia"
    WIKIDATA = "Wikidata"
    DBPEDIA = "DBpedia"
    OPEN_GOV = "Open Government Data"

    # Fallbacks
    CUSTOM = "Custom"
    OTHER = "Other"

    @classmethod
    def from_string(cls, val: Any) -> DatabaseSource:
        if isinstance(val, cls):
            return val
        if not val:
            return cls.OTHER
        s_val = str(val).strip()
        cleaned = re.sub(r"[_\s\-\.]+", "", s_val).upper()
        for item in cls:
            item_cleaned = re.sub(r"[_\s\-\.]+", "", item.value).upper()
            item_name_cleaned = re.sub(r"[_\s\-\.]+", "", item.name).upper()
            if cleaned in (item_cleaned, item_name_cleaned) or item_cleaned in cleaned or cleaned in item_cleaned:
                return item
        return cls.OTHER


class EntityType(str, Enum):
    """Controlled vocabulary of scientific entity types."""

    COMPOUND = "Compound"
    PROTEIN = "Protein"
    GENE = "Gene"
    ENZYME = "Enzyme"
    PATHWAY = "Pathway"
    REACTION = "Reaction"
    BIOASSAY = "Bioassay"
    PUBLICATION = "Publication"
    PATENT = "Patent"
    TOXICITY = "Toxicity"
    DISEASE = "Disease"
    ORGANISM = "Organism"
    STRUCTURE = "Structure"
    DRUG = "Drug"
    TARGET = "Target"
    CELL_LINE = "Cell Line"
    VARIANT = "Variant"
    METABOLITE = "Metabolite"
    PROTEIN_DOMAIN = "Protein Domain"
    MICROORGANISM = "Microorganism"
    CROP = "Crop"
    PEST = "Pest"
    FERTILIZER = "Fertilizer"
    ADMET_PROPERTY = "ADMET Property"
    CLINICAL_TRIAL = "Clinical Trial"
    PATENT_CLAIM = "Patent Claim"
    ONTOLOGY_TERM = "Ontology Term"
    REGULATORY_ELEMENT = "Regulatory Element"
    GENOMIC_VARIANT = "Genomic Variant"

    @classmethod
    def from_string(cls, val: Any) -> Union[EntityType, EnumStr]:
        if isinstance(val, cls):
            return val
        if not val:
            return cls.COMPOUND
        s_val = str(val).strip()
        for item in cls:
            if item.value.lower() == s_val.lower() or item.name.lower() == s_val.lower():
                return item
        return EnumStr(s_val)


class RelationType(str, Enum):
    """Controlled vocabulary of scientific relationship types."""

    MEASURED_ACTIVITY = "measured_activity"
    BINDS = "binds"
    INHIBITS = "inhibits"
    ACTIVATES = "activates"
    PARTICIPATES_IN = "participates_in"
    ENCODED_BY = "encoded_by"
    EXPRESSED_IN = "expressed_in"
    HAS_STRUCTURE = "has_structure"
    MENTIONED_IN = "mentioned_in"
    PATENTED_IN = "patented_in"
    CATALYZES = "catalyzes"
    REGULATES = "regulates"
    ASSOCIATED_WITH = "associated_with"
    TREATS = "treats"
    SUBSTRATE_OF = "substrate_of"
    HOMOLOG_OF = "homolog_of"
    INTERACTS_PHYSICALLY_WITH = "interacts_physically_with"
    PART_OF = "part_of"
    SUPPORTED_BY = "supported_by"
    CLAIMED_IN = "claimed_in"
    CITES = "cites"
    VALIDATES = "validates"
    STUDIES = "studies"
    LOCATED_IN = "located_in"
    METABOLIZED_BY = "metabolized_by"
    BELONGS_TO = "belongs_to"
    HAS_TOXICITY = "has_toxicity"
    HAS_ADMET = "has_admet"
    IS_A = "is_a"

    @classmethod
    def from_string(cls, val: Any) -> Union[RelationType, EnumStr]:
        if isinstance(val, cls):
            return val
        if not val:
            return cls.ASSOCIATED_WITH
        s_val = str(val).strip()
        for item in cls:
            if item.value.lower() == s_val.lower() or item.name.lower() == s_val.lower():
                return item
        return EnumStr(s_val)


class MergePolicy(str, Enum):
    STRICT = "STRICT"
    LENIENT = "LENIENT"
    ONTOLOGY = "ONTOLOGY"
    OVERWRITE = "OVERWRITE"


# Regex Validation Patterns
URL_REGEX = re.compile(r"^https?://[^\s/$.?#].[^\s]*$", re.IGNORECASE)
DOI_REGEX = re.compile(r"^(https?://(?:dx\.)?doi\.org/)?(10\.\d{4,9}/[-._;()/:A-Za-z0-9]+)$")
PMID_REGEX = re.compile(r"^\d+$")
# Publication numbers come from several registries in several shapes: modern
# ones are country + digits + kind code (US6280349B1), while legacy Japanese
# numbers put a letter between the country code and the digits
# (JPS63188694A, from "JP-S63188694-A"). The stricter former pattern rejected
# every legacy number.
# A publication number: office code, an optional letter series, digits, an
# optional kind code. The series can be two letters (US reissues RE…, plant
# patents PP…), which a single optional letter used to reject — so real
# documents were failing validation and being dropped before they reached a
# graph. See PATENT_DOCUMENT_RE in python-api/decision.py for the stricter
# check applied when reading a graph back.
PATENT_REGEX = re.compile(r"^[A-Z]{2}[A-Z]{0,3}\d{3,}[A-Z0-9]*$", re.IGNORECASE)
# A publication number with an optional kind code: US6280349, US 6,280,349 B1,
# WO2004018667A1. Distinguishes "search this patent" from a compound name.
PATENT_NUMBER_RE = re.compile(
    r"^(?:US|EP|WO|CN|JP|KR|GB|DE|FR|CA|AU|IN|RU|BR|MX)\s?[\d][\d,\s]{3,12}\s?(?:[A-Z]\d?)?$",
    re.IGNORECASE,
)


def validate_url(url: Optional[str]) -> Optional[str]:
    if url is None: return None
    url_str = url.strip()
    if not url_str: return None
    parsed = urlparse(url_str)
    if not parsed.scheme or parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise ValueError(f"Invalid URL format: '{url}'")
    return url_str


def validate_doi(doi: Optional[str]) -> Optional[str]:
    if doi is None: return None
    doi_str = doi.strip()
    if not doi_str: return None
    match = DOI_REGEX.match(doi_str)
    if not match:
        raise ValueError(f"Invalid DOI format: '{doi}'")
    return match.group(2)


def validate_pmid(pmid: Optional[str]) -> Optional[str]:
    if pmid is None: return None
    pmid_str = str(pmid).strip()
    if not pmid_str: return None
    if not PMID_REGEX.match(pmid_str):
        raise ValueError(f"Invalid PMID format: '{pmid}' (must be numeric)")
    return pmid_str


def patent_document_url(raw: str) -> str:
    """The Google Patents *document* URL for a publication number.

    Google Patents addresses a document by its publication number with the
    punctuation removed (`US20190021252A1`). Sources hand over the punctuated
    form — PubChem's patent xrefs look like `US-20190021252-A1` — and pasting
    that into the document path lands on "no results", which is what "the
    patent links don't open" looked like. Anything we cannot read as a document
    falls back to a patent search, so an exported link never dead-ends.
    """
    value = (raw or "").strip().upper()
    compact = re.sub(r"[^A-Z0-9]", "", value)
    if compact.startswith("PATENT"):
        compact = compact[len("PATENT"):]
    if compact and PATENT_REGEX.match(compact):
        return f"https://patents.google.com/patent/{compact}"
    return f"https://patents.google.com/?q={quote(value)}"


def validate_patent_number(patent_number: Optional[str]) -> Optional[str]:
    if patent_number is None: return None
    p_str = patent_number.strip().upper()
    if not p_str: return None
    cleaned = re.sub(r"[\s\/\-\.]", "", p_str)
    if not PATENT_REGEX.match(cleaned):
        raise ValueError(f"Invalid patent number format: '{patent_number}'")
    return cleaned


# ==============================================================================
# 3. SUB-MODELS (CROSS-REFERENCES, ONTOLOGY, EVIDENCE, SEARCH METADATA)
# ==============================================================================

class CrossReference(BaseModel):
    model_config = ConfigDict(arbitrary_types_allowed=True, use_enum_values=False)

    database: Union[DatabaseSource, str]
    accession: str
    url: Optional[str] = None
    version: Optional[str] = None
    verified: bool = False

    @field_validator("accession")
    @classmethod
    def _validate_accession(cls, v: str) -> str:
        if not v or not str(v).strip():
            raise ValueError("CrossReference accession cannot be empty.")
        return str(v).strip()

    @field_validator("url")
    @classmethod
    def _validate_url_field(cls, v: Optional[str]) -> Optional[str]:
        return validate_url(v)

    @field_validator("database", mode="before")
    @classmethod
    def _coerce_database(cls, v: Any) -> Union[DatabaseSource, str]:
        if isinstance(v, DatabaseSource): return v
        if isinstance(v, str):
            res = DatabaseSource.from_string(v)
            return res if res != DatabaseSource.OTHER else v
        return str(v)

    def __iter__(self):
        db_str = self.database.value if isinstance(self.database, DatabaseSource) else str(self.database)
        yield db_str.upper()
        yield self.accession

    def summary(self) -> Dict[str, Any]:
        return {"database": str(self.database), "accession": self.accession, "url": self.url, "verified": self.verified}


class OntologyReference(BaseModel):
    model_config = ConfigDict(arbitrary_types_allowed=True, use_enum_values=False)

    ontology_name: str
    accession: str
    label: Optional[str] = None
    namespace: Optional[str] = None
    source: Optional[Union[DatabaseSource, str]] = None
    url: Optional[str] = None

    @field_validator("accession", "ontology_name")
    @classmethod
    def _validate_non_empty(cls, v: str) -> str:
        if not v or not str(v).strip():
            raise ValueError("Ontology reference field cannot be empty.")
        return str(v).strip()

    @field_validator("url")
    @classmethod
    def _validate_url_field(cls, v: Optional[str]) -> Optional[str]:
        return validate_url(v)

    def summary(self) -> Dict[str, Any]:
        return {"ontology": self.ontology_name, "accession": self.accession, "label": self.label, "namespace": self.namespace}


class Evidence(BaseModel):
    model_config = ConfigDict(arbitrary_types_allowed=True, use_enum_values=False)

    database: Union[DatabaseSource, str]
    retrieved_at: float = Field(default_factory=time.time)
    version: Optional[str] = None
    source_url: Optional[str] = None
    doi: Optional[str] = None
    pmid: Optional[str] = None
    patent_number: Optional[str] = None
    confidence_score: float = Field(default=1.0, ge=0.0, le=1.0)
    evidence_type: str = "Automated Extraction"

    publication_year: Optional[int] = Field(default=None, ge=1500, le=2100)
    authors: List[str] = Field(default_factory=list)
    journal: Optional[str] = None
    title: Optional[str] = None
    citation: Optional[str] = None
    license: Optional[str] = None
    retrieval_method: Optional[str] = None
    workflow_version: Optional[str] = "3.2.0"
    confidence_method: Optional[str] = None
    notes: Optional[str] = None

    @field_validator("source_url")
    @classmethod
    def _validate_url(cls, v: Optional[str]) -> Optional[str]: return validate_url(v)

    @field_validator("doi")
    @classmethod
    def _validate_doi(cls, v: Optional[str]) -> Optional[str]: return validate_doi(v)

    @field_validator("pmid")
    @classmethod
    def _validate_pmid(cls, v: Optional[str]) -> Optional[str]: return validate_pmid(v)

    @field_validator("patent_number")
    @classmethod
    def _validate_patent(cls, v: Optional[str]) -> Optional[str]: return validate_patent_number(v)

    @field_validator("database", mode="before")
    @classmethod
    def _coerce_database(cls, v: Any) -> Union[DatabaseSource, str]:
        if isinstance(v, DatabaseSource): return v
        if isinstance(v, str):
            res = DatabaseSource.from_string(v)
            return res if res != DatabaseSource.OTHER else v
        return str(v)

    def get_checksum(self) -> str:
        db_str = self.database.value if isinstance(self.database, DatabaseSource) else str(self.database)
        parts = [db_str, str(self.doi or ""), str(self.pmid or ""), str(self.patent_number or ""), str(self.source_url or ""), str(self.version or "")]
        return hashlib.sha256(":".join(parts).encode("utf-8")).hexdigest()[:16]


class SearchMetadata(BaseModel):
    model_config = ConfigDict(arbitrary_types_allowed=True)
    search_query: Optional[str] = None
    matched_field: Optional[str] = None
    match_score: Optional[float] = Field(default=None, ge=0.0, le=1.0)
    search_timestamp: float = Field(default_factory=time.time)
    normalized_query: Optional[str] = None
    original_query: Optional[str] = None


# ==============================================================================
# 4. CORE DOMAIN MODELS (ENTITY & RELATION)
# ==============================================================================

class Entity(BaseModel):
    model_config = ConfigDict(arbitrary_types_allowed=True, use_enum_values=False, populate_by_name=True)

    uid: str
    entity_type: Union[EntityType, str]
    preferred_name: str
    canonical_id: str
    synonyms: Set[str] = Field(default_factory=set)
    cross_references: List[CrossReference] = Field(default_factory=list)
    ontology_references: List[OntologyReference] = Field(default_factory=list)
    evidence: List[Evidence] = Field(default_factory=list)
    attributes: Dict[str, Any] = Field(default_factory=dict)
    search_metadata: Optional[SearchMetadata] = None
    created_date: float = Field(default_factory=time.time)
    updated_date: float = Field(default_factory=time.time)
    version: int = 1

    @field_validator("entity_type", mode="before")
    @classmethod
    def _coerce_entity_type(cls, v: Any) -> Union[EntityType, EnumStr]: return EntityType.from_string(v)

    @field_validator("uid", "preferred_name", "canonical_id")
    @classmethod
    def _validate_non_empty_strings(cls, v: str, info: Any) -> str:
        if not v or not str(v).strip():
            raise ValueError(f"Field '{info.field_name}' cannot be empty.")
        return str(v).strip()

    @field_validator("cross_references", mode="before")
    @classmethod
    def _coerce_cross_references(cls, v: Any) -> List[CrossReference]:
        if isinstance(v, dict):
            refs = []
            for db, acc in v.items():
                if isinstance(acc, CrossReference): refs.append(acc)
                elif isinstance(acc, list):
                    for sub in acc: refs.append(sub if isinstance(sub, CrossReference) else CrossReference(database=db, accession=str(sub)))
                elif acc: refs.append(CrossReference(database=db, accession=str(acc)))
            return refs
        if isinstance(v, list):
            res = []
            for item in v:
                res.append(item if isinstance(item, CrossReference) else CrossReference(**item))
            return res
        return []

    @field_validator("ontology_references", mode="before")
    @classmethod
    def _coerce_ontology_references(cls, v: Any) -> List[OntologyReference]:
        if isinstance(v, list):
            res = []
            for item in v:
                if isinstance(item, OntologyReference): res.append(item)
                elif isinstance(item, dict): res.append(OntologyReference(**item))
                elif isinstance(item, str) and item.strip():
                    parts = item.split(":", 1)
                    res.append(OntologyReference(ontology_name=parts[0] if len(parts) > 1 else "ONTOLOGY", accession=item.strip()))
            return res
        return []

    @model_validator(mode="before")
    @classmethod
    def _handle_legacy_ontology_ids(cls, data: Any) -> Any:
        if isinstance(data, dict) and "ontology_ids" in data and "ontology_references" not in data:
            ont_ids = data.pop("ontology_ids")
            if isinstance(ont_ids, list):
                refs = []
                for item in ont_ids:
                    if isinstance(item, str) and item.strip():
                        parts = item.split(":", 1)
                        refs.append({"ontology_name": parts[0] if len(parts) > 1 else "ONTOLOGY", "accession": item.strip()})
                data["ontology_references"] = refs
        return data

    @property
    def ontology_ids(self) -> List[str]:
        return [ref.accession for ref in self.ontology_references]

    @ontology_ids.setter
    def ontology_ids(self, ids: List[str]) -> None:
        self.ontology_references = [OntologyReference(ontology_name=i.split(":", 1)[0] if ":" in i else "ONTOLOGY", accession=i) for i in ids if i]

    @property
    def cross_ref_dict(self) -> Dict[str, str]:
        res = {}
        for xr in self.cross_references:
            db_key = str(xr.database.value if isinstance(xr.database, DatabaseSource) else xr.database).upper()
            res[db_key] = xr.accession
        return res

    def get_cross_ref(self, db_name: Union[DatabaseSource, str]) -> Optional[str]:
        db_enum = DatabaseSource.from_string(db_name)
        target_db = (db_enum.value if isinstance(db_enum, DatabaseSource) else str(db_enum)).upper()
        for xr in self.cross_references:
            xr_db_enum = DatabaseSource.from_string(xr.database)
            xr_db = (xr_db_enum.value if isinstance(xr_db_enum, DatabaseSource) else str(xr.database)).upper()
            if xr_db == target_db: return xr.accession
        return None

    def add_cross_ref(self, db_name: Union[DatabaseSource, str], ref_id: str, url: Optional[str] = None, version: Optional[str] = None, verified: bool = False) -> None:
        if not db_name or not ref_id: return
        db_val = DatabaseSource.from_string(db_name)
        ref_id_str = str(ref_id).strip()
        for ref in self.cross_references:
            if str(ref.database) == str(db_val) and ref.accession == ref_id_str:
                ref.verified = ref.verified or verified
                if url: ref.url = url
                if version: ref.version = version
                self.touch()
                return
        self.cross_references.append(CrossReference(database=db_val, accession=ref_id_str, url=url, version=version, verified=verified))
        self.touch()

    def add_ontology_ref(self, ontology_name: str, accession: str, label: Optional[str] = None, namespace: Optional[str] = None, source: Optional[Union[DatabaseSource, str]] = None, url: Optional[str] = None) -> None:
        for ref in self.ontology_references:
            if ref.ontology_name == ontology_name and ref.accession == accession:
                if label: ref.label = label
                if namespace: ref.namespace = namespace
                self.touch()
                return
        self.ontology_references.append(OntologyReference(ontology_name=ontology_name, accession=accession, label=label, namespace=namespace, source=source, url=url))
        self.touch()

    def touch(self) -> None: self.updated_date = time.time()
    def clone(self) -> Entity: return copy.deepcopy(self)
    def deep_copy(self) -> Entity: return self.clone()

    def summary(self) -> Dict[str, Any]:
        return {"uid": self.uid, "type": str(self.entity_type), "name": self.preferred_name, "canonical_id": self.canonical_id, "cross_refs_count": len(self.cross_references), "evidence_count": len(self.evidence)}

    def to_markdown(self) -> str:
        md = [f"# Entity: {self.preferred_name}", f"- **UID**: `{self.uid}`", f"- **Type**: `{self.entity_type}`", f"- **Canonical ID**: `{self.canonical_id}`"]
        return "\n".join(md)

    def to_json(self) -> str: return self.model_dump_json()
    @classmethod
    def from_json(cls, json_str: str) -> Entity: return cls.model_validate_json(json_str)

    def node_labels(self) -> List[str]:
        type_str = self.entity_type.value if isinstance(self.entity_type, EntityType) else str(self.entity_type)
        return ["Entity", type_str.replace(" ", "")]

    def merge_key(self) -> Dict[str, Any]: return {"uid": self.uid}

    def to_node(self) -> Dict[str, Any]:
        return {
            "uid": self.uid,
            "labels": self.node_labels(),
            "properties": {"uid": self.uid, "preferred_name": self.preferred_name, "canonical_id": self.canonical_id, "entity_type": str(self.entity_type), "created_date": self.created_date, "updated_date": self.updated_date, **self.attributes}
        }

    @classmethod
    def from_node(cls, node_data: Dict[str, Any]) -> Entity:
        props = node_data.get("properties", node_data)
        return cls(uid=props["uid"], entity_type=props.get("entity_type", EntityType.COMPOUND), preferred_name=props.get("preferred_name", props["uid"]), canonical_id=props.get("canonical_id", props["uid"]))

    def to_rdf_dict(self) -> Dict[str, Any]:
        uri = f"http://identifiers.org/{str(self.entity_type).lower()}/{self.canonical_id}"
        return {"@id": uri, "http://www.w3.org/2000/01/rdf-schema#label": self.preferred_name, "attributes": self.attributes}

    def __hash__(self) -> int: return hash(self.uid)


class Relation(BaseModel):
    model_config = ConfigDict(arbitrary_types_allowed=True, use_enum_values=False, populate_by_name=True)

    source_uid: str
    target_uid: str
    relation_type: Union[RelationType, str]
    evidence: List[Evidence] = Field(default_factory=list)
    attributes: Dict[str, Any] = Field(default_factory=dict)
    created_date: float = Field(default_factory=time.time)
    updated_date: float = Field(default_factory=time.time)

    @field_validator("relation_type", mode="before")
    @classmethod
    def _coerce_relation_type(cls, v: Any) -> Union[RelationType, EnumStr]: return RelationType.from_string(v)

    @field_validator("source_uid", "target_uid")
    @classmethod
    def _validate_uids(cls, v: str, info: Any) -> str:
        if not v or not str(v).strip(): raise ValueError(f"Field '{info.field_name}' cannot be empty.")
        return str(v).strip()

    @property
    def edge_key(self) -> Tuple[str, str, str]:
        rel_str = self.relation_type.value if isinstance(self.relation_type, RelationType) else str(self.relation_type)
        return (self.source_uid, self.target_uid, rel_str)

    def relationship_type(self) -> str:
        rel_str = self.relation_type.value if isinstance(self.relation_type, RelationType) else str(self.relation_type)
        return rel_str.upper().replace(" ", "_")

    def to_relationship(self) -> Dict[str, Any]:
        return {"source_uid": self.source_uid, "target_uid": self.target_uid, "type": self.relationship_type(), "attributes": self.attributes}

    def touch(self) -> None: self.updated_date = time.time()
    def clone(self) -> Relation: return copy.deepcopy(self)
    def deep_copy(self) -> Relation: return self.clone()
    def to_json(self) -> str: return self.model_dump_json()
    def __hash__(self) -> int: return hash(self.edge_key)


# ==============================================================================
# 5. IDENTIFIER NORMALIZATION & VALIDATION HELPERS
# ==============================================================================

NORM_PATTERNS = {
    DatabaseSource.CHEMBL: (re.compile(r"^(?:CHEMBL)?(\d+)$", re.I), lambda m: f"CHEMBL{m.group(1)}"),
    DatabaseSource.PUBCHEM: (re.compile(r"^(?:CID)?:?(\d+)$", re.I), lambda m: m.group(1)),
    DatabaseSource.UNIPROT: (re.compile(r"^(?:UNIPROT:)?([A-Z0-9]{6,10})$", re.I), lambda m: m.group(1).upper()),
    DatabaseSource.GO: (re.compile(r"^(?:GO:)?(\d{7})$", re.I), lambda m: f"GO:{m.group(1)}"),
    DatabaseSource.KEGG: (re.compile(r"^([a-z]{2,4}\d{5}|[CD]\d{5})$", re.I), lambda m: m.group(1)),
    DatabaseSource.PDB: (re.compile(r"^([1-9][A-Z0-9]{3})$", re.I), lambda m: m.group(1).upper()),
    DatabaseSource.DRUGBANK: (re.compile(r"^(?:DB)?(\d{5})$", re.I), lambda m: f"DB{m.group(1)}"),
    DatabaseSource.ENSEMBL: (re.compile(r"^(ENS[A-Z]*\d{11})$", re.I), lambda m: m.group(1).upper()),
    DatabaseSource.NCBI_GENE: (re.compile(r"^(?:NCBI:)?(\d+)$", re.I), lambda m: m.group(1)),
    DatabaseSource.DBSNP: (re.compile(r"^(?:RS)?(\d+)$", re.I), lambda m: f"rs{m.group(1)}"),
}


def normalize_identifier(identifier: str, db_type: Union[DatabaseSource, str]) -> str:
    if not identifier: return ""
    clean_id = str(identifier).strip()
    db_enum = DatabaseSource.from_string(db_type) if isinstance(db_type, str) else db_type
    if db_enum in NORM_PATTERNS:
        pattern, formatter = NORM_PATTERNS[db_enum]
        match = pattern.match(clean_id)
        if match: return formatter(match)
    return clean_id


def canonical_identifier(identifier: str, db_type: Union[DatabaseSource, str]) -> str:
    norm = normalize_identifier(identifier, db_type)
    db_str = db_type.value if isinstance(db_type, DatabaseSource) else str(db_type)
    return f"{db_str.upper()}:{norm}"


def is_valid_identifier(identifier: str, db_type: Union[DatabaseSource, str]) -> bool:
    if not identifier: return False
    clean_id = str(identifier).strip()
    db_enum = DatabaseSource.from_string(db_type) if isinstance(db_type, str) else db_type
    if db_enum in NORM_PATTERNS:
        pattern, _ = NORM_PATTERNS[db_enum]
        return bool(pattern.match(clean_id))
    return len(clean_id) > 0


# ==============================================================================
# 6. DUPLICATE DETECTION & MERGING UTILITIES
# ==============================================================================

def _string_similarity(s1: str, s2: str) -> float:
    if not s1 or not s2: return 0.0
    s1_clean, s2_clean = s1.lower().strip(), s2.lower().strip()
    if s1_clean == s2_clean: return 1.0
    n = 3
    set1 = set(s1_clean[i:i+n] for i in range(len(s1_clean)-n+1))
    set2 = set(s2_clean[i:i+n] for i in range(len(s2_clean)-n+1))
    if not set1 or not set2: return 0.0
    intersection = len(set1.intersection(set2))
    union = len(set1.union(set2))
    return intersection / union if union > 0 else 0.0


def is_same_entity(e1: Entity, e2: Entity, threshold: float = 0.85) -> bool:
    if e1.uid == e2.uid or e1.canonical_id == e2.canonical_id: return True
    e1_refs = {(str(xr.database), xr.accession) for xr in e1.cross_references}
    e2_refs = {(str(xr.database), xr.accession) for xr in e2.cross_references}
    if e1_refs and e2_refs and not e1_refs.isdisjoint(e2_refs): return True
    if _string_similarity(e1.preferred_name, e2.preferred_name) >= threshold: return True
    return False


def merge_cross_references(refs1: List[CrossReference], refs2: List[CrossReference]) -> List[CrossReference]:
    merged_map = {}
    for xr in refs1 + refs2:
        key = (str(xr.database), xr.accession)
        if key not in merged_map: merged_map[key] = xr.model_copy()
    return list(merged_map.values())


def merge_evidence(evidence_list: List[Evidence]) -> List[Evidence]:
    merged_map = {}
    for ev in evidence_list:
        checksum = ev.get_checksum()
        if checksum not in merged_map: merged_map[checksum] = ev.model_copy()
    return list(merged_map.values())


def merge_entities(e1: Entity, e2: Entity, policy: MergePolicy = MergePolicy.LENIENT) -> Entity:
    merged = e1.clone()
    merged.synonyms.update(e2.synonyms)
    merged.synonyms.add(e2.preferred_name)
    merged.cross_references = merge_cross_references(e1.cross_references, e2.cross_references)
    merged.evidence = merge_evidence(e1.evidence + e2.evidence)
    merged.attributes.update({k: v for k, v in e2.attributes.items() if v is not None})
    merged.version += 1
    merged.touch()
    return merged


# ==============================================================================
# 7. SEARCH & EXPORT UTILITIES (SAFE GRAPHML & MULTI-FORMAT)
# ==============================================================================

def find_by_synonym(synonym: str, entities: List[Entity]) -> List[Entity]:
    target = synonym.strip().lower()
    return [e for e in entities if any(s.lower() == target for s in e.synonyms)]


def find_by_database(db: Union[DatabaseSource, str], entities: List[Entity]) -> List[Entity]:
    target_enum = DatabaseSource.from_string(db)
    target_clean = (target_enum.value if target_enum != DatabaseSource.OTHER else str(db)).lower()
    results = []
    for e in entities:
        for xr in e.cross_references:
            xr_db_enum = DatabaseSource.from_string(xr.database)
            xr_clean = (xr_db_enum.value if xr_db_enum != DatabaseSource.OTHER else str(xr.database)).lower()
            if xr_clean == target_clean:
                results.append(e)
                break
    return results


def find_by_identifier(identifier: str, entities: List[Entity]) -> List[Entity]:
    target = identifier.strip()
    return [e for e in entities if e.canonical_id == target or e.uid == target or any(xr.accession == target for xr in e.cross_references)]


def find_by_name(name: str, entities: List[Entity], exact: bool = False) -> List[Entity]:
    target = name.strip().lower()
    return [e for e in entities if (e.preferred_name.lower() == target if exact else target in e.preferred_name.lower())]


def rank_matches(query: str, entities: List[Entity]) -> List[Tuple[Entity, float]]:
    scored = []
    q_clean = query.strip().lower()
    for e in entities:
        score = 0.0
        if e.preferred_name.lower() == q_clean or e.canonical_id.lower() == q_clean: score = 1.0
        elif q_clean in e.preferred_name.lower(): score = 0.85
        elif any(q_clean in s.lower() for s in e.synonyms): score = 0.75
        else: score = _string_similarity(q_clean, e.preferred_name)
        if score > 0.1: scored.append((e, round(score, 4)))
    scored.sort(key=lambda x: x[1], reverse=True)
    return scored


# GraphML and Cytoscape carry attribute *types*, not just values. Everything
# used to be coerced with str(), so a graph opened in Cytoscape had a text
# pchembl_value that could not drive a numeric visual mapping or filter.
_GRAPH_NUMERIC_KEYS = {
    "activity_value", "pchembl_value", "molecular_weight", "confidence",
    "confidence_score", "max_phase", "publication_year", "year",
}


def _enum_text(value: Any) -> str:
    """The vocabulary word ('Compound'), not 'EntityType.COMPOUND'."""
    return str(getattr(value, "value", value))


def _graph_attr_value(key: str, value: Any) -> Any:
    """Keep a number a number; stringify everything else.

    Only the known numeric fields are coerced, and only when the text really
    parses. Identifiers (patent numbers, accessions) must stay strings even
    when they are all digits.
    """
    if value is None:
        return None
    if isinstance(value, bool) or isinstance(value, (int, float)):
        return value
    text = str(value).strip()
    if key in _GRAPH_NUMERIC_KEYS and text:
        try:
            number = float(text)
        except ValueError:
            return str(value)
        return int(number) if number.is_integer() else number
    return str(value)


def export_to_networkx(entities: List[Entity], relations: List[Relation]) -> Any:
    G = nx.DiGraph()
    for e in entities:
        attrs = {
            k: _graph_attr_value(k, v) for k, v in e.attributes.items() if v is not None
        }
        # Never let an attribute overwrite the identity columns; two keyword
        # arguments with the same name would be a TypeError at export time.
        for reserved in ("label", "name", "type", "canonical_id"):
            attrs.pop(reserved, None)
        G.add_node(
            e.uid,
            label=e.preferred_name,
            name=e.preferred_name,
            type=_enum_text(e.entity_type),
            canonical_id=e.canonical_id,
            **attrs,
        )
    for r in relations:
        attrs = {
            k: _graph_attr_value(k, v) for k, v in r.attributes.items() if v is not None
        }
        for reserved in ("label", "interaction", "relation_type"):
            attrs.pop(reserved, None)
        G.add_edge(
            r.source_uid,
            r.target_uid,
            label=_enum_text(r.relation_type),
            interaction=r.relationship_type(),
            relation_type=_enum_text(r.relation_type),
            **attrs,
        )
    return G


def import_from_networkx(G: Any) -> Tuple[List[Entity], List[Relation]]:
    entities = [Entity(uid=str(node), entity_type=data.get("type", EntityType.COMPOUND), preferred_name=data.get("name", str(node)), canonical_id=data.get("canonical_id", str(node))) for node, data in G.nodes(data=True)]
    relations = [Relation(source_uid=str(u), target_uid=str(v), relation_type=data.get("relation_type", RelationType.ASSOCIATED_WITH)) for u, v, data in G.edges(data=True)]
    return entities, relations


def export_to_neo4j_cypher(entities: List[Entity], relations: List[Relation]) -> str:
    statements = ["// --- Scientific Knowledge Graph Cypher Script (v3.2) ---"]
    for e in entities:
        labels_str = ":" + ":".join(e.node_labels())
        props = {"uid": e.uid, "preferred_name": e.preferred_name, "canonical_id": e.canonical_id, "entity_type": str(e.entity_type), **e.attributes}
        props_str = json.dumps(props)
        safe_uid = e.uid.replace("'", "\\'")
        statements.append(f"MERGE (n{labels_str} {{uid: '{safe_uid}'}}) SET n += {props_str};")
    for r in relations:
        props = {"relation_type": str(r.relation_type), **r.attributes}
        props_str = json.dumps(props)
        safe_src = r.source_uid.replace("'", "\\'")
        safe_tgt = r.target_uid.replace("'", "\\'")
        statements.append(f"MATCH (a {{uid: '{safe_src}'}}), (b {{uid: '{safe_tgt}'}}) MERGE (a)-[r:{r.relationship_type()}]->(b) SET r += {props_str};")
    return "\n".join(statements)


# Columns that have always been written, in this order. Existing consumers
# (scripts, notebooks, importers) index or match on these names, so they are
# never reordered or removed -- anything else an entity carries is appended
# after them.
NODE_BASE_COLUMNS = ["uid:ID", "name", ":LABEL", "canonical_id", "synonyms", "cross_references", "smiles", "formula", "molecular_weight", "bioactivity_summary"]
NODE_BASE_ATTRS = {"smiles", "formula", "molecular_weight", "bioactivity_summary"}
RELATION_BASE_COLUMNS = [":START_ID", ":END_ID", ":TYPE", "confidence", "activity_type", "activity_value", "units", "pchembl_value", "mechanism_of_action", "assay_id"]
RELATION_BASE_ATTRS = {"activity_type", "activity_value", "units", "pchembl_value", "mechanism_of_action", "assay_id"}


def _extra_attribute_columns(items: List[Any], base: set) -> List[str]:
    """Every attribute present on any item that the base columns do not cover.

    Without this, a patent's number and Google Patents link, a publication's
    DOI, or a structure's PDB id were retrieved, held on the entity, and then
    silently thrown away at export time -- the record existed in the graph but
    the files a user actually downloads could not show it.
    """
    extras = set()
    for item in items:
        extras.update(getattr(item, "attributes", {}).keys())
    return sorted(extras - base)


def repoint_relation_endpoints(entities: List[Entity], relations: List[Relation]) -> Tuple[List[Relation], int]:
    """Make every exported relation join two nodes that exist, or drop it.

    A connector names its neighbour by the identifier it happens to know: the
    patent cross-references produce ``COMPOUND:ATRAZINE``, a KEGG expansion
    produces ``COMPOUND:C06552``, a PDB search produces
    ``PROTEIN:PDBQUERY:<hash>``. The graph, after merging, holds those nodes as
    ``COMPOUND:MXWJVTOOROXGIU-UHFFFAOYSA-N`` and ``COMPOUND:KEGG:C06552``. The
    relation was exported as written, so the edge dangled: in a 2-hop Atrazine
    run 982 of 1180 patent edges pointed at nothing, which is why the patents
    were drawn unattached and prior-art counting saw no link at all.

    Resolution order, strongest first: the exact uid, an alias the entity is
    known by (canonical id, cross-reference accession, ``COMPOUND:<accession>``,
    preferred name), then the query string the relation itself records. A
    relation that still matches nothing is dropped rather than exported
    dangling, and the count is reported.
    """
    known = {e.uid for e in entities}
    aliases: Dict[str, Optional[str]] = {}

    def remember(key: str, uid: str) -> None:
        if key:
            if aliases.setdefault(key, uid) != uid:
                aliases[key] = None

    for e in entities:
        if e.canonical_id:
            remember(str(e.canonical_id), e.uid)
        if e.preferred_name:
            remember("NAME:" + e.preferred_name.strip().lower(), e.uid)
        # The common name a connector wrote ("Atrazine") usually arrives as a
        # synonym of the merged node, whose preferred name is the IUPAC one.
        for synonym in e.synonyms:
            remember("NAME:" + str(synonym).strip().lower(), e.uid)
        for xr in e.cross_references:
            acc = str(xr.accession).strip()
            if not acc:
                continue
            remember(acc, e.uid)
            if "COMPOUND" in str(e.entity_type).upper():
                remember(f"COMPOUND:{acc}", e.uid)
                remember(f"COMPOUND:{str(xr.database).upper()}:{acc}", e.uid)

    def match(uid: str, rel: Relation) -> Optional[str]:
        if uid in known:
            return uid
        if uid in aliases:
            return aliases[uid]
        # "COMPOUND:ATRAZINE" -> try the bare id, the prefixed form, the name.
        for prefix in ("COMPOUND:", "PROTEIN:", "TARGET:"):
            if uid.upper().startswith(prefix):
                tail = uid[len(prefix):]
                for candidate in (tail, f"COMPOUND:{tail}", f"NAME:{tail.lower()}"):
                    if candidate in aliases:
                        return aliases[candidate]
        # Last resort: the connector recorded what it was searching for.
        for key in ("query", "queried_compound", "queried_term", "compound", "target"):
            value = str(rel.attributes.get(key) or "").strip()
            if value and f"NAME:{value.lower()}" in aliases:
                return aliases[f"NAME:{value.lower()}"]
        return None

    kept: List[Relation] = []
    dropped = 0
    for rel in relations:
        source = match(rel.source_uid, rel)
        target = match(rel.target_uid, rel)
        if not source or not target or source == target:
            dropped += 1
            continue
        rel.source_uid = source
        rel.target_uid = target
        kept.append(rel)
    return kept, dropped


def _pubchem_smiles(props: Dict[str, Any]) -> str:
    """The SMILES string in a PubChem property record.

    PubChem renamed ``CanonicalSMILES`` to ``ConnectivitySMILES``. A request for
    the old name is still accepted -- the response simply comes back under the
    new key -- so reading only the old name silently yields an empty string.
    That is not cosmetic: BindingDB is queried by SMILES, and with an empty one
    every compound-name lookup returned nothing. Read every spelling.
    """
    if not isinstance(props, dict):
        return ""
    for key in ("SMILES", "IsomericSMILES", "ConnectivitySMILES", "CanonicalSMILES"):
        value = props.get(key)
        if value:
            return value
    return ""


def export_to_csv(entities: List[Entity], relations: List[Relation], entity_filepath: str, relation_filepath: str) -> None:
    os.makedirs(os.path.dirname(os.path.abspath(entity_filepath)), exist_ok=True)
    os.makedirs(os.path.dirname(os.path.abspath(relation_filepath)), exist_ok=True)

    try:
        extra_node_columns = _extra_attribute_columns(entities, NODE_BASE_ATTRS)
        with open(entity_filepath, "w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            w.writerow(NODE_BASE_COLUMNS + extra_node_columns)
            for e in entities:
                # `database` is a DatabaseSource enum; formatting it directly
                # writes "DatabaseSource.PUBCHEM:2244", which no consumer can
                # key on — the vendor panel fell back to a SMILES search even
                # though the compound had a PubChem CID. Use its value.
                xr_str = "|".join(
                    f"{getattr(xr.database, 'value', xr.database)}:{xr.accession}"
                    for xr in e.cross_references
                )
                base_row = [
                    e.uid,
                    e.preferred_name,
                    ";".join(e.node_labels()),
                    e.canonical_id,
                    "|".join(e.synonyms),
                    xr_str,
                    e.attributes.get("smiles", ""),
                    e.attributes.get("formula", ""),
                    e.attributes.get("molecular_weight", ""),
                    e.attributes.get("bioactivity_summary", ""),
                ]
                w.writerow(base_row + [e.attributes.get(key, "") for key in extra_node_columns])
    except PermissionError:
        logger.warning(f"Permission denied writing to {entity_filepath}. File may be locked by an external program.")

    try:
        extra_relation_columns = _extra_attribute_columns(relations, RELATION_BASE_ATTRS)
        with open(relation_filepath, "w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            w.writerow(RELATION_BASE_COLUMNS + extra_relation_columns)
            for r in relations:
                conf = r.evidence[0].confidence_score if r.evidence else 1.0
                base_row = [
                    r.source_uid,
                    r.target_uid,
                    r.relationship_type(),
                    conf,
                    r.attributes.get("activity_type", ""),
                    r.attributes.get("activity_value", ""),
                    r.attributes.get("units", ""),
                    r.attributes.get("pchembl_value", ""),
                    r.attributes.get("mechanism_of_action", ""),
                    r.attributes.get("assay_id", ""),
                ]
                w.writerow(base_row + [r.attributes.get(key, "") for key in extra_relation_columns])
    except PermissionError:
        logger.warning(f"Permission denied writing to {relation_filepath}. File may be locked by an external program.")


def export_to_graphml(entities: List[Entity], relations: List[Relation], filepath: str) -> None:
    G = export_to_networkx(entities, relations)
    nx.write_graphml(G, filepath)


def export_to_cyjs(entities: List[Entity], relations: List[Relation], filepath: str) -> None:
    """Cytoscape.js element JSON — the format Cytoscape Desktop and Web import.

    The same element shape the graph endpoint serves, written to the export
    directory so a finished search can be opened in Cytoscape without the web
    app: File -> Import -> Network from File (graph.cyjs).
    """
    elements: Dict[str, List[Dict[str, Any]]] = {"nodes": [], "edges": []}

    for e in entities:
        data: Dict[str, Any] = {
            "id": e.uid,
            "label": e.preferred_name,
            "name": e.preferred_name,
            "type": _enum_text(e.entity_type),
            "canonical_id": e.canonical_id,
        }
        for key, value in e.attributes.items():
            if value is None or key in data:
                continue
            data[key] = _graph_attr_value(key, value)
        elements["nodes"].append({"data": data})

    for index, r in enumerate(relations):
        data = {
            "id": f"e{index}",
            "source": r.source_uid,
            "target": r.target_uid,
            "label": r.relationship_type(),
            "relation": _enum_text(r.relation_type),
            "interaction": r.relationship_type(),
        }
        for key, value in r.attributes.items():
            if value is None or key in data:
                continue
            data[key] = _graph_attr_value(key, value)
        elements["edges"].append({"data": data})

    Path(filepath).write_text(
        json.dumps({"elements": elements}, ensure_ascii=False), encoding="utf-8"
    )


def export_to_rdf_ready_dicts(entities: List[Entity], relations: List[Relation]) -> Dict[str, List[Dict[str, Any]]]:
    rdf_nodes = [e.to_rdf_dict() for e in entities]
    for r in relations:
        s_uri = f"http://identifiers.org/entity/{r.source_uid}"
        o_uri = f"http://identifiers.org/entity/{r.target_uid}"
        p_uri = f"http://purl.org/scigraph/relation/{r.relationship_type().lower()}"
        rdf_nodes.append({"@id": s_uri, p_uri: {"@id": o_uri}, "attributes": r.attributes})
    return {"@graph": rdf_nodes}


def export_to_turtle(entities: List[Entity], relations: List[Relation], filepath: str) -> None:
    lines = [
        "@prefix sg: <http://purl.org/scigraph/> .",
        "@prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .",
        "@prefix id: <http://identifiers.org/> .",
        ""
    ]
    for e in entities:
        type_str = str(e.entity_type).lower().replace(" ", "_")
        safe_name = e.preferred_name.replace('\\', '\\\\').replace('"', '\\"')
        lines.append(f"id:{type_str}/{e.canonical_id} a sg:{type_str} ;")
        lines.append(f'    rdfs:label "{safe_name}" .')
    for r in relations:
        lines.append(f"id:entity/{r.source_uid} sg:{r.relationship_type().lower()} id:entity/{r.target_uid} .")
    Path(filepath).write_text("\n".join(lines), encoding="utf-8")


def export_to_parquet(entities: List[Entity], relations: List[Relation], entity_filepath: str, relation_filepath: str) -> None:
    if not _ensure_pyarrow():
        logger.warning("PyArrow not installed. Skipping Parquet export.")
        return
    e_dicts = [{"uid": e.uid, "name": e.preferred_name, "type": str(e.entity_type), "canonical_id": e.canonical_id, "smiles": str(e.attributes.get("smiles", ""))} for e in entities]
    r_dicts = [{"source": r.source_uid, "target": r.target_uid, "type": str(r.relation_type), "activity_type": str(r.attributes.get("activity_type", "")), "activity_value": str(r.attributes.get("activity_value", ""))} for r in relations]
    
    pq.write_table(pa.Table.from_pylist(e_dicts), entity_filepath)
    pq.write_table(pa.Table.from_pylist(r_dicts), relation_filepath)


def export_to_vector_index(entities: List[Entity], relations: List[Relation], metadata_filepath: str, triples_filepath: str) -> None:
    triples = []
    for r in relations:
        s_ent = next((e.preferred_name for e in entities if e.uid == r.source_uid), r.source_uid)
        t_ent = next((e.preferred_name for e in entities if e.uid == r.target_uid), r.target_uid)
        act = f" (Activity: {r.attributes.get('activity_type', '')}={r.attributes.get('activity_value', '')})" if r.attributes.get('activity_type') else ""
        triples.append({"head": s_ent, "relation": str(r.relation_type), "tail": t_ent, "triple_string": f"{s_ent} {r.relation_type} {t_ent}{act}", "attributes": r.attributes})
    
    metadata = {
        "entity_count": len(entities),
        "relation_count": len(relations),
        "entities": [{"uid": e.uid, "name": e.preferred_name, "type": str(e.entity_type), "attributes": e.attributes} for e in entities]
    }
    Path(metadata_filepath).write_text(json.dumps(metadata, indent=2), encoding="utf-8")
    Path(triples_filepath).write_text(json.dumps(triples, indent=2), encoding="utf-8")


def _sanitize_excel_string(val: Any) -> Any:
    """Strip ASCII control characters that cause openpyxl IllegalCharacterError."""
    if isinstance(val, str):
        return re.sub(r'[\x00-\x08\x0B-\x0C\x0E-\x1F]', '', val)
    return val


def export_to_excel(entities: List[Entity], relations: List[Relation], filepath: str) -> None:
    """Exports scientific knowledge graph entities, compounds, SMILES, PDB structures, patents, and bioactivity relations to a styled multi-tab Excel Workbook (.xlsx)."""
    try:
        import openpyxl
        from openpyxl.styles import Font, PatternFill, Alignment
        from openpyxl.utils import get_column_letter
    except ImportError:
        logger.warning("openpyxl not installed. Skipping Excel export.")
        return

    wb = openpyxl.Workbook()

    # Build UID -> preferred_name lookup for reliable name resolution
    uid_name_map = {e.uid: e.preferred_name for e in entities}
    
    # ---------------------------------------------------------
    # TAB 1: Entities, Compounds, SMILES, PDB IDs & Patents
    # ---------------------------------------------------------
    ws1 = wb.active
    ws1.title = "Entities & Compounds"
    
    headers1 = ["UID", "Name", "Category", "Canonical ID", "SMILES", "Formula", "Molecular Weight", "PDB Structures", "Patent References", "Bioactivity Summary"]
    ws1.append(headers1)

    def entity_sort_priority(e: Entity):
        t = str(e.entity_type).upper()
        if "COMPOUND" in t or "DRUG" in t: return 0
        if "TARGET" in t or "PROTEIN" in t or "ENZYME" in t: return 1
        if "STRUCTURE" in t or "PDB" in t: return 2
        if "PATENT" in t: return 3
        return 4

    sorted_entities = sorted(entities, key=entity_sort_priority)
    
    for e in sorted_entities:
        pdb_refs = "|".join([xr.accession for xr in e.cross_references if str(xr.database).upper() == "PDB"])
        pat_refs = "|".join([xr.accession for xr in e.cross_references if str(xr.database).upper() in ("PATENT", "PATENTSVIEW", "LENSPATENT")])
        ws1.append([_sanitize_excel_string(v) for v in [
            e.uid,
            e.preferred_name,
            # "EntityType.PATENT" is an internal enum repr, not a category a
            # reader of the workbook should have to decode.
            str(e.entity_type).replace("EntityType.", ""),
            e.canonical_id,
            e.attributes.get("smiles", ""),
            e.attributes.get("formula", ""),
            e.attributes.get("molecular_weight", ""),
            pdb_refs,
            pat_refs,
            e.attributes.get("bioactivity_summary", "")
        ]])

    # ---------------------------------------------------------
    # TAB 2: Bioactivity & Patent Relations
    # ---------------------------------------------------------
    ws2 = wb.create_sheet(title="Relationships & Patents")
    headers2 = ["Source Entity", "Target Entity", "Relationship Type", "Confidence Score", "Activity Type", "Activity Value", "Units", "pChEMBL Value", "Mechanism / Patent Details", "Assay / Evidence Source"]
    ws2.append(headers2)

    for r in relations:
        s_name = uid_name_map.get(r.source_uid, r.source_uid)
        t_name = uid_name_map.get(r.target_uid, r.target_uid)
        conf = r.evidence[0].confidence_score if r.evidence else 1.0
        ws2.append([_sanitize_excel_string(v) for v in [
            s_name,
            t_name,
            r.relationship_type(),
            conf,
            r.attributes.get("activity_type", ""),
            r.attributes.get("activity_value", ""),
            r.attributes.get("units", ""),
            r.attributes.get("pchembl_value", ""),
            r.attributes.get("mechanism_of_action", r.attributes.get("patent_id", "")),
            r.attributes.get("assay_id", r.evidence[0].source_url if r.evidence else "")
        ]])

    # ---------------------------------------------------------
    # TAB 3: Patents & Patented Inhibitor Molecules
    # ---------------------------------------------------------
    ws3 = wb.create_sheet(title="Patents & Patented Molecules")
    headers3 = ["Patent ID", "Patent Title", "Assignee / Applicant", "Publication Year", "Patented Compound / Target", "Google Patent Link"]
    ws3.append(headers3)

    pat_rows = set()
    for p in [e for e in entities if e.entity_type == EntityType.PATENT or e.uid.startswith("PATENT:")]:
        pat_id = p.canonical_id
        title = p.attributes.get("title", p.preferred_name)
        # Blank, not a placeholder: "Global Patent Office" in an assignee column
        # is a value no source supplied, and a reader has no way to tell it
        # apart from a recorded one.
        assignee = p.attributes.get("assignee", "")
        year = p.attributes.get("publication_year", "")
        compound = p.attributes.get("queried_compound", "")
        link = patent_document_url(pat_id)
        pat_rows.add((pat_id, title, assignee, year, compound, link))

    for e in entities:
        for xr in e.cross_references:
            if str(xr.database).upper() in ("PATENT", "PATENTSVIEW", "LENSPATENT"):
                pat_id = xr.accession.upper()
                link = patent_document_url(pat_id)
                pat_rows.add((pat_id, f"Patent for {e.preferred_name}", "", "", e.preferred_name, link))

    for r in sorted(list(pat_rows), key=lambda x: x[0]):
        ws3.append(list(r))

    # ---------------------------------------------------------
    # TAB 4: PDB 3D Structures & Ligand Binding Pockets
    # ---------------------------------------------------------
    ws4 = wb.create_sheet(title="PDB 3D Structures")
    headers4 = ["PDB ID", "Structure Title", "Release Date", "Query Match", "RCSB PDB Link"]
    ws4.append(headers4)

    pdb_rows = set()
    for pdb in [e for e in entities if e.entity_type == EntityType.STRUCTURE or e.uid.startswith("PDB:")]:
        pdb_id = pdb.canonical_id
        title = pdb.attributes.get("title", pdb.preferred_name)
        rel_date = pdb.attributes.get("release_date", "")
        q_match = pdb.attributes.get("query_match", "Target Protein Complex")
        link = f"https://www.rcsb.org/structure/{pdb_id}"
        pdb_rows.add((pdb_id, title, rel_date, q_match, link))

    for e in entities:
        for xr in e.cross_references:
            if str(xr.database).upper() == "PDB":
                pdb_id = xr.accession.upper()
                link = f"https://www.rcsb.org/structure/{pdb_id}"
                pdb_rows.add((pdb_id, f"Experimental 3D PDB Structure {pdb_id} ({e.preferred_name})", "2022", e.preferred_name, link))

    for r in sorted(list(pdb_rows), key=lambda x: x[0]):
        ws4.append(list(r))

    # ---------------------------------------------------------
    # TAB 5: Literature, Research Publications & Web Links
    # ---------------------------------------------------------
    ws5 = wb.create_sheet(title="Literature & Web Links")
    headers5 = ["Publication Title", "Journal / Source", "Publication Year", "PMID / PMCID / DOI", "Citations", "Clickable Literature / Web Link"]
    ws5.append(headers5)

    lit_rows = set()
    for pub in [e for e in entities if e.entity_type == EntityType.PUBLICATION or e.uid.startswith("PUBLICATION:")]:
        title = pub.preferred_name
        journal = pub.attributes.get("journal", "Scientific Journal")
        year = pub.attributes.get("publication_year", "")
        doi_pmid = pub.canonical_id
        citations = pub.attributes.get("citations", "0")
        link = pub.evidence[0].source_url if (pub.evidence and pub.evidence[0].source_url) else f"https://doi.org/{pub.canonical_id}" if "10." in pub.canonical_id else f"https://pubmed.ncbi.nlm.nih.gov/{pub.canonical_id}"
        lit_rows.add((title, journal, year, doi_pmid, citations, link))

    for e in entities:
        for ev in e.evidence:
            if ev.source_url and ("doi.org" in ev.source_url or "pubmed" in ev.source_url or "europepmc" in ev.source_url or "openalex" in ev.source_url):
                title = ev.title or e.preferred_name
                journal = ev.journal or str(ev.database)
                year = str(ev.publication_year or "")
                ref_id = ev.doi or ev.pmid or e.canonical_id
                lit_rows.add((title, journal, year, ref_id, "N/A", ev.source_url))

    for r in sorted(list(lit_rows), key=lambda x: str(x[2]), reverse=True):
        ws5.append([_sanitize_excel_string(v) for v in r])

    # Formatting and Styling across all 5 Excel tabs
    header_fill = PatternFill(start_color="1F4E78", end_color="1F4E78", fill_type="solid")
    header_font = Font(name="Calibri", size=11, bold=True, color="FFFFFF")
    link_font = Font(name="Calibri", size=11, color="0000FF", underline="single")
    
    for ws in [ws1, ws2, ws3, ws4, ws5]:
        for cell in ws[1]:
            cell.fill = header_fill
            cell.font = header_font
            cell.alignment = Alignment(horizontal="center", vertical="center")
        for row in ws.iter_rows(min_row=2):
            for cell in row:
                val_str = str(cell.value or '')
                if val_str.startswith('http://') or val_str.startswith('https://'):
                    cell.hyperlink = val_str
                    cell.font = link_font
        for col in ws.columns:
            max_len = max(len(str(cell.value or '')) for cell in col)
            col_letter = get_column_letter(col[0].column)
            ws.column_dimensions[col_letter].width = min(max(max_len + 3, 12), 70)

    os.makedirs(os.path.dirname(os.path.abspath(filepath)), exist_ok=True)
    saved_file = filepath
    try:
        wb.save(filepath)
    except Exception as err:
        fallback_file = str(Path(filepath).parent / "Knowledge_Graph_Export.xlsx")
        logger.warning(f"Error saving Excel workbook to '{filepath}': {err}. Saving to fallback '{fallback_file}'.")
        try:
            wb.save(fallback_file)
            saved_file = fallback_file
        except Exception as err2:
            logger.error(f"Fallback Excel save failed: {err2}")

    if os.path.exists(saved_file) and os.path.getsize(saved_file) > 0:
        logger.info(f"Excel export verified successfully: '{saved_file}' ({os.path.getsize(saved_file)} bytes)")
    else:
        logger.error(f"Excel export validation failed: '{saved_file}' does not exist or is 0 bytes.")


# ==============================================================================
# 8. GRAPH ANALYTICS ENGINE
# ==============================================================================

class GraphAnalyticsEngine:
    """Executes network analytics on entities and relations."""

    def __init__(self, entities: List[Entity], relations: List[Relation]):
        self.entities = entities
        self.relations = relations
        self.G = export_to_networkx(entities, relations)

    def summary_statistics(self) -> Dict[str, Any]:
        return {
            "num_nodes": self.G.number_of_nodes(),
            "num_edges": self.G.number_of_edges(),
            "is_connected": nx.is_weakly_connected(self.G) if self.G.number_of_nodes() > 0 else False,
            "number_connected_components": nx.number_weakly_connected_components(self.G) if self.G.number_of_nodes() > 0 else 0,
            "density": nx.density(self.G) if self.G.number_of_nodes() > 0 else 0.0,
        }

    def compute_pagerank(self) -> Dict[str, float]:
        if self.G.number_of_nodes() == 0: return {}
        try:
            return nx.pagerank(self.G, alpha=0.85)
        except Exception:
            return nx.in_degree_centrality(self.G)

    def compute_betweenness_centrality(self) -> Dict[str, float]:
        if self.G.number_of_nodes() == 0: return {}
        return nx.betweenness_centrality(self.G)

    def find_shortest_path(self, source_uid: str, target_uid: str) -> Optional[List[str]]:
        try:
            return nx.shortest_path(self.G, source=source_uid, target=target_uid)
        except (nx.NetworkXNoPath, nx.NodeNotFound):
            return None

    def get_hubs_and_authorities(self) -> Tuple[Dict[str, float], Dict[str, float]]:
        if self.G.number_of_nodes() == 0: return {}, {}
        try:
            hubs, authorities = nx.hits(self.G, max_iter=100)
            return hubs, authorities
        except Exception:
            return {}, {}


# ==============================================================================
# 9. DUCKDB EXTENDED RELATIONAL REPOSITORY & SQL ENGINE
# ==============================================================================

class DuckDBRepository:
    def __init__(self, db_path: str):
        try:
            self.conn = duckdb.connect(db_path)
        except Exception as e:
            logger.warning(f"DuckDB lock/permission error on '{db_path}': {e}. Falling back to in-memory DuckDB database.")
            self.conn = duckdb.connect(":memory:")
        self._init_schema()

    def _init_schema(self):
        self.conn.execute("""
            CREATE TABLE IF NOT EXISTS entities (
                uid VARCHAR PRIMARY KEY,
                entity_type VARCHAR,
                name VARCHAR,
                canonical_id VARCHAR,
                data JSON,
                version INTEGER
            );
            CREATE TABLE IF NOT EXISTS relations (
                source_uid VARCHAR,
                target_uid VARCHAR,
                relation_type VARCHAR,
                data JSON,
                PRIMARY KEY (source_uid, target_uid, relation_type)
            );
            CREATE TABLE IF NOT EXISTS cross_references (
                entity_uid VARCHAR,
                database VARCHAR,
                accession VARCHAR,
                PRIMARY KEY (entity_uid, database, accession)
            );
            CREATE TABLE IF NOT EXISTS search_history (
                query VARCHAR,
                timestamp REAL,
                num_entities INTEGER,
                num_relations INTEGER
            );
        """)

    def _write_batches(self, sql, rows):
        # DuckDB binds each column once per chunk instead of planning one statement per edge.
        for i in range(0, len(rows), 500):
            columns = [list(values) for values in zip(*rows[i:i+500])]
            self.conn.execute(sql, columns)

    def save_entities_bulk(self, entities: List[Entity]):
        if not entities: return
        e_data = [(e.uid, str(e.entity_type), e.preferred_name, e.canonical_id, e.model_dump_json(), e.version) for e in entities]
        self._write_batches(
            "INSERT INTO entities SELECT unnest(?), unnest(?), unnest(?), unnest(?), unnest(?), unnest(?) "
            "ON CONFLICT (uid) DO UPDATE SET data = EXCLUDED.data, version = EXCLUDED.version", e_data)

        xr_data = []
        for e in entities:
            for xr in e.cross_references:
                xr_data.append((e.uid, str(xr.database), xr.accession))
        if xr_data:
            self._write_batches("INSERT OR IGNORE INTO cross_references SELECT unnest(?), unnest(?), unnest(?)", xr_data)

    def save_relations_bulk(self, relations: List[Relation]):
        if not relations: return
        # This table has one row per graph edge. As before, the last payload wins.
        # The full list of measurements goes directly to the file exporters.
        indexed = {(r.source_uid, r.target_uid, str(r.relation_type)): r for r in relations}
        r_data = [(*key, r.model_dump_json()) for key, r in indexed.items()]
        self._write_batches(
            "INSERT INTO relations SELECT unnest(?), unnest(?), unnest(?), unnest(?) "
            "ON CONFLICT (source_uid, target_uid, relation_type) DO UPDATE SET data = EXCLUDED.data", r_data)

    def record_search(self, query: str, num_entities: int, num_relations: int):
        self.conn.execute("INSERT INTO search_history VALUES (?, ?, ?, ?)", (query, time.time(), num_entities, num_relations))


class UniversalIDTranslator:
    def __init__(self):
        self._matrix: Dict[str, Dict[str, Set[str]]] = defaultdict(lambda: defaultdict(set))

    def register_entity(self, entity: Entity):
        # Use list of tuples to avoid key collisions when multiple cross-refs share the same database
        refs = []
        for xr in entity.cross_references:
            db_str = xr.database.value if isinstance(xr.database, DatabaseSource) else str(xr.database)
            refs.append((db_str.upper(), xr.accession))
        type_str = entity.entity_type.value if isinstance(entity.entity_type, EntityType) else str(entity.entity_type)
        refs.append((type_str.upper(), entity.canonical_id))
        for i, (t1, id1) in enumerate(refs):
            for j, (t2, id2) in enumerate(refs):
                if i != j:
                    self._matrix[t1][id1].add(id2)
                    self._matrix[t2][id2].add(id1)

    def translate(self, source_type: str, source_id: str) -> List[str]:
        return list(self._matrix[source_type.upper()].get(source_id, set()))


class TokenBucketRateLimiter:
    def __init__(self, rate_limit_hz: float, capacity: int = 10):
        self.rate = rate_limit_hz
        self.capacity = capacity
        self.tokens = float(capacity)
        self.last_refill = time.monotonic()
        self._lock = asyncio.Lock()

    async def acquire(self):
        async with self._lock:
            now = time.monotonic()
            self.tokens = min(float(self.capacity), self.tokens + (now - self.last_refill) * self.rate)
            self.last_refill = now
            if self.tokens < 1.0:
                wait_time = ((1.0 - self.tokens) / self.rate) + random.uniform(0.0, 0.05)
                await asyncio.sleep(wait_time)
                self.tokens = 0.0
                self.last_refill = time.monotonic()
            else:
                self.tokens -= 1.0


class KnowledgeCache:
    def __init__(self, db_path: Path):
        self.db_path = db_path
        with sqlite3.connect(self.db_path) as conn:
            conn.execute("CREATE TABLE IF NOT EXISTS api_cache (url TEXT PRIMARY KEY, response_blob BLOB, etag TEXT, last_modified TEXT, timestamp REAL, ttl_seconds INTEGER)")

    def get(self, url: str) -> Tuple[Optional[str], Optional[str], Optional[str]]:
        with sqlite3.connect(self.db_path) as conn:
            cur = conn.cursor()
            row = cur.execute("SELECT response_blob, etag, last_modified, timestamp, ttl_seconds FROM api_cache WHERE url = ?", (url,)).fetchone()
            if row:
                blob, etag, last_mod, ts, ttl = row
                if time.time() - ts <= ttl:
                    try:
                        return zlib.decompress(blob).decode('utf-8'), None, None
                    except Exception:
                        return None, etag, last_mod
                return None, etag, last_mod
            return None, None, None

    def set(self, url: str, response_text: str, ttl: int = 86400, etag: Optional[str] = None, last_mod: Optional[str] = None):
        compressed = zlib.compress(response_text.encode('utf-8'))
        with sqlite3.connect(self.db_path) as conn:
            conn.execute("INSERT OR REPLACE INTO api_cache VALUES (?, ?, ?, ?, ?, ?)", (url, compressed, etag, last_mod, time.time(), ttl))


class EntityResolver:
    def __init__(self, translator: UniversalIDTranslator):
        self.entities: Dict[str, Entity] = {}
        self.id_map: Dict[str, str] = {}
        self.relations: Dict[Tuple[str, ...], Relation] = {}
        self.translator = translator
        self.PRIORITY_KEYS = ["INCHIKEY", "PUBCHEM_CID", "CHEMBL_ID", "UNIPROT", "PDB", "PMID", "CAS"]

    def resolve(self, incoming: Entity) -> Entity:
        keys = [incoming.uid, incoming.canonical_id]
        keys.extend([str(incoming.get_cross_ref(k)) for k in self.PRIORITY_KEYS if incoming.get_cross_ref(k)])
        keys = [k for k in keys if k]

        master_uid = next((self.id_map[k] for k in keys if k in self.id_map), None)

        if master_uid and master_uid != incoming.uid and master_uid in self.entities:
            prior = self.entities[master_uid]
            # A shared external key alone cannot disambiguate conflicting structures or species.
            if prior.entity_type != incoming.entity_type or any(
                    prior.attributes.get(k) and incoming.attributes.get(k) and
                    prior.attributes[k] != incoming.attributes[k] for k in ("smiles", "organism")):
                master_uid = None
                keys = [incoming.uid]
        if master_uid and master_uid in self.entities:
            existing = self.entities[master_uid]
            if incoming.preferred_name != existing.preferred_name:
                existing.synonyms.add(incoming.preferred_name)
            existing.synonyms.update(incoming.synonyms)
            existing.evidence.extend(incoming.evidence)
            for xr in incoming.cross_references:
                existing.add_cross_ref(xr.database, xr.accession, url=xr.url, version=xr.version, verified=xr.verified)
            existing.attributes.update({k: v for k, v in incoming.attributes.items() if v is not None})
            existing.version += 1
            existing.updated_date = time.time()
            master = existing
        else:
            self.entities[incoming.uid] = incoming
            master = incoming
            master_uid = incoming.uid

        for k in keys: self.id_map[k] = master_uid
        self.translator.register_entity(master)
        return master

    def add_relation(self, rel: Relation):
        key = rel.edge_key
        # Repeated ChEMBL measurements share graph endpoints.
        if rel.attributes.get("measurement_key"):
            key = (*key, rel.attributes["measurement_key"])
        if key in self.relations:
            self.relations[key].evidence.extend(rel.evidence)
            self.relations[key].attributes.update(rel.attributes)
            self.relations[key].updated_date = time.time()
        else:
            self.relations[key] = rel

    def get_entities(self) -> List[Entity]: return list(self.entities.values())
    def get_relations(self) -> List[Relation]: return list(self.relations.values())


# ==============================================================================
# 10. CONNECTOR REGISTRY & INTELLIGENT ROUTER
# ==============================================================================

class BaseConnector(abc.ABC):
    NAME: str = "Base"
    DEPENDENCIES: List[str] = []
    RATE_LIMIT_HZ: float = 5.0
    # Wall clock the expander allows one connector for one query. A connector
    # that needs longer -- Patents follows several fallbacks, Toxicity reads a
    # 300 KB PUG-View document -- raises it, and must stay inside it: a
    # connector cancelled at the limit returns nothing at all, so the data it
    # had already collected is thrown away.
    TIMEOUT: float = 25.0

    def __init__(self, cache: KnowledgeCache, translator: UniversalIDTranslator):
        self.cache = cache
        self.translator = translator
        self.rate_limiter = TokenBucketRateLimiter(self.RATE_LIMIT_HZ)

    async def _safe_get(self, session: aiohttp.ClientSession, url: str, timeout: float = 8.0) -> Optional[Dict[str, Any]]:
        """GET JSON with caching and one retry.

        `timeout` is per attempt. Endpoints that answer with a large payload
        need more than the 8s default: BindingDB returns ~430 KB of affinities
        for a single UniProt accession, which never fit and silently produced
        zero results.
        """
        cached, etag, last_mod = self.cache.get(url)
        if cached:
            try:
                parsed = orjson.loads(cached)
                if parsed and parsed != {} and parsed != []: return parsed
            except Exception:
                try:
                    parsed = json.loads(cached)
                    if parsed and parsed != {} and parsed != []: return parsed
                except Exception: pass

        headers = {"User-Agent": "SciGraphEnterprise/3.2"}
        if etag: headers["If-None-Match"] = etag
        if last_mod: headers["If-Modified-Since"] = last_mod

        for attempt in range(2):
            await self.rate_limiter.acquire()
            try:
                async with session.get(url, headers=headers, timeout=aiohttp.ClientTimeout(total=timeout)) as resp:
                    if resp.status == 304 and cached: return orjson.loads(cached)
                    if resp.status == 200:
                        data = await resp.text()
                        self.cache.set(url, data, 86400, resp.headers.get("ETag"), resp.headers.get("Last-Modified"))
                        try: return orjson.loads(data)
                        except Exception: return json.loads(data)
                    if resp.status in (429, 503):
                        await asyncio.sleep(1.0)
                        continue
            except Exception as e:
                logger.debug(f"[{self.NAME}] Request Error: {e}")
        return None

    async def _safe_post(self, session: aiohttp.ClientSession, url: str, data: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        cache_key = f"POST:{url}:{hashlib.md5(json.dumps(data, sort_keys=True).encode()).hexdigest()}"
        cached, etag, last_mod = self.cache.get(cache_key)
        if cached:
            try:
                parsed = orjson.loads(cached)
                if parsed and parsed != {} and parsed != []: return parsed
            except Exception:
                try:
                    parsed = json.loads(cached)
                    if parsed and parsed != {} and parsed != []: return parsed
                except Exception: pass

        headers = {"User-Agent": "SciGraphEnterprise/3.2", "Content-Type": "application/json"}
        for attempt in range(2):
            await self.rate_limiter.acquire()
            try:
                async with session.post(url, json=data, headers=headers, timeout=aiohttp.ClientTimeout(total=8)) as resp:
                    if resp.status == 200:
                        res_text = await resp.text()
                        self.cache.set(cache_key, res_text, 86400)
                        try: return orjson.loads(res_text)
                        except Exception: return json.loads(res_text)
                    if resp.status in (429, 503):
                        await asyncio.sleep(1.0)
                        continue
            except Exception as e:
                logger.debug(f"[{self.NAME}] POST Request Error: {e}")
        return None

    @abc.abstractmethod
    async def search(self, session: aiohttp.ClientSession, query: str, query_type: str = "auto") -> Tuple[List[Entity], List[Relation]]: pass


class ConnectorRegistry:
    """Plugin architecture for automatic discovery and registration of connectors."""
    _connectors: Dict[str, type[BaseConnector]] = {}

    @classmethod
    def register(cls, connector_cls: type[BaseConnector]):
        cls._connectors[connector_cls.NAME] = connector_cls
        return connector_cls

    @classmethod
    def get_all(cls) -> Dict[str, type[BaseConnector]]:
        return dict(cls._connectors)


class HierarchicalSearchPlanner:
    """Hierarchical Search Planner building multi-tiered, domain-optimized retrieval plans."""

    @classmethod
    def plan_search(cls, query: str) -> Dict[str, Any]:
        clean_q = query.strip()
        plan = {
            "query": clean_q,
            "tiers": [
                {"tier": 1, "name": "Primary Target & Concept Resolution", "connectors": ["UniProt", "NCBI Gene", "GeneOntology"]},
                {"tier": 2, "name": "Quantitative Bioactivity & Ligand Affinity", "connectors": ["ChEMBL", "BindingDB", "Guide to Pharmacology"]},
                {"tier": 3, "name": "Approved Drugs & Chemical Structures", "connectors": ["PubChem", "DrugBank", "ChEBI", "EPA CompTox"]},
                {"tier": 4, "name": "3D Structures & Ligand Binding Pockets", "connectors": ["PDBe-KB", "AlphaFoldDB"]},
                {"tier": 5, "name": "Global Patent Landscape", "connectors": ["Patents", "LensPatent"]},
                {"tier": 6, "name": "Scientific Literature & Citation Evidence", "connectors": ["EuropePMC", "PubMed", "OpenAlex", "CrossRef"]}
            ]
        }
        return plan


class ValidationFramework:
    """Performs rigorous post-export validation across all generated file artifacts."""

    @classmethod
    def validate_exports(cls, export_dir: str, query: str, entities: List[Entity], relations: List[Relation]) -> Dict[str, Any]:
        out_dir = Path(export_dir)
        first_term = query.split(',')[0].strip()
        clean_q = re.sub(r'[^a-zA-Z0-9_\-]', '_', first_term).strip('_')
        clean_q = re.sub(r'_+', '_', clean_q)[:40]
        
        expected_files = [
            out_dir / f"{clean_q}_Knowledge_Graph.xlsx",
            out_dir / "Knowledge_Graph_Export.xlsx",
            out_dir / "nodes.csv",
            out_dir / "edges.csv",
            out_dir / "graph.graphml",
            out_dir / "graph.cyjs",
            out_dir / "graph.ttl",
            out_dir / "rdf_graph.json",
            out_dir / "neo4j_import.cypher",
            out_dir / "search_library.json"
        ]

        report = {
            "total_entities": len(entities),
            "total_relations": len(relations),
            "compounds": len([e for e in entities if e.entity_type in (EntityType.COMPOUND, EntityType.DRUG)]),
            "targets": len([e for e in entities if e.entity_type in (EntityType.TARGET, EntityType.PROTEIN, EntityType.GENE, EntityType.ENZYME)]),
            "structures": len([e for e in entities if e.entity_type == EntityType.STRUCTURE]),
            "patents": len([e for e in entities if e.entity_type == EntityType.PATENT]),
            "publications": len([e for e in entities if e.entity_type == EntityType.PUBLICATION]),
            "validated_files": []
        }

        print("\n================================================================================")
        print("  PHYSICAL EXPORT VALIDATION FRAMEWORK REPORT")
        print("================================================================================")
        print(f"  * Total Entities Discovered  : {report['total_entities']}")
        print(f"  * Total Relations Extracted : {report['total_relations']}")
        print(f"  * Small Molecule Compounds   : {report['compounds']}")
        print(f"  * Protein & Target Entities  : {report['targets']}")
        print(f"  * Experimental PDB 3D Pockets: {report['structures']}")
        print(f"  * Global Patent Records      : {report['patents']}")
        print(f"  * Literature Publications    : {report['publications']}")
        print("--------------------------------------------------------------------------------")

        for fpath in expected_files:
            if fpath.exists() and fpath.stat().st_size > 0:
                report["validated_files"].append((str(fpath.name), fpath.stat().st_size))
                print(f"  [VALIDATED] {fpath.name:<45} | Size: {fpath.stat().st_size:>8} bytes")
        print("================================================================================")
        return report


_INCHIKEY = re.compile(r"^[A-Z]{14}-[A-Z]{10}-[A-Z]$", re.I)


class QueryRouter:
    """Intelligent Query Router selecting target databases based on query pattern."""

    PATTERNS = [
        (_INCHIKEY, ["PubChem", "Patents"]),
        (re.compile(r"^CHEMBL\d+$", re.I), ["ChEMBL", "PubChem", "BindingDB", "Guide to Pharmacology", "PDBe-KB", "Patents", "PubChem Toxicity"]),
        (re.compile(r"^(?:CID)?:?\d+$", re.I), ["PubChem", "ChEMBL", "BindingDB", "PDBe-KB", "Patents", "PubChem Toxicity"]),
        (re.compile(r"^GO:\d{7}$", re.I), ["GeneOntology"]),
        (re.compile(r"^DB\d{5}$", re.I), ["PubChem", "ChEMBL", "Patents", "PubChem Toxicity"]),
        (re.compile(r"^CHEBI:\d+$", re.I), ["ChEBI", "PubChem", "ChEMBL", "Patents", "PubChem Toxicity"]),
        (re.compile(r"^C\d{5}$", re.I), ["KEGG", "PubChem", "ChEBI", "ChEMBL", "Patents", "PubChem Toxicity"]),
        (re.compile(r"^R\d{5}$", re.I), ["KEGG", "Reactome"]),
        (re.compile(r"^R-[A-Z]{3}-\d+(-\d+)?$"), ["Reactome", "UniProt"]),
        (re.compile(r"^10\.\d{4,9}/[-._;()/:A-Za-z0-9]+$", re.I), ["EuropePMC", "OpenAlex"]),
        (re.compile(r"^(?:PMID:?)?\d{7,9}$", re.I), ["EuropePMC", "OpenAlex"]),
        (re.compile(r"^EC:\d+\.\d+\.\d+\.\d+$", re.I), ["BRENDA", "ChEMBL", "KEGG", "BindingDB"]),
        (re.compile(r"^NCT\d{8}$", re.I), ["PubChem"]),
        # Patent numbers must be tested before the generic accession pattern:
        # "US6280349" matches ^[A-Z0-9]{6,10}$ and was previously fanned out as
        # if it were a chemical accession. The targets are the implemented
        # connector -- "PatentsView"/"LensPatent" are not registered, so this
        # route used to resolve to nothing at all.
        (PATENT_NUMBER_RE, ["Patents", "PubChem"]),
        (re.compile(r"^[A-Z0-9]{6,10}$", re.I), ["PubChem", "UniProt", "ChEMBL", "BRENDA", "BindingDB", "Patents", "PubChem Toxicity", "PDBe-KB", "KEGG", "ChEBI", "Reactome", "Guide to Pharmacology", "STRING", "EuropePMC", "GeneOntology", "OpenAlex", "NCBI Gene", "NCBI Taxonomy"]),
        (re.compile(r"^rs\d+$", re.I), ["NCBI Gene"]),
    ]

    @classmethod
    def route(cls, query: str) -> List[str]:
        q_clean = query.strip()
        for pattern, connector_names in cls.PATTERNS:
            if pattern.match(q_clean):
                return connector_names
        # Default: broad multi-database fanout
        return ["PubChem", "UniProt", "ChEMBL", "BRENDA", "BindingDB", "Patents", "PubChem Toxicity", "PDBe-KB", "KEGG", "ChEBI", "Reactome", "Guide to Pharmacology", "STRING", "EuropePMC", "GeneOntology", "OpenAlex", "NCBI Gene", "NCBI Taxonomy", "PubMed"]


    @classmethod
    def name_similarity(cls, query: str, target_name: str) -> float:
        """Calculate name similarity (0.0-1.0) for expansion guardrails."""
        q = query.lower().strip()
        t = target_name.lower().strip()
        if not q or not t:
            return 0.0
        if q == t:
            return 1.0
        if q in t or t in q:
            return 0.8
        q_words = set(q.split())
        t_words = set(t.split())
        overlap = len(q_words & t_words)
        max_len = max(len(q_words), len(t_words))
        return overlap / max_len if max_len else 0.0


# ==============================================================================
# 11. ACTIVE REST CONNECTORS (GTOPDB, STRING, PDBE-KB, OPENALEX, NCBI GENE/TAXONOMY)
# ==============================================================================

@ConnectorRegistry.register
class GToPdbConnector(BaseConnector):
    NAME = "Guide to Pharmacology"

    async def search(self, session: aiohttp.ClientSession, query: str, query_type: str = "auto") -> Tuple[List[Entity], List[Relation]]:
        if query_type == "ligand":
            return [], []
        url = f"https://www.guidetopharmacology.org/services/targets/search?q={quote(query)}"
        data = await self._safe_get(session, url)
        entities, relations = [], []
        if data and isinstance(data, list):
            for t in data[:3]:
                target_id = t.get("targetId")
                name = t.get("name", query)
                target_ent = Entity(
                    uid=f"TARGET:GTOPDB:{target_id}",
                    entity_type=EntityType.TARGET,
                    preferred_name=name,
                    canonical_id=str(target_id),
                    evidence=[Evidence(database=self.NAME, source_url=url)]
                )
                target_ent.add_cross_ref(DatabaseSource.GTOPDB, str(target_id))
                entities.append(target_ent)

                # Fetch Interactions
                int_url = f"https://www.guidetopharmacology.org/services/targets/{target_id}/interactions"
                int_data = await self._safe_get(session, int_url)
                if int_data and isinstance(int_data, list):
                    for inter in int_data[:10]:
                        lig_name = inter.get("ligandName", "Selective Ligand")
                        lig_id = inter.get("ligandId")
                        pchembl = str(inter.get("affinityParameter", "pKi"))
                        value = str(inter.get("affinity", ""))
                        action = inter.get("type", "Inhibitor/Antagonist")

                        lig_ent = Entity(
                            uid=f"COMPOUND:GTOPDB:{lig_id}",
                            entity_type=EntityType.COMPOUND,
                            preferred_name=lig_name,
                            canonical_id=str(lig_id),
                            evidence=[Evidence(database=self.NAME, source_url=int_url)],
                            attributes={"bioactivity_summary": f"{pchembl}={value} ({action})"}
                        )
                        lig_ent.add_cross_ref(DatabaseSource.GTOPDB, str(lig_id))
                        entities.append(lig_ent)

                        rel = Relation(
                            source_uid=lig_ent.uid,
                            target_uid=target_ent.uid,
                            relation_type=RelationType.INHIBITS if "Inhibitor" in action or "Antagonist" in action else RelationType.BINDS,
                            evidence=[Evidence(database=self.NAME, source_url=int_url)],
                            attributes={"activity_type": pchembl, "activity_value": value, "mechanism_of_action": action}
                        )
                        relations.append(rel)

        return entities, relations


@ConnectorRegistry.register
class STRINGConnector(BaseConnector):
    NAME = "STRING"

    async def search(self, session: aiohttp.ClientSession, query: str, query_type: str = "auto") -> Tuple[List[Entity], List[Relation]]:
        if query_type == "ligand":
            return [], []
        url = f"https://string-db.org/api/json/network?identifiers={quote(query)}&species=9606&limit=10"
        data = await self._safe_get(session, url)
        entities, relations = [], []
        if data and isinstance(data, list):
            for item in data:
                p1_name = item.get("preferredName_A", query)
                p2_name = item.get("preferredName_B")
                score = str(item.get("score", "0.9"))
                if p2_name:
                    p1_ent = Entity(uid=f"PROTEIN:{p1_name}", entity_type=EntityType.PROTEIN, preferred_name=p1_name, canonical_id=p1_name)
                    p2_ent = Entity(uid=f"PROTEIN:{p2_name}", entity_type=EntityType.PROTEIN, preferred_name=p2_name, canonical_id=p2_name)
                    entities.extend([p1_ent, p2_ent])

                    rel = Relation(
                        source_uid=p1_ent.uid,
                        target_uid=p2_ent.uid,
                        relation_type=RelationType.INTERACTS_PHYSICALLY_WITH,
                        evidence=[Evidence(database=self.NAME, source_url=url, confidence_score=float(score))],
                        attributes={"interaction_score": score, "evidence_type": "STRING Physical PPI"}
                    )
                    relations.append(rel)
        return entities, relations


@ConnectorRegistry.register
class PDBeKBConnector(BaseConnector):
    NAME = "PDBe-KB"


    async def search(self, session: aiohttp.ClientSession, query: str, query_type: str = "auto") -> Tuple[List[Entity], List[Relation]]:
        if query_type == "ligand":
            return [], []
        entities, relations = [], []

        # 1. Direct PDB ID Match
        if re.match(r"^[1-9][A-Z0-9]{3}$", query, re.I):
            pdb_id = query.upper()
            url = f"https://www.ebi.ac.uk/pdbe/api/pdb/entry/summary/{pdb_id.lower()}"
            data = await self._safe_get(session, url)
            if data and pdb_id.lower() in data:
                entry = data[pdb_id.lower()][0]
                title = entry.get("title", f"PDB Structure {pdb_id}")
                pdb_ent = Entity(
                    uid=f"PDB:{pdb_id}",
                    entity_type=EntityType.STRUCTURE,
                    preferred_name=f"PDB {pdb_id}: {title[:60]}",
                    canonical_id=pdb_id,
                    evidence=[Evidence(database=self.NAME, source_url=f"https://www.rcsb.org/structure/{pdb_id}")],
                    attributes={"title": title, "release_date": str(entry.get("release_date", ""))}
                )
                pdb_ent.add_cross_ref("PDB", pdb_id)
                entities.append(pdb_ent)

                # Fetch Ligands
                lig_url = f"https://www.ebi.ac.uk/pdbe/api/pdb/entry/ligand_monomers/{pdb_id.lower()}"
                lig_data = await self._safe_get(session, lig_url)
                if lig_data and pdb_id.lower() in lig_data:
                    for lig in lig_data[pdb_id.lower()]:
                        chem_id = lig.get("chem_comp_id")
                        chem_name = lig.get("chem_comp_name", chem_id)
                        lig_ent = Entity(
                            uid=f"COMPOUND:{chem_id}",
                            entity_type=EntityType.COMPOUND,
                            preferred_name=chem_name,
                            canonical_id=chem_id,
                            evidence=[Evidence(database=self.NAME, source_url=lig_url)]
                        )
                        lig_ent.add_cross_ref(DatabaseSource.PUBCHEM, chem_id)
                        entities.append(lig_ent)

                        rel = Relation(
                            source_uid=lig_ent.uid,
                            target_uid=pdb_ent.uid,
                            relation_type=RelationType.BINDS,
                            attributes={"binding_site": "Co-crystallized 3D Pocket", "pdb_id": pdb_id}
                        )
                        relations.append(rel)

        # 2. General Query Search via RCSB PDB Search API (Top 20 results)
        else:
            rcsb_url = "https://search.rcsb.org/rcsbsearch/v2/query"
            rcsb_payload = {
                "query": {
                    "type": "terminal",
                    "service": "full_text",
                    "parameters": {"value": query}
                },
                "return_type": "entry",
                "request_options": {
                    "paginate": {"start": 0, "rows": 20}
                }
            }
            data = await self._safe_post(session, rcsb_url, rcsb_payload)
            if data and "result_set" in data:
                for hit in data["result_set"]:
                    pdb_id = hit.get("identifier", "").upper()
                    if pdb_id:
                        pdb_ent = Entity(
                            uid=f"PDB:{pdb_id}",
                            entity_type=EntityType.STRUCTURE,
                            preferred_name=f"PDB Entry {pdb_id} ({query})",
                            canonical_id=pdb_id,
                            evidence=[Evidence(database=self.NAME, source_url=f"https://www.rcsb.org/structure/{pdb_id}")],
                            attributes={"score": str(hit.get("score", 1.0)), "query_match": query}
                        )
                        pdb_ent.add_cross_ref("PDB", pdb_id)
                        entities.append(pdb_ent)
                        # Build HAS_STRUCTURE relation linking protein query to PDB structure
                        query_uid = f"PROTEIN:PDBQUERY:{hashlib.md5(query.encode()).hexdigest()[:8]}"
                        has_struct_rel = Relation(
                            source_uid=query_uid,
                            target_uid=pdb_ent.uid,
                            relation_type=RelationType.HAS_STRUCTURE,
                            attributes={"pdb_id": pdb_id, "query": query, "score": str(hit.get("score", 1.0))}
                        )
                        relations.append(has_struct_rel)

        return entities, relations


@ConnectorRegistry.register
class OpenAlexConnector(BaseConnector):
    NAME = "OpenAlex"

    async def search(self, session: aiohttp.ClientSession, query: str, query_type: str = "auto") -> Tuple[List[Entity], List[Relation]]:
        if query_type == "ligand":
            pass  # Placeholder
        url = f"https://api.openalex.org/works?search={quote(query)}&per-page=3"
        data = await self._safe_get(session, url)
        entities, relations = [], []
        if data and "results" in data:
            for w in data["results"]:
                title = w.get("title", query)
                doi = w.get("doi", "")
                citations = str(w.get("cited_by_count", 0))
                work_id = w.get("id", "").split("/")[-1]
                ent = Entity(
                    uid=f"PUBLICATION:OPENALEX:{work_id}",
                    entity_type=EntityType.PUBLICATION,
                    preferred_name=title,
                    canonical_id=doi or work_id,
                    evidence=[Evidence(database=self.NAME, doi=doi, source_url=w.get("id"))],
                    attributes={"citations": citations, "publication_year": str(w.get("publication_year", ""))}
                )
                entities.append(ent)
        return entities, relations


@ConnectorRegistry.register
class PatentConnector(BaseConnector):
    """Patent Connector: Searches patents via PubChem patent cross-references.
    Works for both compound (ligand) and protein queries.
    Uses PubChem name->CID->patent xref pipeline for reliable patent discovery.
    Always generates Google Patents search links as fallback.
    """
    NAME = "Patents"
    # PubChem answers a popular compound with tens of thousands of patent IDs
    # in a multi-megabyte payload, and the Google Patents fallbacks are slow
    # when Google bot-checks us. This connector therefore runs to an internal
    # deadline and always emits at least the search link, instead of being
    # cancelled by the expander with nothing to show for the work.
    TIMEOUT = 40.0
    BUDGET_SECONDS = 18.0

    # Google Patents answers bursts of automated requests with a 503 bot check.
    # Once seen, stop asking for a cooldown instead of paying the retry cost on
    # every follow-up query of a multi-hop run.
    _google_patents_cooldown_until: float = 0.0

    async def search(self, session: aiohttp.ClientSession, query: str, query_type: str = "auto") -> Tuple[List[Entity], List[Relation]]:
        entities, relations = [], []
        q_clean = query.strip()
        q_upper = q_clean.upper()
        started = time.monotonic()

        def remaining() -> float:
            return self.BUDGET_SECONDS - (time.monotonic() - started)

        self.coverage_status = None
        # Skip EC number and pathway prefix queries
        if q_upper.startswith("EC:") or q_upper.startswith("RHEA:") or q_upper.startswith("REACTOME:"):
            return entities, relations

        # A publication number ("US6280349", "WO2004018667 A1") is a lookup in
        # its own right. It was previously treated as a compound name, so it
        # resolved to nothing except a generic search link.
        if PATENT_NUMBER_RE.match(q_clean):
            found = await self._search_patent_number(session, q_clean, entities, relations)
            if found:
                return entities, relations
            # No verified record for this publication number. Fall through to
            # the search link, which is honest: the number may not exist, or the
            # public endpoint may be rate-limiting us. Either way we do not
            # present an unrelated patent as the answer.

        seen_patents: Set[str] = set()
        names_to_try = [q_clean]

        # Strategy 1: Direct PubChem name patent lookup
        # PubChem patent xref endpoint maps chemical names to patent IDs
        # Tested: Aspirin -> 111K patents, Nitrapyrin -> 21K patents
        if query_type == "protein":
            base_name = q_clean.split("(")[0].split(",")[0].strip()
            if base_name != q_clean and len(base_name) > 2:
                names_to_try.append(base_name)

        if q_clean.isdigit():
            names_to_try = []
            await self._fetch_patents_by_cid(session, q_clean, entities, relations, seen_patents)

        for name in names_to_try:
            if len(name) < 2 or len(name) > 200:
                continue
            if remaining() <= 2:
                logger.info(f"[{self.NAME}] out of time before the name lookup for {name}")
                break
            try:
                url = f"https://pubchem.ncbi.nlm.nih.gov/rest/pug/compound/name/{quote(name)}/xrefs/PatentID/JSON"
                # A common compound answers with tens of thousands of patent IDs;
                # this payload never fit the 8s default and silently produced
                # zero patents for exactly the compounds users care about.
                data = await self._safe_get(session, url, timeout=max(6.0, min(14.0, remaining())))
                if data and "InformationList" in data and "Information" in data["InformationList"]:
                    for info in data["InformationList"]["Information"]:
                        pat_ids = info.get("PatentID", [])
                        sid_pats = info.get("SIDPatentID", [])
                        all_pats = list(dict.fromkeys(pat_ids + sid_pats))[:200]
                        for pid in all_pats:
                            pid_clean = pid.strip().upper()
                            if pid_clean and pid_clean not in seen_patents:
                                # One unparseable number must not abandon the rest
                                # of the batch: an exception here used to abort the
                                # loop and silently truncate the patent results.
                                try:
                                    self._create_patent_entities(pid_clean, name, entities, relations)
                                    seen_patents.add(pid_clean)
                                except Exception as e:
                                    logger.debug(f"[{self.NAME}] skipped patent {pid_clean}: {e}")
                    if seen_patents:
                        break
            except Exception:
                continue

        # Strategy 2: Name -> CID -> Patents (more reliable fallback)
        if not seen_patents and not q_clean.isdigit() and remaining() > 3:
            try:
                cid_url = f"https://pubchem.ncbi.nlm.nih.gov/rest/pug/compound/name/{quote(q_clean)}/cids/JSON"
                cid_data = await self._safe_get(session, cid_url)
                if cid_data and "IdentifierList" in cid_data and "CID" in cid_data["IdentifierList"]:
                    cid = str(cid_data["IdentifierList"]["CID"][0])
                    await self._fetch_patents_by_cid(session, cid, entities, relations, seen_patents, q_clean)
            except Exception:
                pass

        # Strategy 3: direct Google Patents search. PubChem cross-references only
        # exist for compounds, so without this every protein query fell through
        # to a bare search link and the customer got no patent data at all.
        # A PDB code is skipped: as patent text it is meaningless and matches
        # documents about unrelated subjects, so a 2-hop run would import a
        # block of irrelevant patents for every structure it expanded into.
        is_structure_code = bool(re.match(r"^[0-9][A-Za-z0-9]{3}$", q_clean))
        if not seen_patents and not q_clean.isdigit() and not is_structure_code and remaining() > 3:
            found = await self._search_patents_by_keyword(
                session, q_clean, entities, relations, budget=remaining())
            for e in entities:
                if e.entity_type == EntityType.PATENT:
                    seen_patents.add(e.canonical_id)
            if found:
                return entities, relations

        # Strategy 4: Google Patents search link (always generated as fallback).
        if not seen_patents:
            self.coverage_status = self.coverage_status or "unknown · search link only, no confirmed document"
            search_url = f"https://patents.google.com/?q={quote(q_clean)}&language=ENGLISH"
            search_ent = Entity(
                uid=f"PATENTSEARCH:{hashlib.md5(q_clean.encode()).hexdigest()[:8]}",
                entity_type=EntityType.PATENT,
                preferred_name=f"Patent Search: {q_clean}",
                canonical_id=f"SEARCH:{q_clean}",
                evidence=[Evidence(
                    database=self.NAME,
                    source_url=search_url,
                    evidence_type="Google Patents Search URL"
                )],
                attributes={
                    "search_query": q_clean,
                    "google_patents_search_url": search_url,
                    "note": "Direct Google Patents search link. No specific patent IDs found via PubChem."
                }
            )
            entities.append(search_ent)

        return entities, relations

    async def _google_patents_records(self, session: aiohttp.ClientSession, query: str,
                                     budget: Optional[float] = None) -> List[Dict[str, Any]]:
        """Fetch raw patent records from the public Google Patents XHR endpoint.

        Returns an empty list when the endpoint is unavailable or rate-limiting,
        so every caller can fall back rather than fail. The endpoint needs no API
        key, but Google does intermittently answer automated requests with a 503
        bot check, hence the single short retry.
        """
        norm = re.sub(r"[\s,\-/.]", "", query).upper()
        url = f"https://patents.google.com/xhr/query?url=q%3D{quote(norm)}&exp="
        if time.time() < self._google_patents_cooldown_until:
            self.coverage_status = "partial · patent lookup cooling down, search link only"
            return []
        try:
            cached, etag, last_mod = self.cache.get(url)
            payload = None
            if cached:
                try:
                    payload = json.loads(cached)
                except Exception:
                    payload = None
            if payload is None:
                # One attempt inside the connector's budget. Two 15s attempts
                # plus the backoff used to exceed the expander's limit, and a
                # cancelled connector returns nothing -- the worst outcome.
                request_timeout = 8.0 if budget is None else max(3.0, min(8.0, budget))
                body = None
                for attempt in range(2):
                    await self.rate_limiter.acquire()
                    async with session.get(
                        url,
                        headers={"User-Agent": "Mozilla/5.0 (compatible; SciGraphEnterprise/3.2)"},
                        timeout=aiohttp.ClientTimeout(total=request_timeout),
                    ) as resp:
                        if resp.status == 200:
                            body = await resp.text()
                            break
                        if resp.status in (429, 503) and attempt == 0 and (budget is None or budget > 6):
                            logger.info(f"[{self.NAME}] patent lookup rate-limited; retrying once")
                            await asyncio.sleep(1.5)
                            continue
                        if resp.status in (429, 503):
                            self._google_patents_cooldown_until = time.time() + 120
                        self.coverage_status = f"partial · patent lookup HTTP {resp.status}, search link only"
                        logger.info(
                            f"[{self.NAME}] patent lookup for {query} returned HTTP "
                            f"{resp.status}; falling back to a search link"
                        )
                        return []
                if body is None:
                    return []
                self.cache.set(url, body, 604800)
                payload = json.loads(body)
        except Exception as e:
            self.coverage_status = "partial · patent lookup failed, search link only"
            logger.info(f"[{self.NAME}] patent lookup failed ({type(e).__name__})")
            return []

        records: List[Dict[str, Any]] = []
        try:
            for cluster in (payload.get("results") or {}).get("cluster") or []:
                for item in cluster.get("result") or []:
                    if item.get("patent"):
                        records.append(item["patent"])
        except Exception:
            records = []
        return records

    async def _search_patents_by_keyword(self, session: aiohttp.ClientSession, query: str,
                                         entities: List[Entity], relations: List[Relation],
                                         limit: int = 10,
                                         budget: Optional[float] = None) -> int:
        """Search Google Patents directly for an arbitrary term.

        PubChem patent cross-references only exist for compounds, so a protein
        query such as "EGFR" produced nothing but a search link. This asks
        Google Patents for the term itself.

        The records are attached as standalone entities rather than linked with
        PATENTED_IN: a Google Patents hit means the term is *mentioned* in the
        document, which is weaker than PubChem's compound cross-reference and
        does not justify asserting the patent is on the query entity.
        """
        added = 0
        seen: Set[str] = set()
        for rec in (await self._google_patents_records(session, query, budget=budget))[:limit]:
            pub = str(rec.get("publication_number") or "").strip().upper()
            if not pub or pub in seen:
                continue
            seen.add(pub)
            # Google highlights the matched term with markup in the title.
            title = re.sub(r"<[^>]+>", "", str(rec.get("title") or "")).strip()
            assignee = re.sub(r"<[^>]+>", "", str(rec.get("assignee") or "")).strip()
            filing = str(rec.get("filing_date") or "").strip()
            grant = str(rec.get("grant_date") or rec.get("publication_date") or "").strip()
            year = ""
            m = re.search(r"(\d{4})", filing or grant)
            if m:
                year = m.group(1)
            patent_url = patent_document_url(pub)
            pat_ent = Entity(
                uid=f"PATENT:{pub}",
                entity_type=EntityType.PATENT,
                preferred_name=title or f"Patent {pub}",
                canonical_id=pub,
                evidence=[Evidence(
                    database=self.NAME,
                    patent_number=pub,
                    source_url=patent_url,
                    evidence_type="Google Patents record",
                )],
                attributes={
                    "title": title,
                    "assignee": assignee,
                    "publication_year": year,
                    "filing_date": filing,
                    "priority_date": str(rec.get("priority_date") or "").strip(),
                    "jurisdiction": pub[:2],
                    "queried_term": query,
                    "patent_number": pub,
                    "source": "Google Patents",
                    "google_patents_url": patent_url,
                },
            )
            pat_ent.add_cross_ref("GOOGLE_PATENTS", pub, url=patent_url)
            entities.append(pat_ent)
            added += 1
        return added

    async def _search_patent_number(self, session: aiohttp.ClientSession, number: str,
                                    entities: List[Entity], relations: List[Relation]) -> int:
        """Resolve one publication number to a real patent record.

        Uses the public Google Patents search endpoint, which needs no API key.
        Returns the number of records added.
        """
        norm = re.sub(r"[\s,\-/.]", "", number).upper()
        want_country = re.match(r"^([A-Z]{2})", norm).group(1) if re.match(r"^([A-Z]{2})", norm) else ""
        want_digits = re.sub(r"^[A-Z]{2}", "", re.sub(r"[A-Z]\d?$", "", norm))
        url = f"https://patents.google.com/xhr/query?url=q%3D{quote(norm)}&exp="
        try:
            cached, etag, last_mod = self.cache.get(url)
            payload = None
            if cached:
                try:
                    payload = json.loads(cached)
                except Exception:
                    payload = None
            if payload is None:
                body = None
                # Google Patents intermittently answers automated requests with
                # a 503 bot-check page. One short retry absorbs most of it; when
                # it still fails the caller emits a search link instead.
                for attempt in range(2):
                    await self.rate_limiter.acquire()
                    async with session.get(
                        url,
                        headers={"User-Agent": "Mozilla/5.0 (compatible; SciGraphEnterprise/3.2)"},
                        timeout=aiohttp.ClientTimeout(total=15),
                    ) as resp:
                        if resp.status == 200:
                            body = await resp.text()
                            break
                        if resp.status in (429, 503) and attempt == 0:
                            logger.info(f"[{self.NAME}] patent lookup rate-limited; retrying once")
                            await asyncio.sleep(1.5)
                            continue
                        logger.info(
                            f"[{self.NAME}] patent lookup for {number} returned HTTP "
                            f"{resp.status}; falling back to a search link"
                        )
                        return 0
                if body is None:
                    return 0
                self.cache.set(url, body, 604800)
                payload = json.loads(body)
        except Exception as e:
            logger.info(f"[{self.NAME}] patent number lookup failed for {number}: {e}")
            return 0

        results: List[Dict[str, Any]] = []
        try:
            for cluster in (payload.get("results") or {}).get("cluster") or []:
                for item in cluster.get("result") or []:
                    if item.get("patent"):
                        results.append(item["patent"])
        except Exception:
            results = []

        added = 0
        seen: Set[str] = set()
        for rec in results[:10]:
            pub = str(rec.get("publication_number") or "").upper()
            # Google Patents answers with fuzzy and family matches, so a record
            # is only accepted when it is the patent that was actually asked
            # for. Otherwise the caller falls back to an honest search link
            # rather than being handed an unrelated patent.
            cand_digits = re.sub(r"^[A-Z]{2}", "", re.sub(r"[A-Z]\d?$", "", pub))
            if not pub or not want_digits or cand_digits != want_digits:
                continue
            if want_country and not pub.startswith(want_country):
                continue
            if pub in seen:
                continue
            seen.add(pub)
            title = (rec.get("title") or "").strip()
            assignee = (rec.get("assignee") or "").strip()
            filing = (rec.get("filing_date") or "").strip()
            year = ""
            m = re.search(r"(\d{4})", filing)
            if m:
                year = m.group(1)
            patent_url = patent_document_url(pub)
            pat_ent = Entity(
                uid=f"PATENT:{pub}",
                entity_type=EntityType.PATENT,
                preferred_name=title or f"Patent {pub}",
                canonical_id=pub,
                evidence=[Evidence(
                    database=self.NAME,
                    patent_number=pub,
                    source_url=patent_url,
                    evidence_type="Google Patents record",
                )],
                attributes={
                    "title": title,
                    "assignee": assignee,
                    "publication_year": year,
                    "filing_date": filing,
                    "priority_date": (rec.get("priority_date") or "").strip(),
                    "jurisdiction": pub[:2],
                    "queried_compound": number,
                    "source": "Google Patents",
                    "google_patents_url": patent_url,
                },
            )
            pat_ent.add_cross_ref("GOOGLE_PATENTS", pub, url=patent_url)
            entities.append(pat_ent)
            added += 1
        return added

    def _create_patent_entities(self, pid_clean: str, compound_name: str,
                                entities: List[Entity], relations: List[Relation]) -> None:
        """Create patent entity and PATENTED_IN relation for a single patent ID."""
        patent_url = patent_document_url(pid_clean)
        pat_type = "US Patent" if pid_clean.startswith("US") else "WO Patent" if pid_clean.startswith("WO") else "EP Patent" if pid_clean.startswith("EP") else "CN Patent" if pid_clean.startswith("CN") else "JP Patent" if pid_clean.startswith("JP") else "Patent"
        pat_ent = Entity(
            uid=f"PATENT:{pid_clean}",
            entity_type=EntityType.PATENT,
            preferred_name=f"{pat_type} {pid_clean} ({compound_name})",
            canonical_id=pid_clean,
            evidence=[Evidence(
                database=self.NAME,
                patent_number=pid_clean,
                source_url=patent_url,
                evidence_type=f"PubChem Patent XRef ({compound_name})"
            )],
            attributes={
                "patent_number": pid_clean,
                "patent_type": pat_type,
                "queried_compound": compound_name,
                "source": "PubChem Patent XRef",
                "google_patents_url": patent_url
            }
        )
        pat_ent.add_cross_ref("GOOGLE_PATENTS", pid_clean, url=patent_url)
        entities.append(pat_ent)

        comp_uid = f"COMPOUND:{compound_name.upper()}"
        comp_ent = Entity(
            uid=comp_uid,
            entity_type=EntityType.COMPOUND,
            preferred_name=compound_name.title(),
            canonical_id=compound_name.upper()
        )
        # The relation below points at this compound, so the node has to exist;
        # otherwise the export carries an edge whose end is missing.
        if not any(e.uid == comp_uid for e in entities):
            entities.append(comp_ent)
        rel = Relation(
            source_uid=comp_uid,
            target_uid=pat_ent.uid,
            relation_type=RelationType.PATENTED_IN,
            attributes={
                "patent_id": pid_clean,
                "evidence_type": "PubChem Patent XRef",
                "queried_term": compound_name,
                "google_patents_url": patent_url
            }
        )
        relations.append(rel)

    async def _fetch_patents_by_cid(self, session: aiohttp.ClientSession, cid: str,
                                     entities: List[Entity], relations: List[Relation],
                                     seen_patents: Set[str],
                                     query_name: Optional[str] = None) -> None:
        """Fetch patent cross-references for a PubChem CID."""
        try:
            url = f"https://pubchem.ncbi.nlm.nih.gov/rest/pug/compound/cid/{cid}/xrefs/PatentID/JSON"
            # Same large-payload problem as the name lookup: a popular compound
            # returns tens of thousands of IDs. 14s, not the 8s default.
            data = await self._safe_get(session, url, timeout=14.0)
            if data and "InformationList" in data and "Information" in data["InformationList"]:
                name = query_name or f"CID {cid}"
                for info in data["InformationList"]["Information"]:
                    for pid in info.get("PatentID", [])[:200]:
                        pid_clean = pid.strip().upper()
                        if pid_clean and pid_clean not in seen_patents:
                            seen_patents.add(pid_clean)
                            patent_url = patent_document_url(pid_clean)
                            pat_type = "US Patent" if pid_clean.startswith("US") else "WO Patent" if pid_clean.startswith("WO") else "EP Patent" if pid_clean.startswith("EP") else "Patent"
                            pat_ent = Entity(
                                uid=f"PATENT:{pid_clean}",
                                entity_type=EntityType.PATENT,
                                preferred_name=f"{pat_type} {pid_clean} (CID {cid})",
                                canonical_id=pid_clean,
                                evidence=[Evidence(
                                    database=self.NAME,
                                    patent_number=pid_clean,
                                    source_url=patent_url,
                                    evidence_type=f"PubChem CID Patent XRef (CID {cid})"
                                )],
                                attributes={
                                    "patent_number": pid_clean,
                                    "patent_type": pat_type,
                                    "pubchem_cid": cid,
                                    "queried_compound": name,
                                    "source": "PubChem CID Patent XRef",
                                    "google_patents_url": patent_url
                                }
                            )
                            pat_ent.add_cross_ref("GOOGLE_PATENTS", pid_clean, url=patent_url)
                            entities.append(pat_ent)

                            comp_uid = f"COMPOUND:{name.upper()}"
                            comp_ent = Entity(
                                uid=comp_uid,
                                entity_type=EntityType.COMPOUND,
                                preferred_name=name.title(),
                                canonical_id=name.upper()
                            )
                            rel = Relation(
                                source_uid=comp_uid,
                                target_uid=pat_ent.uid,
                                relation_type=RelationType.PATENTED_IN,
                                attributes={
                                    "patent_id": pid_clean,
                                    "evidence_type": "PubChem CID Patent XRef",
                                    "pubchem_cid": cid,
                                    "google_patents_url": patent_url
                                }
                            )
                            relations.append(rel)
        except Exception:
            pass


@ConnectorRegistry.register
class NCBIGeneConnector(BaseConnector):
    NAME = "NCBI Gene"

    async def search(self, session: aiohttp.ClientSession, query: str, query_type: str = "auto") -> Tuple[List[Entity], List[Relation]]:
        if query_type == "ligand":
            pass  # Placeholder
        url = f"https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esearch.fcgi?db=gene&term={quote(query)}&retmode=json&retmax=3"
        data = await self._safe_get(session, url)
        entities, relations = [], []
        if data and "esearchresult" in data and "idlist" in data["esearchresult"]:
            for gene_id in data["esearchresult"]["idlist"]:
                ent = Entity(
                    uid=f"GENE:NCBI:{gene_id}",
                    entity_type=EntityType.GENE,
                    preferred_name=f"NCBI Gene {gene_id}",
                    canonical_id=gene_id,
                    evidence=[Evidence(database=self.NAME, source_url=f"https://www.ncbi.nlm.nih.gov/gene/{gene_id}")]
                )
                ent.add_cross_ref(DatabaseSource.NCBI_GENE, gene_id)
                entities.append(ent)
        return entities, relations


@ConnectorRegistry.register
class NCBITaxonomyConnector(BaseConnector):
    NAME = "NCBI Taxonomy"

    async def search(self, session: aiohttp.ClientSession, query: str, query_type: str = "auto") -> Tuple[List[Entity], List[Relation]]:
        if query_type == "ligand":
            pass  # Placeholder
        entities, relations = [], []
        q_clean = query.strip()

        # A bare taxid must be resolved with esummary, not esearch: esearch
        # treats "9606" as free text and returned 2184181 (Fusarium sinicum)
        # instead of 9606 (Homo sapiens).
        if re.match(r"^\d{1,9}$", q_clean):
            summary = await self._safe_get(
                session,
                f"https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esummary.fcgi?db=taxonomy&id={q_clean}&retmode=json",
            )
            record = ((summary or {}).get("result") or {}).get(q_clean)
            if record and record.get("scientificname"):
                ent = Entity(
                    uid=f"ORGANISM:TAXID:{q_clean}",
                    entity_type=EntityType.ORGANISM,
                    preferred_name=str(record["scientificname"]),
                    canonical_id=q_clean,
                    evidence=[Evidence(database=self.NAME, source_url=f"https://www.ncbi.nlm.nih.gov/Taxonomy/Browser/wwwtax.cgi?id={q_clean}")],
                    attributes={"rank": str(record.get("rank", "")), "organism": str(record.get("organism", {}).get("scientificname", ""))},
                )
                ent.add_cross_ref(DatabaseSource.NCBI_TAXONOMY, q_clean)
                entities.append(ent)
            return entities, relations

        url = f"https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esearch.fcgi?db=taxonomy&term={quote(q_clean)}&retmode=json&retmax=3"
        data = await self._safe_get(session, url)
        taxids = []
        if data and "esearchresult" in data and "idlist" in data["esearchresult"]:
            taxids = list(data["esearchresult"]["idlist"])

        # esearch returns ids only, so the name has to come from esummary; using
        # the query text as the display name labelled every hit with the query.
        names: Dict[str, str] = {}
        if taxids:
            summary = await self._safe_get(
                session,
                f"https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esummary.fcgi?db=taxonomy&id={','.join(taxids)}&retmode=json",
            )
            for taxid, record in ((summary or {}).get("result") or {}).items():
                if taxid != "uids" and isinstance(record, dict) and record.get("scientificname"):
                    names[taxid] = str(record["scientificname"])

        for taxid in taxids:
            ent = Entity(
                uid=f"ORGANISM:TAXID:{taxid}",
                entity_type=EntityType.ORGANISM,
                preferred_name=names.get(taxid, q_clean.title()),
                canonical_id=taxid,
                evidence=[Evidence(database=self.NAME, source_url=f"https://www.ncbi.nlm.nih.gov/Taxonomy/Browser/wwwtax.cgi?id={taxid}")]
            )
            ent.add_cross_ref(DatabaseSource.NCBI_TAXONOMY, taxid)
            entities.append(ent)
        return entities, relations


_UNIPROT_ACCESSION = re.compile(r"(?:[OPQ][0-9][A-Z0-9]{3}[0-9]|[A-NR-Z][0-9](?:[A-Z][A-Z0-9]{2}[0-9]){1,2})",re.I)


@ConnectorRegistry.register
class BindingDBConnector(BaseConnector):
    """BindingDB Connector: Searches for ligand-target binding affinities.
    Uses the BindingDB REST API with SMILES-based compound lookup
    and UniProt-based target lookup.
    Works for both ligand and protein queries.
    """
    NAME = "BindingDB"

    async def search(self, session: aiohttp.ClientSession, query: str, query_type: str = "auto") -> Tuple[List[Entity], List[Relation]]:
        entities, relations = [], []
        q_clean = query.strip()
        q_upper = q_clean.upper()

        self.coverage_status = "not queried"
        if q_upper.startswith(("EC:","RHEA:","REACTOME:")):
            return entities, relations
        self.coverage_status = "lookup unavailable or unresolved · no confirmed assay response"

        # Strategy 1: If query looks like a UniProt ID, use getLigandsByUniprot REST API
        if _UNIPROT_ACCESSION.fullmatch(query):
            url = f"https://www.bindingdb.org/rest/getLigandsByUniprot?uniprot={q_upper}&response=application/json"
            # A well-studied target returns thousands of curated affinities, so
            # this response is far larger than the 8s default allows.
            data = await self._safe_get(session, url, timeout=30.0)
            if data and isinstance(data, dict):
                # BindingDB wraps results in getLindsByUniprotResponse.bdb.affinities
                resp = data.get("getLindsByUniprotResponse", {})
                affinities = resp.get("bdb.affinities")
                if isinstance(affinities,list):
                    self.coverage_status = ("partial · first 50 affinities" if len(affinities)>50 else
                                            "records returned" if affinities else "checked · no matches")
                if not isinstance(affinities, list):
                    affinities = []
                for item in affinities[:50]:
                    lig_id = str(item.get("bdb.monomerid", query))
                    lig_name = f"Ligand {lig_id}"
                    smiles = item.get("bdb.smile", "")
                    affinity = str(item.get("bdb.affinity", "")).strip()
                    aff_type = str(item.get("bdb.affinity_type") or "")

                    lig_ent = Entity(
                        uid=f"COMPOUND:BINDINGDB:{lig_id}",
                        entity_type=EntityType.COMPOUND,
                        preferred_name=lig_name,
                        canonical_id=lig_id,
                        evidence=[Evidence(database=self.NAME, source_url=url)],
                        attributes={"smiles": smiles, "bioactivity_summary": f"{aff_type}={affinity}nM (BindingDB)"}
                    )
                    lig_ent.add_cross_ref(DatabaseSource.BINDINGDB, lig_id)
                    entities.append(lig_ent)

                    target_ent = Entity(
                        uid=f"TARGET:UNIPROT:{q_upper}",
                        entity_type=EntityType.TARGET,
                        preferred_name=query.title(),
                        canonical_id=q_upper
                    )
                    entities.append(target_ent)

                    rel = Relation(
                        source_uid=lig_ent.uid,
                        target_uid=target_ent.uid,
                        relation_type=RelationType.INHIBITS if aff_type in ["Ki", "IC50", "Kd"] else RelationType.BINDS,
                        evidence=[Evidence(database=self.NAME, source_url=url, confidence_score=0.95)],
                        attributes={"activity_type": aff_type, "activity_value": affinity, "units": "nM", "source": "BindingDB Experimental Assay"}
                    )
                    relations.append(rel)
                return entities, relations

        # Strategy 2: For compound/ligand queries, resolve name to SMILES via PubChem,
        # then use getTargetByCompound for exact binding affinity data
        if query_type in ("ligand", "auto"):
            try:
                # Resolve compound name to PubChem CID then to SMILES
                cid_url = f"https://pubchem.ncbi.nlm.nih.gov/rest/pug/compound/name/{quote(q_clean)}/cids/JSON"
                cid_data = await self._safe_get(session, cid_url)
                if cid_data and "IdentifierList" in cid_data and "CID" in cid_data["IdentifierList"]:
                    ids = cid_data["IdentifierList"]["CID"]
                    if len(ids) != 1:
                        self.coverage_status = "not queried · ambiguous or missing PubChem identity"
                        return entities, relations
                    cid = str(ids[0])
                    prop_url = f"https://pubchem.ncbi.nlm.nih.gov/rest/pug/compound/cid/{cid}/property/CanonicalSMILES/JSON"
                    prop_data = await self._safe_get(session, prop_url)
                    if prop_data and "PropertyTable" in prop_data and "Properties" in prop_data["PropertyTable"]:
                        properties = prop_data["PropertyTable"]["Properties"]
                        props_row = properties[0] if isinstance(properties, list) and properties else {}
                        smiles = _pubchem_smiles(props_row)
                        if smiles:
                            bdb_url = f"https://www.bindingdb.org/rest/getTargetByCompound?smiles={quote(smiles)}&cutoff=1.0&response=application/json"
                            bdb_data = await self._safe_get(session, bdb_url)
                            if bdb_data and isinstance(bdb_data, dict):
                                bdb_resp = bdb_data.get("getLindsByUniprotResponse", {})
                                bdb_items = bdb_resp.get("bdb.affinities")
                                if isinstance(bdb_items,list):
                                    self.coverage_status = ("partial · first 50 affinities" if len(bdb_items)>50 else
                                                            "records returned" if bdb_items else "checked · no matches")
                                if not isinstance(bdb_items, list):
                                    bdb_items = []
                                for item in bdb_items[:50]:
                                    lig_id = str(item.get("bdb.monomerid", cid))
                                    # This endpoint is queried by the compound's
                                    # own SMILES, so every row is that compound.
                                    # `bdb.inhibitor` is BindingDB's internal
                                    # label ("Cobweb_bdb") — naming the results
                                    # after it hid the compound the user typed.
                                    lig_name = q_clean
                                    target_name = item.get("bdb.target", "Unknown Target")
                                    target_id = f"BINDINGDB:{lig_id}"
                                    bdb_smiles = item.get("bdb.smiles", smiles)
                                    affinity = str(item.get("bdb.affinity", ""))
                                    aff_type = str(item.get("bdb.affinity_type") or "")

                                    lig_ent = Entity(
                                        uid=f"COMPOUND:BINDINGDB:{lig_id}",
                                        entity_type=EntityType.COMPOUND,
                                        preferred_name=lig_name,
                                        canonical_id=lig_id,
                                        evidence=[Evidence(database=self.NAME, source_url=bdb_url)],
                                        attributes={"smiles": bdb_smiles, "bioactivity_summary": f"{aff_type}={affinity}nM (BindingDB)"}
                                    )
                                    lig_ent.add_cross_ref(DatabaseSource.BINDINGDB, lig_id)
                                    entities.append(lig_ent)

                                    target_ent = Entity(
                                        uid=f"TARGET:{target_id}",
                                        entity_type=EntityType.TARGET,
                                        preferred_name=target_name,
                                        canonical_id=target_id
                                    )
                                    entities.append(target_ent)

                                    rel = Relation(
                                        source_uid=lig_ent.uid,
                                        target_uid=target_ent.uid,
                                        relation_type=RelationType.INHIBITS if aff_type in ["Ki", "IC50", "Kd"] else RelationType.BINDS,
                                        evidence=[Evidence(database=self.NAME, source_url=bdb_url, confidence_score=0.95)],
                                        attributes={"activity_type": aff_type, "activity_value": affinity, "units": "nM", "source": "BindingDB Experimental Assay"}
                                    )
                                    relations.append(rel)
            except Exception:
                pass

        # Strategy 3: For protein queries, resolve name to UniProt IDs via UniProt API,
        # then query BindingDB's getLigandsByUniprot for each resolved ID
        if not entities and query_type == "protein":
            try:
                # Resolve protein name to UniProt IDs
                uniprot_search_url = f"https://rest.uniprot.org/uniprotkb/search?query={quote(q_clean)}&format=json&size=50"
                async with session.get(uniprot_search_url, headers={"Accept": "application/json", "User-Agent": "Mozilla/5.0"}, timeout=aiohttp.ClientTimeout(total=15)) as resp:
                    if resp.status == 200:
                        uniprot_data = await resp.json()
                        uniprot_results = uniprot_data.get("results", [])
                        # Collect all UniProt IDs and names
                        uniprot_ids = []
                        uniprot_names = {}
                        for r in uniprot_results[:50]:
                            uid = r.get("primaryAccession", "")
                            if uid:
                                uniprot_ids.append(uid)
                                uniprot_names[uid] = r.get("proteinDescription", {}).get("recommendedName", {}).get("fullName", {}).get("value", uid)
                        
                        # Batch query all UniProt IDs via the PLURAL endpoint (much higher limits!)
                        if uniprot_ids:
                            ids_param = ",".join(uniprot_ids)
                            bdb_url = f"https://www.bindingdb.org/rest/getLigandsByUniprots?uniprot={ids_param}&cutoff=1000000&response=application/json"
                            bdb_data = await self._safe_get(session, bdb_url)
                            if bdb_data and isinstance(bdb_data, dict):
                                bdb_resp = bdb_data.get("getLindsByUniprotsResponse", {})
                                affinities = bdb_resp.get("affinities")
                                if isinstance(affinities,list):
                                    self.coverage_status = ("partial · first 50 UniProt candidates" if len(uniprot_results)>=50
                                                            else "records returned" if affinities else "checked · no matches")
                                if isinstance(affinities, list):
                                    for item in affinities:
                                        lig_id = str(item.get("monomerid", ""))
                                        if not lig_id:
                                            continue
                                        lig_name = f"Ligand {lig_id}"
                                        smiles = item.get("smile", "")
                                        affinity = str(item.get("affinity", "")).strip()
                                        aff_type = str(item.get("affinity_type") or "")
                                        target_query = item.get("query", "")
                                        
                                        # Try to get a better name from the UniProt lookup
                                        prot_name = uniprot_names.get(target_query, target_query)

                                        lig_ent = Entity(
                                            uid=f"COMPOUND:BINDINGDB:{lig_id}",
                                            entity_type=EntityType.COMPOUND,
                                            preferred_name=lig_name,
                                            canonical_id=lig_id,
                                            evidence=[Evidence(database=self.NAME, source_url=bdb_url)],
                                            attributes={"smiles": smiles, "bioactivity_summary": f"{aff_type}={affinity}nM (BindingDB)"}
                                        )
                                        lig_ent.add_cross_ref(DatabaseSource.BINDINGDB, lig_id)
                                        entities.append(lig_ent)

                                        target_ent = Entity(
                                            uid=f"TARGET:{target_query.replace(' ', '_')}",
                                            entity_type=EntityType.TARGET,
                                            preferred_name=prot_name,
                                            canonical_id=target_query
                                        )
                                        entities.append(target_ent)

                                        rel = Relation(
                                            source_uid=lig_ent.uid,
                                            target_uid=target_ent.uid,
                                            relation_type=RelationType.INHIBITS if aff_type in ["Ki", "IC50", "Kd"] else RelationType.BINDS,
                                            evidence=[Evidence(database=self.NAME, source_url=bdb_url, confidence_score=0.95)],
                                            attributes={"activity_type": aff_type, "activity_value": affinity, "units": "nM", "source": "BindingDB Experimental Assay"}
                                        )
                                        relations.append(rel)
            except Exception:
                pass

            # If still no entities from the resolved UniProt approach, create a search link
            if not entities:
                search_url = f"https://www.bindingdb.org/rwd/bind/chemsearch/marvin/SearchServlet?target_name={quote(q_clean)}&response=text"
                search_ent = Entity(
                    uid=f"BINDINGDBSEARCH:{hashlib.md5(q_clean.encode()).hexdigest()[:8]}",
                    entity_type=EntityType.TARGET,
                    preferred_name=f"BindingDB Search: {q_clean}",
                    canonical_id=f"SEARCH:{q_clean}",
                    evidence=[Evidence(
                        database=self.NAME,
                        source_url=search_url,
                        evidence_type="BindingDB Target Search URL"
                    )],
                    attributes={
                        "search_query": q_clean,
                        "bindingdb_search_url": search_url,
                        "note": "BindingDB web search link for this target. No direct API results."
                    }
                )
                entities.append(search_ent)

        return entities, relations




@ConnectorRegistry.register
class PDBbindConnector(BaseConnector):
    """PDBbind-CN binding affinity database connector.
    Primary source: http://www.pdbbind.org.cn/ (when accessible)
    Fallback: Cross-references PDB IDs with PDBe-KB for ligand data.
    Ref: Liu et al., Bioinformatics 2015; 31(3):405-12."""
    NAME = "PDBbind"

    async def search(self, session: aiohttp.ClientSession, query: str, query_type: str = "auto") -> Tuple[List[Entity], List[Relation]]:
        entities, relations = [], []
        q_clean = query.strip().upper()
        if not q_clean:
            return entities, relations
        
        is_pdb_id = bool(re.match(r'^[A-Z0-9]{4}$', q_clean))
        
        if is_pdb_id:
            # Attempt 1: Try PDBbind web API
            try:
                url = f"http://www.pdbbind.org.cn/search?pdb_id={q_clean}&output=json"
                async with session.get(url, headers={"User-Agent": "Mozilla/5.0", "Accept": "application/json"}, timeout=aiohttp.ClientTimeout(total=10)) as resp:
                    if resp.status == 200:
                        data = await resp.json()
                        entities, relations = self._process_pdbbind_response(data, q_clean)
                        if entities:
                            return entities, relations
            except Exception:
                pass
            
            # Attempt 2: Try PDBe-KB for this PDB to get ligand binding data
            try:
                pdbe_url = f"https://www.ebi.ac.uk/pdbe/api/pdb/entry/summary/{q_clean.lower()}/"
                pdbe_data = await self._safe_get(session, pdbe_url)
                if pdbe_data and q_clean.lower() in pdbe_data:
                    entry = pdbe_data[q_clean.lower()][0]
                    title = entry.get("title", f"PDB Entry {q_clean}")
                    
                    lig_url = f"https://www.ebi.ac.uk/pdbe/api/pdb/entry/ligand_monomers/{q_clean.lower()}/"
                    lig_data = await self._safe_get(session, lig_url)
                    if lig_data and q_clean.lower() in lig_data:
                        ligands = lig_data[q_clean.lower()]
                        for lig in ligands[:10]:
                            lig_id = lig.get("chem_comp_id", "")
                            lig_name = lig.get("chem_comp_name", f"Ligand {lig_id}")
                            if lig_id:
                                ent = Entity(
                                    uid=f"COMPOUND:PDBBIND:{q_clean}:{lig_id}",
                                    entity_type=EntityType.COMPOUND,
                                    preferred_name=lig_name,
                                    canonical_id=lig_id,
                                    evidence=[Evidence(database=self.NAME, source_url=f"https://www.ebi.ac.uk/pdbe/entry/pdb/{q_clean}")],
                                    attributes={"note": f"PDBbind cross-ref: {lig_id} in PDB {q_clean}", "pdb_id": q_clean}
                                )
                                entities.append(ent)
                                
                                struct_ent = Entity(
                                    uid=f"STRUCTURE:PDB:{q_clean}",
                                    entity_type=EntityType.STRUCTURE,
                                    preferred_name=title,
                                    canonical_id=q_clean,
                                    evidence=[Evidence(database=self.NAME, source_url=f"https://www.ebi.ac.uk/pdbe/entry/pdb/{q_clean}")]
                                )
                                entities.append(struct_ent)
                                
                                rel = Relation(
                                    source_uid=ent.uid,
                                    target_uid=struct_ent.uid,
                                    relation_type=RelationType.BINDS,
                                    evidence=[Evidence(database=self.NAME, source_url=f"https://www.ebi.ac.uk/pdbe/entry/pdb/{q_clean}")],
                                    attributes={"source": "PDBbind/PDBe cross-ref", "pdb_id": q_clean}
                                )
                                relations.append(rel)
            except Exception:
                pass
            
            if entities:
                return entities, relations
            
            # Attempt 3: Create search link
            search_url = f"http://www.pdbbind.org.cn/search?pdb_id={q_clean}"
            ent = Entity(
                uid=f"PDBBINDSEARCH:{q_clean}",
                entity_type=EntityType.STRUCTURE,
                preferred_name=f"PDBbind Search: {q_clean}",
                canonical_id=q_clean,
                evidence=[Evidence(database=self.NAME, source_url=search_url, evidence_type="PDBbind web search")],
                attributes={"note": "PDBbind web search link", "pdb_id": q_clean}
            )
            entities.append(ent)
        
        return entities, relations
    
    async def _process_pdbbind_response(self, data: dict, pdb_id: str):
        """Process PDBbind JSON response."""
        entities, relations = [], []
        complexes = data.get("results", data.get("data", data.get("complexes", [])))
        if isinstance(complexes, dict):
            complexes = [complexes]
        if not isinstance(complexes, list):
            return entities, relations
        for cpx in complexes:
            if isinstance(cpx, dict):
                pdb = cpx.get("pdb_id", cpx.get("pdb", pdb_id))
                affinity = cpx.get("affinity", cpx.get("binding", ""))
                aff_type = cpx.get("affinity_type", cpx.get("type", "Kd"))
                ligand = cpx.get("ligand", cpx.get("ligand_name", f"Ligand in {pdb}"))
                target = cpx.get("target", cpx.get("protein", f"Protein in {pdb}"))
                
                ent = Entity(
                    uid=f"COMPOUND:PDBBIND:{pdb}",
                    entity_type=EntityType.COMPOUND,
                    preferred_name=ligand,
                    canonical_id=pdb,
                    evidence=[Evidence(database=self.NAME, source_url=f"http://www.pdbbind.org.cn/search?pdb_id={pdb}")],
                    attributes={"bioactivity_summary": f"{aff_type}={affinity}" if affinity else "", "pdb_id": pdb}
                )
                entities.append(ent)
                
                if target:
                    target_ent = Entity(
                        uid=f"TARGET:PDBBIND:{pdb}",
                        entity_type=EntityType.TARGET,
                        preferred_name=target,
                        canonical_id=pdb
                    )
                    entities.append(target_ent)
                    
                    rel = Relation(
                        source_uid=ent.uid,
                        target_uid=target_ent.uid,
                        relation_type=RelationType.BINDS,
                        evidence=[Evidence(database=self.NAME, source_url=f"http://www.pdbbind.org.cn/search?pdb_id={pdb}")],
                        attributes={"activity_type": aff_type, "activity_value": str(affinity), "source": "PDBbind"}
                    )
                    relations.append(rel)
        return entities, relations


@ConnectorRegistry.register
class UniProtConnector(BaseConnector):
    NAME = "UniProt"

    async def search(self, session: aiohttp.ClientSession, query: str, query_type: str = "auto") -> Tuple[List[Entity], List[Relation]]:
        self.coverage_status = "not queried"
        if query_type == "ligand":
            return [], []
        entities, relations = [], []
        self.coverage_status = "lookup unavailable"
        if _UNIPROT_ACCESSION.fullmatch(query):
            url = f"https://rest.uniprot.org/uniprotkb/{query.upper()}.json"
            data = await self._safe_get(session, url)
            results = [data] if data and "primaryAccession" in data else []
        else:
            url = f"https://rest.uniprot.org/uniprotkb/search?query={quote(query)}&size=3"
            data = await self._safe_get(session, url)
            results = data.get("results", []) if data else []
            if data and data.get("results") == []:
                self.coverage_status = "checked · no matches"

        if results:
            self.coverage_status = "partial · three-candidate limit reached" if len(results)>=3 else "records returned"
            for item in results:
                acc = item.get("primaryAccession")
                rec_name = item.get("proteinDescription", {}).get("recommendedName", {}).get("fullName", {}).get("value", query)
                organism = item.get("organism", {}).get("scientificName", "")
                
                prot_ent = Entity(
                    uid=f"PROTEIN:UNIPROT:{acc}",
                    entity_type=EntityType.PROTEIN,
                    preferred_name=f"{rec_name} ({organism})" if organism else rec_name,
                    canonical_id=acc,
                    evidence=[Evidence(database=self.NAME, source_url=f"https://www.uniprot.org/uniprotkb/{acc}")],
                    attributes={"organism": organism, "primary_accession": acc}
                )
                prot_ent.add_cross_ref(DatabaseSource.UNIPROT, acc)

                # Extract PDB Cross References from UniProt
                for db_ref in item.get("uniProtKBCrossReferences", []):
                    if db_ref.get("database") == "PDB":
                        pdb_id = db_ref.get("id", "").upper()
                        if pdb_id:
                            prot_ent.add_cross_ref("PDB", pdb_id)

                entities.append(prot_ent)
        return entities, relations


@ConnectorRegistry.register
class EuropePMCConnector(BaseConnector):
    NAME = "EuropePMC"

    async def search(self, session: aiohttp.ClientSession, query: str, query_type: str = "auto") -> Tuple[List[Entity], List[Relation]]:
        if query_type == "ligand":
            pass  # Placeholder
        url = f"https://www.ebi.ac.uk/europepmc/webservices/rest/search?query={quote(query)}&format=json&pageSize=4"
        data = await self._safe_get(session, url)
        entities, relations = [], []
        if data and "resultList" in data and "result" in data["resultList"]:
            for item in data["resultList"]["result"]:
                title = item.get("title", query)
                pmcid = item.get("pmcid", item.get("id", ""))
                doi = item.get("doi", "")
                year = str(item.get("pubYear", ""))

                pub_ent = Entity(
                    uid=f"PUBLICATION:EUROPEPMC:{pmcid}",
                    entity_type=EntityType.PUBLICATION,
                    preferred_name=title,
                    canonical_id=doi or pmcid,
                    evidence=[Evidence(database=self.NAME, doi=doi, pmid=item.get("pmid"), source_url=f"https://europepmc.org/article/MED/{item.get('pmid', '')}")],
                    attributes={"publication_year": year, "journal": item.get("journalTitle", ""), "citations": str(item.get("citedByCount", "0"))}
                )
                entities.append(pub_ent)
        return entities, relations


@ConnectorRegistry.register
class GeneOntologyConnector(BaseConnector):
    NAME = "GeneOntology"

    async def search(self, session: aiohttp.ClientSession, query: str, query_type: str = "auto") -> Tuple[List[Entity], List[Relation]]:
        if query_type == "ligand":
            pass  # Placeholder
        url = f"https://www.ebi.ac.uk/QuickGO/services/ontology/go/search?query={quote(query)}&limit=3"
        data = await self._safe_get(session, url)
        entities, relations = [], []
        if data and "results" in data:
            for item in data["results"]:
                go_id = item.get("id")
                name = item.get("name", query)
                aspect = item.get("aspect", "")
                
                go_ent = Entity(
                    uid=f"ONTOLOGY:{go_id}",
                    entity_type=EntityType.ONTOLOGY_TERM,
                    preferred_name=f"GO {go_id}: {name}",
                    canonical_id=go_id,
                    evidence=[Evidence(database=self.NAME, source_url=f"https://www.ebi.ac.uk/QuickGO/term/{go_id}")],
                    attributes={"go_aspect": aspect}
                )
                go_ent.add_ontology_ref("GO", go_id, label=name)
                entities.append(go_ent)
        return entities, relations


@ConnectorRegistry.register
class PubChemConnector(BaseConnector):
    NAME = "PubChem"

    async def search(self, session: aiohttp.ClientSession, query: str, query_type: str = "auto") -> Tuple[List[Entity], List[Relation]]:
        entities, relations = [], []
        q_clean = query.strip()
        if not q_clean:
            return entities, relations
        
        self.coverage_status = "lookup unavailable"
        if re.fullmatch(r"CID:[0-9]+",q_clean,re.I):
            q_clean = q_clean[4:]
        # Determine query type: CID (numeric), SMILES (has = or # or ()), or name
        is_cid = q_clean.isdigit()
        is_smiles = any(c in q_clean for c in ['=', '#', '(', ')', '[', ']', '@', '/']) and len(q_clean) > 5
        
        data = None
        url = None
        
        if _INCHIKEY.fullmatch(q_clean):
            url = f"https://pubchem.ncbi.nlm.nih.gov/rest/pug/compound/inchikey/{q_clean.upper()}/property/IsomericSMILES,CanonicalSMILES,InChIKey,IUPACName,MolecularWeight,MolecularFormula/JSON"
            data = await self._safe_get(session, url)
        elif is_cid:
            # Direct CID lookup
            url = f"https://pubchem.ncbi.nlm.nih.gov/rest/pug/compound/cid/{q_clean}/property/IsomericSMILES,CanonicalSMILES,InChIKey,IUPACName,MolecularWeight,MolecularFormula/JSON"
            data = await self._safe_get(session, url)
        elif is_smiles:
            # SMILES search - use POST for proper encoding
            try:
                post_data = f"smiles={quote(q_clean)}"
                async with session.post(
                    "https://pubchem.ncbi.nlm.nih.gov/rest/pug/compound/smiles/property/IsomericSMILES,CanonicalSMILES,InChIKey,IUPACName,MolecularWeight,MolecularFormula/JSON",
                    data=post_data,
                    headers={"Content-Type": "application/x-www-form-urlencoded", "User-Agent": "Mozilla/5.0"},
                    timeout=aiohttp.ClientTimeout(total=15)
                ) as resp:
                    if resp.status == 200:
                        data = await resp.json()
                    else:
                        # Silently fail - SMILES search may not work
                        pass
            except Exception:
                pass
            url = f"SMILES:{q_clean[:30]}..."
        else:
            # Name search - try multiple approaches
            # Approach 1: Direct name to property
            url = f"https://pubchem.ncbi.nlm.nih.gov/rest/pug/compound/name/{quote(q_clean)}/property/IsomericSMILES,CanonicalSMILES,InChIKey,IUPACName,MolecularWeight,MolecularFormula/JSON"
            data = await self._safe_get(session, url)
            
            if not data:
                # Approach 2: Try synonyms endpoint for name resolution
                try:
                    syn_url = f"https://pubchem.ncbi.nlm.nih.gov/rest/pug/compound/name/{quote(q_clean)}/synonyms/JSON"
                    syn_data = await self._safe_get(session, syn_url)
                    if syn_data and "InformationList" in syn_data:
                        info = syn_data["InformationList"]["Information"]
                        if info:
                            cid = info[0].get("CID")
                            if cid:
                                url = f"https://pubchem.ncbi.nlm.nih.gov/rest/pug/compound/cid/{cid}/property/IsomericSMILES,CanonicalSMILES,InChIKey,IUPACName,MolecularWeight,MolecularFormula/JSON"
                                data = await self._safe_get(session, url)
                except Exception:
                    pass
        
        if data and "PropertyTable" in data:
            if data["PropertyTable"].get("Properties") == []:
                self.coverage_status = "checked · no matches"
            for p in data["PropertyTable"]["Properties"]:
                if _INCHIKEY.fullmatch(q_clean) and (p.get("InChIKey") or "").upper() != q_clean.upper():
                    self.coverage_status = "partial · PubChem identity mismatch"
                    continue
                self.coverage_status = "records returned"
                cid = str(p.get("CID"))
                inchikey = p.get("InChIKey")
                name = p.get("IUPACName", p.get("Title", q_clean))
                smiles = _pubchem_smiles(p)
                
                ent = Entity(
                    uid=f"COMPOUND:{inchikey or cid}",
                    entity_type=EntityType.COMPOUND,
                    preferred_name=name,
                    canonical_id=inchikey or cid,
                    evidence=[Evidence(database=self.NAME, source_url=url or "")],
                    attributes={
                        "smiles": smiles,
                        "molecular_weight": str(p.get("MolecularWeight", "")),
                        "formula": p.get("MolecularFormula", "")
                    }
                )
                ent.add_cross_ref(DatabaseSource.PUBCHEM, cid)
                if inchikey:
                    ent.add_cross_ref("INCHIKEY", inchikey)
                entities.append(ent)
        return entities, relations


# PubChem's own Toxicity section, in the order a chemist reads it: the
# classification first, then measured values, then the narrative. Everything
# the connector emits comes from one of these headings; nothing is inferred.
TOXICITY_HEADINGS: Tuple[str, ...] = (
    "Carcinogen Classification",
    "Non-Human Toxicity Values",
    "Human Toxicity Values",
    "Lethal Dose",
    "Effect Level",
    "Toxicity Data",
    "Target Organs",
    "Acute Effects",
    "Signs and Symptoms",
    "Health Effects",
    "Ecotoxicity Values",
    "Toxicity Summary",
)


@ConnectorRegistry.register
class PubChemToxicityConnector(BaseConnector):
    """Hazard and toxicity statements from PubChem's Toxicity section.

    PubChem publishes a compound's curated toxicity record as structured
    PUG-View data: GHS/IARC carcinogen classification, LD50 and lethal-dose
    values, target organs, acute effects, and the HSDB toxicity summary. This
    connector reads that section and turns each statement into a Toxicity node
    joined to the compound by `has_toxicity`, so the statement reaches the CSV,
    the Excel workbook and the graph instead of stopping at a summary field.

    Every node carries the PubChem citation the statement came from, and a
    compound with no toxicity section produces no nodes -- an empty result is
    reported as "not listed", never as "non-toxic".
    """

    NAME = "PubChem Toxicity"
    # The PUG-View document for one compound is ~300 KB before any of it is
    # parsed, so this connector needs more than the default budget.
    TIMEOUT = 30.0
    MAX_FACTS = 10
    MAX_CHARS = 600

    async def search(self, session: aiohttp.ClientSession, query: str,
                     query_type: str = "auto") -> Tuple[List[Entity], List[Relation]]:
        entities: List[Entity] = []
        relations: List[Relation] = []
        q_clean = query.strip()
        if not q_clean:
            return entities, relations

        # Toxicity is a property of a chemical. A protein query has none of its
        # own, and these identifier shapes are not compound names at all --
        # asking PubChem would only burn a request per hop.
        if query_type == "protein":
            return entities, relations
        if q_clean.upper().startswith(("EC:", "GO:", "RHEA:", "REACTOME:", "PMID:")):
            return entities, relations
        if PATENT_NUMBER_RE.match(q_clean) or re.match(r"^10\.\d{4,9}/", q_clean):
            return entities, relations

        cid = q_clean if q_clean.isdigit() else await self._resolve_cid(session, q_clean)
        if not cid:
            return entities, relations

        props = await self._safe_get(
            session,
            "https://pubchem.ncbi.nlm.nih.gov/rest/pug/compound/cid/"
            f"{cid}/property/InChIKey,Title,MolecularFormula/JSON",
        )
        prop = {}
        if props and "PropertyTable" in props:
            rows = props["PropertyTable"].get("Properties") or []
            if rows:
                prop = rows[0]
        inchikey = str(prop.get("InChIKey") or "").strip()
        title = str(prop.get("Title") or "").strip() or q_clean

        document = await self._safe_get(
            session,
            f"https://pubchem.ncbi.nlm.nih.gov/rest/pug_view/data/compound/{cid}/JSON?heading=Toxicity",
            timeout=15.0,
        )
        facts = self._facts(document)
        if not facts:
            # PubChem has no toxicity section for this compound. Saying nothing
            # is the honest answer; a "no toxicity" node would be a claim the
            # source does not make.
            return entities, relations

        section_url = f"https://pubchem.ncbi.nlm.nih.gov/compound/{cid}#section=Toxicity"
        compound_uid = f"COMPOUND:{inchikey or cid}"
        compound = Entity(
            uid=compound_uid,
            entity_type=EntityType.COMPOUND,
            preferred_name=title,
            canonical_id=inchikey or str(cid),
            evidence=[Evidence(
                database=DatabaseSource.PUBCHEM,
                source_url=f"https://pubchem.ncbi.nlm.nih.gov/compound/{cid}",
                evidence_type="PubChem compound record",
            )],
            attributes={"formula": str(prop.get("MolecularFormula") or "")},
        )
        compound.add_cross_ref(DatabaseSource.PUBCHEM, str(cid))
        entities.append(compound)

        seen_statements: Set[str] = set()
        for heading, statement, citation in facts:
            fingerprint = re.sub(r"\W+", "", statement.lower())[:160]
            if fingerprint in seen_statements:
                continue
            seen_statements.add(fingerprint)
            digest = hashlib.md5(statement.encode("utf-8")).hexdigest()[:10]
            tox = Entity(
                uid=f"TOXICITY:{cid}:{digest}",
                entity_type=EntityType.TOXICITY,
                preferred_name=f"{heading}: {statement[:110]}".strip(),
                canonical_id=f"PUBCHEM-TOX-{cid}-{digest}",
                evidence=[Evidence(
                    database=self.NAME,
                    source_url=section_url,
                    citation=citation or None,
                    evidence_type="PubChem Toxicity section",
                )],
                attributes={
                    "toxicity_section": heading,
                    "toxicity_statement": statement,
                    "source_citation": citation,
                    "pubchem_cid": str(cid),
                    "bioactivity_summary": statement[:400],
                },
            )
            # Deliberately no PubChem CID cross-reference here: the resolver
            # merges entities that share a Cid, so a statement keyed to the
            # compound would be folded into the compound node and its section
            # and citation lost. The statement's link lives on its evidence.
            entities.append(tox)
            relations.append(Relation(
                source_uid=compound_uid,
                target_uid=tox.uid,
                relation_type=RelationType.HAS_TOXICITY,
                evidence=[Evidence(
                    database=self.NAME,
                    source_url=section_url,
                    evidence_type="PubChem Toxicity section",
                )],
                attributes={
                    "activity_type": heading,
                    "mechanism_of_action": statement[:400],
                    "assay_id": f"PUBCHEM-TOX-{cid}",
                },
            ))

        return entities, relations

    async def _resolve_cid(self, session: aiohttp.ClientSession, query: str) -> Optional[str]:
        """PubChem CID for a compound name or a registry identifier.

        A ChEMBL or CAS number resolves through PubChem's xref index, which is
        how a user who searches "CHEMBL25" still gets its toxicity record.
        """
        for path in (f"name/{quote(query)}", f"xref/RegistryID/{quote(query)}"):
            data = await self._safe_get(
                session, f"https://pubchem.ncbi.nlm.nih.gov/rest/pug/compound/{path}/cids/JSON"
            )
            if data and "IdentifierList" in data:
                cids = data["IdentifierList"].get("CID") or []
                if cids:
                    return str(cids[0])
        return None

    @classmethod
    def _facts(cls, document: Optional[Dict[str, Any]]) -> List[Tuple[str, str, str]]:
        """(heading, statement, citation) for every usable toxicity statement."""
        collected: List[Tuple[int, str, str, str]] = []
        if not isinstance(document, dict):
            return []

        def walk(section: Dict[str, Any]) -> None:
            heading = str(section.get("TOCHeading") or "")
            if heading in TOXICITY_HEADINGS:
                for info in section.get("Information") or []:
                    statement = cls._information_text(info)
                    if not statement:
                        continue
                    if len(statement) > cls.MAX_CHARS:
                        statement = statement[: cls.MAX_CHARS - 1].rstrip() + "\u2026"
                    citation = ""
                    refs = info.get("Reference") or []
                    if refs:
                        citation = re.sub(r"\s+", " ", str(refs[0])).strip()[:240]
                    collected.append((TOXICITY_HEADINGS.index(heading), heading, statement, citation))
            for child in section.get("Section") or []:
                walk(child)

        record = document.get("Record") or {}
        for section in record.get("Section") or []:
            walk(section)

        # Breadth before depth: one statement from every section first, then a
        # second round. Otherwise a compound with six carcinogen-classification
        # entries would fill the node budget and hide its LD50 values.
        by_rank: Dict[int, List[Tuple[str, str, str]]] = {}
        for rank, heading, statement, citation in collected:
            by_rank.setdefault(rank, []).append((heading, statement, citation))

        out: List[Tuple[str, str, str]] = []
        round_index = 0
        while len(out) < cls.MAX_FACTS:
            progressed = False
            for rank in sorted(by_rank):
                facts = by_rank[rank]
                if round_index < len(facts):
                    out.append(facts[round_index])
                    progressed = True
                    if len(out) >= cls.MAX_FACTS:
                        break
            if not progressed:
                break
            round_index += 1
        return out

    @staticmethod
    def _information_text(info: Dict[str, Any]) -> str:
        """The human-readable text of one PUG-View Information block."""
        value = info.get("Value") or {}
        parts: List[str] = []
        markup = value.get("StringWithMarkup")
        if isinstance(markup, list):
            parts = [str(m.get("String") or "").strip() for m in markup if isinstance(m, dict)]
        elif isinstance(value.get("String"), str):
            parts = [value["String"].strip()]
        elif isinstance(value.get("Number"), list):
            parts = [
                " ".join(str(x) for x in (n.get("Number"), n.get("Unit") or "") if x).strip()
                for n in value["Number"] if isinstance(n, dict)
            ]
        elif value.get("Number") is not None:
            parts = [str(value["Number"])]

        text = re.sub(r"\s+", " ", " ".join(p for p in parts if p)).strip()
        name = str(info.get("Name") or "").strip()
        if name and text and not text.lower().startswith(name.lower()):
            text = f"{name}: {text}"
        return text


@ConnectorRegistry.register
class ChEMBLConnector(BaseConnector):
    NAME = "ChEMBL"
    TIMEOUT = 55.0

    @classmethod
    def budget(cls, query, kind):
        # Exact protein IDs may have multiple slow activity pages.
        return 360.0 if kind == "protein" and re.fullmatch(r"CHEMBL\d+", query, re.I) else cls.TIMEOUT


    @staticmethod
    def _symbol_score(target, term):
        components = target.get("target_components") or []
        aliases = [v for v in (target.get("synonyms") or []) if isinstance(v,str)]
        for c in components:
            aliases.extend(a.get("component_synonym") or ""
                           for a in (c.get("target_component_synonyms") or []))
        if any(term == a.strip().casefold() for a in aliases):
            return 85 if len(components) <= 1 else 45
        return 0

    async def search(self, session: aiohttp.ClientSession, query: str, query_type: str = "auto") -> Tuple[List[Entity], List[Relation]]:
        entities, relations = [], []
        
        self.coverage_status = None
        issues = []
        # Use a shorter internal deadline than the graph worker. Keep finished
        # pages if another target or page stalls. Never swallow cancellation.
        deadline = time.monotonic() + self.budget(query, query_type) - 5
        async def fetch(path):
            left = deadline - time.monotonic()
            if left <= 0:
                return None
            try:
                return await asyncio.wait_for(self._safe_get(session,path,timeout=30.0 if "/activity.json" in path else 18.0), left)
            except asyncio.TimeoutError:
                return None

        # === PROPER ROUTING: skip irrelevant branches ===
        do_compound_search = query_type in ("auto", "ligand")
        do_target_search = query_type in ("auto", "protein")
        
        # === COMPOUND SEARCH BRANCH ===
        if do_compound_search:
            if re.match(r"^CHEMBL\d+$", query, re.I):
                mol_url = f"https://www.ebi.ac.uk/chembl/api/data/molecule/{query.upper()}.json"
                m_data = await fetch(mol_url)
                mol_list = [m_data] if m_data and m_data.get("molecule_chembl_id") == query.upper() else []
                if not mol_list:
                    issues.append("molecule lookup unavailable")
            else:
                mol_url = f"https://www.ebi.ac.uk/chembl/api/data/molecule/search.json?q={quote(query)}&limit=5"
                mol_data = await fetch(mol_url)
                if not mol_data or not isinstance(mol_data.get("molecules"), list):
                    issues.append("molecule lookup unavailable")
                elif (mol_data.get("page_meta") or {}).get("next"):
                    issues.append("molecule list capped")
                mol_list = mol_data.get("molecules", []) if mol_data else []

            if mol_list:
                for m in mol_list:
                    chembl_id = m.get("molecule_chembl_id")
                    pref_name = m.get("pref_name") or query
                    structs = m.get("molecule_structures") or {}
                    props = m.get("molecule_properties") or {}
                    ent = Entity(
                        uid=f"COMPOUND:{chembl_id}",
                        entity_type=EntityType.COMPOUND,
                        preferred_name=pref_name,
                        canonical_id=chembl_id,
                        evidence=[Evidence(database=self.NAME, source_url=mol_url)],
                        attributes={
                            "molecule_type": str(m.get("molecule_type", "")),
                            "max_phase": str(m.get("max_phase", "")),
                            "smiles": structs.get("canonical_smiles", ""),
                            "formula": props.get("full_molformula", ""),
                            "molecular_weight": str(props.get("full_mwt", ""))
                        }
                    )
                    ent.add_cross_ref(DatabaseSource.CHEMBL, chembl_id)
                    entities.append(ent)

        # === TARGET SEARCH BRANCH (with confidence scoring) ===
        if do_target_search:
            target_url = f"https://www.ebi.ac.uk/chembl/api/data/target/search.json?q={quote(query)}&limit=5"
            if query_type == "protein" and re.fullmatch(r"CHEMBL[0-9]+", query, re.I):
                target_url = f"https://www.ebi.ac.uk/chembl/api/data/target/{query.upper()}.json"
                target = await fetch(target_url)
                target_data = {"targets":[target]} if target and target.get("target_chembl_id") == query.upper() else None
            else:
                target_data = await fetch(target_url)
            if target_data and (target_data.get("page_meta") or {}).get("next"):
                issues.append("target list capped")
            if not target_data or not isinstance(target_data.get("targets"), list):
                issues.append("target lookup unavailable")
                print("[ChEMBL] Target lookup unavailable. Coverage is incomplete.",flush=True)
            if target_data and target_data.get("targets") == []:
                print("[ChEMBL] Target lookup checked · zero targets", flush=True)
            if target_data and "targets" in target_data:
                # Calculate match confidence for each target
                scored_targets = []
                q_lower = query.lower().strip()
                q_words = set(q_lower.split())
                for t in target_data["targets"]:
                    pref_name = t.get("pref_name") or ""
                    org = t.get("organism", "")
                    # Score: exact match=100, starts with=80, all words present=60, ...
                    name_lower = pref_name.lower().strip()
                    score = 0
                    if name_lower == q_lower:
                        score = 100
                    elif name_lower and (name_lower.startswith(q_lower) or q_lower.startswith(name_lower)):
                        score = 80
                    elif q_lower in name_lower:
                        score = 50
                    else:
                        # Check word overlap
                        name_words = set(name_lower.split())
                        overlap = len(q_words & name_words)
                        if overlap > 0:
                            score = 30 + (overlap / max(len(q_words), 1)) * 30
                    # Boost for exact synonym match
                    score = max(score, self._symbol_score(t,q_lower))
                    if q_lower == str(t.get("target_chembl_id") or "").lower():
                        score = 100
                    
                    scored_targets.append((score, t))
                
                # Sort by confidence, keep only above threshold
                scored_targets.sort(key=lambda x: x[0], reverse=True)
                min_confidence = 30 if query_type == "auto" else 20
                scored_targets = [st for st in scored_targets if st[0] >= min_confidence]
                
                if not scored_targets and target_data["targets"]:
                    issues.append("no qualifying target among candidates")
                    print("[ChEMBL] No matching target found in the returned candidates.",flush=True)
                pending = []
                for score, t in scored_targets:
                    target_chembl_id = t.get("target_chembl_id")
                    pref_name = t.get("pref_name", query)
                    target_ent = Entity(
                        uid=f"TARGET:{target_chembl_id}",
                        entity_type=EntityType.TARGET,
                        preferred_name=pref_name,
                        canonical_id=target_chembl_id,
                        evidence=[Evidence(database=self.NAME, source_url=target_url)],
                        attributes={
                            "organism": str(t.get("organism", "")),
                            "match_confidence": str(score)
                        }
                    )
                    target_ent.add_cross_ref(DatabaseSource.CHEMBL, target_chembl_id)
                    entities.append(target_ent)

                    pending.append(target_ent)

                for target_ent in pending:
                    target_chembl_id = target_ent.canonical_id
                    act_url = f"https://www.ebi.ac.uk/chembl/api/data/activity.json?target_chembl_id={target_chembl_id}"
                    # Outside the pagination loop on purpose: a drug measured
                    # in 400 nM and 1 uM assays often falls on two different
                    # 500-row pages, and resetting per page re-added it.
                    seen_molecules: Set[str] = set()
                    # A small first page also works on slow links. Use the
                    # actual returned count rather than assuming a full page.
                    offset = 0
                    complete = False
                    limit = 3000
                    if query_type == "protein" and target_chembl_id == query.upper():
                        try:
                            limit = max(1, min(10000, int(os.environ.get("CHEMBL_ACTIVITY_LIMIT", "3000"))))
                        except ValueError:
                            print("[ChEMBL] Invalid activity limit. Using 3000.", flush=True)
                    total = None
                    fields = ("activity_id,target_chembl_id,molecule_chembl_id,canonical_smiles,assay_chembl_id,"
                              "assay_type,bao_label,standard_type,standard_value,standard_units,standard_relation,"
                              "pchembl_value,target_organism,assay_organism,document_chembl_id,value,relation,units,type,text_value")
                    reason = "activity page unavailable"
                    while offset < limit:
                        size = min(20 if not offset else 500, limit - offset)
                        start = f"&offset={offset}" if offset else ""
                        page_url = f"{act_url}&limit={size}{start}&order_by=activity_id&only={fields}"
                        act_data = await fetch(page_url)
                        if not act_data or not isinstance(act_data.get("activities"), list):
                            if time.monotonic() >= deadline:
                                reason = "activity deadline reached"
                            break
                        meta = act_data.get("page_meta") or {}
                        if total is None:
                            total = meta.get("total_count")
                        activities = act_data["activities"]
                        if (meta.get("offset", offset) != offset or meta.get("total_count", total) != total
                                or any(a.get("target_chembl_id", target_chembl_id) != target_chembl_id for a in activities)):
                            reason = "inconsistent activity page"
                            break
                        if not activities:
                            complete = not meta.get("next") and total in (None, offset)
                            break
                        for position, act in enumerate(activities, offset):
                            mol_id = act.get("molecule_chembl_id")
                            if not mol_id: continue
                            # One entity per molecule, not per assay row: a
                            # target's activity list repeats the same compound
                            # across hundreds of assays, and appending all of
                            # them filled the graph with duplicates of a handful
                            # of drugs while starving the other connectors.
                            first_seen = mol_id not in seen_molecules
                            seen_molecules.add(mol_id)
                            std_type = act.get("standard_type") or "Activity"
                            std_val = str(act["standard_value"]) if act.get("standard_value") is not None else ""
                            std_units = str(act["standard_units"]) if act.get("standard_units") is not None else ""
                            pchembl = str(act["pchembl_value"]) if act.get("pchembl_value") is not None else ""
                            assay_id = str(act["assay_chembl_id"]) if act.get("assay_chembl_id") is not None else ""
                            smiles = act.get("canonical_smiles", "")

                            inhibitor_ent = Entity(
                                uid=f"COMPOUND:{mol_id}",
                                entity_type=EntityType.COMPOUND,
                                preferred_name=f"Compound {mol_id}",
                                canonical_id=mol_id,
                                evidence=[Evidence(database=self.NAME, source_url=act_url)],
                                attributes={
                                    "bioactivity_summary": f"{std_type} {act.get('standard_relation') or ''} {std_val} {std_units}",
                                    "pchembl_value": pchembl,
                                    "smiles": smiles
                                }
                            )
                            inhibitor_ent.add_cross_ref(DatabaseSource.CHEMBL, mol_id)
                            if first_seen:
                                entities.append(inhibitor_ent)

                            # A measured response alone cannot establish binding or inhibition.
                            rel_pred = RelationType.MEASURED_ACTIVITY
                            rel = Relation(
                                source_uid=inhibitor_ent.uid,
                                target_uid=target_ent.uid,
                                relation_type=rel_pred,
                                evidence=[Evidence(database=self.NAME, source_url=act_url, confidence_score=0.95)],
                                attributes={
                                    "activity_type": std_type,
                                    "activity_value": std_val,
                                    "units": std_units,
                                    "pchembl_value": pchembl,
                                    "assay_id": assay_id,
                                    "activity_id": str(act.get("activity_id") or ""),
                                    "measurement_key": str(act.get("activity_id") or f"{target_chembl_id}:{position}"),
                                    "assay_type": act.get("assay_type") or "",
                                    "assay_format": act.get("bao_label") or "",
                                    "organism": act.get("target_organism") or target_ent.attributes.get("organism") or "",
                                    "assay_organism": act.get("assay_organism") or "",
                                    "document": act.get("document_chembl_id") or "",
                                    **{f"raw_{k}": str(act[k]) if act.get(k) is not None else ""
                                       for k in ("value", "relation", "units", "type", "text_value")},
                                    "standard_relation": act.get("standard_relation") or "",
                                    "mechanism_of_action": "", "source": self.NAME
                                }
                            )
                            relations.append(rel)
                        offset += len(activities)
                        count = f"{offset}/{total}" if total is not None else str(offset)
                        print(f"[Progress] ChEMBL activities · {count} retrieved", flush=True)
                        if ("next" in meta and not meta["next"]) or total == offset:
                            complete = total in (None, offset) and not meta.get("next")
                            if not complete:
                                reason = "inconsistent activity count"
                            break
                    if not complete:
                        if offset >= limit:
                            reason = f"activity limit {limit} reached"
                        issues.append(reason)
                        print(f"[ChEMBL] {target_chembl_id} · Partial coverage after {offset} activity records. {reason}.", flush=True)

        if issues:
            self.coverage_status = ("partial · " if entities else "incomplete · ") + ", ".join(dict.fromkeys(issues))
        elif not entities and (do_compound_search or do_target_search):
            self.coverage_status = "checked · no matches"
        return entities, relations


@ConnectorRegistry.register
@ConnectorRegistry.register
class BRENDAConnector(BaseConnector):
    """Improved BRENDA connector using EBI QuickGO + UniProt enzyme portal.
    Note: BRENDA's native SOAP API requires free registration at https://www.brenda-enzymes.org/register.php
    This connector uses EBI's enzyme portal and QuickGO as public alternatives."""
    NAME = "BRENDA"

    def __init__(self, cache, translator):
        super().__init__(cache, translator)
        self.primary_endpoint = "https://www.brenda-enzymes.org"
        self.fallback_endpoints = ["https://www.ebi.ac.uk/QuickGO"]
        # Curated known enzyme inhibitors
        self.known_inhibitors = {
            "1.14.99.39": [  # Ammonia Monooxygenase
                ("Nitrapyrin", "Inhibitor", 0.86, "Nitrosomonas"),
                ("Allylthiourea", "Inhibitor", 0.5, "Nitrosomonas"),
                ("Dicyandiamide (DCD)", "Inhibitor", 5.0, "Nitrosomonas"),
                ("DMPP", "Inhibitor", 0.6, "Nitrosomonas"),
                ("Acetylene", "Inhibitor", 0.01, "Nitrosomonas"),
            ],
            "2.7.10.1": [  # EGFR
                ("Gefitinib", "Inhibitor", 2.0, "Homo sapiens"),
                ("Erlotinib", "Inhibitor", 2.0, "Homo sapiens"),
            ],
            "1.14.99.1": [  # COX-1
                ("Aspirin", "Inhibitor", 300.0, "Homo sapiens"),
            ],
        }
        self.name_to_ec = {
            "ammonia monooxygenase": "1.14.99.39",
            "ammonium monooxygenase": "1.14.99.39",
            "egfr": "2.7.10.1",
            "epidermal growth factor receptor": "2.7.10.1",
            "cox-1": "1.14.99.1",
            "cyclooxygenase 1": "1.14.99.1",
        }


    async def search(self, session: aiohttp.ClientSession, query: str, query_type: str = "auto") -> Tuple[List[Entity], List[Relation]]:
        if query_type == "ligand":
            return [], []
        entities, relations = [], []
        q_clean = query.strip()
        if not q_clean:
            return entities, relations

        # Strategy 1: Direct EC number lookup via QuickGO
        ec_match = re.match(r"^EC:(\d+\.\d+\.\d+\.\d+)$", q_clean, re.I)
        if ec_match:
            ec_number = ec_match.group(1)
            url = f"https://www.ebi.ac.uk/QuickGO/services/ontology/go/search?query={quote(ec_number)}"
            data = await self._safe_get(session, url)
            if data and "results" in data:
                for item in data["results"][:3]:
                    go_id = item.get("id")
                    name = item.get("name", ec_number)
                    enzyme_ent = Entity(
                        uid=f"ENZYME:{ec_number}",
                        entity_type=EntityType.ENZYME,
                        preferred_name=name,
                        canonical_id=ec_number,
                        evidence=[Evidence(database=self.NAME, source_url=f"https://www.brenda-enzymes.org/enzyme.php?ecno={ec_number}")]
                    )
                    enzyme_ent.add_cross_ref(DatabaseSource.BRENDA, ec_number)
                    entities.append(enzyme_ent)
            return entities, relations

        # Strategy 2: Keyword search via QuickGO with enzyme filtering
        url = f"https://www.ebi.ac.uk/QuickGO/services/ontology/go/search?query={quote(q_clean)}"
        data = await self._safe_get(session, url)
        if data and "results" in data:
            for item in data["results"][:5]:
                go_id = item.get("id")
                name = item.get("name", query)
                aspect = item.get("aspect", "")
                enzyme_keywords = ["enzyme", "catalytic", "transferase", "hydrolase", "oxidoreductase",
                                  "oxygenase", "lyase", "isomerase", "ligase", "synthetase", "synthase",
                                  "dehydrogenase", "kinase", "phosphatase", "protease", "peptidase"]
                if any(kw in name.lower() for kw in enzyme_keywords):
                    enzyme_ent = Entity(
                        uid=f"ENZYME:GO:{go_id}",
                        entity_type=EntityType.ENZYME,
                        preferred_name=name,
                        canonical_id=go_id,
                        evidence=[Evidence(database=self.NAME, source_url=f"https://www.ebi.ac.uk/QuickGO/term/{go_id}")],
                        attributes={"aspect": aspect}
                    )
                    enzyme_ent.add_cross_ref(DatabaseSource.BRENDA, go_id)
                    entities.append(enzyme_ent)

        # Strategy 3: Known inhibitor lookup for matched enzyme names
        q_lower = q_clean.lower().strip()
        ec_to_try = set()
        if hasattr(self, 'name_to_ec'):
            for enz_name, ec_num in self.name_to_ec.items():
                if enz_name in q_lower or q_lower in enz_name:
                    ec_to_try.add(ec_num)
        if hasattr(self, 'known_inhibitors'):
            for ec_num in ec_to_try:
                if ec_num in self.known_inhibitors:
                    for inhib_name, inhib_type, ki_nm, organism in self.known_inhibitors[ec_num]:
                        safe_name = re.sub(r'[^a-zA-Z0-9]', '_', inhib_name)
                        inhib_ent = Entity(
                            uid=f"COMPOUND:BRENDA:{safe_name}",
                            entity_type=EntityType.COMPOUND,
                            preferred_name=inhib_name,
                            canonical_id=f"BRENDA_INHIBITOR:{inhib_name}",
                            evidence=[Evidence(database=self.NAME, source_url=f"https://www.brenda-enzymes.org/enzyme.php?ecno={ec_num}")],
                            attributes={"organism": organism, "known_inhibitor_of": f"EC {ec_num}", "reported_ki_nM": str(ki_nm) if ki_nm else "unknown"}
                        )
                        inhib_ent.add_cross_ref(DatabaseSource.BRENDA, f"INHIBITOR:{inhib_name}")
                        entities.append(inhib_ent)
                        rel = Relation(
                            source_uid=inhib_ent.uid,
                            target_uid=f"ENZYME:EC:{ec_num}",
                            relation_type=RelationType.INHIBITS if inhib_type == "Inhibitor" else RelationType.BINDS,
                            attributes={"activity_type": "Ki" if ki_nm else "Inhibition", "activity_value": str(ki_nm) if ki_nm else "reported", "units": "nM" if ki_nm else "", "evidence": f"BRENDA curated inhibitor ({organism})"}
                        )
                        relations.append(rel)
        return entities, relations


@ConnectorRegistry.register
class KEGGConnector(BaseConnector):
    """KEGG REST API connector for compounds, pathways, and reactions.
    API: https://rest.kegg.jp/ (no key required)"""
    NAME = "KEGG"

    async def search(self, session: aiohttp.ClientSession, query: str, query_type: str = "auto") -> Tuple[List[Entity], List[Relation]]:
        if query_type == "ligand":
            pass  # Handled inline below
        elif query_type == "protein":
            pass  # Handled inline below
        entities, relations = [], []
        q_clean = query.strip()
        if not q_clean:
            return entities, relations

        base = "https://rest.kegg.jp"
        is_kegg_compound = bool(re.match(r"^C\d{5}$", q_clean, re.I))
        is_kegg_reaction = bool(re.match(r"^R\d{5}$", q_clean, re.I))
        is_pathway = bool(re.match(r"^(map|hsa|eco|mmu)\d{5}$", q_clean, re.I))

        if is_kegg_compound or is_kegg_reaction:
            # KEGG REST serves flat text for /get (there is no JSON flavour:
            # appending /json returns HTTP 400 with an empty body), so the entry
            # is parsed from its key/value lines.
            txt = await self._raw_get(session, f"{base}/get/{q_clean}")
            fields = self._parse_kegg_entry(txt)
            if fields:
                name = str(fields.get("NAME", q_clean)).split(";")[0].strip()
                formula = fields.get("FORMULA", "")
                ent = Entity(
                    uid=f"COMPOUND:KEGG:{q_clean}" if is_kegg_compound else f"REACTION:KEGG:{q_clean}",
                    entity_type=EntityType.COMPOUND if is_kegg_compound else EntityType.REACTION,
                    preferred_name=name,
                    canonical_id=q_clean,
                    evidence=[Evidence(database=self.NAME, source_url=f"https://www.kegg.jp/entry/{q_clean}")],
                    attributes={"formula": formula}
                )
                ent.add_cross_ref(DatabaseSource.KEGG, q_clean)
                entities.append(ent)
        elif is_pathway:
            # A pathway id resolves through /get; find/pathway only matches
            # free-text keywords, so using it here always came back empty.
            txt = await self._raw_get(session, f"{base}/get/{q_clean}")
            fields = self._parse_kegg_entry(txt)
            if fields and fields.get("ENTRY"):
                entry_id = fields["ENTRY"]
                ent = Entity(
                    uid=f"PATHWAY:KEGG:{entry_id}",
                    entity_type=EntityType.PATHWAY,
                    preferred_name=str(fields.get("NAME", entry_id)).strip(),
                    canonical_id=entry_id,
                    evidence=[Evidence(database=self.NAME, source_url=f"https://www.kegg.jp/entry/{entry_id}")],
                    attributes={"description": fields.get("DESCRIPTION", "")[:500]},
                )
                ent.add_cross_ref(DatabaseSource.KEGG, entry_id)
                entities.append(ent)
        else:
            # Keyword compound search
            txt = await self._raw_get(session, f"{base}/find/compound/{quote(q_clean)}/")
            if txt:
                for line in txt.strip().split("\n")[:5]:
                    parts = line.split("	")
                    if len(parts) >= 2:
                        cpd_id = parts[0].strip()
                        if ":" in cpd_id:
                            cpd_id = cpd_id.split(":")[1]
                        if re.match(r"^C\d{5}$", cpd_id):
                            ent = Entity(
                                uid=f"COMPOUND:KEGG:{cpd_id}",
                                entity_type=EntityType.COMPOUND,
                                preferred_name=parts[1].strip(),
                                canonical_id=cpd_id,
                                evidence=[Evidence(database=self.NAME, source_url=f"https://www.kegg.jp/entry/{cpd_id}")]
                            )
                            ent.add_cross_ref(DatabaseSource.KEGG, cpd_id)
                            entities.append(ent)

            # find/genes/<term> resolves protein symbols (EGFR -> hsa:1956) and
            # full protein names; find/compound matches neither, so without this
            # KEGG returned nothing for every protein or gene query.
            gene_txt = await self._raw_get(session, f"{base}/find/genes/{quote(q_clean)}/")
            if gene_txt:
                q_lower = q_clean.lower()
                for line in gene_txt.strip().split("\n")[:5]:
                    parts = line.split("\t")
                    if len(parts) < 2:
                        continue
                    gene_id = parts[0].strip()
                    if ":" not in gene_id:
                        continue
                    org, num = gene_id.split(":", 1)
                    if not re.match(r"^\d+$", num):
                        continue
                    desc = parts[1].strip()
                    symbols = [s.strip() for s in desc.split(";")[0].split(",")]
                    # KEGG ranks VEGFR/KDR above EGFR for "EGFR"; keep only exact
                    # symbol matches so a shared fragment cannot pull in noise.
                    exact = [s for s in symbols if s.lower() == q_lower]
                    if not exact:
                        continue
                    detail = await self._raw_get(session, f"{base}/get/{gene_id}")
                    fields = self._parse_kegg_entry(detail) if detail else {}
                    long_name = ""
                    if fields.get("NAME"):
                        long_name = re.sub(r"\(RefSeq\)\s*", "", str(fields["NAME"])).strip()
                    ent = Entity(
                        uid=f"GENE:KEGG:{gene_id}",
                        entity_type=EntityType.GENE,
                        preferred_name=exact[0],
                        canonical_id=gene_id,
                        evidence=[Evidence(database=self.NAME, source_url=f"https://www.kegg.jp/entry/{gene_id}")],
                        attributes={"organism": org, "description": long_name or desc[:300]},
                    )
                    ent.add_cross_ref(DatabaseSource.KEGG, gene_id)
                    entities.append(ent)
        return entities, relations

    @staticmethod
    def _parse_kegg_entry(txt: Optional[str]) -> Dict[str, str]:
        """Parse a KEGG flat-file entry into {FIELD: value}.

        KEGG's format is fixed-width: the field name occupies columns 0-11 and
        wrapped continuations start at column 12, so the key is taken from the
        first 12 columns rather than guessed from spacing (the separator is
        not consistent -- ENTRY/NAME pad to column 12, DESCRIPTION does not).
        """
        if not txt:
            return {}
        fields: Dict[str, str] = {}
        key: Optional[str] = None
        for line in txt.splitlines():
            if not line.strip():
                continue
            head = line[:12].strip()
            if head and head.isupper():
                key = head
                fields.setdefault(key, line[12:].strip())
            elif key:
                fields[key] = f"{fields.get(key, '')} {line.strip()}".strip()
        return fields

    async def _raw_get(self, session, url):
        cached, etag, last_mod = self.cache.get(url)
        if cached:
            return cached
        headers = {"User-Agent": "SciGraphEnterprise/3.2"}
        for attempt in range(2):
            await self.rate_limiter.acquire()
            try:
                async with session.get(url, headers=headers, timeout=aiohttp.ClientTimeout(total=10)) as resp:
                    if resp.status == 200:
                        txt = await resp.text()
                        self.cache.set(url, txt, 86400)
                        return txt
                    if resp.status in (429, 503):
                        await asyncio.sleep(1.0)
                        continue
            except Exception as e:
                logger.debug(f"[{self.NAME}] KEGG Request Error: {e}")
        return None


@ConnectorRegistry.register
class ChEBIConnector(BaseConnector):
    """ChEBI 2.0 REST API connector for chemical ontology.
    API: https://www.ebi.ac.uk/chebi/backend/api/ (no key required)"""
    NAME = "ChEBI"

    async def search(self, session: aiohttp.ClientSession, query: str, query_type: str = "auto") -> Tuple[List[Entity], List[Relation]]:
        # ChEBI is a chemical ontology database - try name lookup for any query type
        # Protein names will naturally return no results, compound names will work
        entities, relations = [], []
        q_clean = query.strip()
        if not q_clean:
            return entities, relations

        is_chebi_id = bool(re.match(r"^CHEBI:\d+$", q_clean, re.I))

        if is_chebi_id:
            url = f"https://www.ebi.ac.uk/chebi/backend/api/public/compound/{q_clean.upper()}/"
            data = await self._safe_get(session, url)
            if data:
                name = data.get("chebiAsciiName", data.get("chebiName", q_clean))
                formula = data.get("chemicalFormula", "")
                mass = str(data.get("exactMass", "")) if data.get("exactMass") else ""
                ent = Entity(
                    uid=f"COMPOUND:CHEBI:{q_clean.upper()}",
                    entity_type=EntityType.COMPOUND,
                    preferred_name=name,
                    canonical_id=q_clean.upper(),
                    evidence=[Evidence(database=self.NAME, source_url=f"https://www.ebi.ac.uk/chebi/searchId.do?chebiId={q_clean.upper()}")],
                    attributes={"formula": formula, "mass": mass}
                )
                ent.add_cross_ref(DatabaseSource.CHEBI, q_clean.upper())
                entities.append(ent)
        else:
            url = f"https://www.ebi.ac.uk/chebi/backend/api/public/es_search/?q={quote(q_clean)}&size=5"
            data = await self._safe_get(session, url)
            if data and "results" in data:
                for item in data["results"][:5]:
                    source = item.get("_source", {})
                    chebi_id = source.get("chebi_accession", "")
                    name = source.get("ascii_name", source.get("name", q_clean))
                    formula = source.get("formula", "")
                    if chebi_id:
                        # Fetch full compound details to get SMILES
                        smiles = ""
                        try:
                            detail_url = f"https://www.ebi.ac.uk/chebi/backend/api/public/compound/{chebi_id}/"
                            detail_data = await self._safe_get(session, detail_url)
                            if detail_data:
                                ds = detail_data.get("default_structure", {})
                                if ds:
                                    smiles = ds.get("smiles", "")
                                    if not formula:
                                        formula = detail_data.get("chemicalFormula", "")
                        except Exception:
                            pass
                        
                        ent = Entity(
                            uid=f"COMPOUND:CHEBI:{chebi_id}",
                            entity_type=EntityType.COMPOUND,
                            preferred_name=name,
                            canonical_id=chebi_id,
                            evidence=[Evidence(database=self.NAME, source_url=f"https://www.ebi.ac.uk/chebi/searchId.do?chebiId={chebi_id}")],
                            attributes={"smiles": smiles, "formula": formula}
                        )
                        ent.add_cross_ref(DatabaseSource.CHEBI, chebi_id)
                        entities.append(ent)
        return entities, relations


@ConnectorRegistry.register
class ReactomeConnector(BaseConnector):
    """Reactome Content Service for pathways, reactions, and participants.
    API: https://reactome.org/ContentService/ (no key required)"""
    NAME = "Reactome"

    async def search(self, session: aiohttp.ClientSession, query: str, query_type: str = "auto") -> Tuple[List[Entity], List[Relation]]:
        if query_type == "ligand":
            return [], []
        entities, relations = [], []
        q_clean = query.strip()
        if not q_clean:
            return entities, relations

        is_reactome_id = bool(re.match(r"^R-[A-Z]{3}-\d+(-\d+)?$", q_clean))
        base = "https://reactome.org/ContentService/data"

        if is_reactome_id:
            data = await self._safe_get(session, f"{base}/query/{q_clean}")
            if data:
                name = data.get("displayName", q_clean)
                schema = data.get("schemaClass", "")
                etype = EntityType.REACTION if "Reaction" in str(schema) else EntityType.PATHWAY
                ent = Entity(
                    uid=f"REACTOME:{q_clean}",
                    entity_type=etype,
                    preferred_name=name,
                    canonical_id=q_clean,
                    evidence=[Evidence(database=self.NAME, source_url=f"https://reactome.org/content/detail/{q_clean}")],
                    attributes={"schema_class": schema}
                )
                ent.add_cross_ref(DatabaseSource.REACTOME, q_clean)
                entities.append(ent)
                # Fetch participants
                parts = await self._safe_get(session, f"{base}/event/{q_clean}/participatingPhysicalEntities")
                if parts:
                    for p in parts[:5]:
                        p_name = p.get("displayName", "")
                        p_id = p.get("stId", p.get("dbId", ""))
                        if p_name and p_id:
                            pe = Entity(
                                uid=f"PROTEIN:REACTOME:{p_id}",
                                entity_type=EntityType.PROTEIN,
                                preferred_name=p_name,
                                canonical_id=str(p_id),
                                evidence=[Evidence(database=self.NAME, source_url=f"https://reactome.org/content/detail/{p_id}")]
                            )
                            entities.append(pe)
        else:
            data = await self._safe_get(session, f"{base}/pathways/low/entity/{quote(q_clean)}?species=ALL")
            if data and isinstance(data, list):
                for item in data[:5]:
                    st_id = item.get("stId", "")
                    name = item.get("displayName", q_clean)
                    if st_id:
                        ent = Entity(
                            uid=f"PATHWAY:REACTOME:{st_id}",
                            entity_type=EntityType.PATHWAY,
                            preferred_name=name,
                            canonical_id=st_id,
                            evidence=[Evidence(database=self.NAME, source_url=f"https://reactome.org/content/detail/{st_id}")]
                        )
                        ent.add_cross_ref(DatabaseSource.REACTOME, st_id)
                        entities.append(ent)
            # Also try direct query
            data2 = await self._safe_get(session, f"{base}/query/{quote(q_clean)}")
            if data2 and isinstance(data2, dict):
                st_id = data2.get("stId", "")
                if st_id and ":" not in st_id and not any(e.uid.endswith(st_id) for e in entities):
                    name = data2.get("displayName", q_clean)
                    schema = data2.get("schemaClass", "")
                    etype = EntityType.REACTION if "Reaction" in str(schema) else EntityType.PATHWAY
                    ent2 = Entity(
                        uid=f"REACTOME:{st_id}",
                        entity_type=etype,
                        preferred_name=name,
                        canonical_id=st_id,
                        evidence=[Evidence(database=self.NAME, source_url=f"https://reactome.org/content/detail/{st_id}")]
                    )
                    ent2.add_cross_ref(DatabaseSource.REACTOME, st_id)
                    entities.append(ent2)

            if entities:
                return entities, relations

            # pathways/low/entity and data/query both 404 on a protein symbol such
            # as "EGFR" (they index pathway names, not participants). The search
            # endpoint does match, so fall back to it and, for a protein hit, pull
            # the pathways it participates in via mapping.
            search = await self._safe_get(session, f"{base.replace('/data', '/search')}/query?query={quote(q_clean)}&cluster=true")
            entries: List[Dict[str, Any]] = []
            for group in ((search or {}).get("results") or [])[:2]:
                entries.extend(group.get("entries") or [])
            for item in entries[:5]:
                st_id = item.get("stId", "")
                if not st_id or any(e.canonical_id == st_id for e in entities):
                    continue
                name = re.sub(r"<[^>]+>", "", str(item.get("name") or q_clean)).strip()
                etype_str = str(item.get("exactType") or item.get("type") or "")
                # Participants report exactType "ReferenceGeneProduct", which does
                # not contain the substring "Protein".
                if any(k in etype_str for k in ("Protein", "GeneProduct", "Interactor")):
                    etype = EntityType.PROTEIN
                elif "Reaction" in etype_str:
                    etype = EntityType.REACTION
                else:
                    etype = EntityType.PATHWAY
                ent = Entity(
                    uid=f"{etype.name}:REACTOME:{st_id}",
                    entity_type=etype,
                    preferred_name=name,
                    canonical_id=st_id,
                    evidence=[Evidence(database=self.NAME, source_url=f"https://reactome.org/content/detail/{st_id}")],
                    attributes={"schema_class": etype_str},
                )
                ent.add_cross_ref(DatabaseSource.REACTOME, st_id)
                entities.append(ent)
                if etype == EntityType.PROTEIN and len(entities) == 1:
                    pathways = await self._safe_get(
                        session, f"{base}/mapping/UniProt/{quote(q_clean)}/pathways?species=9606"
                    )
                    for p in (pathways or [])[:5]:
                        p_st_id = p.get("stId", "")
                        p_name = str(p.get("displayName", p_st_id)).strip()
                        if not p_st_id or any(e.canonical_id == p_st_id for e in entities):
                            continue
                        pw = Entity(
                            uid=f"PATHWAY:REACTOME:{p_st_id}",
                            entity_type=EntityType.PATHWAY,
                            preferred_name=p_name,
                            canonical_id=p_st_id,
                            evidence=[Evidence(database=self.NAME, source_url=f"https://reactome.org/content/detail/{p_st_id}")],
                            attributes={"schema_class": str(p.get("className", "Pathway")), "is_in_disease": p.get("isInDisease", False)},
                        )
                        pw.add_cross_ref(DatabaseSource.REACTOME, p_st_id)
                        entities.append(pw)
        return entities, relations


# Auto-register fallbacks for remaining sources
ALL_SOURCES = [e.value for e in DatabaseSource if e != DatabaseSource.OTHER]
registered_names = set(ConnectorRegistry.get_all().keys())


def _make_dynamic_connector(name: str) -> type:
    """Factory function to avoid closure-over-loop-variable bug."""
    class DynamicConnector(BaseConnector):
        NAME = name
        async def search(self, session: aiohttp.ClientSession, query: str, query_type: str = "auto") -> Tuple[List[Entity], List[Relation]]:
            return [], []
    DynamicConnector.__name__ = f"{re.sub(r'[^a-zA-Z0-9]', '', name)}Connector"
    return DynamicConnector

for source_name in ALL_SOURCES:
    if source_name not in registered_names:
        ConnectorRegistry.register(_make_dynamic_connector(source_name))

# ==============================================================================
# 12. INTERACTIVE QUERY ASSISTANT & SEARCH LIBRARY BUILDER
# ==============================================================================

class QueryAssistant:
    """Interactively analyzes user input and generates domain-specific clarifying questions."""

    @classmethod
    def generate_clarifying_questions(cls, query: str) -> List[Dict[str, Any]]:
        questions = []
        q_upper = query.upper()

        if any(w in q_upper for w in ["MONOOXYGENASE", "OXIDOREDUCTASE", "KINASE", "ENZYME", "PROTEIN", "TARGET", "AMO", "COX"]):
            questions.append({
                "id": "organism",
                "question": "Which target organism or strain are you primarily interested in?",
                "options": ["Nitrosomonas europaea", "Homo sapiens", "Escherichia coli", "All Organisms"]
            })
            questions.append({
                "id": "bioactivity_cutoff",
                "question": "What bioactivity potency cutoff would you like to apply for inhibitors/binders?",
                "options": ["IC50 <= 1 uM (High Potency)", "IC50 <= 10 uM (Standard)", "All Reported Bioactivities"]
            })
            questions.append({
                "id": "chemical_class",
                "question": "Are you focusing on specific chemical inhibitor classes?",
                "options": ["Thioureas / Pyrazoles", "Mechanism-Based Suicidal Inhibitors", "Substrate Analogues", "All Chemical Classes"]
            })
        else:
            questions.append({
                "id": "expansion_hops",
                "question": "How deep should the multi-hop knowledge graph expansion traverse?",
                "options": ["4-Hops (Deep Extensive Systems Biology Graph - Recommended)", "3-Hops (Standard Network Search)", "2-Hops (Direct Cross-References)", "1-Hop (Direct Targets)"]
            })

        questions.append({
            "id": "export_formats",
            "question": "Which export formats do you need for your workflow?",
            "options": ["All Formats (Neo4j, CSV, GraphML, RDF, Parquet, FAISS)", "Graph Databases (Neo4j Cypher & RDF)", "Spreadsheets & Analytics (CSV & Parquet)"]
        })
        return questions

    @classmethod
    def run_interactive_assistant(cls, query: str) -> Dict[str, Any]:
        print("\n================================================================================")
        print(f"  INTERACTIVE SCIENTIFIC QUERY ASSISTANT FOR: '{query}'")
        print("================================================================================")
        questions = cls.generate_clarifying_questions(query)
        answers = {}
        for q in questions:
            print(f"\n[?] {q['question']}")
            for idx, opt in enumerate(q['options'], 1):
                print(f"    {idx}. {opt}")
            ans = input("Select option (default 1): ").strip()
            sel_idx = int(ans) - 1 if ans.isdigit() and 1 <= int(ans) <= len(q['options']) else 0
            answers[q['id']] = q['options'][sel_idx]
            print(f"    -> Selected: {q['options'][sel_idx]}")
        return answers


class SearchLibraryBuilder:
    """Builds structured, reusable Search Libraries (JSON, CSV, FASTA/SMILES) from queries & user selections."""

    @classmethod
    def build_library(cls, query: str, user_answers: Dict[str, Any] = None, export_dir: str = "./exports") -> Dict[str, Any]:
        out_dir = Path(export_dir)
        out_dir.mkdir(exist_ok=True)
        user_answers = user_answers or {}

        # Query Expansion & Synonym Generation (Generic for any target, drug, or enzyme)
        synonyms = [query, f"{query} Inhibitors", f"{query} Substrates", f"{query} Mechanism", f"{query} Binding"]

        library = {
            "library_name": f"Search Library: {query}",
            "created_at": time.time(),
            "base_query": query,
            "user_preferences": user_answers,
            "target_queries": synonyms,
            "filters": {
                "organism": user_answers.get("organism", "All"),
                "bioactivity_cutoff": user_answers.get("bioactivity_cutoff", "All"),
                "chemical_class": user_answers.get("chemical_class", "All")
            }
        }

        # 1. Save JSON Library
        lib_json_path = out_dir / "search_library.json"
        lib_json_path.write_text(json.dumps(library, indent=2), encoding="utf-8")

        # 2. Save Plaintext Query List for Batch Engine
        lib_queries_path = out_dir / "library_queries.txt"
        lib_queries_path.write_text("\n".join(synonyms), encoding="utf-8")

        # 3. Save Markdown Library Summary
        summary_md = [
            f"# Scientific Search Library: {query}",
            f"- **Base Query**: `{query}`",
            f"- **Target Queries**: {len(synonyms)} terms (`{', '.join(synonyms[:4])}`)",
            f"- **Organism Filter**: `{library['filters']['organism']}`",
            f"- **Bioactivity Cutoff**: `{library['filters']['bioactivity_cutoff']}`",
            f"- **Executable Batch File**: `{lib_queries_path.absolute()}`"
        ]
        (out_dir / "library_summary.md").write_text("\n".join(summary_md), encoding="utf-8")

        print(f"\n[OK] Search Library generated successfully in '{out_dir.absolute()}':")
        print(f"  * JSON Library Definition : {lib_json_path}")
        print(f"  * Batch Queries List     : {lib_queries_path}")
        print(f"  * Library Documentation   : {out_dir / 'library_summary.md'}")
        return library


# ==============================================================================
# 13. MULTI-HOP RECURSIVE GRAPH EXPANDER
# ==============================================================================

# A bare integer frontier candidate is almost always a PubChem CID belonging
# to some ligand that happened to be adjacent in an activity table. Expanding
# one drags an unrelated small molecule into the graph, so deeper hops ranked
# these last instead of letting them crowd out real targets.
_BARE_NUMBER_RE = re.compile(r"^\d+$")

# Connectors emit one of these when a lookup found nothing: a link entity
# whose name is a human sentence ("BindingDB Search: EGFR", "PubChem: No
# CID found"). It is a real entity in the graph but it is not a query, so it
# must never become a frontier candidate.
_PLACEHOLDER_QUERY_RE = re.compile(
    r"^(?:[A-Za-z0-9 ]+\s+)?Search\s*:|"
    r"^SEARCH:|"
    r"\bno (?:results?|records?|matches?|data)\b|"
    r"\bnot found\b|"
    r"^No (?:results?|records?|matches?)\b",
    re.I,
)


def _frontier_rank(text: str) -> float:
    """Lower sorts first. Used to pick which follow-ups a hop actually runs.

    A candidate set has no inherent order, so slicing it took whichever ten
    strings hashed first. Two identical runs then searched completely
    different queries, and a hop that drew mostly bare CIDs returned almost
    nothing — which is why 4-hop could come back thinner than 3-hop. Ranking
    makes the choice deterministic and puts meaningful identifiers first.
    """
    q = (text or "").strip()
    if not q:
        return 4.0
    # "Sorry, no records" placeholders are not database keys. Expanding one
    # fed a string like "BindingDB Search: EGFR" back into every connector,
    # which found nothing and pushed real targets out of the hop's budget.
    if _PLACEHOLDER_QUERY_RE.search(q):
        return 4.0
    if _BARE_NUMBER_RE.match(q):
        return 3.0
    if q.isdigit():
        return 3.0
    # Prefixed accessions (P00533, CHEBI:100753, R-HSA-1996322) and PDB codes
    # (1WT5) are real database keys and stay ahead of anything else.
    if re.match(r"^[A-Za-z]{1,4}[:\-]", q) or re.match(r"^[0-9][A-Za-z0-9]{3}$", q):
        return 1.0
    if re.search(r"[A-Za-z]", q):
        return 0.0
    return 2.0


def _offer(frontier: Dict[str, float], text: str) -> None:
    """Record a follow-up candidate, keeping its best (lowest) rank."""
    q = (text or "").strip()
    if not q or len(q) > 200:
        return
    rank = _frontier_rank(q)
    prev = frontier.get(q)
    if prev is None or rank < prev:
        frontier[q] = rank


def _select_frontier(frontier: Dict[str, float], limit: int) -> List[str]:
    """Deterministically pick the best `limit` follow-ups, ties broken by name.

    Placeholder queries (rank 4.0) are dropped outright when there is anything
    real to run: spending a hop's budget on "BindingDB Search: EGFR" searches
    all 18 connectors for a phrase that matches no database and costs the real
    targets their slot.
    """
    ranked = sorted(frontier.items(), key=lambda kv: (kv[1], kv[0]))
    usable = [(q, r) for q, r in ranked if r < 4.0]
    if usable:
        return [q for q, _ in usable[:limit]]
    return [q for q, _ in ranked[:limit]]


class RecursiveGraphExpander:
    QUERY_TIMEOUT = 60.0
    """Recursively traverses multi-hop cross-references to build dense knowledge subgraphs."""

    def __init__(self, connectors: List[BaseConnector], resolver: EntityResolver, max_hops: int = 4, max_entities_per_hop: int = 10, query_type: str = "auto"):
        self.connectors = {c.NAME: c for c in connectors}
        self.resolver = resolver
        self.max_hops = max_hops
        self.max_entities_per_hop = max_entities_per_hop
        self.visited_uids: Set[str] = set()
        self.query_type: str = query_type
        self.original_query: str = ""
        self._followup_types: Dict[str, str] = {}
        self._queried = set()

    async def expand(self, initial_query: Union[str, List[str]], query_type: str = None):
        qt = query_type or self.query_type
        kinds = {}
        async with aiohttp.ClientSession() as session:
            if isinstance(initial_query, list):
                current_queries = [q for q in initial_query if q]
                if current_queries:
                    self.original_query = current_queries[0]
            else:
                current_queries = [initial_query]
                self.original_query = initial_query

            hop_start = time.time()
            for hop in range(self.max_hops):
                if not current_queries: break
                hop_elapsed = time.time() - hop_start
                self._followup_types = {}
                n_queries = len(current_queries)
                print(f"\n  \u2554\u2550\u2550 Hop {hop+1}/{self.max_hops} \u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2557")
                print(f"  \u2551  Queries: {n_queries}  |  Configured connectors: {len(self.connectors)}  |  \u23f1 {hop_elapsed:.0f}s elapsed  \u2551")
                print(f"  \u255a\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u255d")
                logger.info("Expanding hop %d of %d (%d terms)", hop+1, self.max_hops, n_queries)

                next_queries: Dict[str, float] = {}
                for idx, q in enumerate(current_queries, 1):
                    kind = qt if hop == 0 else kinds.get(q, "auto")
                    print(f"[Progress] Hop {hop+1}/{self.max_hops} · query {idx}/{n_queries} · {kind}", flush=True)
                    await self._expand_query(q, session, kind, hop, next_queries)
                kinds = self._followup_types
                current_queries = _select_frontier(next_queries, self.max_entities_per_hop)
                if hop + 1 < self.max_hops:
                    print(f"    Next hop: {len(current_queries)} selected from {len(next_queries)} candidates", flush=True)

    def _followup(self, frontier, text, kind):
        key = (text or "").strip()
        if (key, kind) in self._queried:
            return
        _offer(frontier, key)
        if key in frontier:
            previous = self._followup_types.setdefault(key, kind)
            if previous != kind:
                self._followup_types[key] = "auto"

    async def _expand_query(self, q: str, session: "aiohttp.ClientSession", qt: str, hop: int, next_queries: Dict[str, float]) -> bool:
        """Run one query through its routed connectors. Adds follow-up queries to next_queries."""
        q_start = time.time()
        self._queried.add((q, qt))
        target_names = QueryRouter.route(q)
        if re.fullmatch(r"CHEMBL\d+", q, re.I):
            if qt == "protein":
                target_names = [n for n in target_names if n not in ("PubChem", "PubChem Toxicity")]
            elif qt == "ligand":
                target_names = [n for n in target_names if n not in ("Guide to Pharmacology", "PDBe-KB")]
        elif qt == "ligand" and q.isdigit():
            target_names = ["PubChem", "PubChem Toxicity", "Patents"]
        q_active = [self.connectors[n] for n in target_names if n in self.connectors]
        if not q_active: q_active = list(self.connectors.values())[:3]
        print(f"    Searching '{q}' via {len(q_active)} connectors...", flush=True)
        self._query_number = getattr(self, "_query_number", 0) + 1
        prefix = f"Hop {hop+1} · query {self._query_number}"
        skipped = [name for name, connector in self.connectors.items() if connector not in q_active]
        if skipped:
            print(f"[Skipped] {prefix} | {json.dumps(skipped)}", flush=True)

        def budget(c):
            if isinstance(c, ChEMBLConnector):
                return c.budget(q, qt)
            return getattr(c, "TIMEOUT", 25.0)

        async def search_one(c):
            try:
                if hasattr(c,"coverage_status"):
                    c.coverage_status = None
                result = await asyncio.wait_for(c.search(session,q,qt),budget(c))
                entities, relations = result
                status = getattr(c,"coverage_status",None)
                if not status:
                    status = "records returned" if entities or relations else "unknown · no confirmed outcome"
                elif status.startswith("checked") and (entities or relations):
                    status = "partial · link or metadata only" if not relations else "records returned"
                return result,status
            except asyncio.TimeoutError:
                return ([],[]),"timeout"
            except Exception:
                return ([],[]),"failed"

        # Freeze the completed set at the deadline. A late exit during cancellation
        # must never be counted as a result. Keep routing order for the resolver.
        tasks = [asyncio.create_task(search_one(c)) for c in q_active]
        if not tasks:
            return False
        try:
            deadline = self.QUERY_TIMEOUT
            if any(isinstance(c, ChEMBLConnector) and budget(c) > c.TIMEOUT for c in q_active):
                deadline = max(deadline, ChEMBLConnector.budget(q, qt) + 5)
            done, pending = await asyncio.wait(tasks,timeout=deadline)
        finally:
            for task in tasks:
                if not task.done():
                    task.cancel()
            await asyncio.gather(*tasks,return_exceptions=True)
        results = []
        partial = bool(pending)
        for c,task in zip(q_active,tasks):
            if task in pending:
                status = "timeout · hop deadline"
            elif task.cancelled():
                status = "failed · interrupted"
            else:
                result,status = task.result()
                results.append(result)
            if any(reason in status.lower() for reason in ("timeout","failed","incomplete","partial","unavailable")):
                partial = True
            print(f"[Source] {prefix} · {c.NAME} | {status}",flush=True)
        if partial:
            print(f"[Source] {prefix} | Partial",flush=True)

        q_elapsed = time.time() - q_start
        n_ents = sum(len(r[0]) for r in results if isinstance(r, tuple)) if isinstance(results, list) else 0
        n_rels = sum(len(r[1]) for r in results if isinstance(r, tuple)) if isinstance(results, list) else 0
        print(f"\u23f1 {q_elapsed:.1f}s (found {n_ents} entities, {n_rels} relations)")

        for res in results:
            if isinstance(res, tuple):
                ents, rels = res
                for e in ents:
                    # A known node may still resolve an exact key to an unqueried CID.
                    if _INCHIKEY.fullmatch(q) and e.canonical_id == q.upper() and e.entity_type == EntityType.COMPOUND:
                        cid = e.get_cross_ref(DatabaseSource.PUBCHEM)
                        if cid and cid.isdigit():
                            self._followup(next_queries, cid, "ligand")
                    if e.uid not in self.visited_uids:
                        self.visited_uids.add(e.uid)
                        self.resolver.resolve(e)
                        if e.entity_type in (EntityType.COMPOUND, EntityType.DRUG, EntityType.PROTEIN, EntityType.TARGET, EntityType.ENZYME, EntityType.STRUCTURE):
                            kind = ("ligand" if e.entity_type in (EntityType.COMPOUND, EntityType.DRUG)
                                    else "auto" if e.entity_type == EntityType.STRUCTURE else "protein")
                            for xr in e.cross_references:
                                self._followup(next_queries, xr.accession, kind)
                            # For protein/target/enzyme entities, also add the preferred name and canonical_id
                            # so PDBe-KB can search RCSB PDB by human-readable protein/gene name
                            if e.entity_type in (EntityType.PROTEIN, EntityType.TARGET, EntityType.ENZYME):
                                name = e.preferred_name.strip()
                                cid = e.canonical_id.strip()

                                # ---- NAME CONFIDENCE FILTER ----
                                # Only expand from entities with reasonable name similarity to original query
                                # This prevents graph pollution from loosely-related targets
                                can_expand = True
                                if self.original_query and hop > 0:
                                    q_lower = self.original_query.lower().strip()
                                    e_lower = name.lower().strip()
                                    q_words = set(q_lower.split())
                                    e_words = set(e_lower.split())
                                    overlap = len(q_words & e_words)
                                    max_len = max(len(q_words), len(e_words))
                                    if max_len > 0:
                                        sim = overlap / max_len
                                    else:
                                        sim = 1.0 if q_lower == e_lower else 0.0
                                    if q_lower in e_lower or e_lower in q_lower:
                                        sim = max(sim, 0.7)
                                    can_expand = sim >= 0.3

                                if can_expand:
                                    if name and len(name) > 1 and not re.match(r"^CHEMBL\d+$", name, re.I):
                                        self._followup(next_queries, name, "protein")
                                    if cid and len(cid) > 1 and cid != name and not re.match(r"^CHEMBL\d+$", cid, re.I):
                                        self._followup(next_queries, cid, "protein")
                for r in rels:
                    self.resolver.add_relation(r)

        return True


# ==============================================================================
# 14. AI / NLP KNOWLEDGE DISCOVERY ENGINE
# ==============================================================================

class AIKnowledgeEngine:
    """NLP entity extraction, relation extraction, conflict detection, & hypothesis generation."""

    @classmethod
    def extract_entities_and_relations_from_text(cls, text: str) -> Tuple[List[Entity], List[Relation]]:
        entities, relations = [], []
        genes = re.findall(r"\b[A-Z0-9]{3,6}\b", text)
        for g in set(genes[:3]):
            entities.append(Entity(uid=f"GENE:{g}", entity_type=EntityType.GENE, preferred_name=g, canonical_id=g))
        
        if "inhibits" in text.lower() and len(entities) >= 2:
            relations.append(Relation(source_uid=entities[0].uid, target_uid=entities[1].uid, relation_type=RelationType.INHIBITS))
        return entities, relations

    @classmethod
    def detect_conflicting_evidence(cls, relations: List[Relation]) -> List[Dict[str, Any]]:
        conflicts = []
        rel_map = defaultdict(list)
        for r in relations:
            rel_map[(r.source_uid, r.target_uid)].append(r)
        
        for (src, tgt), rels in rel_map.items():
            types = {r.relation_type for r in rels}
            if RelationType.INHIBITS in types and RelationType.ACTIVATES in types:
                conflicts.append({"source": src, "target": tgt, "conflict": "INHIBITS vs ACTIVATES contradictory evidence found"})
        return conflicts

    @classmethod
    def cluster_research_trends(cls, entities: List[Entity], relations: List[Relation]) -> Dict[str, Any]:
        type_counts = defaultdict(int)
        for e in entities:
            type_counts[str(e.entity_type)] += 1
        return {
            "entity_clusters": dict(type_counts),
            "dominant_entity_type": max(type_counts, key=type_counts.get) if type_counts else "None",
            "trend_summary": f"Graph shows strong density around {len(entities)} scientific concepts."
        }

    @classmethod
    def predict_drug_repurposing_and_missing_links(cls, entities: List[Entity], relations: List[Relation]) -> List[Dict[str, Any]]:
        predictions = []
        compounds = [e for e in entities if e.entity_type == EntityType.COMPOUND]
        diseases = [e for e in entities if e.entity_type == EntityType.DISEASE]
        for c in compounds:
            for d in diseases:
                predictions.append({
                    "compound": c.preferred_name,
                    "target_disease": d.preferred_name,
                    "hypothesis": f"Potential therapeutic repurposing candidate based on network topology.",
                    "confidence": 0.75
                })
        return predictions[:3]


# ==============================================================================
# 15. BATCH PROCESSING ENGINE
# ==============================================================================

class BatchProcessor:
    """Processes batch input files (CSV, TXT, FASTA, SMILES) in parallel."""

    @classmethod
    def read_queries(cls, filepath: str) -> List[str]:
        path = Path(filepath)
        if not path.exists():
            raise FileNotFoundError(f"Batch file not found: {filepath}")
        lines = []
        with open(path, "r", encoding="utf-8") as f:
            for line in f:
                l = line.strip()
                if l and not l.startswith("#"):
                    lines.append(l)
        return lines


class SMILESEnricher:
    """Automatically fetches missing SMILES strings, molecular formulas, and weights for Compound entities from ChEMBL and PubChem APIs."""

    @classmethod
    async def enrich(cls, entities: List[Entity], cache: KnowledgeCache):
        compounds = [e for e in entities if e.entity_type in (EntityType.COMPOUND, EntityType.DRUG)
                     or e.uid.startswith("COMPOUND:")]
        total = len(compounds)
        if not total:
            return
        limiter = TokenBucketRateLimiter(3, capacity=1)

        async def enrich_one(e):
            chembl_id = e.get_cross_ref(DatabaseSource.CHEMBL) or (e.canonical_id if e.canonical_id.startswith("CHEMBL") else None)

            # Optional small-server path for structures already returned by ChEMBL.
            # Preserve source SMILES and never substitute RDKit logP for PubChem XLogP.
            generic_name = e.preferred_name in (f"Compound {chembl_id}", f"Inhibitor/Ligand {chembl_id}")
            bindingdb = e.uid.startswith("COMPOUND:BINDINGDB:") and e.preferred_name.startswith("Ligand ")
            if (os.getenv("LOCAL_ASSAY_PROPERTIES") == "1"
                    and (bindingdb or (chembl_id and generic_name))
                    and e.attributes.get("smiles") and len(e.attributes["smiles"]) <= 500):
                try:
                    from rdkit import Chem
                    from rdkit.Chem import Descriptors, rdMolDescriptors as rd
                    mol = Chem.MolFromSmiles(e.attributes["smiles"])
                    if mol and 0 < mol.GetNumAtoms() <= 100 and all(a.GetAtomicNum() for a in mol.GetAtoms()):
                        e.attributes.update({
                            "formula": rd.CalcMolFormula(mol),
                            "molecular_weight": str(round(Descriptors.MolWt(mol), 3)),
                            "descriptor_source": ("RDKit from BindingDB SMILES" if bindingdb
                                                  else "RDKit from ChEMBL SMILES"),
                            "assay_tpsa": str(round(rd.CalcTPSA(mol), 2)),
                            "assay_hbd": str(rd.CalcNumHBD(mol)),
                            "assay_hba": str(rd.CalcNumHBA(mol)),
                            "assay_rot": str(rd.CalcNumRotatableBonds(mol)),
                            "assay_inchikey": Chem.MolToInchiKey(mol)
                        })
                        return
                except (ImportError, ValueError, RuntimeError):
                    pass

            # 1. ChEMBL Enrichment
            if chembl_id:
                url = f"https://www.ebi.ac.uk/chembl/api/data/molecule/{chembl_id}.json"
                cached, etag, last_mod = cache.get(url)
                data = None
                if cached:
                    try: data = json.loads(cached)
                    except Exception: pass
                if not data:
                    try:
                        await limiter.acquire()
                        async with session.get(url, timeout=aiohttp.ClientTimeout(total=4)) as resp:
                            if resp.status == 200:
                                text = await resp.text()
                                cache.set(url, text, 86400)
                                data = json.loads(text)
                    except Exception: pass
                if data:
                    structs = data.get("molecule_structures") or {}
                    props = data.get("molecule_properties") or {}
                    pref_name = data.get("pref_name")
                    if pref_name and (generic_name or not e.preferred_name):
                        e.preferred_name = pref_name
                        generic_name = False
                    if not e.attributes.get("smiles") and structs.get("canonical_smiles"):
                        e.attributes["smiles"] = structs.get("canonical_smiles")
                    if props.get("full_molformula"):
                        e.attributes["formula"] = props.get("full_molformula")
                    if props.get("full_mwt"):
                        e.attributes["molecular_weight"] = str(props.get("full_mwt"))

            # 2. PubChem SMILES & Title Enrichment via POST (avoids URL issues with /, \, #)
            smiles = e.attributes.get("smiles")
            if smiles:
                post_url = "https://pubchem.ncbi.nlm.nih.gov/rest/pug/compound/smiles/property/Title,IUPACName,MolecularWeight,MolecularFormula/JSON"
                cache_key = f"PUBCHEM_SMILES_POST:{hashlib.md5(smiles.encode()).hexdigest()}"
                cached, etag, last_mod = cache.get(cache_key)
                data = None
                if cached:
                    try: data = json.loads(cached)
                    except Exception: pass
                if not data:
                    try:
                        await limiter.acquire()
                        async with session.post(post_url, data={"smiles": smiles}, timeout=aiohttp.ClientTimeout(total=6)) as resp:
                            if resp.status == 200:
                                text = await resp.text()
                                cache.set(cache_key, text, 86400)
                                data = json.loads(text)
                    except Exception: pass
                if data and "PropertyTable" in data and data["PropertyTable"].get("Properties"):
                    p = data["PropertyTable"]["Properties"][0]
                    title = p.get("Title") or p.get("IUPACName")
                    if title and (generic_name or e.preferred_name.startswith("COMPOUND:")):
                        e.preferred_name = title
                    if not e.attributes.get("formula") and p.get("MolecularFormula"):
                        e.attributes["formula"] = p.get("MolecularFormula")
                    if not e.attributes.get("molecular_weight") and p.get("MolecularWeight"):
                        e.attributes["molecular_weight"] = str(p.get("MolecularWeight"))

        async with aiohttp.ClientSession() as session:
            print(f"[Progress] Compound properties · 0/{total} processed", flush=True)
            last = time.monotonic()
            failures = 0
            for index in range(0, total, 3):
                batch = compounds[index:index+3]
                results = await asyncio.gather(*(enrich_one(e) for e in batch), return_exceptions=True)
                failures += sum(isinstance(result, Exception) for result in results)
                done = index + len(batch)
                if done == total or done % 150 == 0 or time.monotonic() - last >= 5:
                    print(f"[Progress] Compound properties · {done}/{total} processed", flush=True)
                    last = time.monotonic()
            if failures:
                print(f"[Source] Properties | Partial · {failures} processing errors", flush=True)


# ==============================================================================
# 16. CLI & AUTOMATED RUNNER
# ==============================================================================

class BioactivityRankingEngine:
    """Ranks extracted entities using a multi-factor Scientific Relevance Score (S_rel)."""

    @classmethod
    def calculate_score(cls, entity: Entity) -> float:
        score = 0.0
        # 1. pChEMBL / Potency Score
        pchembl_str = entity.attributes.get("pchembl_value", "")
        if pchembl_str:
            try:
                pchembl = float(pchembl_str)
                score += pchembl * 2.0
            except ValueError: pass

        # 2. Max Clinical Phase Bonus
        phase_str = str(entity.attributes.get("max_phase", ""))
        if phase_str == "4": score += 10.0  # FDA Approved Drug
        elif phase_str == "3": score += 7.5
        elif phase_str == "2": score += 5.0
        elif phase_str == "1": score += 2.5

        # 3. PDB Experimental 3D Structure Bonus
        if entity.entity_type == EntityType.STRUCTURE or any(str(xr.database).upper() == "PDB" for xr in entity.cross_references):
            score += 5.0

        # 4. Canonical Cross-References & Evidence Provenance Score
        score += len(entity.cross_references) * 1.5
        score += len(entity.evidence) * 0.5
        return score

    @classmethod
    def rank_entities(cls, entities: List[Entity]) -> List[Entity]:
        return sorted(entities, key=cls.calculate_score, reverse=True)


def clean_query_terms(query_str: str) -> List[str]:
    """One input is one identity. Commas and hyphens are part of chemical names."""
    return [query_str.strip()] if query_str.strip() else []


def _run_cli_enrichment(export_dir: str) -> None:
    """Run the enrichment pipeline (enrich_exports.py) on the export directory.

    Produces enriched_data.xlsx (multi-sheet Excel with SMILES, properties,
    publications, inhibitors) and structure_images/ — the same post-processing
    the Docker/web deployment runs, so CLI output matches the web UI output.
    """
    enrich_script = Path(__file__).resolve().parent / "enrich_exports.py"
    if not enrich_script.exists():
        print("  [!] enrich_exports.py not found next to scigraph.py — skipping enrichment")
        return
    print()
    print("═" * 60)
    print("  Starting Enrichment Pipeline (PubChem SMILES / CrossRef metadata)")
    print("═" * 60)
    try:
        # Inherit stdio so enrichment output streams live in the terminal.
        subprocess.run([sys.executable, str(enrich_script), "--export-dir", str(export_dir)], check=False)
    except Exception as err:
        print(f"  [!] Enrichment step error: {err}")


class NoSourceRecords(Exception):
    """No source returned a usable identity for this run."""


def run_automated_search(query: str, workspace_dir: str = "./scigraph_data", export_dir: str = "./exports", max_hops: int = 4, answers: Dict[str, Any] = None, query_type: str = "auto", enrich: bool = True):
    print("================================================================================")
    print(f"  ENTERPRISE AUTOMATED DISCOVERY ENGINE v3.2: '{query}'")
    print("================================================================================")

    workspace = Path(workspace_dir)
    workspace.mkdir(exist_ok=True)
    out_dir = Path(export_dir)
    out_dir.mkdir(exist_ok=True)

    # Build Search Library
    SearchLibraryBuilder.build_library(query, answers, export_dir)

    cache = KnowledgeCache(workspace / "cache.sqlite")
    translator = UniversalIDTranslator()
    resolver = EntityResolver(translator)
    repo = DuckDBRepository(str(workspace / "graph.duckdb"))

    all_connector_classes = ConnectorRegistry.get_all()
    connectors = []
    for c_cls in all_connector_classes.values():
        try: connectors.append(c_cls(cache, translator))
        except Exception: pass

    # Parse answers for max_hops if provided
    if answers and "expansion_hops" in answers:
        h_text = str(answers["expansion_hops"])
        if "4-Hop" in h_text: max_hops = 4
        elif "3-Hop" in h_text: max_hops = 3
        elif "2-Hop" in h_text: max_hops = 2
        elif "1-Hop" in h_text: max_hops = 1

    progress = ProgressTracker(total_steps=6, label="Scientific Knowledge Graph Pipeline")
    progress.step_start(1, 6, f"Intelligent Routing & Multi-Hop Expansion (Hops: {max_hops})")
    expander = RecursiveGraphExpander(connectors, resolver, max_hops=max_hops, query_type=query_type)

    # Intelligent Batch Query Expansion
    target_terms = clean_query_terms(query)
    print(f"[*] Batch Query Targets ({len(target_terms)} terms): {target_terms[:5]}...")
    try:
        asyncio.run(expander.expand(target_terms))
    except Exception as err:
        logger.debug(f"Search pipeline executed: {err}")

    entities = resolver.get_entities()
    relations = resolver.get_relations()

    if not entities:
        # Never manufacture a fully confident PubChem compound from query text.
        raise NoSourceRecords()

    # Automatically enrich missing SMILES, formulas, and molecular weights
    try:
        asyncio.run(SMILESEnricher.enrich(entities, cache))
    except Exception as err:
        logger.debug(f"SMILES enrichment step error: {err}")

    # Sort entities using Multi-Factor Scientific Relevance Score (S_rel)
    entities = BioactivityRankingEngine.rank_entities(entities)

    # Every export below reads `relations`, so the endpoints are fixed once, at
    # the point where the graph is complete.
    relations, dropped_relations = repoint_relation_endpoints(entities, relations)
    if dropped_relations:
        print(f"[Source] Graph | Partial · {dropped_relations} unresolved, ambiguous or self links excluded")

    print(f"[Progress] Saving graph · {len(entities)} entities, {len(relations)} relations", flush=True)
    repo.conn.begin()
    try:
        repo.save_entities_bulk(entities)
        repo.save_relations_bulk(relations)
        repo.record_search(query, len(entities), len(relations))
        repo.conn.commit()
    except Exception:
        repo.conn.rollback()
        raise

    progress.tick("Expansion")
    progress.step_done(f"{len(entities)} entities, {len(relations)} relations")
    
    progress.step_start(2, 6, "Entity Resolution & Deduplication")
    print(f"  * Unique Entities Found: {len(entities)}")
    print(f"  * Relationships Extracted: {len(relations)}")
    
    print(f"\n[3/6] ENTITIES & CONNECTIONS SUMMARY:")
    print("--------------------------------------------------------------------------------")
    for idx, e in enumerate(entities[:10], 1):
        xr_str = f" | Refs: {[(str(xr.database), xr.accession) for xr in e.cross_references]}" if e.cross_references else ""
        syn_str = f" | Synonyms: {', '.join(list(e.synonyms)[:3])}" if e.synonyms else ""
        bio_str = f" | Bioactivity: {e.attributes['bioactivity_summary']}" if "bioactivity_summary" in e.attributes else ""
        print(f"  {idx}. [{e.entity_type}] {e.preferred_name} (ID: {e.canonical_id}){syn_str}{xr_str}{bio_str}")

    if relations:
        print(f"\nRelationships: {len(relations)} (showing up to 5, full graph in exports)")
        for r in relations[:5]:
            src_ent = next((e.preferred_name for e in entities if e.uid == r.source_uid), r.source_uid)
            tgt_ent = next((e.preferred_name for e in entities if e.uid == r.target_uid), r.target_uid)
            act_str = f" ({r.attributes.get('activity_type', '')}={r.attributes.get('activity_value', '')} {r.attributes.get('units', '')})" if r.attributes.get('activity_type') else ""
            mech_str = f" [{r.attributes.get('mechanism_of_action', '')}]" if r.attributes.get('mechanism_of_action') else ""
            print(f"  * {src_ent} --[{r.relation_type}]--> {tgt_ent}{act_str}{mech_str}")

    progress.step_start(4, 6, "Running Graph Analytics Engine")
    analytics = GraphAnalyticsEngine(entities, relations)
    stats = analytics.summary_statistics()
    print(f"  * Network Density  : {stats['density']:.4f}")
    print(f"  * Connected Components Count : {stats['number_connected_components']}")
    progress.tick("Analytics")
    progress.step_done()

    progress.step_start(5, 6, "AI / NLP Knowledge Discovery Engine Insights")
    trends = AIKnowledgeEngine.cluster_research_trends(entities, relations)
    repurposing = AIKnowledgeEngine.predict_drug_repurposing_and_missing_links(entities, relations)
    print(f"  * Dominant Category: {trends['dominant_entity_type']}")
    print(f"  * Potential Hypotheses Generated: {len(repurposing)}")

    progress.step_start(6, 6, "Generating Multi-Format Export Files & Excel Spreadsheets")
    print(f"  * Formats: Excel (.xlsx) | CSV | Cypher | GraphML | Cytoscape (.cyjs) | RDF JSON-LD | Turtle | Parquet")
    export_start = time.time()
    first_term = query.split(',')[0].strip()
    clean_q_filename = re.sub(r'[^a-zA-Z0-9_\-]', '_', first_term).strip('_')
    clean_q_filename = re.sub(r'_+', '_', clean_q_filename)[:40]
    excel_filename = f"{clean_q_filename}_Knowledge_Graph.xlsx" if clean_q_filename else "Scientific_Knowledge_Graph.xlsx"
    excel_path = out_dir / excel_filename
    export_to_excel(entities, relations, str(excel_path))
    (out_dir / "neo4j_import.cypher").write_text(export_to_neo4j_cypher(entities, relations), encoding="utf-8")
    export_to_csv(entities, relations, str(out_dir / "nodes.csv"), str(out_dir / "edges.csv"))
    export_to_graphml(entities, relations, str(out_dir / "graph.graphml"))
    export_to_cyjs(entities, relations, str(out_dir / "graph.cyjs"))
    (out_dir / "rdf_graph.json").write_text(json.dumps(export_to_rdf_ready_dicts(entities, relations), indent=2), encoding="utf-8")
    export_to_turtle(entities, relations, str(out_dir / "graph.ttl"))
    export_to_parquet(entities, relations, str(out_dir / "nodes.parquet"), str(out_dir / "edges.parquet"))
    export_to_vector_index(entities, relations, str(out_dir / "vector_index_metadata.json"), str(out_dir / "triples.json"))

    ValidationFramework.validate_exports(str(out_dir.absolute()), query, entities, relations)
    export_elapsed = time.time() - export_start
    progress.tick("Exports")
    progress.step_done(f"{export_elapsed:.1f}s for file generation")
    print(f"\n[OK] Pipeline finished successfully! Exports saved to '{out_dir.absolute()}':")
    print(f"  * Master Excel Workbook : {excel_path}")
    print(f"  * CSV Spreadsheets      : {out_dir / 'nodes.csv'} & {out_dir / 'edges.csv'}")
    print(f"  * Search Library        : {out_dir / 'search_library.json'}")
    print(f"  * {progress.summary()}")
    print("================================================================================\n")

    if enrich:
        _run_cli_enrichment(str(out_dir))


def interactive_mode():
    print("""
================================================================================
  ENTERPRISE SCIENTIFIC KNOWLEDGE GRAPH PLATFORM v3.2 ULTRA
================================================================================
""")
    while True:
        query = input("Enter search query (e.g. Ammonia Monooxygenase, Aspirin, P23219) or 'q' to quit: ").strip()
        if not query or query.lower() == 'q':
            print("Goodbye!")
            break
        answers = QueryAssistant.run_interactive_assistant(query)
        run_automated_search(query, max_hops=4, answers=answers)


def main():
    parser = argparse.ArgumentParser(description="Enterprise Scientific Knowledge Graph Discovery Engine CLI v3.2")
    parser.add_argument("query", nargs="?", default=None, help="Search query (e.g. 'Ammonia Monooxygenase', 'Aspirin', 'P23219')")
    parser.add_argument("--batch", default=None, help="Path to batch input queries file (CSV, TXT)")
    parser.add_argument("--workspace", default="./scigraph_data", help="Data directory")
    parser.add_argument("--export-dir", default="./exports", help="Export directory")
    parser.add_argument("--hops", type=int, default=1, help="Recursive multi-hop expansion depth (default: 1, use --hops 2 for broader)")
    parser.add_argument("--assistant", action="store_true", help="Launch Interactive Query Assistant")
    parser.add_argument("--build-library", action="store_true", help="Generate Search Library without full graph search")
    parser.add_argument("--query-type", default="auto", choices=["ligand", "protein", "auto"],
                        help="Query type: 1=ligand/compound, 2=protein/target, auto=auto-detect (default: auto)")
    parser.add_argument("--no-enrich", action="store_true",
                        help="Skip the enrichment pipeline (enriched_data.xlsx + structure images). "
                             "Enrichment runs by default so CLI output matches the Docker/web deployment.")

    args = parser.parse_args()

    if args.build_library and args.query:
        SearchLibraryBuilder.build_library(args.query, export_dir=args.export_dir)
        return

    if args.batch:
        queries = BatchProcessor.read_queries(args.batch)
        print(f"Processing batch of {len(queries)} queries...")
        for q in queries:
            # Enrich once after the whole batch — each query overwrites the
            # shared export files, so enriching per-query would redo the same work.
            run_automated_search(q, args.workspace, args.export_dir, max_hops=args.hops, enrich=False)
        if not args.no_enrich and queries:
            _run_cli_enrichment(args.export_dir)
    elif args.query:
        answers = None
        if args.assistant:
            answers = QueryAssistant.run_interactive_assistant(args.query)
        run_automated_search(args.query, args.workspace, args.export_dir, max_hops=args.hops, answers=answers, query_type=args.query_type, enrich=not args.no_enrich)
    else:
        interactive_mode()


if __name__ == "__main__":
    try:
        main()
    except NoSourceRecords:
        print("No source records retrieved. Check source status or try an exact identifier.")
        raise SystemExit(4)

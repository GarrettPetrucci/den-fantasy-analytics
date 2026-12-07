"""Project-local intake/evidence locations, with a separate public library.

Evidence aliases preserve the exact registry bytes and historical provenance
identifiers. Only explicitly inventoried evidence is relocated; arbitrary caller
paths keep their original project-relative meaning and validation constraints.
"""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DATA_ROOT = ROOT / 'data'
OUTPUT_ROOT = ROOT / 'output'
# OUTPUT_ROOT is the historical source owner, retained for archived references.
PUBLIC_DATA_ROOT = ROOT.parent / 'data'
INTERNAL_ROOT = ROOT / '_internal'
DOCS_ROOT = ROOT / 'docs'
CONFIG_ROOT = INTERNAL_ROOT / 'config'
EVIDENCE_ROOT = INTERNAL_ROOT / 'evidence'
VALIDATION_ROOT = INTERNAL_ROOT / 'validation'
LEGACY_ROOT = INTERNAL_ROOT / 'legacy'
CHECKPOINT_ROOT = INTERNAL_ROOT / 'checkpoints'
BROWSER_PROFILE = INTERNAL_ROOT / 'collection' / 'browser' / 'fantasypros'

HISTORICAL_IDENTITIES = CONFIG_ROOT / 'historical_identities.json'
PLAYER_NAME_ALIASES = CONFIG_ROOT / 'player_name_aliases.json'
SOURCE_COVERAGE_REVIEWS = CONFIG_ROOT / 'source_coverage_reviews.json'
YAHOO_CANDIDATES = CONFIG_ROOT / 'yahoo_candidates.json'
YAHOO_URLS = CONFIG_ROOT / 'yahoo_urls.json'
REBUILD_STATUS = CHECKPOINT_ROOT / 'rebuild_status.json'
MODIFIED_FILES = CHECKPOINT_ROOT / 'modified_files.json'
EVIDENCE_INDEX = EVIDENCE_ROOT / 'paths.json'


def evidence_path(relative):
    """Use only caller-reviewed paths under this portfolio package."""
    return ROOT / relative

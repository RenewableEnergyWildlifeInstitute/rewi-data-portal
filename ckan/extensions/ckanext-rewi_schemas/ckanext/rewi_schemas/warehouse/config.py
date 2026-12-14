# encoding: utf-8
"""Configuration of the Wildlife Evidence Warehouse (``rewi.warehouse.*``).

The keys are declared in ``plugin.declare_config_options`` and set in
``ckan/config/ckan.ini.d/40-warehouse.ini``. This module is the one place
that reads them, and it returns plain values in a :class:`Settings` object,
so the loader, the mappings and their tests never import CKAN: tests and the
CLI build a ``Settings`` directly.
"""
import os
from dataclasses import dataclass, field
from typing import Any, Mapping, Optional

PREFIX = 'rewi.warehouse.'

#: Connection URLs, one role per purpose (architecture.md 1.4).
URL_KEYS = {
    'owner': PREFIX + 'owner_url',      # alembic DDL (wh_owner)
    'loader': PREFIX + 'loader_url',    # promotion, catalog mirror (wh_loader)
    'mart': PREFIX + 'mart_url',        # web reads of mart.* (wh_mart)
    'dossier': PREFIX + 'dossier_url',  # the sysadmin dossier (wh_dossier)
}

#: Defaults for every non-URL key; plugin.py declares these values.
DEFAULTS = {
    PREFIX + 'spatial_match_m': 2000,
    PREFIX + 'archive_path': '',
    PREFIX + 'boundaries_path': '',
    PREFIX + 'gbif_enabled': True,
    PREFIX + 'gbif_match_url': 'https://api.gbif.org/v1/species/match',
    PREFIX + 'gbif_timeout': 10,
    PREFIX + 'promote_job_timeout': 3600,
    PREFIX + 'download_max_bytes': 1073741824,
    PREFIX + 'archive_keep_loads': 2,
    PREFIX + 'dossier_detail_limit': 200,
    PREFIX + 'statement_timeout_ms': 30000,
    PREFIX + 'uswtdb_url': 'https://energy.usgs.gov/uswtdb/assets/data/uswtdbCSV.zip',
    PREFIX + 'uspvdb_url': 'https://energy.usgs.gov/uspvdb/assets/data/uspvdbCSV.zip',
    PREFIX + 'bcr_url': '',
    PREFIX + 'bcr_sha256': '',
    # Client-question default (architecture.md 15, Q3): META-ONLY and PRIVATE
    # data feed aggregates only if the owner opts in; facilities registered
    # from such packages are confidential (public location = county centroid).
    PREFIX + 'confidential_tiers': 'meta_only private',
}

#: Job queue and ids (architecture.md 5.2/5.3).
QUEUE = 'evidence'
PROMOTE_JOB_PREFIX = 'rewi-promote-'
RETRACT_JOB_PREFIX = 'rewi-retract-'
WITHDRAW_JOB_PREFIX = 'rewi-withdraw-'
BLOB_JOB_PREFIX = 'rewi-blobhash-'
#: Component insights' debounced mart refresh.
MARTS_JOB = 'ckanext.rewi_schemas.insights.jobs.refresh_marts'
MARTS_JOB_ID = 'rewi-marts'


def _as_bool(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() in ('1', 'true', 'yes', 'on')


def _as_int(value: Any, default: int) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


@dataclass
class Settings:
    """Everything the loader needs to know about its environment."""
    storage_path: str = '/var/lib/ckan'
    archive_path: str = ''
    boundaries_path: str = ''
    spatial_match_m: float = 2000
    gbif_enabled: bool = True
    gbif_match_url: str = DEFAULTS[PREFIX + 'gbif_match_url']
    gbif_timeout: int = 10
    download_max_bytes: int = 1073741824
    archive_keep_loads: int = 2
    confidential_tiers: tuple = ('meta_only', 'private')
    extra: dict = field(default_factory=dict)

    @property
    def archive_root(self) -> str:
        """``<storage_path>/evidence_archive`` unless overridden."""
        return self.archive_path or os.path.join(self.storage_path,
                                                 'evidence_archive')

    @property
    def boundaries_root(self) -> str:
        return self.boundaries_path or os.path.join(self.storage_path,
                                                    'evidence_boundaries')


def _ckan_config() -> Mapping[str, Any]:
    from ckan.plugins import toolkit
    return toolkit.config


def get(key: str, config: Optional[Mapping[str, Any]] = None) -> Any:
    """A ``rewi.warehouse.*`` value, falling back to its default."""
    config = _ckan_config() if config is None else config
    value = config.get(key)
    if value in (None, ''):
        return DEFAULTS.get(key, value)
    return value


def url(name: str, config: Optional[Mapping[str, Any]] = None) -> str:
    """Connection URL for role ``name`` (owner/loader/mart/dossier), or ''."""
    config = _ckan_config() if config is None else config
    return (config.get(URL_KEYS[name]) or '').strip()


def settings(config: Optional[Mapping[str, Any]] = None) -> Settings:
    """Settings from the CKAN config (or any mapping, for tests)."""
    config = _ckan_config() if config is None else config
    return Settings(
        storage_path=config.get('ckan.storage_path') or '/var/lib/ckan',
        archive_path=get(PREFIX + 'archive_path', config) or '',
        boundaries_path=get(PREFIX + 'boundaries_path', config) or '',
        spatial_match_m=float(get(PREFIX + 'spatial_match_m', config)),
        gbif_enabled=_as_bool(get(PREFIX + 'gbif_enabled', config)),
        gbif_match_url=get(PREFIX + 'gbif_match_url', config),
        gbif_timeout=_as_int(get(PREFIX + 'gbif_timeout', config), 10),
        download_max_bytes=_as_int(
            get(PREFIX + 'download_max_bytes', config), 1073741824),
        archive_keep_loads=max(1, _as_int(
            get(PREFIX + 'archive_keep_loads', config), 2)),
        confidential_tiers=tuple(str(
            get(PREFIX + 'confidential_tiers', config)).split()),
    )


def int_option(key: str, config: Optional[Mapping[str, Any]] = None) -> int:
    return _as_int(get(key, config), DEFAULTS.get(key, 0))

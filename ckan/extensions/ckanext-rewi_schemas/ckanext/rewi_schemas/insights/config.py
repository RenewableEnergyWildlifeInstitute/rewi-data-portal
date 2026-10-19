# encoding: utf-8
"""Settings of the insights component (``rewi.insights.*``).

The keys are declared in ``plugin.RewiInsightsPlugin.declare_config_options``
and set in ``ckan/config/ckan.ini.d/70-insights.ini``. This module is the one
place that reads them and returns plain values, so the mart SQL rendering
and its tests never need a CKAN config: they build a :class:`Settings`
directly.
"""
from dataclasses import dataclass
from typing import Any, Mapping, Optional

PREFIX = 'rewi.insights.'

#: Defaults for every key; plugin.py declares these values.
DEFAULTS = {
    # The 5/3 disclosure rule of architecture.md 10.2 (R25): a cell of a
    # logged-in dashboard is shown only when it holds at least min_studies
    # studies from at least min_owners owning organizations. A "study" is a
    # distinct research project, or the dataset when it has none (client
    # question 2 default, decided by the lead; catalog.package.study_id).
    # Keep REWI_MIN_STUDIES / REWI_MIN_OWNERS of the r-batch jobs equal, so
    # the simulator releases a species exactly when the dashboards would.
    PREFIX + 'min_studies': 5,
    PREFIX + 'min_owners': 3,
    # Seconds an action result stays in Redis (architecture.md 10.1).
    PREFIX + 'cache_seconds': 600,
    # Datasets read per organization dashboard request (one package_search
    # page; ckan.search.rows_max caps it too).
    PREFIX + 'dashboard_max_datasets': 1000,
    # Months of download history on the organization dashboard.
    PREFIX + 'dashboard_months': 12,
}


def _as_int(value: Any, default: int, minimum: int = 1) -> int:
    try:
        number = int(value)
    except (TypeError, ValueError):
        return default
    return number if number >= minimum else default


@dataclass(frozen=True)
class Settings:
    """Everything the mart SQL and the actions need to know."""
    min_studies: int = DEFAULTS[PREFIX + 'min_studies']
    min_owners: int = DEFAULTS[PREFIX + 'min_owners']
    cache_seconds: int = DEFAULTS[PREFIX + 'cache_seconds']
    dashboard_max_datasets: int = DEFAULTS[PREFIX + 'dashboard_max_datasets']
    dashboard_months: int = DEFAULTS[PREFIX + 'dashboard_months']

    @property
    def suppressed_label(self) -> str:
        """The label architecture.md 10.2 puts on suppressed states."""
        return 'Fewer than {} studies from {} owners'.format(
            self.min_studies, self.min_owners)


def _ckan_config() -> Mapping[str, Any]:
    from ckan.plugins import toolkit
    return toolkit.config


def get(key: str, config: Optional[Mapping[str, Any]] = None) -> Any:
    """A ``rewi.insights.*`` value, falling back to its default."""
    config = _ckan_config() if config is None else config
    value = config.get(key)
    if value in (None, ''):
        return DEFAULTS.get(key, value)
    return value


def settings(config: Optional[Mapping[str, Any]] = None) -> Settings:
    """Settings from the CKAN config (or any mapping, for tests).

    Invalid numbers fall back to the defaults rather than failing: a typo in
    an ini file must never lower the disclosure thresholds, and below 1 the
    rule would mean nothing.
    """
    config = _ckan_config() if config is None else config

    def number(name: str, minimum: int = 1) -> int:
        key = PREFIX + name
        return _as_int(get(key, config), DEFAULTS[key], minimum)

    return Settings(
        min_studies=number('min_studies'),
        min_owners=number('min_owners'),
        cache_seconds=number('cache_seconds', minimum=0),
        dashboard_max_datasets=number('dashboard_max_datasets'),
        dashboard_months=number('dashboard_months'),
    )

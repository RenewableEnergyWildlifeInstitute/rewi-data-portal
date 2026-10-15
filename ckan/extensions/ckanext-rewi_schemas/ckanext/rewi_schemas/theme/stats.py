"""Turn whatever ``rewi_public_stats()`` returns into home-page stat cards.

The helper belongs to component ``insights`` (architecture.md section 10.3,
R24) and reads ``mart.public_stats``. The theme only presents it, so this
module is deliberately tolerant about shape: it accepts either a flat
``{key: number}`` mapping or a list of ``{label, value}`` dicts, ignores
nested breakdowns (by tier, by type...) that belong on ``/insights``, and
returns an empty list when there is nothing worth showing, which hides the
cards altogether.
"""

#: Preferred order and labels for the headline numbers in
#: ``mart.public_stats``. Several aliases map to one card because the mart's
#: column names are owned by another component; whichever alias is present
#: first wins.
HEADLINE_STATS = (
    (('datasets', 'n_datasets', 'dataset_count'), 'Datasets'),
    (('projects', 'n_projects', 'project_count'), 'Research projects'),
    (('papers', 'n_papers', 'paper_count'), 'Papers'),
    (('organizations', 'orgs', 'n_orgs', 'organization_count'),
     'Contributing organizations'),
    (('states', 'states_covered', 'n_states'), 'States covered'),
    (('species', 'species_detected', 'n_species'), 'Species detected'),
    (('trap_days', 'camera_days', 'trap_nights'), 'Camera-trap days'),
    (('gps_fixes', 'fixes', 'n_fixes'), 'GPS fixes'),
)

#: The home page shows a single row; the full table lives on /insights.
MAX_CARDS = 4


def _is_number(value):
    # bool is an int subclass but "True datasets" is not a statistic.
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def format_number(value):
    """Thousands-separated integer, or one decimal place for fractions."""
    if isinstance(value, float) and not value.is_integer():
        return f'{value:,.1f}'
    return f'{int(value):,}'


def _cards_from_mapping(stats):
    cards = []
    for aliases, label in HEADLINE_STATS:
        for key in aliases:
            value = stats.get(key)
            if _is_number(value):
                cards.append({'key': aliases[0], 'label': label,
                              'value': format_number(value)})
                break
    return cards


def _cards_from_list(stats):
    cards = []
    for item in stats:
        if not isinstance(item, dict):
            continue
        value = item.get('value')
        label = item.get('label') or item.get('title')
        if label and _is_number(value):
            cards.append({'key': item.get('key') or str(label).lower(),
                          'label': str(label),
                          'value': format_number(value)})
    return cards


def stat_cards(stats, limit=MAX_CARDS):
    """Normalise ``stats`` into at most ``limit`` cards.

    Each card is ``{'key', 'label', 'value'}`` with ``value`` already
    formatted. Cards whose value is zero are kept: an honest "0 papers" on a
    new portal is better than a layout that changes once data arrives.
    """
    if isinstance(stats, dict):
        # Actions conventionally wrap their payload; accept both forms.
        inner = stats.get('stats') if isinstance(stats.get('stats'),
                                                  (dict, list)) else stats
        cards = (_cards_from_list(inner) if isinstance(inner, list)
                 else _cards_from_mapping(inner))
    elif isinstance(stats, (list, tuple)):
        cards = _cards_from_list(stats)
    else:
        cards = []
    return cards[:limit]

# Single tables (legacy starter templates)

**Key:** `legacy_table_v1` · **Warehouse:** none (validated, not warehoused)

This type keeps the portal's original flat validation templates working. Each
file is checked on its own against one of:

| Role | Template |
|---|---|
| `site_metadata_v1` | `validation_templates/site_metadata_v1.json` |
| `water_quality_sample_v1` | `validation_templates/water_quality_sample_v1.json` |

Both are **starter templates** and are due to be replaced by purpose-built
package types. No role is required, and the package check only confirms that the
files are readable and valid against their template.

Resources saved before package types existed stored the bare template name
(for example `site_metadata_v1`) in `validation_template`. Those values still
resolve to this type.

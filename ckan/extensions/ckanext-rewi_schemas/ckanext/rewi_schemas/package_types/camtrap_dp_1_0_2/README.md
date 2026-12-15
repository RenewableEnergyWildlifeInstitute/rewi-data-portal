# Camera trap data package (Camtrap DP 1.0.2)

**Key:** `camtrap_dp_1_0_2` · **Standard:** [TDWG Camtrap DP 1.0.2](https://camtrap-dp.tdwg.org/) ·
**Warehouse:** `camtrap.deployment`, `camtrap.media`, `camtrap.observation`, `effort.v_camtrap_effort`

Use this type for camera-trap surveys exported from Agouti, Wildlife Insights,
camtraptor, Trapper or any other tool that writes Camtrap DP 1.0.2.

For new camera data, prefer **REWI Camera Trap** (`rewi_camera_trap_1_0_0`).
It holds the same information with REWI names, and adds the sites, sampling
locations, facility details (fencing, arrays, turbines) and reference sites
that the other REWI types share, so camera data can be analysed with acoustic
and survey data. Use this type for data that exists only as Camtrap DP.

## Resources

| Role | Required | File | Table Schema |
|---|---|---|---|
| `deployments` | yes | CSV | [deployments-table-schema.json](https://raw.githubusercontent.com/tdwg/camtrap-dp/1.0.2/deployments-table-schema.json) |
| `media` | yes | CSV | [media-table-schema.json](https://raw.githubusercontent.com/tdwg/camtrap-dp/1.0.2/media-table-schema.json) |
| `observations` | yes | CSV | [observations-table-schema.json](https://raw.githubusercontent.com/tdwg/camtrap-dp/1.0.2/observations-table-schema.json) |

Other files (protocols, photos of the site, a `datapackage.json`) can be added
with the role **Supplementary**. They are stored as files only.

## How it is validated

1. **Each file, on upload.** Files up to 10 MB are checked while you wait and
   errors are shown on the form. Larger files are checked in the background and
   the result appears on the resource page.
2. **The package as a whole.** Once every file has passed, the portal checks that:
   - all three required files are present;
   - every `deploymentID` in `media` and `observations` exists in `deployments`,
     and every `mediaID` in `observations` exists in `media` (foreign keys);
   - the files match the Camtrap DP 1.0.2 profile. Package-level metadata
     (`project`, `taxonomic` and so on) comes from the dataset form, so gaps there
     are reported as warnings rather than failures.

## Linking deployments to facilities

Put `facility:<FACILITY CODE>` in `deploymentGroups`, for example
`facility:SOL-TX-0042`. Deployments without a code are matched to the nearest
facility within 2 km; anything left over appears on your organization dashboard
for review.

Camera media are never uploaded to the portal: `filePath` should point to where
the images already live.

## Example

`example/` holds two deployments, five media and six observations from an
illustrative Texas solar facility. Upload the three CSV files to a new dataset of
this type to see a passing package, or use **Import data package** with
`example/datapackage.json`.

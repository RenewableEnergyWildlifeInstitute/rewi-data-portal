# Uploading data

This page explains how to publish a dataset: choosing its package type,
filling in the form, adding the files and reading the validation reports.
Only Data Managers and Administrators of an organization can publish. If
you are not in an organization, see
[Joining an organization](getting-started.md#joining-an-organization).

## Data packages

The portal accepts *Frictionless data packages*. A package type defines
the files a dataset needs and a Table Schema for each. The portal checks
each file against its schema, then checks the files together, and for
most types loads a valid package into the Wildlife Evidence Warehouse. The
dashboards and the simulator read the Warehouse. The portal does not run
field-data tools such as Trapper, so prepare the package with your own
tools.

The following diagram shows the steps from upload to the Warehouse:

```mermaid
--8<-- "docs/diagrams/upload-swimlane.mmd"
```

## Choosing a package type

Select **Add dataset**, and choose the **Data package type** first. The
type decides which files the dataset needs and how they are checked:

| Type | Use it for | Loaded into the Warehouse |
|---|---|---|
| [Camera trap data package (Camtrap DP 1.0.2)](../developer/package-types/camtrap_dp_1_0_2.md) | Camera-trap deployments, media and observations | Yes |
| [Animal movement tracks (REWI movement v1, Movebank attributes)](../developer/package-types/rewi_movement_v1.md) | Tagged animals and their GPS fixes | Yes |
| [Facility register (REWI facility v1)](../developer/package-types/rewi_facility_v1.md) | Facilities, their characteristics and infrastructure | Yes |
| [Facility operations schedule (REWI operations v1)](../developer/package-types/rewi_operations_v1.md) | Curtailment, mowing, grazing and other operations | Yes |
| [Survey effort (REWI effort v1)](../developer/package-types/rewi_effort_v1.md) | Carcass searches, acoustic nights, point counts and telemetry | Yes |
| [Wildlife field observation surveys (SolSource Established Plot 1.0.0)](../developer/package-types/solsource_plot_1_0_0.md) | Wildlife surveys at established plots, transects and points: sites, locations, surveys, observations. Cannot be made Public yet | No, validated only |
| [Single tables (legacy starter templates)](../developer/package-types/legacy_table_v1.md) | Site metadata and water-quality samples | No, validated only |
| **Other data – not a data package (unvalidated)** | Anything else, such as reports, rasters or spreadsheets in your own layout | No, stored as files only |

The portal's **Data package types** page, `/package-types`, shows each
type's files and fields, with its Table Schemas and an example package to
download. Starting from the example is the quickest way to get the columns
right. You cannot change the type once the dataset has data files.

![The new-dataset form, with the package type (1), research project (2) and access tier (3) fields outlined](../assets/screenshots/dataset-new.png){ .screenshot }

## Filling in the dataset form

These fields need care:

| Field | What to enter |
|---|---|
| **Research project** | The project the data belongs to. This field is required. See [Linking a dataset to a project](projects-and-papers.md#linking-a-dataset-to-a-project). |
| **Organization** | The owner. Only organizations where you are a Data Manager or an Administrator are listed. |
| **Access** | The tier. The default is Restricted Access. See [Access tiers](tiers.md). |
| **License** | CC BY 4.0 for PUBLIC data. |
| **Allow these data to contribute to summary statistics and models** | Off by default. See [Aggregate use](tiers.md#aggregate-use). |
| **Where were the data collected?** | The study area and the **Location detail shown to others**. Optional, but it lets people find the dataset by location. See [Study area](#study-area). |
| **Data collected from**, **Data collected to**, **Taxa** and **US states** | Nothing, for a type loaded into the Warehouse. The portal fills them in from the validated data. |
| **Facilities** | The codes of the facilities the data comes from, such as `SOL-TX-0042`. |

## Study area

The **Where were the data collected?** section of the form takes the area
the data come from. It is optional. For a type loaded into the Warehouse
you can leave it to the portal, which fills it in from your validated
data; choose **Use my own area instead** to give your own. An area you
give always wins: later loads do not replace it. **Use the area from my
data instead** hands it back to the portal, and **Remove study area**
deletes it.

There are three ways to give the area:

- **Upload a file**: GeoJSON (`.geojson`, `.json`), KML or KMZ, up to 1 MB,
  with longitude and latitude in WGS 84 (EPSG:4326). Only the shapes are
  kept. Names, descriptions and other details in the file are discarded,
  and the file itself is not stored.
- **Draw on the map**: choose **Area**, **Line or transect** or **Point**
  and click on the map. The switch at the top right of the map changes
  between **Street map** and **Outlines only**. Finish each area or line with **Finish shape**.
  Everything you draw is added together.
- **Paste GeoJSON (advanced)**: a geometry, Feature or FeatureCollection.

Points, lines and areas can be combined. A file with more than 1,000
shapes or 50,000 points is refused; an outline with more than 5,000 points
is simplified, and the preview says so. Upload the outline of the study
area, not every site or GPS fix.

### What others see

The preview shows **What your organization sees** next to **What everyone
else sees**. Your organization, sysadmins and people you grant access to
the data see the exact shape. Everyone else sees it at the level chosen in
**Location detail shown to others**:

| Choice | What others see |
|---|---|
| **County (recommended)** | One box per state, around the counties the area lies in. Small counties are grouped with their neighbours, so a box always covers at least 2,500 km². A small site, such as a lek or a short transect, is placed in the one county that holds it. |
| **State** | One box per state the area lies in. |
| **Exact shape (public datasets only)** | The shape itself, to everyone. Do not choose it for sensitive species, nest or roost sites, or confidential facilities. |

If the dataset's research project also has datasets that are not public,
**Exact shape** asks you to tick **I understand** before it saves: the
exact outline of public data, shown next to them, could reveal where
their sites are. The project map shows such a dataset at county level to
people without access, but its own page, search and the catalog feed show
the exact shape.

The preview names the counties or states, and the same list appears under
the map on the dataset page.

### Converting a shapefile

The portal does not read shapefiles. Convert one to GeoJSON or KML first,
in WGS 84:

- **QGIS**: right-click the layer, then **Export** > **Save Features As**.
  Choose the format **GeoJSON** (or **Keyhole Markup Language [KML]**),
  set **CRS** to **EPSG:4326 - WGS 84**, and save.
- **ArcGIS Pro**: run the **Features To JSON** tool with **Output to
  GeoJSON** and **Project to WGS_1984** ticked, or the **Layer To KML**
  tool.
- **GDAL** on the command line:
  `ogr2ogr -f GeoJSON -t_srs EPSG:4326 study_area.geojson study_area.shp`
- **Google Earth** or **Google My Maps** already save KML or KMZ: upload
  that file.

If the portal says the file "uses a map projection the portal cannot
read", it was saved in a projected system such as UTM: export it again
with EPSG:4326. If it says the area is outside North America, longitude
and latitude are probably swapped; **Swap and retry** fixes that.

## Adding the files

Each file of a data package has a *role*, which decides the Table Schema it
is checked against. For example, a Camtrap DP package has the roles
`deployments`, `media` and `observations`. When you add a file, choose its
**Role in the data package**. Choose **Supplementary file** for files such
as protocols, reports and site photos, which the portal stores but never
validates or loads.

The files of a Restricted Access or PRIVATE dataset must be uploaded, not linked,
because the portal cannot control access to a file on another site. Each
uploaded file can be up to 1 GB. Do not upload camera-trap photos and
videos. The `media` table links to wherever you keep them.

## Importing a whole package

If you already have a `datapackage.json`, you can add all its files at
once:

1. Zip the `datapackage.json` together with its CSV files.
2. On the dataset page, select **Import data package**.
3. Choose the **Data package type** and the file, and select **Import**.

The portal adds one file for each file listed in `datapackage.json`. A
file whose `name` there matches a role of the type gets that role, and any
other file becomes a supplementary file.

## Reading the validation reports

The portal validates a dataset each time a file is added or changed, in
two stages.

First, it checks each file against the Table Schema of its role: column
names and types, required and allowed values, and unique keys. A file of
up to 10 MB is checked while you wait. If it fails, the form shows the
report and does not save the file. A larger file is saved at once and
checked in the background, and then shows its result. Select the file to
see its report.

Second, when every file has a result, the portal checks the package as a
whole: the type's profile, that every required role is present, and the
links between files. For example, the `deploymentID` of every observation
must exist in `deployments`. The **Data package** box on the dataset page
shows the result, such as **Valid data package** or **Failed package
validation**. Its **Validation report** lists each problem with its file,
row and field. If there are many problems, it lists only the first ones.

![A package validation report, with the failing rows and fields](../assets/screenshots/validation-report.png){ .screenshot }

## Promotion to the Warehouse

When a package of a Warehouse type passes validation, the portal
*promotes* it: it copies the rows into the Warehouse, links them to
facilities, sites and taxa, and fills in the dataset's states, taxa, dates
and study area. If a later change fails validation, the Warehouse keeps
the last valid version, so evidence never disappears in the middle of an
edit.

## Unvalidated data

For anything that fits no package type, choose **Other data – not a data
package (unvalidated)**, and select the check box **I understand that
these files will not be validated and will not be included in the
Wildlife Evidence Warehouse.**

An unvalidated dataset is stored as files only, with no preview table and
nothing in the Warehouse. Its page, its file pages and its search results
carry a warning. On the dataset page, it reads:

> **Unvalidated data:** these files have not been checked against a REWI
> data-package schema. They are stored as files only and are not included
> in the Wildlife Evidence Warehouse.

A supplementary file carries the same warning on its own page. An
unvalidated dataset still has a tier, a project and a licence, and the
same download rules apply. To find unvalidated datasets, filter a search
on **Validation**.

![The unvalidated-data warning on a dataset page](../assets/screenshots/unvalidated-warning.png){ .screenshot }

## Dataset history

The portal records every change to a dataset and its files. The dataset's
**Governance** tab shows its activity to everyone who can see the dataset.
Members of the owning organization also see its validation runs, access
decisions and Warehouse loads there.

## Troubleshooting

| Symptom | Cause | Fix |
|---|---|---|
| A file fails with errors about columns of another file | The file has the wrong role, such as `media` for observations | Edit the file, and change its **Role in the data package**. |
| The **Data package** box stays at **Validation pending** | A required file is missing, such as one of the three files of a Camtrap DP package | Add the missing file. |
| The report lists broken links between files | A row refers to a key that another file lacks, such as a `mediaID` that is not in `media` | Upload a corrected file to replace the old one. |
| Dates fail validation | The dates are not in ISO 8601 with a time zone | Write dates such as `2024-03-01T06:00:00-06:00`. |
| You cannot change the **Data package type** | The dataset already has data files | Delete the files first, or create a new dataset. |

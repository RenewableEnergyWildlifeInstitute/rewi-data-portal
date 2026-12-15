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

Choose **Contribute data → Add a dataset**, and choose the **Data package type** first. The
type decides which files the dataset needs and how they are checked:

| Type | Use it for | Loaded into the Warehouse |
|---|---|---|
| [Camera trap surveys (REWI Camera Trap 1.0.0)](../developer/package-types/rewi_camera_trap_1_0_0.md) | **Use this for new camera data.** Camera traps at fixed sampling locations: deployments, images and videos, software runs and reviews, identifications per image or event. Shares sites and sampling locations with the other REWI types. Cannot be made Public yet | Not yet: checked and stored only |
| [Camera trap data package (Camtrap DP 1.0.2)](../developer/package-types/camtrap_dp_1_0_2.md) | Camera-trap deployments, media and observations that exist only as Camtrap DP | Yes |
| [Animal movement tracks (REWI movement v1, Movebank attributes)](../developer/package-types/rewi_movement_v1.md) | Tagged animals and their GPS fixes | Yes |
| [Facility operations schedule (REWI operations v1)](../developer/package-types/rewi_operations_v1.md) | Curtailment, mowing, grazing and other operations | Yes |
| [Wildlife field observation surveys (REWI Observational 1.0.0)](../developer/package-types/rewi_observational_1_0_0.md) | Wildlife surveys at established plots, transects and points: sites, locations, surveys with their search effort, observations. Cannot be made Public yet | Yes |
| [Acoustic detector surveys (REWI Passive Acoustic 1.0.0)](../developer/package-types/rewi_passive_acoustic_1_0_0.md) | Recordings from bat, bird, frog or insect detectors at fixed stations: deployments, recordings, identifications and nightly presence. Cannot be made Public yet | Not yet: checked and stored only |
| **Other data – not a data package (unvalidated)** | Anything else, such as reports, rasters or spreadsheets in your own layout | No, stored as files only |

The facility register ([REWI facility v1](../developer/package-types/rewi_facility_v1.md))
is curated reference data, so only sysadmins see it in the form. Ask a portal
administrator to register a facility that is missing.

The portal's **Data package types** page, `/package-types`, shows each
type's files and fields, with its Table Schemas and an example package to
download. Starting from the example is the quickest way to get the columns
right. You cannot change the type once the dataset has data files.

Wildlife field observation surveys also come as an **Excel data-entry
template** (and a filled example) on that type's page. It has one sheet per
file, drop-down lists for coded fields, and a note on every column giving its
meaning, unit and allowed values. When it is filled in, export each sheet to
a CSV file as its *Start here* sheet explains, and upload those files.
[Entering data in Excel](excel-template.md) walks through it.

![The new-dataset form, with the package type (1), research project (2) and Access & license (3) fields outlined; below the access choice, the Contribute to the Evidence Warehouse checkbox](../assets/screenshots/dataset-new.png){ .screenshot }

## Filling in the dataset form

These fields need care:

| Field | What to enter |
|---|---|
| **Research project** | The project the data belongs to. This field is required for Public and Restricted Access data; Private data cannot join a project. See [Linking a dataset to a project](projects-and-papers.md#linking-a-dataset-to-a-project). |
| **Organization** | The owner. Only organizations where you are a Data Manager or an Administrator are listed. |
| **Access & license** | The tier, which also sets the licence: CC BY-SA 4.0 for Public, owner-managed for Restricted Access, "Private – files kept within the organization" for Private. There is no separate licence field. The default is Restricted Access. See [Access tiers](tiers.md). |
| **Contribute to the Evidence Warehouse** | Ticked and locked for Public data. For Restricted Access and Private data it is off unless you tick it; when you tick it, also tick "I confirm that I have the appropriate permissions and data sharing agreements to contribute this data." The form is not saved without it. See [Contributing to the Evidence Warehouse](tiers.md#contributing-to-the-evidence-warehouse). |
| **Embargo until** and **Reason for the embargo** | Optional. A date holds back the files and the Warehouse loading until 00:00 UTC on that date; your organization, people you grant access and the listed members of the dataset's research project can still download. The reason is an optional note for colleagues. See [Embargo](tiers.md#embargo). |
| **Where were the data collected?** | The study area and the **Location detail shown to others**. Optional, but it lets people find the dataset by location. See [Study area](#study-area). |
| **Data collected from**, **Data collected to**, **Taxa** and **US states** | Usually nothing. The portal fills them in from your data once it passes validation. See [Fields filled from your data](#fields-filled-from-your-data). |
| **Facilities** | The codes of the facilities the data comes from, such as `SOL-TX-0042`. Left blank, the portal fills in the facilities your data names, if it knows them. |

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
| **Exact shape (public datasets only)** | The shape itself, to everyone. Do not choose it for sensitive species, nest or roost sites, or confidential facilities. Not available when the dataset's taxa include a sensitive taxon (see below). |

For example, a camera-trap grid of about 3 km by 1 km in Tom Green County,
Texas, shown at **County** level:

![The study area preview with "What Alpha Energy sees" (the owning organization) selected, zoomed in: the exact outline of a small camera-trap grid, drawn as a dashed blue rectangle](../assets/screenshots/study-area-org.png){ .screenshot }

![The same preview with "What everyone else sees" selected: a box tens of kilometres across around San Angelo, with the sentence "Everyone else sees: a box around Tom Green County, TX." below the map](../assets/screenshots/study-area-public.png){ .screenshot }

If the dataset's research project also has datasets that are not public,
**Exact shape** asks you to tick **I understand** before it saves: the
exact outline of public data, shown next to them, could reveal where
their sites are. The project map shows such a dataset at county level to
people without access, but its own page, search and the catalog feed show
the exact shape.

The preview names the counties or states, and the same list appears under
the map on the dataset page.

### Sensitive taxa

REWI keeps a list of sensitive taxa: species whose exact locations must
not be published, such as those collected for the pet trade. A row for a
genus covers every species in it. If any name under **Taxa**, typed by
you or filled in from your data, is on the list, **Exact shape** is not
available:

- the preview says so as soon as it knows the taxa, and the form refuses
  to save **Exact shape**, naming the taxon. Choose **County** or
  **State**;
- if the taxa are filled in from your data after you chose **Exact
  shape**, or the dataset is harvested from another catalogue, the portal
  shows the study area at county level instead. A note on the dataset
  page, which only your organization sees, says why.

REWI scientists maintain the list. Until they fill it in, no taxon is
blocked.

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

If the role is still empty when you choose the file, the form selects the
role the file name names, such as **Surveys** for `Surveys.csv` or
`surveys_2025.csv`, and shows "Role set from the file name"; check it, and
change it if it is wrong.

The files of a Restricted Access or Private dataset must be uploaded, not linked,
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

The portal also reads the files straight away and fills in the dataset's
blank dates, taxa, states and facilities, so you can check them before
validation finishes. A message lists the fields it filled.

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

A dataset whose package passed gets a green **VALIDATED** badge on its
page and in search results; others show **VALIDATING**, **VALIDATION
FAILED** or **UNVALIDATED**. Only a valid dataset that is contributed and
not under embargo is loaded into the Evidence Warehouse.

![A package validation report, with the failing rows and fields](../assets/screenshots/validation-report.png){ .screenshot }

## Fields filled from your data

When your package passes validation, the portal reads the files and fills
in these fields, for every package type, whether or not it is loaded into
the Warehouse:

| Field | Taken from |
|---|---|
| **Data collected from**, **Data collected to** | The earliest start and the latest end date in the data, such as the deployment or survey dates. |
| **Taxa** | The distinct scientific names in the data (up to 500). |
| **US states** | The states that the data's coordinates fall in. |
| **Facilities** | The facility codes the data names, such as `facility:SOL-TX-0042` in Camtrap DP `deploymentGroups`, or a REWI Observational `eiaPlantCode`, which is looked up as the facility with that EIA plant code. Only facilities the portal knows are added. |

The portal only fills **blank** fields. It never replaces something you
typed:

- A filled-in value is labelled **Filled from your data** on the dataset
  page and on the edit form.
- While a field still shows the value the portal filled in, a later
  upload updates it. For example, adding a new survey moves **Data
  collected to** on.
- Once you change the value, it is yours, and the portal leaves it as you
  set it. If you empty the field, the portal fills it in again next time.
- If the data says more than your value, the dataset page shows a note to
  you and the other editors, such as "Your data also covers NM." or "Your
  data starts earlier, on 2024-03-01." Add the value if it belongs, or
  leave yours as it is.
- A facility code that the portal does not know is not added. The note
  lists it, so you can check it or ask a curator to add the facility.

Only a package that passes validation fills fields. When the package is
also loaded into the Warehouse, the load may refine the filled-in values
under the same rules: for example, it uses more detailed state
boundaries and the matched scientific names of the taxa.

## Promotion to the Warehouse

When a package of a Warehouse type passes validation, the portal
*promotes* it: it copies the rows into the Warehouse, links them to
facilities, sites and taxa, and fills in the dataset's blank states, taxa
and dates (see [Fields filled from your data](#fields-filled-from-your-data))
and its study area. If a later change fails validation, the Warehouse keeps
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

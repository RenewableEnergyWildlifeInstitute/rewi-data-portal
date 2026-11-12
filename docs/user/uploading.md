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
| **Location precision shown to others** | County by default. See [Location precision](tiers.md#location-precision). |
| **Study area**, **Data collected from**, **Data collected to**, **Taxa** and **US states** | Nothing, for a type loaded into the Warehouse. The portal fills them in from the validated data. |
| **Facilities** | The codes of the facilities the data comes from, such as `SOL-TX-0042`. |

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

# Uploading data

Only **Data Managers** and **Administrators** of an organization can publish
(R19). If you are not in an organization, ask to join one: see
[Getting started](getting-started.md#joining-an-organization-r18-r26-r27).

The portal does not run field-data tools such as Trapper (R32). It accepts
**Frictionless data packages**: you choose the schema your files follow and
the portal validates them against it.

## Overview

```mermaid
--8<-- "docs/diagrams/upload-swimlane.mmd"
```

## 1. Choose a package type

Select **Add dataset** and pick the **Data package type** first. It decides
which files the dataset needs and how they are checked. The types shipped in
v1 are:

| Type | Use it for | Loaded into the Warehouse |
|---|---|---|
| [Camera trap data package (Camtrap DP 1.0.2)](../developer/package-types/camtrap_dp_1_0_2.md) | Camera-trap deployments, media and observations | yes |
| [Animal movement tracks (REWI movement v1)](../developer/package-types/rewi_movement_v1.md) | Tagged animals and GPS fixes (Movebank attribute names) | yes |
| [Facility register (REWI facility v1)](../developer/package-types/rewi_facility_v1.md) | Facilities, their characteristics and infrastructure | yes |
| [Facility operations schedule (REWI operations v1)](../developer/package-types/rewi_operations_v1.md) | Curtailment, mowing, grazing and other operations | yes |
| [Survey effort (REWI effort v1)](../developer/package-types/rewi_effort_v1.md) | Carcass searches, acoustic nights, point counts, telemetry | yes |
| [Single tables (legacy starter templates)](../developer/package-types/legacy_table_v1.md) | Site metadata and water-quality samples | no, validated only |
| **Other data – not a data package (unvalidated)** | Anything else: reports, rasters, spreadsheets in your own layout | no, stored as files only |

The portal's **Data package types** page (`/package-types`) shows each
type's files and fields, and offers its Table Schemas and an example
package for download. Starting from the example is the quickest way to get
the columns right.

The type is locked once the dataset has data files. To change it, delete
the files first, or create a new dataset.

![The new-dataset form, with the package type, research project and access tier fields outlined](../assets/screenshots/dataset-new.png){ .screenshot }

## 2. Fill in the dataset form

| Field | Notes |
|---|---|
| **Research project** | Required. See [Projects and papers](projects-and-papers.md). |
| **Organization** | The owner. Only organizations where you are a Data Manager or Administrator are listed. |
| **Access** | PUBLIC, META-ONLY (default) or PRIVATE. See [Access tiers](tiers.md). |
| **License** | PUBLIC data must use CC BY 4.0. |
| **Allow these data to contribute to summary statistics and models** | Opt-in for META-ONLY and PRIVATE data. See [aggregate use](tiers.md#aggregate-use). |
| **Location precision shown to others** | County by default. |
| **Study area, dates, taxa, US states** | Leave these empty for warehoused types: they are filled in from the validated data. |
| **Facilities** | Facility codes such as `SOL-TX-0042`. They help link your data to the right facility. |

## 3. Add the files, each with its role

Each file of a data package has a **role**: for Camtrap DP these are
`deployments`, `media` and `observations`. When you add a file, choose its
**Role in the data package**. The role decides which Table Schema the file
is checked against. The list offers only the roles of the dataset's type,
plus **Supplementary file** for things like protocols and photos of the
site. Supplementary files are stored but never validated or loaded.

For META-ONLY and PRIVATE datasets, files must be **uploaded**, because an
external link could not be protected.

### Or import a whole package

If you already have a `datapackage.json`, or a `.zip` that holds one, use
**Import data package** on the dataset page
(`/dataset/<name>/import-package`). The portal creates one file per
resource in the descriptor, taking each role from the resource `name`.

## 4. Read the validation reports

Validation happens on every upload and every change (R11), at two levels.

**Each file** is checked against its role's Table Schema: column names,
types, required values, allowed values, unique keys.

- Files up to **10 MB** are checked while you wait. If a file fails, the
  form shows the report and the file is not saved. Fix it and upload it
  again.
- Larger files are saved straight away with the status **pending** and
  checked in the background. The file then shows a **valid** or
  **invalid** badge. Select it to see the report.

**The package as a whole** is checked once every file has its own result:
the type's profile, that every required role is present, and the links
between files (for example, every observation's `deploymentID` must exist
in `deployments`). The dataset shows **Package validation**: success or
failure. Its page at `/dataset/<name>/package-validation` lists the
problems, each with the file, row and field. Only the first 1,000 problems
are listed.

![A validation report with the failing rows and fields](../assets/screenshots/validation-report.png){ .screenshot }

!!! tip "Common problems"
    - **Wrong role**: a file uploaded as `media` that is really
      `observations`. Edit the file and change its role.
    - **Missing required role**: a Camtrap DP dataset needs all three
      files. Package validation waits until they are there.
    - **Broken links between files**: an observation refers to a
      `mediaID` that is not in `media`. Upload a corrected file to replace
      the old one.
    - **Dates**: use ISO 8601 with a time zone, such as
      `2024-03-01T06:00:00-06:00`.

### What happens after validation succeeds

For types loaded into the Warehouse, a successful package is **promoted**.
Its rows are copied into the Wildlife Evidence Warehouse, linked to
facilities, sites and taxa, and the dataset's states, taxa, dates and
study area are filled in from the data. The dataset page then shows
**Loaded into the Wildlife Evidence Warehouse**.

If a later edit fails validation, the Warehouse **keeps the last valid
version**, and the dataset says from when. Evidence never disappears in
the middle of an edit.

## Unvalidated data

Choose **Other data – not a data package (unvalidated)** for anything that
does not fit a package type (R8). You must tick *I understand that these
files will not be validated and will not be included in the Wildlife
Evidence Warehouse.*

Such a dataset:

- is stored as files only. It gets no preview table, and none of its
  contents go into the Warehouse (R10);
- is marked everywhere it appears (dataset page, file pages and search
  results) with this warning (R9):

> **Unvalidated data:** these files have not been checked against a REWI
> data-package schema. They are stored as files only and are not included
> in the Wildlife Evidence Warehouse.

It still has a tier, a project and a licence, and the same download rules
apply. Searches can filter on **Validation: unvalidated**.

![The unvalidated-data warning on a dataset page](../assets/screenshots/unvalidated-warning.png){ .screenshot }

## Editing and history

Every change to a dataset or its files is recorded (R12). The dataset's
**Governance** tab (`/dataset/<name>/governance`) brings together the
activity stream, validation runs, tier and access decisions and Warehouse
loads. Members of the owning organization see everything there. Others see
only the activity titles.

# Entering data in Excel

Wildlife field observation surveys (REWI Observational 1.0.0) can
be entered in an Excel workbook instead of written as CSV files by hand.
Acoustic detector surveys (REWI Passive Acoustic 1.0.0) and camera-trap
surveys (REWI Camera Trap 1.0.0) have workbooks too, offered on their
type's page in the same way; this page uses the
observation surveys as its example.
This page covers the portal's part: where to get the workbook, how to turn
it into files the portal accepts, and how to upload them. It also
summarises how to fill the workbook in.

The full guide for data-entry crews, sheet by sheet, is
[Filling in the Excel workbook](https://github.com/RenewableEnergyWildlifeInstitute/rewi_portal-standards/blob/main/profiles/rewi-observational/docs/data-entry-workbook.md)
in the REWI portal standards. The standards define the data; the workbook
is generated from them, so the guide there is always the one that matches
the workbook.

## Get the workbook

Open the portal's **Data package types** page, `/package-types`, and choose
**Wildlife field observation surveys (REWI Observational 1.0.0)**.
Under **Downloads** there are:

| Download | What it is |
|---|---|
| **Data-entry template (.xlsx)** | The blank workbook: one sheet per file of the package |
| **Filled example (.xlsx)** | The same workbook filled with a fictional desert tortoise survey |
| **Example package (.zip)** | The same example as CSV files |

Take a fresh copy of the template for every dataset, and do not change its
layout: no renamed, added, moved or deleted columns or sheets. The
workbook's *Start here* sheet names the version of the standard it was made
for. Download it again after the portal moves to a new version of the
standard.

## Fill it in

The workbook explains itself: its *Start here* sheet, a note on every
column header (hover over the column name), a *Field guide*, the
*Vocabularies* with every allowed value and its meaning, and the *Rules*.
The points crews most often get wrong:

- **Fill the sheets from left to right.** They are in the order the tables
  link: `sites`, `site_facilities`, `taxa`, `sampling_locations`, the
  `sampling_location_*` sheets, `surveys`, `survey_covariates`,
  `observations`, `opportunistic_observations`. Link columns, such as
  `surveys.samplingLocationID`,
  then offer the identifiers you already typed. Identifiers are
  case-sensitive.
- **Dark blue headers are required**, light blue optional. A red underline
  marks the table's identifier. **Italic headers** are columns with a
  vocabulary: the header note names it, and the *Vocabularies* sheet lists
  its values and what each means.
- **Coded columns have a dropdown**, and Excel refuses other values.
  `observations.behavior` and `sampling_location_management.managementMethods` may
  hold several values separated by `;` with no spaces, such as
  `flying;nectaring`. Excel shows a message when you type a list; choose
  **OK** to keep it.
- **Dates** are `YYYY-MM-DD`. **Date-times** are local time with the UTC
  offset, seconds included, such as `2023-03-02T07:30:00-08:00`, never
  `Z`. These columns are formatted as Text; keep them that way.
- **Numbers** go without units. Proportions such as `proportionSearched`
  and `panelDensity` (on the `sampling_location_solar_arrays` sheet) are from 0 to
  1, not percents.
- **Leave a cell empty** when the value was not recorded. Do not write
  `NA`, `null`, `-` or `0`.
- **Globe temperatures** (`globeTemperatureUnderPanels` and
  `globeTemperatureBetweenRows` in `survey_covariates`) are read from the
  black globe of a handheld heat-stress (WBGT) meter, its centre 10 cm
  above the ground, once the reading has settled: one in the shade under
  the panels and one in the sun between rows, in the same survey. Give the
  meter's make and model in `instrument` and `inSituMeasurement` as the
  `source`.
- **Habitat classes** are checked in the order of their list:
  `sampling_location_habitats.habitatClass` is the first class whose definition
  fits, so ground under the panels is always `panelRows`. `rank` 1 is the
  class with the largest area.
- **Management**: `mowingsPerYear` is filled in exactly when
  `managementMethods` includes `mown` or `hayed`. `none` and `hardSurface`
  stand on their own. `validTo` is the last day of the period.
- **Fencing** goes on `sampling_location_facilities`: `fenceType` (or
  `noFence`), `fenceHeight_m`, and `fenceGaps`, whether gaps are
  intentional, unintentional or both. When there are gaps, give the width
  and height of the largest in `fenceGapWidth_m` and `fenceGapHeight_m`.
  With `noFence`, leave the other fence columns empty.

Excel checks values as you type them, but not pasted values, not whether
required columns are filled, and not the rules. Most rules are not checked
by the portal yet either (see [What the portal checks](#what-the-portal-checks)),
so go through the workbook's *Rules* sheet by hand.

## Turn the workbook into files

The portal does not read `.xlsx` files as data. Turn the workbook into one
CSV file per sheet in one of two ways.

- **With Python** (recommended): the standards repository has a converter,
  `scripts/xlsx_to_package.py`. It writes every CSV with every column, in
  the format the schemas expect, and a `datapackage.json`, and it stops
  with a message on problems such as a renamed column, an Excel error like
  `#N/A`, or a date-time without its UTC offset. The standards guide shows
  how to install and run it.
- **In Excel only**: for each sheet with rows, and for the required sheets
  `sites`, `taxa`, `sampling_locations`, `surveys` and `observations` even when
  empty, choose **File → Save As → CSV UTF-8 (Comma delimited)** and name
  the file exactly as the sheet, such as `surveys.csv`. Excel saves only
  the open sheet. Keep every column, even empty ones: the portal rejects a
  file with a missing column.

## Upload the files

1. Choose **Contribute data → Add a dataset**, choose the data package type
   **Wildlife field observation surveys (REWI Observational 1.0.0)**,
   and fill in the form as described in
   [Filling in the dataset form](uploading.md#filling-in-the-dataset-form).
   The package metadata, such as its title and licence, comes from this
   form.
   Datasets of this type cannot be made Public yet.
2. Add the files, in either of these ways:
    - add each CSV file and check its **Role in the data package**. The
      form picks the role from the file name, such as **Surveys** for
      `surveys.csv`;
    - if you used the Python converter, zip the output folder, with its
      `datapackage.json`, and use **Import data package**, as described in
      [Importing a whole package](uploading.md#importing-a-whole-package).
3. If you have shapes of your plots and transects in
   `location_geometries.geojson`, add that file as a **Supplementary
   file**. The portal stores it but does not check it yet.
4. Read the validation reports, as described in
   [Reading the validation reports](uploading.md#reading-the-validation-reports).
   Fix problems in the workbook, export again, and upload the corrected
   file to replace the old one.

## What the portal checks

The [type's page](../developer/package-types/rewi_observational_1_0_0.md)
lists what the portal checks. In short:

- each file, when you add it: column names, types, required values,
  allowed codes, patterns such as the `;` lists, and ranges;
- the package, once every file has a result: the links between files,
  the required files, unique combinations such as one survey per location
  and start time, and values that must be greater than 0.

The other rules of the standard, such as "`mowingsPerYear` only for mown
or hayed periods" or "a pair has exactly two locations", are not checked
yet. A package can pass validation and still break them.

## Troubleshooting

| Symptom | Cause | Fix |
|---|---|---|
| A file fails because a column is missing | The CSV was saved without an empty column, or a column was deleted from the sheet | Export from a fresh template, keeping every column. |
| A date-time fails | It ends in `Z`, has no seconds, or Excel turned it into its own date | Type it as text, such as `2023-03-02T07:30:00-08:00`, in a Text-formatted cell. |
| `behavior` or `managementMethods` fails its pattern | A space after `;`, a `;` at the start or end, or a misspelt value | Write values from the list joined by `;` only, such as `prescribedFire;mown`. |
| A code fails as not allowed | It was pasted, so Excel did not check it, or its capitals differ | Pick it from the dropdown. Codes are case-sensitive. |
| The package fails with broken links | A row names an identifier that its parent sheet lacks, such as a `surveyID` not in `surveys` | Add the parent row, or correct the spelling, and upload both files again. |
| A number fails or is read as text | It was typed with a unit, a `%` sign or a thousands separator | Type the number only. |

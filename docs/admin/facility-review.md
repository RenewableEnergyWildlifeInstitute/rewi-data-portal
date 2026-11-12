# Facility review

The REWI Wildlife Evidence Warehouse links each camera deployment, tag
deployment, survey bout and operations event to the *facility* it studied.
A facility can be a solar array, a wind farm or a reference site. This link
lets the Warehouse gather everything known about one facility. When the
Warehouse cannot work out the facility for some rows, it lists them for
review on the organization dashboard. This page explains how facilities are
matched and how to clear that list.

## Facility matching

Facilities are registered by datasets of the package type **Facility
register (REWI facility v1)**. A maintainer can also load the public USGS
databases of wind turbines and solar facilities.

When the Warehouse loads a dataset, it tries these methods for each row, in
order:

1. The row names a registered facility code in its package type's facility
   field. For example, a Camtrap DP deployment has `facility:SOL-TX-0042` in
   `deploymentGroups`, and an effort or operations file has a
   `facility_code` column.
2. The row names a known alias of a facility, or the dataset's
   **Facilities** field lists the facility. If the field lists several, the
   one nearest to the row is used.
3. The row's position lies within 2,000 m of a facility's footprint, or of
   its centre if it has no footprint. The nearest facility is used. Some
   package types use a different distance.
4. Nothing matches. The row is loaded without a facility and goes on the
   review list.

## Confidential facilities

A facility registered from a Restricted Access or PRIVATE dataset is
*confidential*. Public maps show it only at the centre of its county, and
its footprint is never published. It is not suggested when someone types a
facility code, and it does not appear on project maps. You can still type
its code in a dataset's **Facilities** field, and the Warehouse links data
to it as usual.

## Clearing facility keys

The **Facility keys to review** list is in the Warehouse panel of the
[organization dashboard](org-dashboard.md). Each entry shows the dataset,
the file, the value that did not match, the number of rows, and a suggested
facility when one is nearby. Rows that name no facility are listed by their
row key and position.

![Facility keys to review on the organization dashboard](../assets/screenshots/facility-review.png){ .screenshot }

A dataset's facility links change only when the Warehouse loads it again,
which happens when its files change. If you fix an entry without changing a
file, ask a maintainer to load the dataset again.

The fix depends on the cause:

| Cause | Fix |
|---|---|
| The file has a typo or an old code | Correct the code in the file and upload the file again. The dataset is loaded again, and the entry disappears. |
| The dataset does not list the facility | Add the facility's code to the dataset's **Facilities** field and save. The rows match at the next load. |
| The facility is not registered | Publish a Facility register dataset that registers it, or ask the facility's owner to publish one. Your rows match at your dataset's next load. |
| The location is not a facility, such as a control site | Leave the facility column empty. The rows are loaded without a facility, and they stay on the list. |

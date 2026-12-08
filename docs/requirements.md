# Requirements (as given by the client, 2026-10-14)

Numbered for traceability (R1…). Text is verbatim apart from numbering.

I would like you to work on a unified data management portal that uses CKAN as a base and utilizes frictionless data packages to validate information on wildlife data observations.

- R1. The system should allow users to publish their data openly, publish only the metadata for their data packages, or keep their data packages private.
- R2. The system should only allow data download for registered users, but all metadata should be discoverable without logging in.
- R3. The system should use a database cluster whereby CKAN has it's own database and a [cumulative database] where individual tables within data packages are added to matching related tables so that a superuser could, for example, query the camera trap observations, wildlife movement tracks, facility characteristics, research efforts, papers published, facility operations schedules, associated with any given facility.
- R4. Come up with a better, more descriptive name for the [cumulative database] and determine if it should actually be multiple databases.
- R5. A primary unit of organization should be the "research project" which connects users, datasets, and published papers.
- R6. The system should be deployable using Docker.
- R7. The system should follow the styling found on rewi.org
- R8. The system should be extensible to new data package types, but also accept non-data package data.
- R9. Non-data package data should come with a warning that they are unvalidated
- R10. Unvalidated data should only be stored as blobs and should not have it's components split out into tables in the [cumulative database]
- R11. Validation should occur when a dataset is uploaded or modified
- R12. Dataset modifications should be tracked to show governance
- R13. The system should be extensible to the addition of other data package types
- R14. The system should allow for scraping and database crosswalk using the DCAT standard
- R15. The system should include high-level visualizations about the coverage of data across the united states
- R16. The system should include a unified search portal that returns datasets, research projects, and papers
- R17. The system should allow users to sign up for an account
- R18. The system should allow for organizations to accept members
- R19. The system should NOT allow members who are NOT part of an organization to upload data
- R20. The system should allow members who are NOT part of an organization to download ONLY PUBLIC data
- R21. The system should allow for data sharing under 3 different terms. PUBLIC: CC-A, META-ONLY: Metadata are made public, but requests for data are routed to the owners, who may grant time-limited download priviiges, and PRIVATE: Owning organizations are the only ones who can see these data
- R22. The system should allow organizations to have different roles: Administrator, Data Manager, Viewer
- R23. The system should provide organizations with a dashboard so that they may see the status of their data contributions and how often they have been accessed.
- R24. The system should include high-level summary statistics and dashboards viewable by any users
- R25. The system should include other summary dashboards and simple simulation apps for logged in users. For example, roughly, where are data (summarized by state when a state has 5 studies from 3 owners) and a simulation app for the question: if I place a solar facility in X region with Y building and management methods, placed in Z landscape, what wildlife would I expect to see using camera trapping?
- R26. The system should NOT allow registered users to directly join an organization.
- R27. The system should only allow Superadmins and Organization admins to add registered users to their organization
- R28. Organization structure should be flat, not hierarchical
- R29. The system should be extensible to hosting new visualizations and apps
- R30. The system should be optimized for low-cost hosting options (<$10,000 per year)
- R31. The system should include documentation for users, administrators, maintainers, and developers which utilize both descriptions and figures which help those roles understand how they are intended to utilize the system
- R32. The system should not be deploying applications like Trapper. Instead, it should be designed to accept frictionless data packages. Data uploaders should be able to select which defined frictionless data schema their upload adheres to, which is then validated

## Starting points (per client, 2026-10-14)

- `ckan/extensions/ckanext-rewi_schemas` — imported from `~/dev/ckanext-rewi_schemas` (with history). That repository has since dropped its CKAN plugin and become [rewi_portal-standards](https://github.com/RenewableEnergyWildlifeInstitute/rewi_portal-standards), which the portal vendors (see [package types](developer/package-types.md#types-vendored-from-the-rewi-portal-standards))
- `apps/spatcovext` — imported from `~/dev/spatCovExt` (with history, plus uncommitted working changes)

## Client review (2026-11-19)

Verbatim apart from numbering. Decisions taken with the client on the same
day are noted in brackets.

- C1. Test: data contribution to projects that you are a partner on
- C2. UI modification: Projects Search: Groups needs to be dropped from side panel
- C3. UI modification: Side bar panel should include Taxa, States
- C4. UI modification: Projects Details: Deduplicate description
- C5. UI modification: Projects Details: Do not show People related projects or allow users to search by people related to projects.
- C6. New field: Projects: Funding Organizations (for note, REWRF would be a funding organization)
- C7. Field Renaming: Projects: Redefine Partners into: Collaborators
- C8. New field: Projects: Key Questions
- C9. UI modification: Apps and Tools renamed to Apps and Insights
- C10. Test: Activity stream and governance changes
- C11. Test: "Follow" feature for projects
- C12. New Feature: Turning on comments for datasets [signed-in users read and post; new comments wait for approval except from trusted authors; moderators are org Administrators and sysadmins]
- C13. New Feature: DOI minting to datasets and papers [sysadmins only; built against the DataCite test system until REWI has a DataCite repository]

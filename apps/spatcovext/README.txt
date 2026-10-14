README

Andrew Wilk
2025-09-05

Scripts that define functions for extracting spatial covariates for points or 
other features. The functions are used to document and streamline the process for
extracting spatial covariates at different buffers. We mostly use the R package
`terra` for this

The workflow of spatial extraction works as generally follows
- Identify the features require covariate extraction
  - CRS
  - Type
- Identify the buffer(s) that variables need to be extracted as
  - Vector
  - Units
- Buffer the target features
- Identify the spatial data to be summarized.
  - Should be gridded
  - CRS
-Begin summary
  - Transform vector features to the crs of the data
  - Provide some context or warning about the number of cells summarized

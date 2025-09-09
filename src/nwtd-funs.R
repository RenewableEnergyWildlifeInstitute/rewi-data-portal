#NWTD Dataset

# Code from previous work to summarize National Wind Turbine Datba --------
# Libs
source("./src/setup.R")

nwtd.setup <- function(){
  if(!dir.exists("./data/nwtd")){
    dir.create("./data/nwtd")
  }
  if(!dir.exists("./data/nwtd/archive")){
    dir.create("./data/nwtd/archive")
  }
  
  return("./data/nwtd")
  
}

# NWTD Download Function -----
## Function checks NWTD online and downloads data and exports to csv if necessary

nwtd.download <- function(return.data = F, nwtd.dir = nwtd.setup()){
  
  require(jsonlite)
  require(httr)
  
  # set internal paths
  uswtdb.url <- "https://energy.usgs.gov/api/uswtdb/v1/turbines?&"
  
  nwtd.status <- GET(url = paste0(uswtdb.url, "limit=1&offset=0"), 
                     add_headers(Prefer = "count=exact"))
  nwtd.ok <- nwtd.status$status_code == 200|206
  nwtd.length <- as.numeric(gsub(".+/", "", nwtd.status$headers$`content-range`))
  
  
  # Check if we have a cached version
  if(length(grepl("nwtd_*", list.files(nwtd.dir, pattern = ".csv"))) == 0){
    if(!nwtd.ok){
      stop("No Cached version present and US National Wind Turbine Database not status 200 or 206\nInstead returned status ", nwtd.status$status_code, "\nTry again later.")
    } else {
      message("No existing data present: Writing National Wind Turbine Database to CSV")
      nwtd <- GET(url = uswtdb.url)
      nwtd.df <- nwtd |> parse_json(simplifyVector = T) |> select(-1) # Drop first column which is just an index vector
      write.csv(nwtd.df, file.path(nwtd.dir, paste0("nwtd_", Sys.Date(), ".csv")))
      message("Write Complete.")
    }
  }
  
  # If we have a cached version, read it
  if(grepl("nwtd_*", list.files(nwtd.dir, pattern = ".csv"))){
    
    saved.fname <- list.files(nwtd.dir, pattern = ".csv")
    if(length(saved.fnames > 1)){stop("More than one nwtd present in the top level directory, please archive one")}
    message("Cached Version of nwtd Present: Checking file - ", saved.fname)
    
    saved.nwtd <- read.csv(file.path(nwtd.dir, saved.fname))
    
    # Check if cached version has equal length as online version
    if(nrow(saved.nwtd) == nwtd.length){
      message("Current Saved nwtd equivalent in length to online version. Using Saved version")
      nwtd.df <- saved.nwtd
    } else {
      message("Current Saved nwtd of unequal length to online version. Archiving and downloading new.")
      file.copy(from = list.files(nwtd.dir, pattern = ".csv", full.names = T),
                to = file.path(nwtd.dir, "archive", saved.fname),
                copy.date = T)
      
      file.remove(list.files(nwtd.dir, pattern = ".csv", full.names = T))
      message("Archived version of nwtd can be found at ", nwtd.dir, "/archive/", saved.fname)
      
      message("Downloading Most Recent nwtd data")
      nwtd <- GET(url = uswtdb.url)
      nwtd.df <- nwtd |> parse_json(simplifyVector = T) |> select(-1) # Drop first column which is just an index vector
      write.csv(nwtd.df, file.path(nwtd.dir, paste0("nwtd_", Sys.Date(), ".csv")))
      message("Write Complete.")
    }
  }
  if(return.data){return(nwtd.df)}
}

# Get NWTD Function -----
## Function to run the download function and return the data

nwtd.get <- function(){
  nwtd.download(return = T)
}

# Convert NWTD to Multipoint Function -----
## Function for modifying raw nwtd data into a multipoint object

## The database provides data mostly at the project level but includes some amount of information 
## at the turbine level. We convert the points file into a multipoint feature so that the aggregation 
## metrics (total MW) are meaningful at the multipoint level
## Note: Creates unique points for different projects because there were some overlap in "unknown project sites"

nwtd.convert.sf <- function(nwtd.df) {
  
  require(sf)
  require(dplyr)
  
  sf <- st_as_sf(
    nwtd.df,
    coords = c("xlong", "ylat"),
    crs = st_crs(4326) # Try global geodesic
  ) |> 
    mutate(uuid = paste(p_name, t_state, sep = "-")) |> 
    group_by(uuid) |> 
    mutate(n_phases = length(unique(p_year))) # Calculate number of phases by examining number of years for each uuid
  
  sf.multi <- aggregate(sf, list(name = sf$uuid), FUN = max) 
  
}
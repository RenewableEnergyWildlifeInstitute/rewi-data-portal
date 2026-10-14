# Main entry point for the Shiny App
library(shiny)

source("./ui.R")
source("./server.R")

shinyApp(ui = ui, server = server)


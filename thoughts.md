

Given these two datasets, try combining them to help manage the risk of a pole falling over. Create an API that returns a risk score (0-1) given a lat/long or a city (support either).

    Public soil data: https://sis.agr.gc.ca/cansis/nsdb/slc/index.html

    Climate data: https://climate.weather.gc.ca/




# Ingestion side. Keeping data update
A crawler that scrapes regularly to ingest the data sets and their own metadata. 
Perhaps some indicator to check if we need to crawl again.


# A model/agent trained on these dataset
- A component that clean data, standardize data, and store in another datastore
- A service for a plugged in model to use this.



# A serving API layer
an API that returns a risk score (0-1) given a lat/long or a city (support either).


# First iteration
Just store data locally.
Local model


# Open questions
- Is there any license to use/download?
- How to check if dataset is updated?
- What if the data schema changes?
- Probably we can track lineage, or "version-control" data.
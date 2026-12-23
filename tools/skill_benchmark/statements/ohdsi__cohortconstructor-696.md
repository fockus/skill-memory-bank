Handle leap year birthdays in demographicsCohort
@nmercadeb @catalamarti shouldn't min age be 18 in the case below?

``` r
library(CDMConnector)
library(CodelistGenerator)
library(PatientProfiles)
library(CohortConstructor)
#> 
#> Attaching package: 'CohortConstructor'
#> The following objects are masked from 'package:CDMConnector':
#> 
#>     intersectCohorts, unionCohorts
library(dplyr)
#> 
#> Attaching package: 'dplyr'
#> The following objects are masked from 'package:stats':
#> 
#>     filter, lag
#> The following objects are masked from 'package:base':
#> 
#>     intersect, setdiff, setequal, union

con <- DBI::dbConnect(duckdb::duckdb(), 
                      dbdir = eunomia_dir())
cdm <- cdm_from_con(con, cdm_schema = "main", 
                    write_schema = c(prefix = "my_study_", schema = "main"))

cdm$working_age_cohort <- demographicsCohort(cdm = cdm, 
                                             ageRange = c(18, 65), 
                                             name = "working_age_cohort")
#> Ã¢ÂÂ¹ Building new trimmed cohort
#> Adding birth date
#> Creating initial cohort
#> Trim age
#> Ã¢ÂÂ Cohort trimmed

cdm$working_age_cohort |> 
  addAge(indexDate = "cohort_start_date") |> 
  summarise(min_start_age = min(age), 
            median_start_age = median(age), 
            max_start_age = max(age))
#> Warning: Missing values are always removed in SQL aggregation functions.
#> Use `na.rm = TRUE` to silence this warning
#> This warning is displayed once every 8 hours.
#> # Source:   SQL [1 x 3]
#> # Database: DuckDB v0.10.3-dev775 [eburn@Windows 10 x64:R 4.4.0/C:\Users\eburn\AppData\Local\Temp\RtmpUJzNcL\file48942f7e6037.duckdb]
#>   min_start_age median_start_age max_start_age
#>           <int>            <dbl>         <int>
#> 1            17               18            18
```

<sup>Created on 2024-05-22 with [reprex v2.1.0](https://reprex.tidyverse.org)</sup>

### Additional contract requirements

For people born on February 29 of a leap year, `demographicsCohort()` and `trimDemographics()` derive age-based eligibility dates as follows:

- In years in which February 29 does not occur, the birthday anniversary is treated as occurring on March 1 of that year.
- The bounds of each age range are inclusive: a person enters at their minimum-age anniversary and remains eligible through the day before the anniversary at which they would exceed the maximum age.
- Records that end before the lower age bound is reached are excluded from the resulting cohort.

These rules apply across all supported age ranges and database backends.

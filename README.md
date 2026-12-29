# Austin serious crash dashboard

Where and when do serious road crashes happen in Austin, are they falling, and how far are they from emergency care?

This project combines about 74,000 City of Austin crash records with hospital, traffic and weather data. It has a Power BI report, a small Python and SQL pipeline, and an interactive web page.

![The web dashboard, with headline numbers, a map of crash hotspots and a ranked list of places](screenshots/web-dashboard.png)

**Open the live dashboard from the website link in the About box on this page.** Click a circle, bar or square to filter everything else.

**[Ask CrashLens your own question](https://austin-crash-dashboard.onrender.com/#chat).** It sleeps when nobody uses it, so the first visit may take about a minute.

<!-- Power BI screenshots: add the four pictures to the screenshots folder with these names, then delete this line and the last line of this block.

## The Power BI report

![Overview page](screenshots/power-bi-overview.png)
![Where page](screenshots/power-bi-where.png)
![Traffic page](screenshots/power-bi-traffic.png)
![Weather page](screenshots/power-bi-weather.png)

-->

## What it shows

Data from January 1, 2021 to December 9, 2026. The live page may show newer records.

| Question | Answer |
| --- | --- |
| Are serious crashes falling? | 291 in 2026 up to December 9, against 351 on the same dates in 2025, a drop of 17%. That one-year drop could still be chance. The fall since 2022, from 546, is clear. |
| Where should the city look first? | US 183 at East Riverside Drive. It has the most serious crashes of any place (10) and is about 5 miles from the nearest emergency hospital. |
| Which roads are dangerous, and which are just busy? | I-35 has the most serious crashes (400) but only 3.7 per 100 million miles driven. Rundberg Lane has 28, but 23.3 per 100 million miles. |
| When are crashes worst? | From midnight to 3 am, 5.7 of every 100 crashes are serious. From 3 to 6 pm it is 2.6. |
| Do rainy days have more serious crashes? | No clear difference: 1.23 a day, against 1.27 on dry days. |

## How it works

- **Power BI report:** Power Query downloads and cleans the data. DAX measures handle fair year-to-date comparisons, straight-line distance to 17 hospitals, a statistical test, a monthly forecast and crash rates per mile driven.
- **Pipeline:** `pipeline/pipeline.py` downloads the crash records, checks them with SQL and saves them in a SQLite database. If a check fails, the old data stays. `pipeline/questions.sql` has example queries.
- **Daily refresh:** a GitHub job downloads the newest crashes and rain each morning, checks them and updates the saved copy. If a check fails, the old data stays.
- **Web page:** a companion to the Power BI report, written in plain JavaScript. It loads the newest crash records from the city when it opens, and uses a saved copy if the city's site does not answer.

- **CrashLens, a multi-agent AI data analyst:** click **Ask the data** on the dashboard, ask a question in plain English and get a checked answer with its SQL. Three AI agents plan, query and check, inside limits that code enforces. The dashboard on GitHub Pages offers saved answers. To type your own question, use the [live version](https://austin-crash-dashboard.onrender.com/#chat), which has its own small server. See [`analyst`](analyst/README.md).

## What is in this repository

| Folder or file | What it is |
| --- | --- |
| `index.html`, `assets` | The web dashboard |
| `power-bi/AustinCrashes.zip` | The Power BI project. Reads data straight from the web |
| `power-bi/AustinCrashes-pipeline.zip` | The same report, reading files made by the pipeline |
| `pipeline` | Python and SQL code |
| `.github/workflows` | The daily refresh |
| `analyst` | CrashLens, the AI data analyst, with its tests and evaluation |
| `google-map` | Hotspots and hospitals, ready to import into Google My Maps |

To open the Power BI project, extract the zip to a short folder path, open `Austin.pbip` in Power BI Desktop and click **Refresh**. If it asks you to sign in to a site, choose **Anonymous**.

## Limits

- The city holds back about the last two weeks of crash records, and some reports arrive later. Recent counts can rise.
- Distances are straight lines, not drive times. The data does not say which hospital treated anyone.
- A hotspot is an intersection or road section with five or more serious crashes. That earns a closer look. It does not prove the road design is dangerous.
- Traffic volumes count vehicles only, and some street counts date from 2020.
- Rain is a daily total at the airport. It cannot show whether the road was wet when a crash happened.

## Data sources

- [Austin crash records](https://data.austintexas.gov/d/y2wy-tgr5), City of Austin, public domain. For information only, and may contain errors
- [Austin real-time traffic incidents](https://data.austintexas.gov/d/dx9v-zd7x), City of Austin (Power BI report only)
- [Hospital general information](https://data.cms.gov/provider-data/dataset/xubh-q36u), Centers for Medicare & Medicaid Services
- [Texas trauma facilities](https://dshs.texas.gov/dshs-ems-trauma-systems/trauma-system-development/texas-trauma-facilities), Texas Department of State Health Services
- Roadway inventory, Texas Department of Transportation
- [Daily weather records](https://noaa-ghcn-pds.s3.amazonaws.com/csv/by_station/USW00013904.csv) for Austin airport, NOAA
- Street map: © [OpenStreetMap](https://www.openstreetmap.org/copyright) contributors, shown with [Leaflet](https://leafletjs.com)

This is a personal project and is not affiliated with the City of Austin. I built it with help from an AI assistant.

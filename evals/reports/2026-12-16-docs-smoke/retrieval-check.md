Retrieval check: .docs-index, pricer commit 33c8484025fa0337e8638c5ab74afc3de454cbfc, embedding model nomic-embed-text, top 4

| Case | Result | Rank | Expected sources |
| --- | --- | --- | --- |
| doc-settlement-station | hit | 1 | docs/decisions/0003-city-value-at-settlement-station.md |
| doc-sea-cells | hit | 1 | docs/decisions/0003-city-value-at-settlement-station.md, docs/specs/002-era5-daily-temps.md |
| doc-rounding-ties | hit | 1 | docs/decisions/0004-settlement-rounding-daily-hdd.md |
| doc-season-label | miss | - | README.md, docs/specs/003-burn-analysis.md |
| doc-mx2t | hit | 1 | docs/decisions/0002-daily-tmax-tmin-source.md |
| doc-london-window | hit | 1 | docs/decisions/0005-per-station-observation-windows.md, docs/specs/002-era5-daily-temps.md |
| doc-parquet-reader | hit | 1 | docs/decisions/0001-parquet-reader.md |
| doc-missing-day | hit | 1 | docs/specs/006-rest-price-endpoint.md, README.md |

hits: 7/8 in top 4

## Data files: one CSV per water type

The portal reads three independent files from `data/input/`:

| Water type | File | Measurement columns |
| --- | --- | --- |
| Precipitation | precipitation.csv | precip_mm |
| Groundwater | groundwater.csv | gw_depth_m |
| Surface water | surfacewater.csv | water_flow_cms, water_level_m, wq_temp_c, wq_ec_uscm, wq_tds_ppm, wq_ph |

Each file stands alone. Required columns: `site_id`, `msmt_datetime`, `qc_flag`
and at least one measurement column. Optional: `name`, `project`, `watershed`,
`source`, `latitude`, `longitude`, `elevation`. Column order does not matter and
unknown columns are ignored (listed in the quality report). There is no separate
station file: station details are taken from each station's rows.

**To update the data, replace the whole file** with the sponsor's full export,
keeping the same file name (on GitHub: open `app/data/input/`, then
*Add file → Upload files*). The portal notices the change and rebuilds the
prepared data on its next page load. If a file has a problem, the portal shows
what is wrong and keeps showing the previous data until it is fixed.

# S4W Nepal — Streamlit Data Portal

A runnable, six-page draft using three independent CSVs (precipitation, groundwater, surface water).
The archive includes the original CSVs, prepared tables, commented Python code,
page-layout sketches, data contracts, and tests. No hosted service is created.

## Run locally (Windows / macOS / Linux)

Requires Python 3.11 or 3.12. Open a terminal **inside this extracted folder**:

```bash
python -m venv .venv
```

Activate on Windows PowerShell: `.venv\Scripts\Activate.ps1`

Activate on macOS/Linux: `source .venv/bin/activate`

```bash
python -m pip install -r requirements.txt
python -m streamlit run app.py
```

Prepared data is included, so the first launch does not need preprocessing.
The app rebuilds it automatically when a file in `data/input/` changes. To rebuild
by hand (for example after changing a scientific setting in `portal/config.py`):

```bash
python -m scripts.prepare_data
python -m pytest -q
```

All processing code stays outside the pages (`scripts/prepare_data.py`); the app
only triggers it. The cached loader invalidates when `data/processed/audit.json` changes.

## Where to edit

| File | Purpose |
| --- | --- |
| `app.py` | Entry point, navigation and persistent sidebar widgets |
| `pages/` | Home, Temporal, Spatial, Integrated, Data & Download, About |
| `portal/config.py` | Input files, units, seasons and coverage thresholds |
| `portal/processing.py` | Aggregation, climatology, trends and future tipper adapter |
| `portal/ui.py` | Cached loading, filters, accessible chart/table/download helper |
| `scripts/prepare_data.py` | Validates inputs and prepares tables offline |
| `docs/PAGE_LAYOUT.md` | Page sketches and feature inventory |
| `docs/DATA_CONTRACT.md` | Exact input/output schemas and scientific assumptions |
| `docs/QA.md` | Inspection findings, tests and limitations |
| `data/layers/` | Optional approved WGS84 GeoJSON boundaries |

## Current source-data constraints

- 5,002 input rows; 148 metadata stations. Metadata sources differ from observation
  sources and are explicitly mapped. Station identity is `(source, site_id)`.
- Rainfall is a January–October 2025 sample. Missing accumulation intervals mean
  its sums are **observed amounts**, not validated calendar-day totals. The UI
  does not imply that missing days are dry days.
- Set `CS_DAILY_CONFIRMED = True` only after S4W confirms that each rainfall row
  is a complete local-day amount dated to that day. Multiple rows on one day
  are still not certified; reconcile those upstream before using rain-day counts.
- Temperature is **water temperature**, not air temperature. Monthly/irregular
  observations cannot establish continuous daily temperature extremes.
- Tipping-bucket data and rivers/watersheds/wards are placeholders. The tipper
  transformation functions are implemented and tested on synthetic fixtures,
  but automatic ingestion into the portal is intentionally not enabled.
- Trends and climatologies are calculated only when eligibility checks pass.
  The supplied rainfall does not qualify. These are exploratory statistics,
  not climate normals or evidence of causation.

## Future tipping-bucket integration

1. Read `docs/DATA_CONTRACT.md` and fill `data/templates/tipping_bucket_template.csv`.
2. Add station metadata and approved tipper/CS pairs (template in `data/templates/`).
3. Run the preprocessing command. It produces separate `tipper_*.parquet`
   products: hourly, daily, monthly/seasonal/annual, extremes and diurnal.
4. Extend the long/summary adapter to include those products while preserving
   coverage and period boundaries. Do not simply melt interval rain into the CS
   adapter: that would lose complete-window checks.
5. Enable the currently placeholder dataset and matched-day comparison only
   after source conventions, QC and pairings are confirmed.

## Publishing with GitHub

GitHub stores the code; a Python app host runs Streamlit. Push this project to an
approved repository, retain `requirements.txt`, `.streamlit/config.toml`, `app.py`
and prepared data. Configure your host to run `python -m streamlit run app.py`.
On Streamlit Community Cloud choose the repository and `app.py` as the entrypoint.
Use a private repository/host until S4W approves publication of station locations
and observations. No credentials belong in the repository. The app performs no
writes and has no user-account system. Pin versions after your host's acceptance
checks; `requirements-tested.txt` records the versions tested for this draft.

## Design and accessibility

Light theme, clear units, full widget labels, keyboard-operable controls, visible
empty states, chart tables, CSV exports and map links outside the map. Interactive
HTML charts are self-contained; exported map tiles require internet. Plotly's
camera button exports PNG. No accessibility certification is claimed: complete
manual keyboard, screen-reader and small-screen checks before release.

## Technical references

- Streamlit navigation: https://docs.streamlit.io/develop/api-reference/navigation/st.navigation
- Streamlit caching: https://docs.streamlit.io/develop/api-reference/caching-and-state/st.cache_data
- Streamlit AppTest: https://docs.streamlit.io/develop/api-reference/app-testing/st.testing.v1.apptest
- SciPy Theil–Sen: https://docs.scipy.org/doc/scipy/reference/generated/scipy.stats.theilslopes.html
- Original Mann–Kendall is implemented explicitly in `portal/processing.py`, with
  tie-corrected variance and continuity correction, using annual summaries.

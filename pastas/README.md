# Pastas pipeline: groundwater models and return levels

For every groundwater series we:
1. Fit time-series models (Pastas) that explain the measured head from precipitation and evaporation.
2. Check whether each model is credible.
3. Pick one model per series.
4. Drive that model with a long synthetic climate to estimate how high or low the head gets once in T years (return levels, e.g. T = 10, 100, 1000).

The Boxplots cross sections and the app show those return levels. The monitoring dashboard shows which series have a usable model.

Everything runs on Databricks (or, for the validated series, on a laptop with `scripts/run_local.py`):
- **Code:** read from this Git folder.
- **Source:** read-only, from `gold_prd`.
- **Results:** written to our own schema `waterkeringbeheer_prd.jvanruitenbeek`. Model files go to the `misc_files` volume.

```
meting (raw) or validated_meting (reviewed)        KNMI 249 Berkhout P + Makkink E, radar P, lake, pressure
        │                                                       │
        ▼                                                       ▼
 build_manifest ──► fit_pastas_models: 29 model types per series (config/), checks, holdout R²
                            │  .pas files, fit_metrics, model_checks, simulations
                            ▼
                    run_extremes: each model × 16 IMPREX climate members → ~704 synthetic years
                            │  extremes, return levels, model_selection (the pick)
                            ▼
        app: pick family / overrule model ──► load_family_choice ──► views *_return_levels_chosen, *_model_in_use
                            │                                        └─► profile_return_levels ──► *_profile_return_levels
                            ▼
        export_results (git copy for the app)      monitoring dashboard (Pastas page)
```

## Which data

### Heads (`data_basis`)

Every notebook has a `data_basis` widget. Everything it reads and writes follows from it (`tarso_pipeline.paths`).

| `data_basis` | reads | tables | artefacts on the volume |
|---|---|---|---|
| `unvalidated` (default) | `gold_prd.hl_grondwaterpeilmeting.meting`: every row with a value, whatever its `validatie_status` | `unvalid_pastas_<kind>` | `…/pastas_pipeline/unvalid_pastas/run_yy_mm_dd/` |
| `validated` | `waterkeringbeheer_prd.jvanruitenbeek.validated_meting`: only the hours approved in the data validation review, with corrections applied (see [`data_validation/README.md`](../data_validation/README.md)) | `valid_pastas_<kind>` | `…/pastas_pipeline/valid_pastas/run_yy_mm_dd/` |

- **Same shape:** both sets of tables are identical in shape, so the two bases compare row for row (app: *Pastas → Gevalideerd vs ongevalideerd*).
- **Cleaning:** duplicate timestamps are averaged and the series is resampled to daily means (`clean.py`).
- **Minimum length:** a series must span at least `min_days` = 365 days and have `min_obs` = 100 daily values. A Tarso fit needs a full seasonal cycle.

### KNMI forcing: calibration

The calibration uses the daily values of **KNMI station 249 Berkhout** from the KNMI *daggegevens* product:
- `RH`: the daily precipitation sum;
- `EV24`: the Makkink reference evaporation.

Both are published in 0.1 mm and converted to mm (`RH = −1`, "< 0.05 mm", becomes 0).

Handling in the fit:
- **Units:** the fit notebook converts them to **m/day** (`forcing_units=m`), the unit of the head. The unit is recorded on every fit.
- **Warmup:** 3650 days before the first head, to spin up the model's memory. Station 249 starts in 1999 and the heads in 2022, so the full warmup fits. Station 235 De Kooy (from 1970) is there for older series.
- **Publication lag:** KNMI publishes 1–2 days behind. The calibration end is trimmed back to the last forcing day, and the trim is recorded (`calibration_trimmed`, `days_trimmed_from_end`).

The cluster has no internet access, so the forcing is fetched locally and committed (`data/forcing/knmi_forcing_249.csv`, refreshed by `scripts/check_knmi.py`). It is then copied to `/Volumes/waterkeringbeheer_prd/misc_files/misc_files/pastas_pipeline/knmi_forcing/`. See [Refreshing the forcing](#refreshing-the-knmi-forcing).

### Where Databricks finds the inputs

Nothing on Databricks calls KNMI, RWS or the radar. Every input is a file made on a laptop and committed to [`data/forcing/`](data/forcing/README.md), so a pull of the Git folder brings it along:

| file | what | made by | lookup on Databricks |
|---|---|---|---|
| `knmi_forcing_249.csv` | Berkhout precipitation + Makkink | `scripts/check_knmi.py` | `forcing_dir` widget (default the volume folder `…/knmi_forcing/`), then the repo |
| `radar_forcing_<polder>.csv` | radar precipitation per polder | `scripts/build_forcing_sources.py --fetch` | same |
| `stress_lake_edam.csv`, `stress_pressure_240.csv` | Markermeer level, air pressure | same | same |
| `imprex_berkhout_ens01..16_daily_{precipitation,evaporation}.csv` | the 16 climate members (fixed) | – | `imprex_dir` widget of `run_extremes` (default the volume folder), **no repo fallback** |

- **The volume wins:** the fit takes a file from `forcing_dir` when it is there and from the repo only when it is not. An old `knmi_forcing_249.csv` on the volume is used without warning. The fit notebook prints the path of every input; check it, or set `forcing_dir` to the Git folder's `pastas/data/forcing`, so the inputs are those of the commit.
- **IMPREX:** upload the 32 files to the volume folder once, or set `imprex_dir` to the same `pastas/data/forcing` folder. Without them `run_extremes` stops with "No IMPREX members".
- **The polder per series** (which radar file) comes from `data_validation/input_output/output_databricks/metadata/object_data.csv`, also in git. The bucket is computed from P and E; it has no file.
- **The monitoring job** reads only the volume copy of `knmi_forcing_249.csv`.

### IMPREX ensemble: extremes

The return levels are not extrapolated from the few years of measurements. Each calibrated model is instead driven by the **bias-corrected IMPREX ensemble**:
- **Source:** 16 members of the KNMI-RACMO-ECEARTH historical run, 1951–2000, for the Berkhout grid cell.
- **Columns:** daily `precipitation_mm` and `makkink_mm`.
- **Bias correction:** already applied; do not apply another.

Turning the simulations into extremes:
- **Blocks:** per member the first 5 years are dropped as spin-up. The annual extremes are taken per hydrological year (April–March), and partial years are dropped.
- **Pooling:** the extremes are pooled across members, giving **704 synthetic years** per tail (16 × 44).
- **What a return level means:** it describes how the model responds to a 50-year climate sampled 16 times. It is not a measurement.

## Which models

The model types (`tarso_pipeline.fit.MODEL_SPECS`) build on five base types. Which ones every series is fitted with is set in [`config/model_settings.toml`](config/model_settings.toml) (`[fit] model_types`; by default the extended set below):

| model type | recharge | response | parameters |
|---|---|---|---|
| `tarso` | Tarso: two drainage levels, a threshold model, the series' own range as `dmin`/`dmax` | exponential per level | 6 (A0, a0, d0, A1, a1, d1), no constant |
| `linear_exp` | linear, `R = P − f·E` | Exponential (A, a) | 3 (+ constant) |
| `linear_gamma` | linear | Gamma (A, n, a) | 4 (+ constant) |
| `linear_dexp` | linear | DoubleExponential (A, α, a1, a2) | 5 (+ constant) |
| `linear_fourparam` | linear | FourParam (A, n, a, b) | 5 (+ constant) |

**The extended set (default since 2026-11-24, `EXTENDED_MODEL_TYPES`, 29 types since 2026-11-25).** The five above, plus:

| model types | what is added |
|---|---|
| `linear_<rfunc>_lake_baro`, `flex_exp_lake_baro`, `flex_gamma_lake_baro` | the Markermeer level at Edam and air pressure (KNMI 240), each an instantaneous response (`ps.One`) on its anomaly from the calibration mean; `flex_*` is a soil-moisture bucket (`ps.rch.FlexModel`, `kv` fixed) |
| `<type>_lake_baro_bucket` (the 6 types above) | also the deficit of a root-zone soil-moisture bucket (Smax 150 mm, ET reduced below 70 % full; `inputs.bucket_deficit`) from the model's own P and E, with an Exponential response of either sign; solved nested on the type without it (`fit.solve_model`) |
| each of the above with `_radar` | precipitation from the KNMI radar pixel of the series' polder (Beemster, Purmer, Heerhugowaard) instead of Berkhout |

- **Why:** on the 89 validated series lake + pressure took the passed models from 35 to 61, and the bucket from 60 to 65 (none lost, a better drought fit with the drought left out of the fit). The selection picks per series whichever model passes, on the station or on radar. See [`2026-11-19_accepted-models.md`](../docs/experiments/2026-11-19_accepted-models.md) and [`2026-11-24_drought.md`](../docs/experiments/2026-11-24_drought.md).
- **Logged per fit:** `precipitation_source` (`knmi_249`, `radar_purmer`, ...), `evaporation_source` and `extra_stresses`. The app shows them as *neerslag*, *verdamping* and *extra stresses*.
- **Inputs:** `tarso_pipeline.inputs`, from `data/forcing/` (`radar_forcing_<polder>.csv`, `stress_lake_edam.csv`, `stress_pressure_240.csv`, built by `scripts/build_forcing_sources.py`).
- **Return periods:** IMPREX has no lake level or air pressure, so they are held at their calibration mean, and the return periods are rain-driven, given a normal lake. Radar models get the IMPREX members scaled per month to their radar climate. The bucket is rebuilt from each member's own P and E (`InputLibrary.member_forcing`), so a dry IMPREX year has its own empty bucket.
- **Radar types** are fitted only for series in a polder with a radar file. Elsewhere, a series gets 17 types.

Why these five:
- **Grid test:** a test on the validated series compared Tarso, Linear, Berendrecht, Peterson and FlexModel × four responses. It left these five.
- **Dropped:**
  - Berendrecht hit its parameter bounds on every series and ran away in the extremes.
  - FlexModel fitted worse.
  - Peterson won on AIC but predicted unseen data worse. `peterson_gamma` can still be fitted on request.
- **Noise model:** none by default (`noise=none`). An AR(1) or ARMA(1,1) noise model did not make the runs test pass and lowered the R² of the simulation.
- **Holdout:** each fit also gets a second fit on the first 70 % of the observations, scored on the last 30 % with the forcing only (`r2_holdout`). That shows what the model does on data it has not seen.

## The checks, and when a model passes

The checks follow **Brakenhoff et al. (2022)**, *"Application of time series analysis to estimate drawdown from multiple well fields"*. The paper proposes a checklist for whether a Pastas model is credible enough to use.

They are implemented with pastas' own check functions (`tarso_pipeline.model_checks`) and written per fit, one row per check, to `<prefix>_model_checks`:

| check | `check` label starts with | passes when | why |
|---|---|---|---|
| **R²** (`pass_rsq`) | `rsq` | R² ≥ 0.7 | the model explains most of the variation |
| **Response memory** (`pass_memory`) | `t95` | t95, the time in which 95 % of the response to a rain pulse has passed, < half the calibration period. For Tarso both drainage levels | a memory longer than the data cannot be identified from it |
| **Gain** (`pass_gain`) | `\|` | \|A\| > 1.96 σ: the gain differs significantly from zero | the stress actually does something |
| **Parameter bounds** (`pass_bounds`) | `Bounds` | no optimal parameter sits on its lower or upper bound | a parameter on its bound means the optimum lies outside the allowed range |
| Runs test (`pass_runs`) | `runs` | residuals not autocorrelated (p ≥ 0.05) | **reported only**: without a noise model, daily residuals are always autocorrelated |

A checklist that errors becomes one `checklist_error` row and passes nothing.

### The pick per series (`run_extremes` → `<prefix>_model_selection`)

1. **Candidates:** the fits that succeeded and do **not run away**. Running away means a T=100 level more than **1.5 m** beyond the measured range of the series (`eligible`, `runaway`).
2. **"Passed" stamp:** R², memory, gain *and* bounds all pass (`passed`). If any candidate has the stamp, only those compete (`tier = passed`); otherwise all candidates do (`tier = best_effort`).
3. **Holdout:** a lower AIC bought with worse prediction is overfitting. In this order, each rule drops a candidate only while at least one is left:
   - a. holdout R² more than 0.05 below Tarso's;
   - R. calibration R² more than 0.10 below the best R² left, so the next rules cannot give up the fit;
   - b. a bucket model with a holdout R² more than 0.05 below the same model without the bucket;
   - c. holdout R² more than 0.10 below the best holdout left.
4. **AIC:** the lowest AIC wins, but a model with fewer parameters within 2 AIC of the lowest wins over it.

The thresholds are in [`config/model_settings.toml`](config/model_settings.toml). Rules R, b and c were added on 2026-11-26. On the run of 2026-11-25 they kept the same 122 of 160 passed, changed 37 picks (all with a better holdout, at most 0.095 lower R²) and took the median holdout R² of the picks from 0.57 to 0.61 ([the log](../docs/experiments/2026-11-26_selection_holdout.md)).

Model types that [`config/series_overrides.csv`](config/README.md) excludes for a series are not fitted and never picked.

The reason is in `reason`, in Dutch, for every model type.

A person can overrule the pick in the app (*Pastas → Modellen → Modelvergelijking en keuze*). The pick is saved to `model_choice/<prefix>_model_choice.csv` and loaded by `load_family_choice`. The view `<prefix>_model_in_use` then gives per series the model that applies: `bron = handmatig` (picked by a person) or `automatisch`.

### When a model is up for review (monitoring dashboard)

The Pastas page of the monitoring dashboard ([`databricks_dashboard/README.md`](../databricks_dashboard/README.md)) colours each series by its **model in use on the validated data**:

| colour | rule | action |
|---|---|---|
| gray | no validated data or no validated fit | review the data first, then run with `data_basis=validated` |
| red | the fit failed, the model runs away in the extremes, or no model type is eligible | not usable; look at the data and the fit |
| **yellow** | has an R², but fails R² ≥ 0.7, the response memory or the parameter bounds | **up for review**: compare the model types in the app, overrule the pick or accept it with a note |
| green | passes R², memory and bounds | usable |

The map leaves the gain out of its colour. A green series can still fail the gain check, and then its automatic pick is `best_effort`; the dashboard's model table shows `pass_gain`.

## Return levels

| T | level |
|---|---|
| ≤ 100 | **empirical**, from the 704 pooled synthetic years (~7 exceedances at T=100); no distribution needed |
| 250–500 | the **picked family** above the **picked threshold**: `gpd` (the tail flattens off) or `exp` (it does not) |
| 1000 | the same, but extrapolation whatever the family: **indicative** |

How the families are fitted:
- **GPD and exponential:** fitted to the years above a threshold, with their lower bound at that threshold.
- **GEV:** fitted to all years, as a comparison only.
- **Nothing is picked automatically:** per tail (dry, wet), a person picks the family and threshold in the app (*Pastas → Familie kiezen*), using the return-period plot and the threshold plot. That plot shows the GPD shape and T=1000 per number of years kept; where they stop changing, the threshold is high enough.
- **Saving the pick:** picks are saved to `family_choice/<prefix>_family_choice.csv` and loaded by `load_family_choice`. A tail without a pick has no levels beyond T=100.
- **Per dwarsprofiel:** `profile_return_levels` (run after `load_family_choice`) writes those levels per well in each cross section (`<prefix>_profile_return_levels`, default T = 10, 100, 300), the same wells and series Boxplots uses. A T the run did not compute, like 300, is rebuilt exactly from its 250/500/1000 levels: both families are `a + b·T^ξ`, so three levels at doubling T fix the curve at any threshold.

None of these numbers includes the uncertainty of the model itself, which was calibrated on a few years of heads and is taken as exact here. That uncertainty is probably larger than the difference between families. The bootstrap bands of `explore_shape_and_uncertainty` cover only the sampling of the pooled years.

## Tables in our workspace

All in `waterkeringbeheer_prd.jvanruitenbeek`, once per basis: `<prefix>` = `unvalid_pastas` or `valid_pastas`.

Every run appends with its own `run_id`, so old runs stay. Readers take the latest run per series and model type (`tarso_pipeline.results.latest_run_sql`).

A rerun of only some model types (`model_types=tarso`) therefore mixes runs within one series: Tarso from the new run, the Linear models from the old one. The pick in `model_selection` is made per `run_extremes` run over whatever is latest, so rerun `run_extremes` after such a partial fit, or fit all model types together.

| table / view | written by | one row per | holds |
|---|---|---|---|
| `<prefix>_series_manifest` | `build_manifest` | series | the work list: series spanning ≥ 365 days, span, count, duplicate timestamps (overwritten) |
| `<prefix>_fit_metrics` | `fit_pastas_models` | series × model type × run | success / error, nobs, tmin/tmax, EVP, R², holdout R², RMSE, AIC/BIC, t95, gain, `parameters` (JSON), forcing station and units, `.pas` path |
| `<prefix>_model_checks` | `fit_pastas_models` | check × fit | the Brakenhoff checklist: statistic, threshold, passed |
| `<prefix>_simulations` | `fit_pastas_models` | day × fit | observed and simulated daily head (the app and dashboard plot this) |
| `<prefix>_evt_selection` | `run_extremes` | model × tail | the automatic family per tail (for reference) |
| `<prefix>_extremes_summary` | `run_extremes` | model | pooled extremes, empirical T=100 per tail, GPD/GEV parameters |
| `<prefix>_return_levels` | `run_extremes` | model × tail × family × T | the return level |
| `<prefix>_model_selection` | `run_extremes` | series × model type | the checks, `passed`, `runaway`, `eligible`, `tier`, `selected`, `reason` |
| `<prefix>_shape_uncertainty`, `<prefix>_return_level_ci` | `explore_shape_and_uncertainty` (optional) | model × tail (× T) | bootstrap shape SE, 95 % bands |
| `<prefix>_family_choice`, `<prefix>_model_choice` | `load_family_choice` | model × tail / series | the picks made in the app (from git, overwritten) |
| view `<prefix>_return_levels_chosen` | `load_family_choice` | model × tail × T | the levels in the picked family |
| view `<prefix>_model_in_use` | `load_family_choice` | series | the model that applies, `handmatig` or `automatisch` |
| `<prefix>_profile_return_levels` | `profile_return_levels` | well × dwarsprofiel × tail × T | the chosen levels per well in the cross sections (overwritten) |

On the volume, `/Volumes/waterkeringbeheer_prd/misc_files/misc_files/pastas_pipeline/<prefix>/run_yy_mm_dd/` holds:
- `pas_files/`;
- the result and diagnostics figures of the models in use;
- the pooled extremes and the return-period, threshold and QQ plots.

The monitoring job reads these tables into `monitoring_pastas_models` and `monitoring_pastas_series`.

## Running it

| notebook | purpose | writes |
|---|---|---|
| `exploration/explore_meting.py` | what is in the source; how many series qualify | nothing |
| `ingestion/build_manifest.py` | the work list | `<prefix>_series_manifest` |
| `transformation/fit_pastas_models.py` | clean, fit every model type, checks, holdout, `.pas` | `fit_metrics`, `model_checks`, `simulations`, `.pas` |
| `transformation/run_extremes.py` | IMPREX simulations, extremes, return levels, the pick, figures of the models in use | `evt_selection`, `extremes_summary`, `return_levels`, `model_selection` |
| `analysis/explore_shape_and_uncertainty.py` | optional: bootstrap SE and bands | `shape_uncertainty`, `return_level_ci` |
| `analysis/load_family_choice.py` | the app's picks (git) into Delta, plus the views | `family_choice`, `model_choice`, views |
| `analysis/export_results.py` | the latest results and plots into `results_export/` for the app (until it reads live) | files in the Git folder |
| `analysis/plot_models_in_use.py` | after a model pick in the app: the missing figures of the models now in use | PNGs |
| `analysis/inspect_results.py` | did it work, are the fits any good | nothing |

As one job:

```
03_validated_to_delta → build_manifest → fit_pastas_models → run_extremes → export_results
```

`explore_shape_and_uncertainty` is an optional branch off `run_extremes`.

### On Databricks, step by step

1. **Pull** the Git folder (branch `development`), so the code, `config/`, the review stores and `data/forcing/` are current.
2. **`03_validated_to_delta`** (data validation): rebuilds `validated_meting` from the pushed review stores. Only for `data_basis=validated`.
3. **`build_manifest`**: the series that are long enough.
4. **`fit_pastas_models`**: every model type per series. Run it with `limit_series=1` the first time. Leave `model_types`, `holdout` and `min_days` blank (they come from `config/model_settings.toml`). Check the printed input paths (see [Where Databricks finds the inputs](#where-databricks-finds-the-inputs)).
5. **`run_extremes`**: IMPREX, return levels and the pick. It needs the IMPREX members (`imprex_dir`).
6. **`export_results`**: copies the latest results to `results_export/` in the Git folder. Commit and push them from the Git-folder UI, so the app sees them.
7. After picks in the app: **`load_family_choice`** (and `plot_models_in_use` for the figures of a newly picked model).

Give every notebook the same `data_basis` (the notebooks default to `unvalidated`) and `run_folder`. The pipeline installs `pastas==1.12.*` with `%pip` on the cluster's pandas 2.

Settings:
- **Same parameters:** give every task the same `data_basis` and `run_folder`. The run folder defaults to today's date, so a job that crosses midnight would otherwise split.
- **Saving and resuming:** the fit writes its results every `write_every` series (default 25). If a run stops, rerun it with the same `run_id` and `run_folder`; series that already have rows for that run are skipped. `<prefix>_simulations` keeps the newest `keep_simulation_runs` (3) runs per series and model type.
- **First run:** run the fit with `limit_series=1` first. The `WRITE VOLUME` grant is separate from the table grant, and the notebook probes it with a throwaway file before fitting.
- **Widgets:** `model_types` (comma-separated), `noise` (`none`/`ar1`/`arma`), `holdout` and `min_days` are widgets on the fit notebook. Left blank, `model_types`, `holdout` and `min_days` take their value from [`config/model_settings.toml`](config/model_settings.toml).
- **Settings and exceptions:** the settings for every series are in `config/model_settings.toml`, the exceptions for one series in `config/series_overrides.csv` (see [config/README.md](config/README.md)). Pull the repo before a run, so a change is picked up.
- **Figures:** only the models in use get figures. The fit draws none (`save_plots=false`); `run_extremes` (`make_plots=in_use`) draws them after the pick, and `export_results` (`plot_models=in_use`) copies only those to git.

### Locally

```bash
(cd .. && uv run python scripts/run_tests.py) # every suite of the repo; --slow adds the real fits
pip install -e ".[pastas,dev]"                 # or a venv of your own: pastas 1.12 and pandas < 3
python scripts/run_local.py                    # fit every validated series from the review files
python scripts/run_local.py --imprex-dir data/forcing --export
```

Use **pandas < 3**: pastas 1.12's checklist fails on pandas 3 ("assignment destination is read-only"), so every check would become `checklist_error`. The `pastas` extra and the test runner pin it. The root `uv.lock` (the app) has pandas 3, so `uv run` from the root needs `--with "pastas==1.12.*" --with "pandas<3"`, as in [the experiment logs](../docs/experiments/2026-11-26_selection_holdout.md#6-reproduce).

`run_local.py` reads the review stores in `data_validation/input_output/output_repository/`. Its options:
- `--imprex-dir` also runs the extremes;
- `--pooled-dir <pooled_extremes folder>` refits the pooled extremes of an earlier run;
- `--export` writes to `results_export/valid_pastas/`;
- `--model-types`, `--noise` and `--holdout` work as in the fit notebook (defaults from `config/model_settings.toml`), and `--workers` runs the extremes of that many models at once;
- `--reselect <run folder> --export` redoes only the model selection of a finished run, for example after changing `[selection]` in the settings. It takes minutes, not a refit.

Run folders go to `local_runs/`, which is git-ignored.

## Refreshing the KNMI forcing

```bash
python scripts/check_knmi.py                       # incremental; station 249
python scripts/check_knmi.py --station 235 --backlog-start 1970-01-01
git add data/forcing && git commit -m "Refresh KNMI forcing" && git push
```

Then pull the Git folder and copy the CSV to the volume folder `…/pastas_pipeline/knmi_forcing/`. The monitoring job reads only that copy, and the fit prefers it over the repo's, so a stale volume copy would hide the refresh. The radar, lake and pressure files are refreshed the same way with `scripts/build_forcing_sources.py --fetch`.

This route is a stopgap: refreshing needs a person at a laptop. Once outbound HTTPS to `www.daggegevens.knmi.nl` is allowed from the cluster, the forcing can be fetched on a schedule.

## Layout

```
src/tarso_pipeline/
  meting.py        SQL over the source: verdicts, manifest, duplicates
  clean.py         collapse duplicate timestamps + resample; counts recorded
  forcing.py, io.py, knmi.py, forcing_plot.py   forcing: load, coverage, KNMI download, chart
  fit.py           model types, build_model, solve_model (nested bucket solve), fit_series (never raises), holdout R²
  inputs.py        per model type: station or radar P, lake and pressure stresses, the bucket; IMPREX per member
  fit_metrics.py   the fit_metrics row
  model_checks.py  the Brakenhoff (2022) checklist
  imprex.py, simulate.py, extremes.py, extremes_run.py   IMPREX members, simulation, block extremes
  evt.py, evt_report.py, evt_plots.py, uncertainty.py    return levels, plots, bootstrap
  selection.py     the stamp, the runaway check, the pick, the person's model choice
  settings.py      config/model_settings.toml: the settings for every series
  overrides.py     config/series_overrides.csv: exceptions for one series
  results.py       latest run per series, the levels per pick (shared with the app)
  model_plots.py   figures of the models in use
  paths.py         every table name, volume path and the data_basis switch
notebooks/          see "Running it"
config/             model_settings.toml, series_overrides.csv (see config/README.md)
scripts/            run_local.py, check_knmi.py, build_forcing_sources.py (radar, lake, pressure)
results_export/     the app's copy of the latest results (in git)
family_choice/, model_choice/   the picks made in the app (in git)
data/forcing/       the committed KNMI, radar, lake and pressure CSVs and the IMPREX members
data/stresses/      RWS Markermeer daily levels (source of stress_lake_edam.csv); archive/ is git-ignored (pumping stations, research only)
research/           experiments that may change the pipeline (logs in ../docs/experiments/)
docs/               PIPELINE_DATASETS.md: what the pipeline reads and writes (the shared Databricks docs are in ../docs/)
tests/              pytest (no Spark; -m "not slow" skips the real fits)
```

## Conventions

- **Source names:** source columns are never renamed (`meetreeks_id`, `waarde`, `tijdstempel`, `validatie_status`). An alias is used only for a value the source does not have (`n_values`, `span_days`, `series_name`). `tests/test_meting.py` enforces this.
- **`series_name`:** `series_<first 24 hex of meetreeks_id>`. It is a label for files and folders, not a key; the full `meetreeks_id` is on every row.
- **`gold_prd` is read-only:** all output goes to `waterkeringbeheer_prd.jvanruitenbeek` and the `misc_files` volume (`paths.py`).
- **Old table names:** the tables used to be called `pastas_<kind>`. Rename them once to keep that history as the unvalidated basis:
  ```sql
  ALTER TABLE waterkeringbeheer_prd.jvanruitenbeek.pastas_fit_metrics  RENAME TO waterkeringbeheer_prd.jvanruitenbeek.unvalid_pastas_fit_metrics;
  ALTER TABLE waterkeringbeheer_prd.jvanruitenbeek.pastas_model_checks RENAME TO waterkeringbeheer_prd.jvanruitenbeek.unvalid_pastas_model_checks;
  -- likewise pastas_series_manifest, pastas_evt_selection, pastas_extremes_summary
  ```

Background on the source schema, permissions and the location registry: [`../docs/`](../docs/), in particular `DATABRICKS_HANDOFF.md` §2.0 and `DATABRICKS_PERMISSIONS.md`.

# Databricks notebook source
# MAGIC %md
# MAGIC # Return levels per dwarsprofiel
# MAGIC
# MAGIC **Run by hand after `load_family_choice.py`** (Git folder pulled). Writes
# MAGIC `<prefix>_profile_return_levels`: per well in each cross section (dwarsprofiel) the return
# MAGIC levels of the model its series uses, in the family picked per tail. These are the levels
# MAGIC Boxplots draws in the cross section.
# MAGIC
# MAGIC | part | from |
# MAGIC |---|---|
# MAGIC | wells per dwarsprofiel, and the series per well | `boxplots/input_data/config.csv` + `databricks_export/reeksen.csv` (git), the same choice as Boxplots |
# MAGIC | model per series | the person's pick (`pastas/model_choice/`), else the automatic pick of `<prefix>_model_selection` |
# MAGIC | family per tail | `pastas/family_choice/<prefix>_family_choice.csv` (git) |
# MAGIC | levels | the latest run of `<prefix>_return_levels`: up to T=100 empirical, past it the picked family at the picked threshold |
# MAGIC
# MAGIC A T the run did not compute (300) is added exactly from the run's 250/500/1000 levels of
# MAGIC that family and threshold (`results.with_periods`). A tail without a picked family has no
# MAGIC rows, so the table grows as more families are picked: rerun after each pull.

# COMMAND ----------

dbutils.widgets.dropdown("data_basis", "validated", ["unvalidated", "validated"], "Trained on")
dbutils.widgets.text("return_periods", "10,100,300", "Return periods (years)")
dbutils.widgets.text("output_catalog", "waterkeringbeheer_prd", "Output catalog")
dbutils.widgets.text("output_schema", "jvanruitenbeek", "Output schema")

# COMMAND ----------

import os
import sys
from types import SimpleNamespace


def _pastas_root() -> str:
    current = os.getcwd()
    while True:
        if os.path.isfile(os.path.join(current, "pyproject.toml")):
            return current
        parent = os.path.dirname(current)
        if parent == current:
            raise RuntimeError(f"No pyproject.toml above {os.getcwd()}; run this from the Git folder.")
        current = parent


ROOT = _pastas_root()                 # .../pastas
REPO = os.path.dirname(ROOT)          # the Git folder: boxplots/ and platform_app/ sit next to pastas/
for path in (os.path.join(ROOT, "src"), REPO, os.path.join(REPO, "boxplots")):
    if path not in sys.path:
        sys.path.insert(0, path)

import pandas as pd  # noqa: E402
from pyspark.sql import functions as F  # noqa: E402

from modules import databricks_reeksen  # noqa: E402
from platform_app.herhalingstijden_data import profiel_tabel  # noqa: E402
from platform_app.stijghoogtes_data import catalogus  # noqa: E402
from tarso_pipeline.paths import output_table  # noqa: E402
from tarso_pipeline.results import (  # noqa: E402
    chosen_levels, family_choice_path, latest_run_sql, read_family_choice, with_periods)
from tarso_pipeline.selection import model_choice_path, model_in_use, read_model_choice  # noqa: E402

BASIS = dbutils.widgets.get("data_basis")
PERIODS = sorted({int(t) for t in dbutils.widgets.get("return_periods").replace(" ", "").split(",") if t})
CATALOG = dbutils.widgets.get("output_catalog").strip()
SCHEMA = dbutils.widgets.get("output_schema").strip()
LEVELS_TABLE = output_table(BASIS, "return_levels", CATALOG, SCHEMA)
METRICS_TABLE = output_table(BASIS, "fit_metrics", CATALOG, SCHEMA)
SELECTION_TABLE = output_table(BASIS, "model_selection", CATALOG, SCHEMA)
OUT_TABLE = output_table(BASIS, "profile_return_levels", CATALOG, SCHEMA)
print(f"T = {PERIODS} -> {OUT_TABLE}")

# COMMAND ----------

# The picks and the model per series.
choice = read_family_choice(family_choice_path(ROOT, BASIS))
picked = choice[choice["family"].isin(["gpd", "exp"])]
fits = spark.sql(f"SELECT DISTINCT meetreeks_id FROM ({latest_run_sql(METRICS_TABLE)})").toPandas()
selection = (spark.sql(latest_run_sql(SELECTION_TABLE, keys=("meetreeks_id",))).toPandas()
             if spark.catalog.tableExists(SELECTION_TABLE) else pd.DataFrame())
in_use = model_in_use(selection, read_model_choice(model_choice_path(ROOT, BASIS)), series=fits["meetreeks_id"])
print(f"{picked[['meetreeks_id', 'model_type']].drop_duplicates().shape[0]} model(s) with a picked family "
      f"({len(picked)} tails); {len(in_use)} series with a model in use")

# The latest levels of the picked series, plus the periods the run did not compute.
ids = picked["meetreeks_id"].unique().tolist()
levels = (spark.sql(latest_run_sql(LEVELS_TABLE)).where(F.col("meetreeks_id").isin(ids)).toPandas())
levels = with_periods(levels, PERIODS)
chosen = chosen_levels(levels, choice)

# The wells of every cross section, with the series Boxplots shows for each.
wells = catalogus(SimpleNamespace(reeksen=databricks_reeksen.lees_reeksen()))
print(f"{len(wells)} well rows in {wells['dwarsprofiel'].nunique()} dwarsprofielen; "
      f"{wells['meetreeks_id'].notna().sum()} with a series")

table = profiel_tabel(wells, chosen, PERIODS, in_use)
table = table.drop(columns=[c for c in ("keuze", "written_at", "default_kept") if c in table])
unused = picked.merge(in_use, on=["meetreeks_id", "model_type"], how="left", indicator=True)
unused = unused[unused["_merge"] == "left_only"]
if len(unused):
    print(f"{len(unused)} picked tail(s) belong to a model that is not in use for its series; left out:")
    display(unused[["series_name", "model_type", "tail", "family"]])

# COMMAND ----------

if table.empty:
    dbutils.notebook.exit("No well has a series with a picked family yet: nothing written.")
for column in table.select_dtypes(exclude=["number", "bool"]).columns:   # text, with None for blanks
    table[column] = table[column].map(lambda v: None if pd.isna(v) else str(v))
(spark.createDataFrame(table)
 .withColumn("loaded_at", F.current_timestamp())
 .write.format("delta").mode("overwrite").option("overwriteSchema", "true")
 .saveAsTable(OUT_TABLE))
print(f"overwrote {OUT_TABLE}: {len(table)} rows, {table['peilbuis'].nunique()} wells, "
      f"{table['dwarsprofiel'].nunique()} dwarsprofielen")

# COMMAND ----------

# MAGIC %md
# MAGIC ## Overview: per dwarsprofiel, how many of its wells have levels

# COMMAND ----------

display(spark.sql(f"""
    SELECT project, dwarsprofiel, tail, count(DISTINCT peilbuis) AS wells_with_levels,
           concat_ws(', ', sort_array(collect_set(peilbuis))) AS wells
    FROM {OUT_TABLE} GROUP BY ALL ORDER BY ALL
"""))

# COMMAND ----------

# MAGIC %md
# MAGIC ## Wide: one row per well, a column per tail x T (m NAP)

# COMMAND ----------

wide = table.pivot_table(index=["project", "dwarsprofiel", "x_profiel", "peilbuis", "diepte_niveau", "model_type"],
                         columns=["tail", "return_period"], values="level")
wide.columns = [f"{'nat' if tail == 'wet' else 'droog'}_T{t}" for tail, t in wide.columns]
display(wide.reset_index())

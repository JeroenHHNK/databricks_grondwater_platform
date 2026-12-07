"""
Return levels per well in a cross section, without Streamlit (so a Databricks notebook can
use it too: pastas/notebooks/analysis/profile_return_levels.py).

The wells are the Stijghoogtes catalogue (``stijghoogtes_data.catalogus``: one row per well
per cross section with the series Boxplots shows for it); the levels are
``results.chosen_levels`` (the family picked per tail); the model per series is
``selection.model_in_use``. The app draws the same rows (``herhalingstijden``).
"""

from __future__ import annotations

from pandas import DataFrame

MODEL_TYPE = "tarso"
PUNT_KOLOMMEN = ["x_profiel", "peilbuis", "diepte_niveau", "tail", "return_period", "level", "family",
                 "meetreeks_id", "model_type"]


def profiel_tabel(putten: DataFrame, niveaus: DataFrame, perioden: list[int],
                  in_gebruik: DataFrame | None = None) -> DataFrame:
    """Every column of `putten` with, per well x tail x T, the level of the model the series uses.

    `putten` needs meetreeks_id and x_profiel (a well without either is left out: it cannot
    be placed in the cross section); `in_gebruik` has meetreeks_id, model_type (and bron).
    Without it: Tarso. A tail without a picked family has no levels, so no rows.
    """
    lv = niveaus[niveaus["return_period"].isin(perioden)]
    if in_gebruik is None or in_gebruik.empty:
        lv = lv[lv["model_type"] == MODEL_TYPE]
    else:
        kolommen = [k for k in ("meetreeks_id", "model_type", "bron") if k in in_gebruik]
        gebruikt = in_gebruik[kolommen].rename(columns={"bron": "model_bron"})
        lv = lv.merge(gebruikt, on=["meetreeks_id", "model_type"], how="inner")
    uit = putten.dropna(subset=["meetreeks_id", "x_profiel"]).merge(lv, on="meetreeks_id", how="inner")
    return uit.dropna(subset=["level"]).sort_values(["tail", "return_period", "x_profiel"], ignore_index=True)


def punten(putten: DataFrame, niveaus: DataFrame, perioden: list[int],
           in_gebruik: DataFrame | None = None) -> DataFrame:
    """One row per well x tail x T: x_profiel, peilbuis, level, family, model_type (what the app draws)."""
    if putten.empty or niveaus.empty:
        return DataFrame(columns=PUNT_KOLOMMEN)
    return profiel_tabel(putten, niveaus, perioden, in_gebruik)[PUNT_KOLOMMEN]


__all__ = ["MODEL_TYPE", "PUNT_KOLOMMEN", "profiel_tabel", "punten"]

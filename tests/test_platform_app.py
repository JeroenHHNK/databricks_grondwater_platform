"""Tests for the central app's own code (platform_app/): run from the repo root with `uv run pytest tests`."""

import sys
from pathlib import Path

import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parents[1]
for pad in (ROOT, ROOT / "boxplots", ROOT / "data_validation", ROOT / "pastas" / "src"):
    if str(pad) not in sys.path:
        sys.path.insert(0, str(pad))

from modules import databricks_reeksen  # noqa: E402
from platform_app import stijghoogtes_data as data  # noqa: E402
from platform_app import toegang  # noqa: E402


@pytest.mark.parametrize("code, zone", [
    ("B_D11-DP_79+1_BIKR_GMW_PB2_F-4.26", "BIKR"),
    ("B_D11-DP_70+6_BUKR_GMW_PB1_F-1.71", "BUKR"),
    ("B_D11-DP_75+5_INBIB_GMW_PB2_F-8.28", "INBIB"),
    ("X_INSTEEK_GMW", "INST"),
    ("HB483PB01", data.ONBEKEND),
    (None, data.ONBEKEND),
])
def test_zone_token(code, zone):
    assert data.zone_token(code) == zone


def _bron():
    reeksen = pd.DataFrame({
        "meetlocatie_id": ["loc1", "loc2"], "meetreeks_id": ["r1", "r2"], "eenheid": ["m NAP", "m NAP"],
        "metingen": [10, 5],
    })
    dag = pd.DataFrame({
        "meetreeks_id": ["r1", "r1", "r2"],
        "datum": pd.to_datetime(["2026-01-01", "2026-01-02", "2026-01-01"]),
        "gem": [-1.0, -1.2, 0.5], "min": [-1.1, -1.3, 0.4], "max": [-0.9, -1.1, 0.6], "n_status_1": [0, 2, 0],
    })
    return databricks_reeksen.Bron(databricks_reeksen.EXPORT, reeksen, dag)


def _config():
    return pd.DataFrame({
        "LD_project": ["P", "P", "P"], "LD_cross_section_key": ["DP1", "DP1", "DP1"],
        "LD_diepte_niveau": ["hoofd", "A", "hoofd"], "LD_peilbuis": ["PB1", "PB2", "PB3"],
        "LD_code": ["x_BIKR_GMW_PB1", "x_BIKR_GMW_PB2", "x_BUKR_GMW_PB1"],
        "LD_x_profiel": [50.0, 50.0, 40.0], "LD_bk_peilbuis": [3.5, 3.5, 3.6],
        "LD_bk_filter": [-1.0, -4.0, -1.2], "LD_ok_filter": [-2.0, -5.0, -2.2],
        "DD_meetlocatie_id": ["loc1", "loc2", None], "DD_meetreeks_id": [None, None, None],
    })


def test_catalogus_links_wells_to_series_and_zones():
    cat = data.catalogus(_bron(), _config())
    assert list(cat.columns) == data.KOLOMMEN
    rij = cat.set_index("peilbuis")
    assert rij.loc["PB1", "meetreeks_id"] == "r1" and rij.loc["PB1", "zone"] == "BIKR"
    assert rij.loc["PB2", "meetreeks_id"] == "r2" and rij.loc["PB2", "diepte_niveau"] == "A"
    assert pd.isna(rij.loc["PB3", "meetreeks_id"]) and rij.loc["PB3", "zone"] == "BUKR"
    assert data.zones_in(cat) == ["BUKR", "BIKR"]


@pytest.mark.parametrize("profiel, code, naam", [
    ("BE_0072", "B_BE0072+3_BUKR_GMW_PB1_F-385", "BE_0072_BUKR_PB1"),
    ("BE_0072", "B_BE0072+3_BIT_GMW_PB2_F-769", "BE_0072_BIT_PB2"),
    ("BE_0188", "B_BE0188+23_KR_GMW_PB1_F-547", "BE_0188_KR_PB1"),
    (None, "B_BE0072+3_BUKR_GMW_PB1_F-385", None),
])
def test_profielnaam(profiel, code, naam):
    assert data.profielnaam(profiel, code) == naam


def test_profielnamen_give_each_series_its_cross_section():
    namen = data.profielnamen(data.catalogus(_bron(), _config())).set_index("meetreeks_id")
    assert set(namen.index) == {"r1", "r2"}
    assert "_BIKR" in namen.loc["r1", "profielnaam"]


def test_samenvatting_and_breed():
    b = _bron()
    cat = data.catalogus(b, _config()).dropna(subset=["meetreeks_id"])
    dag = data.dagwaarden(b, cat["meetreeks_id"].tolist())
    s = data.samenvatting(cat, dag).set_index("peilbuis")
    assert s.loc["PB1", "dagen"] == 2 and s.loc["PB1", "laagste"] == -1.2
    wide = data.breed(dag, {"r1": "PB1", "r2": "PB2"})
    assert list(wide.columns) == ["PB1", "PB2"] and len(wide) == 2


class _Cursor:
    """A DB-API cursor that fails on statements containing any of `weiger`."""

    def __init__(self, weiger=(), tabellen=()):
        self.weiger, self.tabellen, self.sql, self.laatste = weiger, tabellen, [], ""

    def execute(self, sql):
        self.sql.append(sql)
        self.laatste = sql
        if any(w in sql for w in self.weiger):
            raise RuntimeError(f"PERMISSION_DENIED: {sql.split()[0]}")

    def fetchone(self):
        return ["app-sp-123"] if "current_user" in self.laatste else [0]

    def fetchall(self):
        if self.laatste.startswith("SHOW TABLES"):
            return [("s", t, False) for t in self.tabellen]
        return [(1,)]


def test_controleer_all_good_is_read_only():
    cursor = _Cursor(tabellen=["validated_meting"])
    wie, uit = toegang.controleer(cursor, "cat.schema")
    assert wie == "app-sp-123" and all(u.gelukt for u in uit)
    assert not any(s.startswith(("CREATE", "INSERT", "DROP")) for s in cursor.sql)


def test_controleer_reports_missing_read_grant_with_sql():
    wie, uit = toegang.controleer(_Cursor(weiger=["hl_cs_objecten.meetlocatie"]), "cat.schema")
    fout = [u for u in uit if not u.gelukt]
    assert len(fout) == 1 and "meetlocatie" in fout[0].controle
    assert "GRANT SELECT ON TABLE gold_prd.hl_cs_objecten.meetlocatie TO `app-sp-123`" in fout[0].oplossing


def test_controleer_checks_the_pastas_tables_that_exist():
    cursor = _Cursor(tabellen=["validated_meting", "valid_pastas_fit_metrics", "valid_pastas_model_checks",
                               "unvalid_pastas_fit_metrics"],
                     weiger=["valid_pastas_model_checks"])
    _, uit = toegang.controleer(cursor, "cat.schema")
    fout = [u for u in uit if not u.gelukt]
    assert [u.controle for u in fout] == ["Lezen: cat.schema.valid_pastas_model_checks"]
    assert fout[0].oplossing == "GRANT SELECT ON TABLE cat.schema.valid_pastas_model_checks TO `app-sp-123`;"
    assert any(u.controle == "Lezen: cat.schema.valid_pastas_fit_metrics" and u.gelukt for u in uit)
    assert not any("unvalid_pastas" in u.controle for u in uit)          # an old table is not checked
    assert "valid_pastas_return_levels" in uit[-1].detail                 # not there yet: one line


def test_schrijftest_cleans_up_after_a_failed_insert():
    cursor = _Cursor(weiger=["INSERT"])
    _, uit = toegang.controleer(cursor, "cat.schema", schrijftest=True)
    schrijf = uit[-1]
    assert not schrijf.gelukt and schrijf.detail.startswith("INSERT")
    assert "CREATE TABLE ON SCHEMA cat.schema" in schrijf.oplossing
    assert cursor.sql[-1] == f"DROP TABLE IF EXISTS cat.schema.{toegang.SCHRIJFTEST_TABEL}"


# --- Peilbuizen map -----------------------------------------------------------------------------

def _meta():
    return pd.DataFrame({
        "filename": ["A1", "A2", "B1"], "code": ["HB1-PB1", "HB1-PB2", "X"], "vendor": ["fugro", "fugro", "wiertsema"],
        "cs_naam": ["Dijk 1", "Dijk 1", None], "rd_x": [100.0, 100.04, None], "rd_y": [200.0, 200.0, None],
        "map_lon": [4.9, 4.9, None], "map_lat": [52.6, 52.6, None], "has_location": [True, True, False],
        "eind_filter": [-4.0, -1.5, -2.0],
    })


def test_filters_of_one_well_share_one_marker_shallowest_first():
    from platform_app import peilbuizen_data as pb

    locs = pb.locaties(_meta())
    assert len(locs) == 1 and locs.loc[0, "n_reeksen"] == 2
    assert pb.reeksen_op_locatie(_meta(), locs.loc[0, "loc"])["filename"].tolist() == ["A2", "A1"]
    assert pb.label(next(_meta().itertuples())) == "HB1-PB1 · Dijk 1 · fugro"


def test_daily_values_from_export_and_validated_store(tmp_path):
    from local_validation import validation_store as vs
    from platform_app import peilbuizen_data as pb

    pad = tmp_path / "A1.csv"
    pd.DataFrame({"Time": pd.date_range("2024-01-01", periods=48, freq="h"), "head": 1.0}).to_csv(pad, index=False)
    dag = pb.dag_uit_export(pad)
    assert dag["n"].tolist() == [24, 24] and dag["gem"].tolist() == [1.0, 1.0]
    assert pb.dag_uit_export(tmp_path / "missing.csv").empty

    store = vs.ensure_columns(pd.DataFrame({"timestamp": pd.date_range("2024-01-01", periods=48, freq="h"),
                                            "raw_data": 1.0, "gecontroleerd": 1, "afgekeurd": 0}))
    store.loc[:23, "afgekeurd"] = 1                          # day 1 rejected
    store, _ = vs.set_correction(store, "2024-01-02", "2024-01-03", 0.1)
    val = pb.dag_gevalideerd(store)
    assert val["datum"].tolist() == [pd.Timestamp("2024-01-02")] and val["gem"].tolist() == [1.1]


# --- Pastas return levels in the cross section ---------------------------------------------------

def test_return_levels_land_on_the_wells_of_the_cross_section():
    import plotly.graph_objects as go
    from platform_app import herhalingstijden as h

    putten = pd.DataFrame({"meetreeks_id": ["r1", "r2", None], "x_profiel": [10.0, 30.0, 50.0],
                           "peilbuis": ["PB1", "PB2", "PB3"], "diepte_niveau": "hoofd"})
    niveaus = pd.DataFrame({"meetreeks_id": ["r1", "r1", "r1", "r9"], "model_type": "tarso",
                            "tail": ["wet", "wet", "dry", "wet"], "family": "gev",
                            "return_period": [10, 100, 10, 10], "level": [0.5, 0.8, -2.0, 9.0]})
    pt = h.punten(putten, niveaus, [10, 100])
    assert set(pt["peilbuis"]) == {"PB1"} and len(pt) == 3          # r2 has no model, r9 is elsewhere
    fig = go.Figure(go.Scatter(x=[0], y=[0]), layout={"yaxis": {"range": [-1, 1]}})
    uit = h.voeg_toe(fig, pt)
    assert len(fig.data) == 1 and len(uit.data) == 4                  # the original is not changed
    assert tuple(uit.layout.yaxis.range) == (-2.3, 1.1)               # widened to show every marker


def test_the_return_levels_come_from_the_model_each_series_uses():
    from platform_app import herhalingstijden as h

    putten = pd.DataFrame({"meetreeks_id": ["r1", "r2"], "x_profiel": [10.0, 30.0], "peilbuis": ["PB1", "PB2"],
                           "diepte_niveau": "hoofd"})
    niveaus = pd.DataFrame({"meetreeks_id": ["r1", "r1", "r2", "r2"],
                            "model_type": ["tarso", "linear_gamma", "tarso", "linear_gamma"],
                            "tail": "wet", "family": "emp", "return_period": 10, "level": [1.0, 2.0, 3.0, 4.0]})
    gebruikt = pd.DataFrame({"meetreeks_id": ["r1", "r2"], "model_type": ["linear_gamma", "tarso"]})
    pt = h.punten(putten, niveaus, [10], gebruikt).set_index("peilbuis")
    assert pt["level"].to_dict() == {"PB1": 2.0, "PB2": 3.0}
    assert pt["model_type"].to_dict() == {"PB1": "linear_gamma", "PB2": "tarso"}
    assert h.punten(putten, niveaus, [10])["level"].tolist() == [1.0, 3.0]   # no selection: Tarso


def test_the_models_table_gets_the_stamp_and_the_model_in_use():
    from platform_app.pastas_pagina import voeg_selectie_toe

    tabel = pd.DataFrame({"meetreeks_id": ["r1", "r1"], "model_type": ["tarso", "linear_dexp"]})
    selectie = pd.DataFrame({"meetreeks_id": ["r1", "r1"], "model_type": ["tarso", "linear_dexp"],
                             "passed": [False, True], "selected": [False, True], "d_aic_tarso": [0.0, -297.0]})
    gebruikt = pd.DataFrame({"meetreeks_id": ["r1"], "model_type": ["linear_dexp"], "bron": ["automatisch"]})
    uit = voeg_selectie_toe(tabel, selectie, gebruikt).set_index("model_type")
    assert uit.loc["linear_dexp", ["stempel", "in_gebruik"]].tolist() == ["passed", "✓ automatisch"]
    assert uit.loc["tarso", ["stempel", "in_gebruik"]].tolist() == ["", ""]
    leeg = voeg_selectie_toe(tabel, pd.DataFrame(), gebruikt.iloc[:0])     # a run from before the selection
    assert leeg["stempel"].tolist() == ["", ""] and leeg["in_gebruik"].tolist() == ["", ""]


def test_a_return_period_is_one_line_across_the_wells_sorted_by_x():
    import plotly.graph_objects as go
    from platform_app import herhalingstijden as h

    # PB2 has two filters at the same x: the line goes through their mean, not up and down.
    pt = pd.DataFrame({"x_profiel": [30.0, 10.0, 30.0], "peilbuis": ["PB2", "PB1", "PB2"],
                       "diepte_niveau": "hoofd", "tail": "wet", "return_period": 10,
                       "level": [1.0, 0.5, 2.0], "family": "gev", "meetreeks_id": ["r2", "r1", "r3"]})
    uit = h.voeg_toe(go.Figure(), pt)
    lijn = uit.data[-1]
    assert lijn.mode == "lines+markers"
    assert list(lijn.x) == [10.0, 30.0] and list(lijn.y) == [0.5, 1.5]


def test_pastas_results_come_from_the_export_when_there_is_no_warehouse(monkeypatch, tmp_path):
    from platform_app import pastas_bron
    from tarso_pipeline import results

    monkeypatch.delenv("DATABRICKS_WAREHOUSE_ID", raising=False)
    monkeypatch.setattr(pastas_bron, "PASTAS", tmp_path)
    monkeypatch.setattr(pastas_bron, "ROOT", tmp_path)
    leeg = pastas_bron.lees("validated", "fit_metrics")
    assert leeg.bron == pastas_bron.GEEN and leeg.data.empty
    uit = results.export_dir(tmp_path, "validated")
    uit.mkdir(parents=True)
    pd.DataFrame({"meetreeks_id": ["a", "a"], "model_type": "tarso", "run_id": ["1", "2"],
                  "r2": [0.1, 0.9]}).to_csv(uit / "fit_metrics.csv", index=False)
    r = pastas_bron.lees("validated", "fit_metrics")
    assert r.bron == pastas_bron.EXPORT and r.data["r2"].tolist() == [0.9]   # the latest run only


def test_the_family_overview_shows_per_model_what_is_picked():
    from platform_app.pastas_familie import overzicht

    tabel = pd.DataFrame({"meetreeks_id": ["a", "b", "c"], "model_type": "tarso",
                          "series_name": ["sa", "sb", "sc"], "code": ["A", "B", "C"]})
    keuze = pd.DataFrame({"meetreeks_id": ["a", "a", "b"], "series_name": ["sa", "sa", "sb"],
                          "model_type": "tarso", "tail": ["dry", "wet", "wet"], "family": ["gpd", "exp", "gev"],
                          "n_kept": ["200", "", ""], "note": ["lang", "", ""], "chosen_by": "jeroen",
                          "chosen_at": "2026-11-12T15:09:09+01:00"})
    uit = overzicht(tabel, keuze).set_index("series_name")
    # b's only pick is an old gev one, which no longer counts.
    assert uit["status"].to_dict() == {"sa": "klaar", "sb": "open", "sc": "open"}
    assert uit.loc["sa", ["droog", "drempel droog", "drempel nat", "notitie droog"]].tolist() == [
        "GPD (staart vlakt af)", "200", "standaard", "lang"]
    assert uit.loc["sb", "nat"] == "gev (opnieuw kiezen)" and uit.loc["sb", "droog"] == "–"
    assert uit.loc["sa", "op droog"] == "2026-11-12 15:09"


def test_bronnen_show_the_forcing_source_with_a_fallback_for_old_rows():
    from platform_app.pastas_pagina import voeg_bronnen_toe

    tabel = pd.DataFrame({"model_type": ["a", "b", "c"], "forcing_station": ["249", "249", 249.0],
                          "precipitation_source": ["radar_purmer", None, None],
                          "evaporation_source": ["knmi_249", None, None],
                          "extra_stresses": ["lake,pressure", None, ""]})
    uit = voeg_bronnen_toe(tabel)
    assert uit["neerslag"].tolist() == ["KNMI radar (Purmer)", "KNMI 249 Berkhout", "KNMI 249 Berkhout"]
    assert uit["verdamping"].tolist() == ["KNMI 249 Berkhout"] * 3
    assert uit["extra"].tolist() == ["meerpeil (Edam) + luchtdruk (KNMI 240)", "–", "–"]


def test_the_return_period_chart_has_a_steady_axis_and_no_grey_box():
    """Familie kiezen: fixed ticks and range on the log axis, no shapes or annotations (those sit in
    log10 units on a log axis and made the axis jump), and the T=100 boundary as a plain trace."""
    from platform_app.pastas_pagina import HERHALING_T, _plot_herhaling

    rows = [{"meetreeks_id": "a", "model_type": "tarso", "tail": "wet", "family": fam, "return_period": t,
             "level": 1.0 + 0.1 * i, "n_kept": 250, "default_kept": True}
            for fam in ("emp", "gpd", "exp", "gev") for i, t in enumerate(HERHALING_T)]
    fig = _plot_herhaling(pd.DataFrame(rows), "wet", "gpd")
    assert not fig.layout.shapes and not fig.layout.annotations
    assert fig.layout.xaxis.type == "log" and list(fig.layout.xaxis.tickvals) == list(HERHALING_T)
    assert fig.layout.xaxis.range is not None and fig.layout.yaxis.range is not None
    assert any(t.name and "gekozen" in t.name for t in fig.data)


def test_every_pastas_figure_has_a_dutch_reading_guide():
    from platform_app import pastas_uitleg
    from tarso_pipeline.results import PLOT_KINDS

    assert set(PLOT_KINDS) <= set(pastas_uitleg.UITLEG)
    assert "0 = exponentieel" in pastas_uitleg.UITLEG["threshold"]


def test_the_profile_table_keeps_the_well_columns_and_why_the_model_applies():
    from platform_app.herhalingstijden_data import profiel_tabel

    putten = pd.DataFrame({"project": "P", "dwarsprofiel": "D1", "meetreeks_id": ["r1", "r2"],
                           "x_profiel": [10.0, None], "peilbuis": ["PB1", "PB2"], "diepte_niveau": "hoofd"})
    niveaus = pd.DataFrame({"meetreeks_id": ["r1", "r1", "r2"], "model_type": ["tarso", "flex", "flex"],
                            "tail": "wet", "family": "gpd", "return_period": 300, "level": [1.0, 2.0, 3.0],
                            "bron": "familie"})
    gebruikt = pd.DataFrame({"meetreeks_id": ["r1", "r2"], "model_type": "flex", "bron": "automatisch"})
    uit = profiel_tabel(putten, niveaus, [300], gebruikt)
    assert uit[["dwarsprofiel", "peilbuis", "level", "bron", "model_bron"]].values.tolist() == [
        ["D1", "PB1", 2.0, "familie", "automatisch"]]                 # PB2 has no x: not in the profile


def test_boxplots_validated_heads_are_approved_hours_with_correction(monkeypatch):
    from local_validation import data_io, stores
    from modules import gevalideerd

    uren = pd.date_range("2024-01-01", periods=48, freq="h")
    store = pd.DataFrame({"timestamp": uren, "raw_data": 1.0, "gecontroleerd": 1, "afgekeurd": 0,
                          "note": "", "correctie": 0.0})
    store.loc[24:, "correctie"] = 0.5          # day 2 corrected by +0.5 m
    store.loc[:5, "afgekeurd"] = 1             # 6 rejected hours on day 1
    store.loc[[6, 7], "raw_data"] = 9.0        # two more rejected hours with a spike
    store.loc[[6, 7], "afgekeurd"] = 1
    store.loc[30:, "gecontroleerd"] = 0        # not reviewed yet: not validated
    monkeypatch.setattr(data_io, "load_settings", lambda: {})
    monkeypatch.setattr(data_io, "load_object_data", lambda s: pd.DataFrame(
        {"meetreeks_id": ["a" * 64, "b" * 64], "filename": ["A1", "B1"]}))
    monkeypatch.setattr(stores, "load_saved", lambda s, f: store if f == "A1" else None)

    dag = gevalideerd.dag_uit_stores(["a" * 64, "b" * 64])
    assert dag["meetreeks_id"].unique().tolist() == ["a" * 64]          # B1 has no store: no rows
    assert dag["n"].tolist() == [16, 6]
    assert dag["gem"].tolist() == [1.0, 1.5]                          # spike gone, correction applied


def test_boxplots_figures_say_which_data_they_show():
    import plotly.graph_objects as go
    from modules import gevalideerd
    from modules.profiel import ProfielFiguren

    figuren = ProfielFiguren("P1", "P1", go.Figure(layout={"title": {"text": "Grondwaterstand P1"}}),
                             go.Figure(layout={"title": {"text": "Tijdreeks P1"}}))
    for soort in gevalideerd.SOORTEN:
        uit = gevalideerd.markeer(figuren, soort)
        assert uit.uitvoer_stam == f"P1_{soort}"
        for fig in (uit.profiel_figuur, uit.tijdreeks_figuur):
            assert gevalideerd.LABEL[soort].upper() in fig.layout.title.text
            assert fig.layout.annotations[0].text == f"<b>{gevalideerd.BALK[soort]}</b>"
            assert fig.layout.annotations[0].bgcolor == gevalideerd.KLEUR[soort]
        assert gevalideerd.BALK[soort].split(" · ")[0] in uit.als_html()   # also in the downloaded HTML
    assert not figuren.profiel_figuur.layout.annotations                # the cached original is untouched


def test_boxplots_timeseries_legend_controls_the_wells_in_the_profile():
    """Every well in the time series has its pipe and filter in the profile, tagged with the same index."""
    if not databricks_reeksen.export_beschikbaar():
        pytest.skip("no Databricks export")
    from modules import plotten
    from modules import profiel as pm

    ctx = pm.laad_project_context("Beemster")
    f = pm.maak_profiel_figuren(ctx, "BE_0072", databricks_reeksen.laad_reeksen(databricks_reeksen.export_bron(),
                                                                                  "Beemster"))
    in_tijdreeks = {t.meta["peilbuis"] for t in f.tijdreeks_figuur.data if t.meta}
    buizen = {t.meta["peilbuis"] for t in f.profiel_figuur.data if t.meta and "peilbuis" in t.meta}
    filters = {int(s.name.split("_")[1]) for s in f.profiel_figuur.layout.shapes if (s.name or "").startswith("peilbuis_")}
    assert in_tijdreeks and in_tijdreeks == buizen == filters
    gedeeld = [t for t in f.profiel_figuur.data if t.meta and "peilbuis_per_punt" in t.meta]
    assert gedeeld and all(len(t.meta["peilbuis_per_punt"]) == len(t.x) for t in gedeeld)
    assert all(isinstance(t.y, (list, tuple)) for t in gedeeld)        # plain arrays the script can filter
    assert plotten.PEILBUIS_SYNC_SCRIPT in f.als_html()

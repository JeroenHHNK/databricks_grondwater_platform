# gevalideerd.py
"""
Gevalideerde of ongevalideerde stijghoogtes in de Boxplots, en hoe de figuur dat laat zien.

Twee soorten data, met dezelfde meetreeks per peilbuis (`databricks_reeksen.kies_reeksen`),
zodat het verschil alleen de waarden zijn:

- ONGEVALIDEERD: de ruwe daggemiddelden uit `gold_prd…meting` (`Bron.dag`), alles wat de
  bron heeft, ook wat bij de review is afgekeurd;
- GEVALIDEERD: alleen de uren die in de review zijn goedgekeurd (`gecontroleerd = 1`,
  niet `afgekeurd`), met de correctie erbij (`raw_data + correctie`). Live uit
  `validated_meting` (wat de Pastas-modellen ook gebruiken); anders, of als dat mislukt,
  uit de review-stores in git (`data_validation/input_output/output_repository/`), waar
  `validated_meting` van gemaakt wordt.

Een peilbuis zonder gevalideerde data valt in de gevalideerde weergave weg; er wordt niet
stilletjes ruwe data voor in de plaats gezet.

`markeer` zet de soort in beide figuren: een gekleurde balk boven de plot en de soort in
de titel, zodat ook een gedownloade HTML of een schermafdruk zegt wat het is.
"""

from __future__ import annotations

import dataclasses
import re
from typing import TYPE_CHECKING

import pandas as pd
import plotly.graph_objects as go
from pandas import DataFrame

from . import databricks_live, paths

if TYPE_CHECKING:
    from .databricks_reeksen import Bron
    from .profiel import ProfielFiguren

GEVALIDEERD, ONGEVALIDEERD = "gevalideerd", "ongevalideerd"
SOORTEN = (GEVALIDEERD, ONGEVALIDEERD)
LABEL = {GEVALIDEERD: "Gevalideerd", ONGEVALIDEERD: "Ongevalideerd (ruw)"}
# Wat er in de figuur staat: kort en in hoofdletters, plus wat het betekent.
BALK = {
    GEVALIDEERD: "GEVALIDEERDE DATA · alleen goedgekeurde uren, met correctie",
    ONGEVALIDEERD: "ONGEVALIDEERDE DATA · ruwe metingen, niet gecontroleerd",
}
KLEUR = {GEVALIDEERD: "#1b7f3b", ONGEVALIDEERD: "#c2410c"}
BESTAND = {GEVALIDEERD: "gevalideerd", ONGEVALIDEERD: "ongevalideerd"}

# Herkomst van de gevalideerde data.
LIVE_TABEL, REVIEW = "validated_meting (live)", "review-stores (git)"

_ID = re.compile(r"[0-9a-f]{16,64}")
DAG_KOLOMMEN = ["meetreeks_id", "datum", "gem", "n"]


def dag_uit_stores(meetreeks_ids) -> DataFrame:
    """Per meetreeks per UTC-dag het gemiddelde van de goedgekeurde, gecorrigeerde uren.

    Leest de review-stores van data_validation; een reeks zonder store of zonder
    goedgekeurde uren heeft geen rijen.
    """
    from local_validation import data_io, stores, validation_store

    ids = {i for i in meetreeks_ids if isinstance(i, str)}
    settings = data_io.load_settings()
    namen = data_io.load_object_data(settings)[["meetreeks_id", "filename"]]
    namen = namen[namen["meetreeks_id"].isin(ids)].drop_duplicates("meetreeks_id")
    delen: list[DataFrame] = []
    for mid, bestand in namen.itertuples(index=False):
        store = stores.load_saved(settings, bestand)
        if store is None or store.empty:
            continue
        ok = store[(store["gecontroleerd"] == 1) & (store["afgekeurd"] != 1)].dropna(subset=["raw_data"])
        if ok.empty:
            continue
        waarde = validation_store.corrected(ok)
        dag = waarde.groupby(ok["timestamp"].dt.floor("D")).agg(["mean", "size"])
        delen.append(DataFrame({"meetreeks_id": mid, "datum": dag.index,
                                "gem": dag["mean"].round(4).to_numpy(), "n": dag["size"].to_numpy()}))
    return pd.concat(delen, ignore_index=True) if delen else DataFrame(columns=DAG_KOLOMMEN)


def dag_live(meetreeks_ids) -> DataFrame:
    """Hetzelfde uit `validated_meting`, via het SQL warehouse."""
    ids = sorted({i for i in meetreeks_ids if isinstance(i, str) and _ID.fullmatch(i)})
    if not ids:
        return DataFrame(columns=DAG_KOLOMMEN)
    lijst = ", ".join(f"'{i}'" for i in ids)
    with databricks_live.verbinding() as cursor:
        cursor.execute(f"""
            SELECT meetreeks_id, to_date(tijdstempel_utc) AS datum,
                   round(avg(waarde), 4) AS gem, count(*) AS n
            FROM {paths.TBL_VALIDATED}
            WHERE meetreeks_id IN ({lijst}) AND waarde IS NOT NULL
            GROUP BY meetreeks_id, to_date(tijdstempel_utc)
        """)
        dag = cursor.fetchall_arrow().to_pandas()
    dag["datum"] = pd.to_datetime(dag["datum"])
    return dag


def gevalideerde_bron(bron: Bron, meetreeks_ids) -> tuple[Bron, str, str | None]:
    """`bron` met de gevalideerde daggemiddelden van `meetreeks_ids` in plaats van de ruwe.

    Geeft (bron, herkomst, melding): live uit `validated_meting` als de ruwe data ook live
    is, anders (of als dat mislukt, met de reden in `melding`) uit de review-stores.
    """
    from .databricks_reeksen import LIVE

    melding = None
    if bron.soort == LIVE:
        try:
            return dataclasses.replace(bron, dag=dag_live(meetreeks_ids), fout=None), LIVE_TABEL, None
        except Exception as fout:  # noqa: BLE001 - de review-stores zijn de terugval
            melding = f"validated_meting live lezen mislukte ({type(fout).__name__}: {str(fout)[:200]})"
    return dataclasses.replace(bron, dag=dag_uit_stores(meetreeks_ids), fout=None), REVIEW, melding


def markeer(figuren: ProfielFiguren, soort: str) -> ProfielFiguren:
    """Een kopie van `figuren` met de soort data in een gekleurde balk en in de titels."""
    return dataclasses.replace(
        figuren,
        profiel_figuur=_markeer_figuur(figuren.profiel_figuur, soort),
        tijdreeks_figuur=_markeer_figuur(figuren.tijdreeks_figuur, soort),
        uitvoer_stam=f"{figuren.uitvoer_stam}_{BESTAND[soort]}",
    )


def _markeer_figuur(figuur: go.Figure, soort: str) -> go.Figure:
    fig = go.Figure(figuur)
    kleur = KLEUR[soort]
    titel = fig.layout.title.text or ""
    fig.update_layout(title_text=f"<span style='color:{kleur}'><b>[{LABEL[soort].upper()}]</b></span> {titel}")
    # De balk linksboven in de plot, boven de assen; ook in de gedownloade HTML.
    fig.add_annotation(
        text=f"<b>{BALK[soort]}</b>", xref="paper", yref="paper", x=0, y=1, xanchor="left", yanchor="bottom",
        yshift=6, showarrow=False, align="left", font={"color": "white", "size": 14},
        bgcolor=kleur, bordercolor=kleur, borderpad=6,
    )
    # Een rand om het plotvlak in dezelfde kleur.
    fig.add_shape(type="rect", xref="paper", yref="paper", x0=0, y0=0, x1=1, y1=1,
                  line={"color": kleur, "width": 3}, fillcolor="rgba(0,0,0,0)", layer="above")
    return fig


__all__ = ["BALK", "GEVALIDEERD", "KLEUR", "LABEL", "LIVE_TABEL", "ONGEVALIDEERD", "REVIEW", "SOORTEN",
           "dag_live", "dag_uit_stores", "gevalideerde_bron", "markeer"]

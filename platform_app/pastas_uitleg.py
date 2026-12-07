"""
Uitleg bij de Pastas-grafieken: per grafiek een korte, Nederlandse leeswijzer in een
inklapbaar blok onder de figuur. Gebruikt door Pastas -> Familie kiezen en Pastas -> Modellen.

De teksten volgen wat de figuren echt tekenen (``tarso_pipeline.evt_plots``,
``ml.plots.results()`` / ``.diagnostics()`` en ``pastas_pagina._plot_herhaling``).
"""

from __future__ import annotations

import streamlit as st

from tarso_pipeline.evt import EMPIRICAL_MAX_T, INDICATIVE_MIN_T

_VORM = """
| GPD-vorm ξ | staart | betekenis |
|---|---|---|
| **< 0** | vlakt af, heeft een grens | de extreme standen naderen een grens: nat een plafond (bijv. maaiveld of een drainageniveau), droog een bodem (bijv. een slootpeil). GPD geeft **minder extreme** T=1000-niveaus dan exponentieel. |
| **≈ 0** | exponentieel | elke 10× langere herhalingstijd voegt ongeveer hetzelfde aantal centimeters toe |
| **> 0** | zwaar | wordt steeds extremer; GPD geeft **extremere** niveaus dan exponentieel |
"""

UITLEG: dict[str, str] = {
    "results": """
**Wat je ziet** (`ml.plots.results()`):
- **Bovenste paneel:** de gemeten stijghoogte (punten) en de gesimuleerde stijghoogte van het model (lijn).
  Hoe beter de lijn de punten volgt, hoe beter het model.
- **Daaronder:** de residuen (gemeten − gesimuleerd). Ze horen rond 0 te liggen, zonder trend of seizoenspatroon.
- **Bijdragen per stress:** hoeveel elke invoer (neerslag/verdamping, en waar gebruikt meerpeil, luchtdruk of
  bodemvochtbuffer) op elk moment aan de stijghoogte bijdraagt.
- **Rechts:** de staprespons per stress (hoe de stijghoogte reageert op een blijvende eenheid invoer, en hoe snel)
  en de geschatte parameters.

**Waar let je op:** een systematisch verschil in natte of droge perioden, residuen met een trend, of een
staprespons die pas na jaren uitdooft (langer geheugen dan de meetreeks lang is).
""",
    "diagnostics": """
**Wat je ziet** (`ml.plots.diagnostics()`): de residuen in de tijd, hun autocorrelatie, een histogram met een
normale verdeling en een kansplot.

**Waar let je op:**
- Zonder ruismodel zijn dagelijkse residuen altijd onderling gecorreleerd: een hoge autocorrelatie is hier
  normaal en geen reden om het model af te keuren (de runs-test wordt daarom alleen gerapporteerd).
- Wel verdacht: een scheef histogram, uitschieters, of residuen die in een bepaalde periode allemaal dezelfde
  kant op liggen. Dat wijst op een stress die het model mist of op een meetfout.
""",
    "return_periods": f"""
**Wat je ziet:** links de droge staart (laagste standen), rechts de natte (hoogste standen). Herhalingstijd T
(jaar, logaritmisch) tegen stijghoogte (m NAP).
- **Grijze punten:** de jaarextremen van het model, aangedreven door 16 × 44 = 704 synthetische klimaatjaren
  (IMPREX). Dit is het empirische niveau.
- **Doorgetrokken lijn = GPD, gestreept = exponentieel:** beide gefit op de jaren boven de **drempel**
  (de horizontale lijn).
- **Gestippeld grijs = GEV:** gefit op alle jaren, alleen ter vergelijking; die kies je niet.
- **Grijs vlak (T ≤ {EMPIRICAL_MAX_T}):** daar geldt het empirische niveau, de familie doet er niet toe.
- **Lijn bij T = {INDICATIVE_MIN_T}:** daarna is het extrapolatie en indicatief.

**Waar let je op:** welke lijn de punten in het rechterdeel (T van ongeveer 50 tot {EMPIRICAL_MAX_T}) het best
volgt, en hoe ver GPD en exponentieel bij T = {INDICATIVE_MIN_T} uit elkaar liggen. Liggen ze dicht bij elkaar,
dan maakt de keuze weinig uit.
""",
    "threshold": f"""
**Wat je ziet:** per staart (links droog, rechts nat) twee panelen. De **x-as** is `n_kept`: hoeveel van de 704
synthetische jaren boven de drempel liggen (100 t/m 400). **Links = hoge drempel** (alleen de extreemste jaren,
weinig data, onzekerder); **rechts = lagere drempel** (meer jaren, stabieler, maar met "gewone" jaren erbij die
de staart misschien niet volgen). De **grijze verticale lijn** is de standaarddrempel.

**Bovenste paneel: de GPD-vorm (ξ) per drempel.**
- **Punten en lijn ("GPD-vorm"):** de gefitte vorm bij elke `n_kept`.
- **Gekleurde band ("95% (asymptotisch)"):** vorm ± 1,96 standaardfout, uit een benadering voor grote
  steekproeven.
- **Gestippelde lijn op 0 ("0 = exponentieel"):** een vaste referentielijn, geen data. Een GPD met vorm 0 ís de
  exponentiële verdeling; daarom ligt die lijn altijd op 0,00.
{_VORM}
**Onderste paneel:** het T = {INDICATIVE_MIN_T}-niveau van GPD en exponentieel per drempel (m NAP), met in grijs
GPD T = {EMPIRICAL_MAX_T} als referentie. Zo zie je in meters hoe ver de families uit elkaar liggen en hoe gevoelig
ze voor de drempel zijn.

**Zo kies je:**
1. Zoek het bereik van `n_kept` waar de vorm ongeveer vlak blijft.
2. Valt de band daar over de 0? Dan is GPD niet van exponentieel te onderscheiden: kies **exponentieel**
   (één parameter minder, robuuster).
3. Ligt de band duidelijk onder 0? De staart vlakt echt af: kies **GPD**, zeker als er een fysieke grens is.
4. Ligt de band duidelijk boven 0? Een zware staart: GPD is verdedigbaar, maar controleer de QQ-plot.
5. Laat de drempel op standaard, tenzij de vorm rond de grijze lijn duidelijk instabiel is.

Bij een sterk negatieve vorm (onder ongeveer −0,5) is de asymptotische band onbetrouwbaar; lees dan vooral
"vlakt duidelijk af" en niet de breedte van de band.
""",
    "qq": """
**Wat je ziet:** per staart de **gefitte** stijghoogte (x-as) tegen de **empirische** (y-as), beide in m NAP, per
familie. GPD en exponentieel op de jaren boven de drempel, GEV op alle jaren.

**Waar let je op:** hoe dichter de punten bij de diagonaal, hoe beter de familie past. Kijk vooral naar het
extreme uiteinde: buigen de punten daar weg van de diagonaal, dan onder- of overschat die familie de zeldzame
standen.
""",
    "confidence": """
**Wat je ziet:** GPD en exponentieel boven de drempel, elk met een 95%-band uit een bootstrap (de extremen
honderden keren opnieuw getrokken en opnieuw gefit).

**Waar let je op:** een brede band betekent dat het niveau onzeker is. Overlappen de banden van GPD en
exponentieel bij T = 1000 grotendeels, dan maakt de keuze weinig uit.
""",
    "herhaling": f"""
**Wat je ziet:** de herhalingsniveaus van dit model voor één staart, bij de drempel die je hieronder kiest.
- **Zwart:** empirisch (uit de 704 synthetische jaren). Tot T = {EMPIRICAL_MAX_T} (de dunne stippellijn) geldt dit
  niveau, welke familie je ook kiest.
- **Blauw = GPD, oranje = exponentieel:** de twee families waaruit je kiest; ze bepalen alleen de niveaus na
  T = {EMPIRICAL_MAX_T}. De gekozen familie is dik getekend.
- **Grijs gestippeld = GEV:** op alle jaren, alleen ter vergelijking.
- T = {INDICATIVE_MIN_T} is extrapolatie en daarom indicatief. Beweeg over de lijnen voor de waarden.
""",
}


def toon(kind: str, titel: str = "Hoe lees ik deze grafiek?") -> None:
    """The reading guide of one figure kind, collapsed under the figure (nothing for an unknown kind)."""
    tekst = UITLEG.get(kind)
    if tekst:
        with st.expander(titel):
            st.markdown(tekst)


__all__ = ["UITLEG", "toon"]

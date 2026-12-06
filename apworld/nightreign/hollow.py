"""Display logic for the Great Hollow. Elevation bands are viewing ranges in game metres."""
from .hollow_data import BOUNDS, CRYSTALS, HEIGHTS

SHATTERED = 1037400205
SELECTED = 1037400210
FLAGS = {SELECTED, SHATTERED} | {flag for row in CRYSTALS for flag in row[3:]}
BAND_SIZE = 25
BANDS = sorted({int(y // BAND_SIZE) * BAND_SIZE for y in HEIGHTS.values()}, reverse=True)


def add_crystals(state, on, flag_locations, checked, labels):
    if SELECTED not in on or SHATTERED in on:
        return
    for ident, x, z, selected, revealed, destroyed in CRYSTALS:
        if selected not in on or revealed not in on:
            continue
        first = set(flag_locations.get(destroyed, ()))
        shattered = set(flag_locations.get(SHATTERED, ()))
        if not first and not shattered:
            continue
        used = destroyed in on
        active = first | shattered
        available = [] if used else sorted(labels.get(i, str(i)) for i in active - checked)
        done = sorted(labels.get(i, str(i)) for i in active & checked)
        state["pois"].append(dict(slot=-ident, x=x, z=z, tile=0, map="", type="Set Piece",
                                  tier="N", certain=True, fixed=True, bosses=["Resonating crystal"],
                                  flags=[destroyed], killed=used, open_checks=available, done_checks=done))


def add_elevations(state):
    state["bounds"] = BOUNDS
    for poi in state["pois"]:
        if poi["slot"] in HEIGHTS:
            poi["elevation"] = HEIGHTS[poi["slot"]]


def apply_band(state, band):
    if state.get("earth") != "Great Hollow" or state.get("level") == "off":
        return
    state["height_bands"] = BANDS
    state["height_band"] = band
    if band is not None:
        state["pois"] = [poi for poi in state["pois"]
                         if "elevation" not in poi or band <= poi["elevation"] < band + BAND_SIZE]

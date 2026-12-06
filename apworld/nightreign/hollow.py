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


# Each arena has three native layout slots vertically stacked at one map position.
NIGHT_ARENAS = ((1111, 1112, 1113), (1114, 1115, 1116))
ARENA_BY_SLOT = {slot: group for group in NIGHT_ARENAS for slot in group}


def display_markers(state, band):
    """Prepare the Hollow map after resolving checks and before hiding seed-specific information."""
    state = dict(state)
    apply_band(state, band)
    visible = []
    arenas = {}
    for poi in state["pois"]:
        arena = ARENA_BY_SLOT.get(poi["slot"])
        if arena and poi["type"] == "Night Boss":
            arenas.setdefault(arena, []).append(poi)
            continue
        if poi["type"] == "DLC POI":
            if not any(poi.get(key) for key in ("open_checks", "possible_checks", "done_checks")):
                continue
            poi = dict(poi, type="Field Boss" if poi["bosses"] else "Great Hollow landmark")
        visible.append(poi)

    for group in arenas.values():
        # Each row describes a possible encounter. A remaining named check on a
        # row does not establish that the game picked that encounter this night.
        possible = {name for poi in group for key in ("open_checks", "possible_checks") for name in poi.get(key, [])}
        done = {name for poi in group for name in poi.get("done_checks", [])}
        marker = dict(group[0], type="Night boss arena", map="", tile=0, flags=[], shared_sites=0,
                      bosses=sorted({name for poi in group for name in poi["bosses"]}),
                      killed=any(poi["killed"] for poi in group), certain=all(poi["certain"] for poi in group),
                      open_checks=[], possible_checks=sorted(possible - done), done_checks=sorted(done),
                      all_named_done=all(poi.get("all_named_done") for poi in group))
        if len(group) > 1:
            marker.pop("elevation", None)
        visible.append(marker)
    state["pois"] = visible
    return state

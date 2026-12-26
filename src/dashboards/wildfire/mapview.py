"""The Leaflet map.

Layers, drawn bottom to top: fire perimeters, evacuation areas, satellite hotspots, fires.
Fires are coloured by their real status - out of control in the fire-orange accent (the
same colour used for perimeters and everywhere else "fire" appears), being held in amber,
under control in green - so the map shows what's actually going on at a glance instead of
lumping every non-urgent fire into one vague grey "other" bucket. Out-of-control fires are
still drawn last and slightly larger, so the most urgent ones are never hidden underneath
the rest. Evacuation orders and alerts use the same reserved status colours and differ by
line style too (solid for orders, dashed for alerts), so colour is never the only cue for
either.

The ``Map`` widget itself is created once per session (``new_map``) and its overlay
layers are then replaced in place (``update_layers``) whenever a filter or a "Map layers"
checkbox changes. It used to be rebuilt from scratch - a fresh ``ipyleaflet.Map`` - on
every such change; that mostly worked, but Leaflet can fail to reinitialize a new map
into a browser element that still holds a previous map instance, especially across two
rebuilds in quick succession (uncheck a layer, then recheck it). When that happens the
old tiles stay frozen on screen and the new overlay layers never attach, which is the
blank grey landmass a layer toggle used to sometimes produce. ``build_map`` is kept as a
convenience for tests and other one-shot callers; it just calls the two in sequence.
"""

from __future__ import annotations

import math
from html import escape
from typing import Callable

import pandas as pd
from ipyleaflet import DivIcon, GeoJSON, Map, Marker, TileLayer
from ipywidgets import Layout

from core import config
from core.frames import evac_frame
from core.normalize import FIRE_STATUS_ORDER, normalize_evac_status
from core.theme import tokens

BC_CENTER = (54.5, -125.5)
BC_ZOOM = 5
FOCUS_MAX_ZOOM = 11        # "See on map" for a single small area: close, but with a town or two in view
FIRE_FOCUS = ("active", "ooc")
EVAC_FOCUS = ("Order", "Alert")
FIRE_MAX_ZOOM = 9          # the same for a single fire: a big one can be 40 km across
MAX_LABELLED_PINS = 6      # more pins than this and their name labels would overlap

# (minimum hectares, marker radius in px): marker size grows with fire size.
RADIUS_BUCKETS = [(0.0, 3), (1.0, 5), (100.0, 8), (1000.0, 11), (10000.0, 14)]

LAYER_CHOICES = {
    "perimeters": "Fire perimeters",
    "fires": "Fires",
    "evacuations": "Evacuation orders and alerts",
    "hotspots": "Satellite hotspots (24 h)",
}
DEFAULT_LAYERS = ["perimeters", "fires", "evacuations"]

TILES = {
    "light": "https://{s}.basemaps.cartocdn.com/light_all/{z}/{x}/{y}{r}.png",
    "dark": "https://{s}.basemaps.cartocdn.com/dark_all/{z}/{x}/{y}{r}.png",
}
ATTRIBUTION = "&copy; OpenStreetMap contributors &copy; CARTO"


def tile_url(mode: str) -> str:
    """Tile URL for "light" or "dark", with the CARTO key attached when one is configured."""
    url = TILES["dark" if mode == "dark" else "light"]
    key = config.CARTO_KEY
    return f"{url}?key={key}" if key else url


def radius_for(size_ha) -> int:
    """Marker radius in px for a fire of ``size_ha`` hectares (unknown size gets the smallest)."""
    try:
        size = float(size_ha)
    except (TypeError, ValueError):
        return RADIUS_BUCKETS[0][1]
    if size != size:  # NaN
        return RADIUS_BUCKETS[0][1]
    radius = RADIUS_BUCKETS[0][1]
    for minimum, r in RADIUS_BUCKETS:
        if size >= minimum:
            radius = r
    return radius


def safe_https_url(url) -> str | None:
    """Only ever link to https URLs."""
    text = str(url or "")
    return text if text.startswith("https://") else None


def fire_detail_items(row) -> list[tuple[str, str]]:
    """Label/value pairs describing one fire, ready for display."""
    size = row["size_ha"]
    ignited = row["ignition_date"]
    return [
        ("Status", str(row["status"])),
        ("Size", "unknown" if pd.isna(size) else f"{size:,.1f} ha"),
        ("Cause", str(row["cause"])),
        ("Ignited", "unknown" if pd.isna(ignited) else pd.Timestamp(ignited).strftime("%Y-%m-%d")),
        ("Near", str(row["description"]) or "unknown"),
    ]


def fires_feature_collection(frame: pd.DataFrame) -> dict:
    """Minimal GeoJSON for the fire markers (the map only needs the fire number)."""
    features = []
    for row in frame.itertuples():
        features.append({
            "type": "Feature",
            "geometry": {"type": "Point", "coordinates": [row.lon, row.lat]},
            "properties": {"fire_number": row.fire_number},
        })
    return {"type": "FeatureCollection", "features": features}


def filter_perimeters(fc: dict, fire_numbers: set[str]) -> dict:
    """Keep perimeters of the fires currently shown. Perimeters without a fire number stay."""
    kept = []
    for feature in fc.get("features", []):
        number = (feature.get("properties") or {}).get("FIRE_NUMBER")
        if number is None or str(number) in fire_numbers:
            kept.append(feature)
    return {"type": "FeatureCollection", "features": kept}


def wildfire_evac_features(fc: dict) -> dict:
    """Only wildfire orders and alerts that are in effect (not All Clear, not floods or slides)."""
    kept = []
    for feature in fc.get("features", []):
        props = feature.get("properties") or {}
        is_fire = "fire" in str(props.get("EVENT_TYPE", "")).lower()
        status = normalize_evac_status(props.get("ORDER_ALERT_STATUS"))
        if is_fire and status in {"Order", "Alert"}:
            kept.append(feature)
    return {"type": "FeatureCollection", "features": kept}


def status_colour(status: str, t: dict) -> str:
    """The colour a fire's status reads as on the map - the same reserved status colours
    used everywhere else (KPIs, freshness pills), so "amber" always means the same thing.
    An unrecognized or "Out" status falls back to neutral grey rather than guessing."""
    return {
        "Out of Control": t["orange"],
        "Being Held": t["warning"],
        "Under Control": t["good"],
    }.get(status, t["context"])


def evac_style(feature: dict, mode: str) -> dict:
    t = tokens(mode)
    status = normalize_evac_status((feature.get("properties") or {}).get("ORDER_ALERT_STATUS"))
    colour = t["critical"] if status == "Order" else t["warning"]
    style = {"color": colour, "weight": 2, "fillColor": colour, "fillOpacity": 0.3}
    if status == "Alert":
        style["dashArray"] = "6 4"
    return style


def _positions(coords):
    """Every (lon, lat) in a GeoJSON coordinates array, however deeply nested."""
    if coords and isinstance(coords[0], (int, float)):
        yield float(coords[0]), float(coords[1])
    else:
        for part in coords or ():
            yield from _positions(part)


def evac_places(fc: dict, status: str) -> list[dict]:
    """Where each wildfire notice with this status ("Order" or "Alert") is: a label and a point.

    Labelled by the community that issued it, as on the headline tiles, or by the notice's
    own area name when one community has issued several.
    """
    found = []
    for feature in wildfire_evac_features(fc)["features"]:
        props = feature.get("properties") or {}
        if normalize_evac_status(props.get("ORDER_ALERT_STATUS")) != status:
            continue
        positions = list(_positions((feature.get("geometry") or {}).get("coordinates")))
        if not positions:
            continue
        lons, lats = [p[0] for p in positions], [p[1] for p in positions]
        found.append({"agency": str(props.get("ISSUING_AGENCY") or "").strip(),
                      "name": str(props.get("ORDER_ALERT_NAME") or "").strip(),
                      "bounds": (min(lats), min(lons), max(lats), max(lons))})
    agencies = [p["agency"] for p in found]
    return [{"label": p["agency"] if p["agency"] and agencies.count(p["agency"]) == 1
             else p["name"] or p["agency"],
             "lat": (p["bounds"][0] + p["bounds"][2]) / 2,
             "lon": (p["bounds"][1] + p["bounds"][3]) / 2,
             "bounds": p["bounds"]} for p in found]


def fire_places(points: pd.DataFrame, focus: str) -> list[dict]:
    """The fires behind a headline tile: every active one, or only those out of control."""
    keep = points["status"] == "Out of Control" if focus == "ooc" else points["status"] != "Out"
    return [{"label": r.name if r.name != r.fire_number else f"Fire {r.fire_number}",
             "lat": r.lat, "lon": r.lon, "bounds": (r.lat, r.lon, r.lat, r.lon)}
            for r in points[keep].dropna(subset=["lat", "lon"])[["name", "fire_number", "lat", "lon"]]
            .itertuples(index=False)]


def _mercator(lat: float) -> float:
    return math.degrees(math.log(math.tan(math.pi / 4 + math.radians(lat) / 2)))


def crowded(places: list[dict], zoom: int) -> list[bool]:
    """Which places need their label above the pin, not below, to miss a neighbour's label."""
    px = 256 * 2 ** zoom / 360                    # screen pixels per degree at this zoom
    at = [(p["lon"] * px, _mercator(p["lat"]) * px) for p in places]
    up: list[bool] = []
    for i, (x, y) in enumerate(at):
        up.append(any(not up[j] and abs(x - at[j][0]) < 130 and abs(y - at[j][1]) < 26 for j in range(i)))
    return up


def view_for(places: list[dict], max_zoom: int = FOCUS_MAX_ZOOM) -> tuple[tuple[float, float], int]:
    """Map centre and zoom that fit every place, or the whole-BC view if there are none.

    Worked out here rather than with ipyleaflet's ``fit_bounds``, which steps the zoom one
    browser round trip at a time. The browser's real map width isn't known on the server,
    so this fits a phone-sized area and a wider screen simply sees a bit more around it.
    """
    if not places:
        return BC_CENTER, BC_ZOOM

    south, west = min(p["bounds"][0] for p in places), min(p["bounds"][1] for p in places)
    north, east = max(p["bounds"][2] for p in places), max(p["bounds"][3] for p in places)
    centre = ((south + north) / 2, (west + east) / 2)
    width, height = 340, 400                      # px of map to fit into (the map is 560 tall)
    zooms = [math.log2(px * 360 / (256 * span))
             for px, span in ((width, east - west), (height, _mercator(north) - _mercator(south)))
             if span > 0]
    return centre, max(BC_ZOOM - 1, min([max_zoom, *(math.floor(z) for z in zooms)]))


def _place_pin(place: dict, kind: str, what: str, labelled: bool = True,
               above: bool = False) -> Marker:
    """``kind`` picks the pin's look (``.map-pin-<kind>``), ``what`` is its spoken description."""
    # Feed text goes into raw HTML here, so it has to be escaped.
    label = f'<span class="map-pin-label{" above" if above else ""}">{escape(place["label"])}</span>' if labelled else ""
    icon = DivIcon(html=f'<span class="map-pin map-pin-{kind}"></span>{label}',
                   icon_size=[22, 22], icon_anchor=[11, 11])
    return Marker(location=(place["lat"], place["lon"]), icon=icon, draggable=False,
                  title=place["label"], alt=f"{what}: {place['label']}", name=f"{what} pin")


def new_map(mode: str) -> Map:
    """Create the map's underlying ``ipyleaflet.Map``, with only its base tile layer.

    Call this once per session and keep the result; feed it to ``update_layers`` on every
    later change instead of building a new ``Map``. See the module docstring for why.
    """
    tile = TileLayer(url=tile_url(mode), attribution=ATTRIBUTION, max_zoom=18)
    return Map(center=BC_CENTER, zoom=BC_ZOOM, basemap=tile, scroll_wheel_zoom=True,
               layout=Layout(height="560px", width="100%"))


def _build_overlays(*, points: pd.DataFrame, perimeters_fc: dict, evac_fc: dict, hotspots_fc: dict,
                    layers: set[str], mode: str,
                    on_select: Callable[[str], None] | None = None,
                    focus: str | None = None) -> list:
    """The overlay layers (everything but the base tiles), bottom to top."""
    t = tokens(mode)
    overlays: list = []

    if "perimeters" in layers:
        shown = filter_perimeters(perimeters_fc, set(points["fire_number"].astype(str)))
        if shown["features"]:
            overlays.append(GeoJSON(
                data=shown, name="Fire perimeters",
                style={"color": t["orange"], "weight": 1.5, "fillColor": t["orange"], "fillOpacity": 0.2},
                hover_style={"weight": 3, "fillOpacity": 0.4}))

    if "evacuations" in layers:
        shown = wildfire_evac_features(evac_fc)
        if shown["features"]:
            overlays.append(GeoJSON(data=shown, name="Evacuation orders and alerts",
                                    style_callback=lambda feature: evac_style(feature, mode),
                                    hover_style={"weight": 3, "fillOpacity": 0.45}))

    if "hotspots" in layers and hotspots_fc.get("features"):
        overlays.append(GeoJSON(
            data=hotspots_fc, name="Satellite hotspots (24 h)",
            point_style={"radius": 3, "color": t["violet"], "fillColor": t["violet"],
                         "fillOpacity": 0.7, "weight": 0}))

    if "fires" in layers and not points.empty:
        frame = points.dropna(subset=["lat", "lon"])
        radii = frame["size_ha"].map(radius_for)
        # Draw least urgent first, out-of-control last/on top (the emphasis form), colouring
        # each real status distinctly instead of lumping non-urgent fires into one grey bucket.
        present = set(frame["status"])
        draw_order = sorted(present - set(FIRE_STATUS_ORDER))  # any unrecognized status, drawn first
        draw_order += [s for s in reversed(FIRE_STATUS_ORDER) if s in present]
        for status in draw_order:
            is_ooc = status == "Out of Control"
            in_group = frame["status"] == status
            for radius in sorted(set(radii[in_group])):
                subset = frame[in_group & (radii == radius)]
                layer = GeoJSON(
                    data=fires_feature_collection(subset),
                    name=f"{status} fires",
                    point_style={
                        "radius": radius + (1 if is_ooc else 0),
                        "color": t["surface"], "weight": 2 if is_ooc else 1,
                        "fillColor": status_colour(status, t),
                        "fillOpacity": 0.9 if is_ooc else 0.75,
                    },
                    hover_style={"weight": 3, "fillOpacity": 1.0},
                )
                if on_select is not None:
                    def handler(feature=None, _cb=on_select, **_kwargs):
                        number = ((feature or {}).get("properties") or {}).get("fire_number")
                        if number:
                            _cb(str(number))
                    layer.on_click(handler)
                overlays.append(layer)

    if focus in FIRE_FOCUS and "fires" in layers:
        # Fires already have markers, so these only name them - and only while there are few
        # enough to read. They follow the filters, like the markers they sit on.
        places = fire_places(points, focus)
        if len(places) <= MAX_LABELLED_PINS:
            above = crowded(places, view_for(places, FIRE_MAX_ZOOM)[1])
            overlays += [_place_pin(p, "fire", "Fire", above=up) for p, up in zip(places, above)]
    elif focus in EVAC_FOCUS:
        # Many evacuation areas are a few hundred metres across - a pixel or two at any zoom
        # that fits more than one of them - so "See on map" pins them at a fixed size.
        places = evac_places(evac_fc, focus)
        overlays += [_place_pin(p, focus.lower(), f"Evacuation {focus.lower()}",
                                len(places) <= MAX_LABELLED_PINS, above=up)
                     for p, up in zip(places, crowded(places, view_for(places)[1]))]
    return overlays


def update_layers(fmap: Map, *, points: pd.DataFrame, perimeters_fc: dict, evac_fc: dict,
                  hotspots_fc: dict, layers: set[str], mode: str,
                  on_select: Callable[[str], None] | None = None,
                  focus: str | None = None) -> None:
    """Replace ``fmap``'s overlay layers in place. ``on_select(fire_number)`` is called
    when a fire marker is clicked. ``focus`` is the headline tile whose "See on map" was
    used, if any: its fires (``FIRE_FOCUS``) or evacuation areas (``EVAC_FOCUS``) get named.

    The base tile layer is left alone unless ``mode`` (light/dark) changed, in which case
    its URL is swapped rather than replacing the layer. Reassigning ``fmap.layers`` once,
    rather than calling ``.remove()``/``.add()`` layer by layer, sends the browser a single
    update instead of a flurry of them.
    """
    base = fmap.layers[0] if fmap.layers else None
    wanted_tile_url = tile_url(mode)
    if base is not None and getattr(base, "url", None) != wanted_tile_url:
        base.url = wanted_tile_url

    overlays = _build_overlays(points=points, perimeters_fc=perimeters_fc, evac_fc=evac_fc,
                               hotspots_fc=hotspots_fc, layers=layers, mode=mode,
                               on_select=on_select, focus=focus)
    fmap.layers = ((base,) if base is not None else ()) + tuple(overlays)


def build_map(*, points: pd.DataFrame, perimeters_fc: dict, evac_fc: dict, hotspots_fc: dict,
              layers: set[str], mode: str,
              on_select: Callable[[str], None] | None = None,
              focus: str | None = None) -> Map:
    """Build a map with its overlay layers already in place, in one call.

    Convenient for tests and other one-shot callers. The live app instead keeps a single
    ``Map`` per session (``new_map``) and calls ``update_layers`` on every later change -
    see the module docstring for why that split matters there.
    """
    fmap = new_map(mode)
    update_layers(fmap, points=points, perimeters_fc=perimeters_fc, evac_fc=evac_fc,
                  hotspots_fc=hotspots_fc, layers=layers, mode=mode, on_select=on_select, focus=focus)
    return fmap


def evac_summary(evac_fc: dict) -> pd.DataFrame:
    """Wildfire orders and alerts in effect, as a table (used for the accessible table view)."""
    frame = evac_frame(wildfire_evac_features(evac_fc))
    return frame[["name", "status", "agency", "homes", "population", "start_date"]]

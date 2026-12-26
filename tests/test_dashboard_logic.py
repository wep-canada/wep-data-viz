import json

import pandas as pd
import pytest

from core.frames import evac_frame, points_frame
from core.theme import DARK, LIGHT, contrast_ratio, css, tokens
from dashboards.wildfire import charts, filters, kpis, mapview
from dashboards.wildfire.data import load_indicators
from helpers import FIXTURES


def fc(name):
    return json.loads((FIXTURES / "live" / f"{name}.geojson").read_text(encoding="utf-8"))


@pytest.fixture
def points():
    return points_frame(fc("bc_fire_points"))


@pytest.fixture
def evac():
    return evac_frame(fc("bc_evac_orders"))


# --------------------------------------------------------------- filters

def test_default_filters_hide_fires_that_are_out(points):
    shown = filters.apply_fire_filters(points, filters.FireFilters())
    assert (shown["status"] != "Out").all()
    assert len(shown) == int(points["is_active"].sum())
    with_out = filters.apply_fire_filters(points, filters.FireFilters(include_out=True))
    assert len(with_out) == len(points)


def test_filters_combine(points):
    f = filters.FireFilters(statuses=("Out of Control",), causes=("Lightning", "Person"), min_size_ha=100)
    shown = filters.apply_fire_filters(points, f)
    assert (shown["status"] == "Out of Control").all()
    assert shown["cause"].isin(["Lightning", "Person"]).all()
    assert (shown["size_ha"] >= 100).all()

    one = points["centre"].iloc[0]
    only = filters.apply_fire_filters(points, filters.FireFilters(centres=(one,), include_out=True))
    assert (only["centre"] == one).all() and not only.empty


def test_filtering_to_nothing_is_fine(points):
    shown = filters.apply_fire_filters(points, filters.FireFilters(min_size_ha=10**9))
    assert shown.empty and list(shown.columns) == list(points.columns)


def test_showing_text_gives_the_total_when_filters_hide_fires():
    text = filters.showing_text
    assert text(1, 4) == "Showing 1 of 4 active fires, based on your filters."
    assert text(4, 4) == "Showing all 4 active fires."
    assert text(1, 1) == "Showing 1 active fire."
    assert text(0, 0) == "No active fires to show."
    assert text(9, 1482, True) == "Showing 9 of 1,482 fires this season, based on your filters."


def test_centre_labels_fall_back_to_the_code(points):
    assert filters.centre_label("3", {}) == "Fire centre 3"
    assert filters.centre_label("3", {"3": "Kamloops"}) == "Kamloops"
    assert filters.centre_label("", {}) == "Unknown"
    choices = filters.centre_choices(points, {"1": "Zed"})
    assert choices["1"] == "Zed" and all(v for v in choices.values())
    assert list(choices)[0] == filters.ALL                      # "All centres" leads the list


def test_all_option_gives_way_to_specific_picks_and_back():
    everything = (filters.ALL,)
    assert filters.resolve_all((filters.ALL, "3")) == ("3",)          # picking one drops "All"
    assert filters.resolve_all(("3", "5", "1")) == ("3", "5", "1")    # still a multi-select
    assert filters.resolve_all(("3", "5", filters.ALL)) == everything
    assert filters.resolve_all(()) == filters.resolve_all(None) == everything
    assert filters.restriction(everything) == () and filters.restriction(("3", "5")) == ("3", "5")


def _fire(status, centre, cause, size_ha):
    return {"status": status, "centre": centre, "cause": cause, "size_ha": size_ha,
            "fire_number": "X", "name": "X", "ignition_date": pd.NaT, "description": "",
            "zone": "", "url": "", "of_note": False, "lon": -125.0, "lat": 54.0,
            "is_active": status != "Out"}


def test_default_selection_never_leaves_the_combination_empty(points):
    defaults = filters.default_selection(points)
    f = filters.FireFilters(centres=tuple(defaults["centres"]), statuses=tuple(defaults["statuses"]),
                            causes=tuple(defaults["causes"]), min_size_ha=float(defaults["min_size"]))
    assert not filters.apply_fire_filters(points, f).empty


def test_default_selection_narrows_status_then_centre_then_cause():
    frame = pd.DataFrame([
        _fire("Under Control", "5", "Lightning", 12.0),
        _fire("Under Control", "5", "Lightning", 40.0),
        _fire("Under Control", "5", "Person", 5.0),
        _fire("Under Control", "6", "Person", 5.0),
        _fire("Out of Control", "5", "Lightning", 900.0),
    ])
    defaults = filters.default_selection(frame)
    assert defaults == {"statuses": ["Under Control"], "centres": ["5"], "causes": ["Lightning"],
                        "min_size": "1"}


def test_default_selection_falls_back_to_any_size_when_the_pick_is_tiny():
    frame = pd.DataFrame([
        _fire("Under Control", "5", "Lightning", 0.2),
        _fire("Under Control", "5", "Lightning", 0.4),
    ])
    assert filters.default_selection(frame)["min_size"] == "0"


def test_default_selection_ignores_a_blank_centre_code():
    frame = pd.DataFrame([
        _fire("Under Control", "", "Lightning", 5.0),
        _fire("Under Control", "", "Lightning", 5.0),
        _fire("Under Control", "4", "Person", 5.0),
    ])
    assert filters.default_selection(frame)["centres"] == ["4"]


def test_default_selection_is_empty_with_no_under_control_fires():
    frame = pd.DataFrame([_fire("Out of Control", "5", "Lightning", 900.0)])
    assert filters.default_selection(frame) == {"statuses": [], "centres": [], "causes": [],
                                                 "min_size": "0"}


# ------------------------------------------------------------------ KPIs

def test_kpis_match_the_data(points, evac):
    by_key = {k.key: k for k in kpis.compute_kpis(points, evac, 25)}
    assert by_key["active"].value == f"{int(points['is_active'].sum()):,}"
    assert by_key["ooc"].value == str(int((points["status"] == "Out of Control").sum()))
    assert by_key["orders"].value == "2"                 # wildfire orders only
    assert by_key["orders"].sub == "About 165 homes told to leave"               # 120 + 45
    assert by_key["alerts"].value == "2"
    assert by_key["alerts"].sub == "About 320 homes told to be ready to leave"    # 300 + 20
    assert by_key["ooc"].sub == f"of {by_key['active'].value} active fires"
    assert not any("of note" in t.sub for t in by_key.values())
    assert by_key["hotspots"].value == "25"
    assert by_key["hectares"].value.endswith(" ha")


def test_kpis_with_no_data_say_so_instead_of_showing_zeros(points, evac):
    empty_points, empty_evac = points.iloc[0:0], evac.iloc[0:0]
    tiles = kpis.compute_kpis(empty_points, empty_evac, None)
    assert [t.value for t in tiles] == [kpis.DASH] * 6
    assert all(t.sub == "No data yet" for t in tiles)
    assert all(t.status is None for t in tiles)               # nothing to flag with no data


def test_kpis_flag_out_of_control_fires_and_evacuation_orders(points, evac):
    by_key = {k.key: k for k in kpis.compute_kpis(points, evac, 25)}
    # fixture data has at least one "Out of Control" fire and 2 wildfire orders (see above)
    assert by_key["ooc"].status == "critical"
    assert by_key["orders"].status == "critical"
    assert by_key["alerts"].status == "warning"
    # tiles with no inherent good/bad direction are never colour-flagged
    assert by_key["active"].status is None
    assert by_key["hectares"].status is None
    assert by_key["hotspots"].status is None


def test_kpis_show_good_when_nothing_is_out_of_control_or_under_order(points):
    calm = points[points["status"] != "Out of Control"].copy()
    no_orders = _evac(("Alert", "Town", 0))
    by_key = {k.key: k for k in kpis.compute_kpis(calm, no_orders, 25)}
    assert by_key["ooc"].status == "good"
    assert by_key["orders"].status == "good"
    assert by_key["orders"].value == "0" and by_key["orders"].sub == "None in effect"
    assert by_key["orders"].places == ()
    assert by_key["alerts"].sub == "Residents told to be ready to leave"   # no homes count given


def _evac(*rows):
    return pd.DataFrame([
        {"is_wildfire": True, "status": status, "agency": agency, "name": f"{agency} area",
         "homes": homes, "modified": pd.Timestamp(f"2026-08-{day:02d}", tz="UTC")}
        for day, (status, agency, homes) in enumerate(rows, start=1)])


def test_evacuation_tiles_say_where_most_affected_first(points):
    evac = _evac(("Order", "Small", 1), ("Order", "Big", 90), ("Order", "Medium", 20),
                 ("Order", "Big", 5), ("Order", "", None))
    orders = {k.key: k for k in kpis.compute_kpis(points, evac, 25)}["orders"]
    assert orders.value == "5"
    assert orders.places == ("Big", "Medium") and orders.more_places == 2   # each place once
    assert orders.updated == "Aug 5, 2026"                                  # the newest notice
    assert "Big, Medium + 2 more" in orders.summary()

    one = {k.key: k for k in kpis.compute_kpis(points, _evac(("Order", "Small", 1)), 25)}["orders"]
    assert one.sub == "About 1 home told to leave" and one.more_places == 0


def test_hotspot_tile_only_claims_the_last_24_hours_when_live(points, evac):
    def sub(as_of):
        return kpis.compute_kpis(points, evac, 103, as_of)[-1].sub
    assert sub(None) == "BC detections, last 24 hours"
    assert sub(pd.Timestamp("2026-12-08T02:58:11Z")) == "24 hours to Dec 8, 2026 (latest available)"


def test_number_formats():
    assert kpis.fmt_int(1234567) == "1,234,567" and kpis.fmt_int(None) == kpis.DASH
    assert kpis.fmt_hectares(2_840_545) == "2.84 M ha"
    assert kpis.fmt_hectares(886_300) == "886,300 ha"
    assert kpis.fmt_hectares(float("nan")) == kpis.DASH


def test_equity_tiles_come_from_the_curated_file():
    tiles = {t.key: t for t in kpis.equity_tiles(load_indicators())}
    assert tiles["isc_fn_evacuees_bc"].value == "11,848"
    assert tiles["statcan_indigenous_evac_share_2023"].value == "42%"
    assert tiles["firesmart_funding_dispersed"].value == "$71 M"
    assert "Indigenous Services Canada" in tiles["isc_fn_evacuees_bc"].sub


# ---------------------------------------------------------------- charts

def test_cause_bar_is_sorted_and_labelled(points):
    fig = charts.cause_bar(points, "light")
    bar = fig.data[0]
    assert list(bar.x) == sorted(bar.x, reverse=True)
    assert sum(bar.x) == len(points)
    assert bar.marker.color == LIGHT["ember"]           # one hue, magnitude; the fire accent
    assert bar.marker.cornerradius == 4
    assert fig.layout.showlegend is False and fig.layout.yaxis.autorange == "reversed"


def test_charts_show_a_message_when_there_is_nothing_to_draw(points):
    fig = charts.cause_bar(points.iloc[0:0], "light")
    assert len(fig.data) == 0 and "No fires match" in fig.layout.annotations[0].text
    assert charts.centre_bar(points.iloc[0:0], "dark", {}).layout.annotations


def test_centre_bar_uses_names_when_known(points):
    code = points["centre"].iloc[0]
    fig = charts.centre_bar(points, "light", {code: "Named Centre"})
    assert "Named Centre" in list(fig.data[0].y)


def test_trend_line_needs_two_days():
    import pandas as pd
    from pipeline.history import COLUMNS
    one = pd.DataFrame([{**{c: 1 for c in COLUMNS}, "date": pd.Timestamp("2026-09-01")}])
    fig = charts.trend_line(one, "fires_active", "light")
    assert len(fig.data) == 0 and "1 day of history" in fig.layout.annotations[0].text
    assert "first daily pipeline run" in charts.trend_line(one.iloc[0:0], "fires_active", "light").layout.annotations[0].text

    two = pd.concat([one, one.assign(date=pd.Timestamp("2026-09-02"), fires_active=5)], ignore_index=True)
    line = charts.trend_line(two, "fires_active", "light").data[0]
    assert line.line.width == 2 and line.marker.size >= 8 and list(line.y) == [1, 5]
    assert line.line.color == LIGHT["ember"]
    # A day where the source failed (NaN) is a gap, not a zero.
    gappy = two.assign(fires_active=[1.0, float("nan")])
    assert len(charts.trend_line(gappy, "fires_active", "light").data) == 0


def test_emphasis_bars_highlight_only_the_latest_year():
    fig = charts.emphasis_bars_by_year(load_indicators(), "cultural_fire_hectares", "light")
    bar = fig.data[0]
    assert list(bar.x) == ["2022", "2023", "2024", "2025"]
    assert list(bar.marker.color) == [LIGHT["context"]] * 3 + [LIGHT["accent"]]
    assert bar.marker.cornerradius == 4
    assert list(bar.y) == [1647, 2214.4, 3412.8, 6351]
    assert charts.emphasis_bars_by_year(load_indicators(), "no_such_id", "light").layout.annotations


def test_dark_charts_use_dark_tokens(points):
    fig = charts.cause_bar(points, "dark")
    assert fig.data[0].marker.color == DARK["ember"]
    assert fig.layout.font.color == DARK["text_2"]


# --------------------------------------------------------------- map

def layers_named(fmap, name):
    return [layer for layer in fmap.layers if getattr(layer, "name", "") == name]


FIRE_STATUS_LAYER_NAMES = [f"{s} fires" for s in ("Out of Control", "Being Held", "Under Control", "Out")]


def fire_marker_layers(fmap):
    return [layer for layer in fmap.layers if getattr(layer, "name", "") in FIRE_STATUS_LAYER_NAMES]


def build(points, mode="light", layers=None, **kw):
    return mapview.build_map(
        points=points, perimeters_fc=fc("bc_fire_perimeters"), evac_fc=fc("bc_evac_orders"),
        hotspots_fc=fc("cwfis_hotspots"),
        layers=set(layers if layers is not None else mapview.LAYER_CHOICES), mode=mode, **kw)


def test_map_has_the_requested_layers_only(points):
    shown = filters.apply_fire_filters(points, filters.FireFilters())
    full = build(shown)
    assert layers_named(full, "Fire perimeters") and layers_named(full, "Evacuation orders and alerts")
    assert layers_named(full, "Satellite hotspots (24 h)") and layers_named(full, "Out of Control fires")
    bare = build(shown, layers=[])
    assert len(bare.layers) == 1                                    # just the base map
    assert len(build(shown, layers=["hotspots"]).layers) == 2


def test_map_only_draws_wildfire_orders_in_effect(points):
    shown = mapview.wildfire_evac_features(fc("bc_evac_orders"))
    assert len(shown["features"]) == 4                              # no landslide, no All Clear


def test_evac_styles_differ_by_line_not_just_colour():
    order = mapview.evac_style({"properties": {"ORDER_ALERT_STATUS": "Order"}}, "light")
    alert = mapview.evac_style({"properties": {"ORDER_ALERT_STATUS": "Alert"}}, "light")
    assert order["color"] == LIGHT["critical"] and "dashArray" not in order
    assert alert["color"] == LIGHT["warning"] and alert["dashArray"]


def test_map_theme_follows_mode(points):
    assert "light_all" in build(points, "light").layers[0].url
    assert "dark_all" in build(points, "dark").layers[0].url


def test_fire_markers_report_clicks(points):
    shown = filters.apply_fire_filters(points, filters.FireFilters())
    clicked = []
    fmap = build(shown, layers=["fires"], on_select=clicked.append)
    marker_layers = fire_marker_layers(fmap)
    assert marker_layers
    feature = marker_layers[0].data["features"][0]
    marker_layers[0]._click_callbacks(feature=feature, event="click")
    assert clicked == [feature["properties"]["fire_number"]]
    marker_layers[0]._click_callbacks(feature=None)                 # a click with no feature is ignored
    assert len(clicked) == 1


def test_every_fire_is_drawn_exactly_once(points):
    shown = filters.apply_fire_filters(points, filters.FireFilters(include_out=True))
    fmap = build(shown, layers=["fires"])
    drawn = [f["properties"]["fire_number"] for layer in fmap.layers[1:] for f in layer.data["features"]]
    assert sorted(drawn) == sorted(shown["fire_number"])


def test_out_of_control_fires_are_drawn_last_in_the_accent_colour(points):
    shown = filters.apply_fire_filters(points, filters.FireFilters(include_out=True))
    fmap = build(shown, layers=["fires"])
    names = [layer.name for layer in fmap.layers[1:]]
    other_names = [n for n in names if n != "Out of Control fires"]
    assert names.index("Out of Control fires") > max(names.index(n) for n in other_names)
    ooc = layers_named(fmap, "Out of Control fires")[0]
    assert ooc.point_style["fillColor"] == LIGHT["orange"]


def test_being_held_and_under_control_fires_get_their_own_colours(points):
    shown = filters.apply_fire_filters(points, filters.FireFilters())
    fmap = build(shown, layers=["fires"])
    assert fire_marker_layers(fmap)  # sanity: the helper actually matches real layer names
    held_layer = layers_named(fmap, "Being Held fires")[0]
    under_layer = layers_named(fmap, "Under Control fires")[0]
    assert held_layer.point_style["fillColor"] == LIGHT["warning"]
    assert under_layer.point_style["fillColor"] == LIGHT["good"]


def test_perimeters_follow_the_filtered_fires(points):
    all_perims = fc("bc_fire_perimeters")
    number = all_perims["features"][0]["properties"]["FIRE_NUMBER"]
    kept = mapview.filter_perimeters(all_perims, {number})
    assert [f["properties"]["FIRE_NUMBER"] for f in kept["features"]] == [number]
    assert mapview.filter_perimeters(all_perims, set())["features"] == []


def test_update_layers_reuses_the_same_map_and_base_tile(points):
    # This is the map-toggle bug fix: `update_layers` must mutate the same `Map` object
    # in place (never construct a new one), including keeping the same base tile layer
    # when the mode hasn't changed, or the browser can be left with a leaked, stuck map.
    shown = filters.apply_fire_filters(points, filters.FireFilters())
    fmap = mapview.new_map("light")
    base_tile = fmap.layers[0]
    mapview.update_layers(fmap, points=shown, perimeters_fc=fc("bc_fire_perimeters"),
                          evac_fc=fc("bc_evac_orders"), hotspots_fc=fc("cwfis_hotspots"),
                          layers=set(mapview.LAYER_CHOICES), mode="light")
    assert fmap.layers[0] is base_tile                               # base tile untouched
    assert layers_named(fmap, "Fire perimeters")

    # Toggling a layer off then back on (the reported bug) must not blank the map: the
    # fire markers must come back exactly as before.
    mapview.update_layers(fmap, points=shown, perimeters_fc=fc("bc_fire_perimeters"),
                          evac_fc=fc("bc_evac_orders"), hotspots_fc=fc("cwfis_hotspots"),
                          layers=set(mapview.LAYER_CHOICES) - {"evacuations"}, mode="light")
    assert not layers_named(fmap, "Evacuation orders and alerts")
    mapview.update_layers(fmap, points=shown, perimeters_fc=fc("bc_fire_perimeters"),
                          evac_fc=fc("bc_evac_orders"), hotspots_fc=fc("cwfis_hotspots"),
                          layers=set(mapview.LAYER_CHOICES), mode="light")
    assert fmap.layers[0] is base_tile
    assert layers_named(fmap, "Evacuation orders and alerts")
    assert fire_marker_layers(fmap)


def test_update_layers_swaps_the_base_tile_when_mode_changes(points):
    fmap = mapview.new_map("light")
    assert "light_all" in fmap.layers[0].url
    mapview.update_layers(fmap, points=points, perimeters_fc=fc("bc_fire_perimeters"),
                          evac_fc=fc("bc_evac_orders"), hotspots_fc=fc("cwfis_hotspots"),
                          layers=set(), mode="dark")
    assert "dark_all" in fmap.layers[0].url
    assert len(fmap.layers) == 1


def _pins(fmap):
    return [layer for layer in fmap.layers if (layer.name or "").endswith(" pin")]


def test_see_on_map_pins_only_the_chosen_notices(points):
    args = dict(points=points, perimeters_fc=fc("bc_fire_perimeters"), evac_fc=fc("bc_evac_orders"),
                hotspots_fc=fc("cwfis_hotspots"), layers=set(mapview.DEFAULT_LAYERS), mode="light")
    fmap = mapview.new_map("light")
    mapview.update_layers(fmap, **args)
    assert _pins(fmap) == []
    mapview.update_layers(fmap, **args, focus="Order")
    # one agency issued both, so the area names tell them apart; the landslide order is left out
    assert [p.title for p in _pins(fmap)] == ["Synthetic Area A", "Synthetic Area B"]
    mapview.update_layers(fmap, **args)
    assert _pins(fmap) == []


def test_see_on_map_names_fires_only_while_there_are_few(points):
    ooc = points[points["status"] == "Out of Control"]
    assert len(mapview.fire_places(points, "ooc")) == len(ooc)
    assert len(mapview.fire_places(points, "active")) == int(points["is_active"].sum())

    def pins(shown, focus):
        fmap = mapview.build_map(points=shown, perimeters_fc=fc("bc_fire_perimeters"), focus=focus,
                                 evac_fc=fc("bc_evac_orders"), hotspots_fc=fc("cwfis_hotspots"),
                                 layers=set(mapview.DEFAULT_LAYERS), mode="light")
        return [p.title for p in _pins(fmap)]
    few = ooc.head(3).copy()
    few.iloc[0, few.columns.get_loc("name")] = few.iloc[0]["fire_number"]     # an unnamed fire
    assert pins(few, "ooc") == [f"Fire {few.iloc[0]['fire_number']}", *few["name"].iloc[1:]]
    assert len(points) > mapview.MAX_LABELLED_PINS and pins(points, "active") == []


def test_close_neighbours_get_their_labels_on_opposite_sides():
    def at(lat, lon):
        return {"lat": lat, "lon": lon}
    assert mapview.crowded([at(58.0, -122.0), at(58.1, -121.9), at(51.0, -121.0)], 5) == [False, True, False]
    assert mapview.crowded([at(58.0, -122.0), at(58.1, -121.9)], 11) == [False, False]   # zoomed in: room for both


def test_view_for_fits_the_places():
    places = mapview.evac_places(fc("bc_evac_orders"), "Order")
    (lat, lon), zoom = mapview.view_for(places)
    assert 50.0 < lat < 51.25 and -122.0 < lon < -120.25
    assert mapview.BC_ZOOM < zoom < mapview.FOCUS_MAX_ZOOM
    assert mapview.view_for(places[:1])[1] > zoom                # one place: closer in
    assert mapview.view_for([]) == (mapview.BC_CENTER, mapview.BC_ZOOM)


def test_place_names_from_the_feed_are_escaped():
    pin = mapview._place_pin({"label": "<script>x</script>", "lat": 50, "lon": -120}, "order", "Evacuation order")
    assert "<script>" not in pin.icon.html and "&lt;script&gt;" in pin.icon.html


def test_marker_radius_grows_with_size():
    r = mapview.radius_for
    assert r(0.01) == 3 and r(5) == 5 and r(500) == 8 and r(5000) == 11 and r(50000) == 14
    assert r(None) == 3 and r(float("nan")) == 3


def test_only_https_links_are_used():
    assert mapview.safe_https_url("https://x.example/a") == "https://x.example/a"
    assert mapview.safe_https_url("javascript:alert(1)") is None
    assert mapview.safe_https_url("http://insecure") is None
    assert mapview.safe_https_url("") is None


def test_fire_detail_items_handle_unknowns(points):
    row = points.iloc[0].copy()
    row["size_ha"] = float("nan")
    row["ignition_date"] = pd.NaT
    items = dict(mapview.fire_detail_items(row))
    assert items["Size"] == "unknown" and items["Ignited"] == "unknown"


def test_evac_table_lists_only_wildfire_orders_and_alerts(evac):
    table = mapview.evac_summary(fc("bc_evac_orders"))
    assert len(table) == 4 and set(table["status"]) == {"Order", "Alert"}


# ----------------------------------------------------------------- theme

@pytest.mark.parametrize("mode", ["light", "dark"])
def test_text_colours_are_readable(mode):
    t = tokens(mode)
    for name in ("text", "text_2", "muted"):
        for background in ("surface", "page"):
            assert contrast_ratio(t[name], t[background]) >= 4.5, f"{mode}: {name} on {background}"
    for background in ("chip", "table_head"):
        assert contrast_ratio(t["text"], t[background]) >= 4.5
    assert contrast_ratio(t["control"], t["surface"]) >= 3.0
    for name in ("accent", "orange", "violet", "ember"):
        assert contrast_ratio(t[name], t["surface"]) >= 3.0, f"{mode}: mark colour {name}"


def test_css_defines_every_token_for_both_modes():
    text = css()
    for key in LIGHT:
        assert f"--wd-{key.replace('_', '-')}:" in text
    assert LIGHT.keys() == DARK.keys()
    assert '[data-bs-theme="dark"]' in text and "prefers-color-scheme: dark" in text


def test_contrast_ratio_reference_values():
    assert contrast_ratio("#000000", "#ffffff") == pytest.approx(21.0)
    assert contrast_ratio("#777777", "#777777") == pytest.approx(1.0)

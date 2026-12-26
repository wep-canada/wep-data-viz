"""Shiny UI and server for the wildfire dashboard (a module, so more dashboards can sit beside it)."""

from __future__ import annotations

from typing import Callable

import pandas as pd
from shiny import module, reactive, render, ui
from shinywidgets import output_widget, render_widget

from core import config
from core.freshness import STATE_ICON, STATE_LABEL
from . import charts, data, filters, mapview
from . import kpis as kpi_calc

NOTICE = (
    "For awareness and analysis only, not an emergency alert service. For evacuation orders and "
    "safety information, use EmergencyInfoBC, the BC Wildfire Service and your local authority."
)


# What each headline tile's "See on map" link shows: the map focus (see ``mapview``), the
# link's input id, and what it is called for a screen reader.
MAP_LINKS = {
    "active": ("active", "see_active", "active fires"),
    "ooc": ("ooc", "see_ooc", "out of control fires"),
    "orders": ("Order", "see_orders", "evacuation orders"),
    "alerts": ("Alert", "see_alerts", "evacuation alerts"),
}


def see_on_map(kpi: kpi_calc.Kpi) -> list:
    """The tile's "See on map" link, or nothing if it has no places to show."""
    if kpi.key not in MAP_LINKS or kpi.value in ("0", kpi_calc.DASH):
        return []
    _, link_id, what = MAP_LINKS[kpi.key]
    map_card = module.resolve_id("fire_map_card")
    return [ui.input_action_link(link_id, "See on map",
                                 onclick=f"document.getElementById('{map_card}').scrollIntoView()",
                                 aria_label=f"See {what} on the map")]


def kpi_details(kpi: kpi_calc.Kpi) -> list:
    """The lines under a tile's number: what it means, where, how recent, and the map link."""
    link = see_on_map(kpi)
    if not kpi.places:
        return [ui.div(kpi.sub, *([" · ", *link] if link else []), class_="kpi-sub")]
    where = [" · ".join(kpi.places)]
    if kpi.more_places:
        where += [" ", ui.a(f"+ {kpi.more_places} more", href=f"#{module.resolve_id('evac_table_card')}")]
    updated = [f"Last updated {kpi.updated} · "] if kpi.updated else []
    return [ui.div(kpi.sub, class_="kpi-sub"), ui.div(*where, class_="kpi-places"),
            ui.div(*updated, *link, class_="kpi-sub")]


def kpi_tile(kpi: kpi_calc.Kpi):
    # Colour is reserved for the tiles with a real good/bad direction (is anything out of
    # control, is anyone under an evacuation order or alert) and never carried by the
    # number itself - the icon badge carries it, same pattern as the freshness pills,
    # so the plain count stays in the ordinary text colour either way.
    if kpi.status:
        value = ui.div(
            ui.span(kpi_calc.KPI_STATUS_ICON[kpi.status], {"aria-hidden": "true"},
                     class_=f"pill-icon st-{kpi.status}"),
            ui.span(kpi.value),
            class_="kpi-value kpi-value-flagged",
        )
    else:
        value = ui.div(kpi.value, class_="kpi-value")
    return ui.div(
        ui.div(kpi.label, class_="kpi-label"),
        value,
        *kpi_details(kpi),
        class_="kpi",
    )


def freshness_pill(status: dict):
    state = status["state"]
    return ui.span(
        ui.span(STATE_ICON[state], {"aria-hidden": "true"}, class_=f"pill-icon st-{state}"),
        f"{status['label']}: ",
        ui.strong(STATE_LABEL[state]),
        f" · {status['text']}",
        class_="pill",
    )


def link_cell(url, label: str):
    """A clickable link for a data-grid cell, or "" if there's no safe URL to link to.

    Shiny's DataGrid renders htmltools tags in a cell as real HTML rather than escaping
    them to text, so this is what makes the fire list's and indicator table's "Link"
    columns actually clickable instead of showing a bare URL string.
    """
    safe = mapview.safe_https_url(url)
    return ui.a(label, href=safe, target="_blank", rel="noopener") if safe else ""


def legend():
    return ui.div(
        ui.span(ui.span(class_="lg lg-dot lg-ooc"), "Out of control", class_="lg-item"),
        ui.span(ui.span(class_="lg lg-dot lg-held"), "Being held", class_="lg-item"),
        ui.span(ui.span(class_="lg lg-dot lg-under"), "Under control", class_="lg-item"),
        ui.span(ui.span(class_="lg lg-box lg-order"), "Evacuation order (solid)", class_="lg-item"),
        ui.span(ui.span(class_="lg lg-box lg-alert"), "Evacuation alert (dashed)", class_="lg-item"),
        ui.span(ui.span(class_="lg lg-dot lg-hot"), "Satellite hotspot", class_="lg-item"),
        ui.span("Marker size grows with hectares burned. Fires declared out (if shown) are grey.",
               class_="lg-note"),
        class_="legend",
    )


def _overview_panel():
    sidebar = ui.sidebar(
        ui.h5("Filters"),
        ui.p("Filters apply to the map, charts and fire list. The headline numbers are province-wide. "
             "They start narrowed to a representative slice, not everything at once. "
             "Pick as many centres, statuses and causes as you like.",
             class_="side-note"),
        ui.input_action_link("reset_filters", "Show all fires", class_="reset-filters-link"),
        ui.input_selectize("centres", "Fire centre", choices={filters.ALL: "All centres"},
                           selected=filters.ALL, multiple=True),
        ui.input_selectize("statuses", "Fire status", choices=filters.status_choices(),
                           selected=filters.ALL, multiple=True),
        ui.input_selectize("causes", "Cause", choices=filters.cause_choices(),
                           selected=filters.ALL, multiple=True),
        ui.input_select("min_size", "Minimum size", filters.MIN_SIZE_CHOICES, selected="0"),
        ui.input_switch("include_out", "Include fires declared out", value=False),
        ui.hr(),
        ui.input_checkbox_group("layers", "Map layers", mapview.LAYER_CHOICES,
                                selected=mapview.DEFAULT_LAYERS),
        width=300,
    )
    return ui.layout_sidebar(
        sidebar,
        ui.div(NOTICE, class_="notice"),
        ui.output_ui("freshness"),
        ui.output_ui("kpis"),
        ui.card(
            ui.card_header("Fires, evacuations and satellite detections"),
            output_widget("fire_map"),
            ui.input_action_link(
                "reset_map", "Reset map view",
                icon=ui.span("↺", {"aria-hidden": "true"}),
                class_="btn-outline-reset",
            ),
            ui.output_ui("map_note"),
            ui.output_ui("fire_detail"),
            legend(),
            full_screen=True,
            id="fire_map_card",
        ),
        ui.layout_columns(
            ui.card(ui.card_header("Fires by cause"), output_widget("cause_chart")),
            ui.card(ui.card_header("Fires by fire centre"), output_widget("centre_chart")),
            col_widths=[6, 6],
        ),
        ui.card(
            ui.card_header("Trend, one point per day since the pipeline started"),
            ui.input_select("trend_metric", None, charts.TREND_METRICS, width="280px"),
            output_widget("trend_chart"),
        ),
        ui.card(ui.card_header("Fire list (table view)"), ui.output_data_frame("fire_table"),
                full_screen=True),
        ui.card(ui.card_header("Wildfire evacuation orders and alerts in effect (table view)"),
                ui.output_data_frame("evac_table"), full_screen=True, id="evac_table_card"),
    )


def _equity_panel():
    return ui.div(
        ui.div(
            "These figures are maintained by hand in data/curated/indicators.csv, each with its source "
            "link and whether it was re-checked against the source page. They change once or twice a "
            "year. Definitions differ between years for some measures, so compare with care.",
            class_="notice",
        ),
        ui.output_ui("equity_tiles"),
        ui.layout_columns(
            ui.card(ui.card_header("Cultural and prescribed fire: hectares treated"),
                    output_widget("cultural_ha_chart")),
            ui.card(ui.card_header("Cultural and prescribed fire: projects"),
                    output_widget("cultural_projects_chart")),
            col_widths=[6, 6],
        ),
        ui.card(ui.card_header("All curated indicators"), ui.output_data_frame("indicator_table"),
                full_screen=True),
    )


def _gaps_panel():
    gaps = data.load_data_gaps()
    panels = []
    for row in gaps.itertuples():
        panels.append(ui.accordion_panel(
            row.question,
            ui.p(ui.strong("Why it matters. "), row.why_it_matters),
            ui.p(ui.strong("What exists. "), row.what_exists),
            ui.p(ui.strong("What is missing. "), row.what_is_missing),
            ui.p(ui.strong("A possible path. "), row.possible_path),
            value=row.gap_id,
        ))
    return ui.div(
        ui.div("Where data are not available the dashboard shows the gap rather than inventing a proxy. "
               "The gaps are themselves a finding: they show what governments cannot currently measure.",
               class_="notice"),
        ui.accordion(*panels, open=False, id="gaps") if panels else ui.p("No data gaps recorded."),
    )


@module.ui
def wildfire_ui():
    return ui.navset_pill(
        ui.nav_panel("Overview", _overview_panel()),
        ui.nav_panel("Equity and governance", _equity_panel()),
        ui.nav_panel("Data gaps", _gaps_panel()),
        id="section",
    )


@module.server
def wildfire_server(input, output, session, mode: Callable[[], str]):
    centre_names = data.load_centre_names()
    indicators = data.load_indicators()

    @reactive.calc
    def live():
        reactive.invalidate_later(config.LIVE_TTL_SECONDS)
        return data.load_all()

    selected_fire = reactive.Value(None)   # fire number of the fire clicked on the map
    map_focus = reactive.Value(None)       # set by a tile's "See on map" (see MAP_LINKS), else None
    defaults_applied = reactive.Value(False)   # the one-time starting filter, not re-applied later

    @reactive.calc
    def history():
        reactive.invalidate_later(3600)
        return data.load_history()

    @reactive.effect
    def _centre_choices():
        points = live().points
        choices = filters.centre_choices(points, centre_names)
        with reactive.isolate():
            apply_defaults = not defaults_applied()
        if apply_defaults:
            # Runs once, the first time real data is in hand - a narrowed starting view
            # (see `filters.default_selection`) instead of every fire in the province at
            # once. Later `live()` refreshes (every 15 min) must never re-run this, or a
            # visitor's own filter choices would keep getting overwritten from under them.
            defaults = filters.default_selection(points)
            defaults_applied.set(True)
            ui.update_selectize("centres", choices=choices, selected=defaults["centres"] or [filters.ALL])
            ui.update_selectize("statuses", selected=defaults["statuses"] or [filters.ALL])
            ui.update_selectize("causes", selected=defaults["causes"] or [filters.ALL])
            ui.update_select("min_size", selected=defaults["min_size"])
        else:
            with reactive.isolate():
                selected = [c for c in (input.centres() or ()) if c in choices]
            ui.update_selectize("centres", choices=choices, selected=selected or [filters.ALL])

    def _keep_all_exclusive(input_id: str):
        @reactive.effect
        @reactive.event(input[input_id], ignore_init=True)
        def _():
            picked = tuple(input[input_id]() or ())
            wanted = filters.resolve_all(picked)
            if wanted != picked:
                ui.update_selectize(input_id, selected=list(wanted))

    for _input_id in ("centres", "statuses", "causes"):
        _keep_all_exclusive(_input_id)

    def _show_all_fires(status: str = filters.ALL):
        # The starting default narrows the view (see `default_selection` above), but "all
        # fires, no restriction" stays one click away rather than requiring each of the four
        # filters to be cleared by hand.
        ui.update_selectize("centres", selected=[filters.ALL])
        ui.update_selectize("statuses", selected=[status])
        ui.update_selectize("causes", selected=[filters.ALL])
        ui.update_select("min_size", selected="0")

    @reactive.effect
    @reactive.event(input.reset_filters)            # the link in the sidebar
    def _reset_filters():
        _show_all_fires()

    @reactive.effect
    @reactive.event(input.show_all)                 # the same link, in the line under the map
    def _reset_filters_from_map():
        _show_all_fires()

    @reactive.calc
    def current_filters() -> filters.FireFilters:
        return filters.FireFilters(
            centres=filters.restriction(input.centres()),
            statuses=filters.restriction(input.statuses()),
            causes=filters.restriction(input.causes()),
            min_size_ha=float(input.min_size() or 0),
            include_out=bool(input.include_out()),
        )

    @reactive.calc
    def filtered() -> pd.DataFrame:
        return filters.apply_fire_filters(live().points, current_filters())

    # ------------------------------------------------------------- overview
    @render.ui
    def freshness():
        return ui.div(*[freshness_pill(s) for s in data.layer_statuses(live())], class_="pills")

    @render.ui
    def kpis():
        d = live()
        tiles = kpi_calc.compute_kpis(d.points, d.evac, d.hotspot_count, d.hotspots_as_of)
        return ui.div(ui.div(*[kpi_tile(k) for k in tiles], class_="kpi-row kpi-row-headline"),
                      class_="kpi-wrap")

    @render.ui
    def map_note():
        shown = len(filtered())
        include_out = bool(input.include_out())
        total = len(filters.apply_fire_filters(live().points, filters.FireFilters(include_out=include_out)))
        parts = [filters.showing_text(shown, total, include_out)]
        if shown < total:
            parts += [" ", ui.input_action_link("show_all", "Show all fires")]
        if shown:
            parts.append(" · Click a fire for details." if shown < total else " Click a fire for details.")
        return ui.p(*parts, class_="map-note")

    @render.ui
    def fire_detail():
        number = selected_fire()
        points = live().points
        match = points[points["fire_number"] == number] if number else points.iloc[0:0]
        if match.empty:
            return ui.div()
        row = match.iloc[0]
        url = mapview.safe_https_url(row["url"])
        return ui.div(
            ui.div(ui.strong(row["name"]), f" ({row['fire_number']})", class_="fd-title"),
            ui.tags.dl(*[part for label, value in mapview.fire_detail_items(row)
                         for part in (ui.tags.dt(label), ui.tags.dd(value))], class_="fd-list"),
            ui.a("BC Wildfire Service page", href=url, target="_blank", rel="noopener") if url else ui.span(),
            class_="fire-detail",
        )

    @reactive.calc
    def map_widget():
        # Built once per session (rebuilt only if the light/dark mode changes - a full
        # theme swap). Every other change (a filter, a "Map layers" checkbox) updates this
        # same widget's layers in place via `_update_map_layers` below, rather than handing
        # `render_widget` a brand-new `Map` each time - see the `mapview` module docstring
        # for why rebuilding on every change could leave the map blank after a toggle.
        return mapview.new_map(mode())

    @render_widget
    def fire_map():
        return map_widget()

    @reactive.effect
    @reactive.event(input.reset_map)
    def _reset_map_view():
        # Clicking a fire sets selected_fire and nothing ever clears it or moves the map
        # back - a visitor who's clicked around and zoomed in had no way back to the
        # starting BC-wide view short of reloading the page. This clears the fire-detail
        # panel and flies the same Map widget back to its starting centre/zoom (no rebuild,
        # same reasoning as `_update_map_layers` below: mutate the existing widget in place).
        selected_fire.set(None)
        map_focus.set(None)
        fmap = map_widget()
        fmap.center = mapview.BC_CENTER
        fmap.zoom = mapview.BC_ZOOM

    def _see_on_map(key: str):
        focus, link_id, _ = MAP_LINKS[key]
        is_fires = focus in mapview.FIRE_FOCUS

        @reactive.effect
        @reactive.event(input[link_id])
        def _():
            map_focus.set(focus)
            layer = "fires" if is_fires else "evacuations"
            layers = list(input.layers() or ())
            if layer not in layers:               # the visitor asked to see them, so show them
                ui.update_checkbox_group("layers", selected=[*layers, layer])
            if is_fires:
                # The tile counts the whole province, so the filters have to match it or the
                # map would show fewer fires than the number that was just clicked.
                _show_all_fires("Out of Control" if focus == "ooc" else filters.ALL)
                ui.update_switch("include_out", value=False)
                view = mapview.view_for(mapview.fire_places(live().points, focus), mapview.FIRE_MAX_ZOOM)
            else:
                view = mapview.view_for(mapview.evac_places(live().fc("bc_evac_orders"), focus))
            fmap = map_widget()
            fmap.center, fmap.zoom = view

    for _key in MAP_LINKS:
        _see_on_map(_key)

    @reactive.effect
    def _update_map_layers():
        d = live()
        mapview.update_layers(
            map_widget(),
            points=filtered(),
            perimeters_fc=d.fc("bc_fire_perimeters"),
            evac_fc=d.fc("bc_evac_orders"),
            hotspots_fc=d.fc("cwfis_hotspots"),
            layers=set(input.layers() or ()),
            mode=mode(),
            on_select=selected_fire.set,
            focus=map_focus(),
        )

    @render_widget
    def cause_chart():
        return charts.cause_bar(filtered(), mode())

    @render_widget
    def centre_chart():
        return charts.centre_bar(filtered(), mode(), centre_names)

    @render_widget
    def trend_chart():
        return charts.trend_line(history(), input.trend_metric(), mode())

    @render.data_frame
    def fire_table():
        frame = filtered().sort_values("size_ha", ascending=False, na_position="last")
        view = pd.DataFrame({
            "Fire": frame["name"],
            "Number": frame["fire_number"],
            "Status": frame["status"],
            "Cause": frame["cause"],
            "Size (ha)": frame["size_ha"].round(1),
            "Ignited": frame["ignition_date"].dt.strftime("%Y-%m-%d").fillna("—"),
            "Fire centre": frame["centre"].map(lambda c: filters.centre_label(c, centre_names)),
            "Near": frame["description"],
            "Link": frame["url"].map(lambda u: link_cell(u, "Details")),
        })
        return render.DataGrid(view, width="100%", height="420px")

    @render.data_frame
    def evac_table():
        view = mapview.evac_summary(live().fc("bc_evac_orders")).rename(columns={
            "name": "Area", "status": "Status", "agency": "Issued by", "homes": "Homes",
            "population": "People", "start_date": "Event start"})
        view["Event start"] = view["Event start"].dt.strftime("%Y-%m-%d").fillna("—")
        return render.DataGrid(view, width="100%", height="300px")

    # ------------------------------------------------------ equity and governance
    @render.ui
    def equity_tiles():
        return ui.div(*[kpi_tile(k) for k in kpi_calc.equity_tiles(indicators)], class_="kpi-row")

    @render_widget
    def cultural_ha_chart():
        return charts.emphasis_bars_by_year(indicators, "cultural_fire_hectares", mode())

    @render_widget
    def cultural_projects_chart():
        return charts.emphasis_bars_by_year(indicators, "cultural_fire_projects", mode())

    @render.data_frame
    def indicator_table():
        view = indicators[["label", "period", "value", "unit", "definition", "source_name",
                           "origin", "notes"]].rename(columns={
            "label": "Indicator", "period": "Period", "value": "Value", "unit": "Unit",
            "definition": "Definition", "source_name": "Source", "origin": "Checked",
            "notes": "Notes"})
        view["Link"] = indicators["source_url"].map(lambda u: link_cell(u, "Open"))
        return render.DataGrid(view, width="100%", height="420px")


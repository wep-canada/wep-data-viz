"""The "Data and sources" page: where every number comes from, its licence and how fresh it is.

Shared by every dashboard. It reads the source registry and the freshness manifest the
pipeline writes, so it never needs editing when a source is added.
"""

from __future__ import annotations

from datetime import datetime

from shiny import module, reactive, render, ui

from core import config, freshness
from core.freshness import STATE_ICON, STATE_LABEL
from pipeline.sources import SOURCES
from pipeline.watch import PAGES


def status_text(entry: dict | None, status: dict, provider: str) -> str:
    """When this source was last saved and, if it can't be refreshed, whose feed is down.

    The raw error is deliberately not shown: it means nothing to a visitor. Whoever runs
    the pipeline gets it in the failure email and in ``data/freshness.json``.
    """
    last_success = freshness.parse_iso((entry or {}).get("last_success"))
    if last_success is None:
        return ""
    if status["state"] == "fresh":
        return f"Saved {freshness.humanize_age(status['age'])}"
    text = f"Last saved {freshness.format_date(last_success)}."
    if (entry or {}).get("last_error"):
        text += (f" {provider}'s feed has been unavailable since then. "
                 "We check it every day and will update this once it's back.")
    return text


def source_rows(manifest: dict, now: datetime | None = None) -> list[dict]:
    rows = []
    for key, spec in SOURCES.items():
        entry = manifest.get("sources", {}).get(key)
        status = freshness.status_for(entry, now)
        rows.append({
            "label": spec.label,
            "landing_page": spec.landing_page,
            "licence": spec.licence,
            "licence_url": spec.licence_url,
            "state": status["state"],
            "text": status_text(entry, status, spec.provider),
            "rows": (entry or {}).get("rows"),
        })
    return rows


def _row_ui(row: dict):
    return ui.tags.tr(
        ui.tags.td(ui.a(row["label"], href=row["landing_page"], target="_blank", rel="noopener")),
        ui.tags.td(
            ui.span(STATE_ICON[row["state"]], {"aria-hidden": "true"}, class_=f"pill-icon st-{row['state']}"),
            ui.strong(STATE_LABEL[row["state"]]),
            f" · {row['text']}" if row["text"] else "",
        ),
        ui.tags.td("" if row["rows"] is None else f"{row['rows']:,}"),
        ui.tags.td(ui.a(row["licence"], href=row["licence_url"], target="_blank", rel="noopener")),
    )


@module.ui
def sources_ui():
    return ui.div(
        ui.h3("Data and sources"),
        ui.p("The map, headline numbers and charts read open government data. The live feeds are fetched "
             "when you open the dashboard (and cached for 15 minutes); a copy is saved every day so "
             "the dashboard still works if a feed is down. Each panel shows how old its data is."),
        ui.output_ui("snapshot_table"),
        ui.h4("Pages watched for changes"),
        ui.p("These sources publish numbers as text and have no data feed. A weekly check flags when a "
             "page changes, and the figures in the curated indicators file are then updated by hand."),
        ui.tags.ul(*[ui.tags.li(ui.a(p.label, href=p.url, target="_blank", rel="noopener")) for p in PAGES]),
        ui.h4("Attribution"),
        ui.p("Contains information licensed under the Open Government Licence – British Columbia and "
             "the Open Government Licence – Canada. Base map © OpenStreetMap contributors "
             "© CARTO. This is an independent analysis and is not endorsed by the data providers."),
        class_="sources-page",
    )


@module.server
def sources_server(input, output, session):
    @reactive.calc
    def manifest():
        reactive.invalidate_later(300)
        return freshness.load_manifest(config.FRESHNESS_PATH)

    @render.ui
    def snapshot_table():
        m = manifest()
        generated = freshness.parse_iso(m.get("generated_at"))
        note = (f"Last daily check: {freshness.humanize_age(freshness.utcnow() - generated)}."
                if generated else "The first daily check has not run yet.")
        return ui.div(
            ui.p(note, class_="side-note"),
            ui.div(ui.tags.table(
                ui.tags.thead(ui.tags.tr(*[ui.tags.th(h) for h in
                                           ("Source", "Status", "Records", "Licence")])),
                ui.tags.tbody(*[_row_ui(r) for r in source_rows(m)]),
                class_="table sources-table",
            ), class_="table-responsive"),
        )

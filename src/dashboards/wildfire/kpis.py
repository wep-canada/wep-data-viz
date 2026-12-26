"""Headline numbers. Province-wide, deliberately not affected by the sidebar filters."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

import pandas as pd

from core.freshness import format_date

DASH = "—"

# Reserved status colours (core/theme.py), never used as plain decoration: a tile only
# gets one of these when its count has a real good/bad direction for a visitor to react
# to (are there fires out of control right now, is anyone under an evacuation order).
# Always paired with the icon below *and* the tile's own label/value text, never colour
# alone - a screen reader gets the same answer from "Out of control: 0" as a sighted
# visitor gets from the green check. "warning" is for evacuation alerts only, matching
# the amber they already have on the map (orders are "critical" in both places).
KPI_STATUS_ICON = {"good": "✓", "warning": "!", "critical": "!"}

PLACES_SHOWN = 2   # how many communities an evacuation tile names before "+ N more"


@dataclass(frozen=True)
class Kpi:
    key: str
    label: str
    value: str
    sub: str
    status: str | None = None  # "good" / "warning" / "critical", or None for a plain magnitude
    places: tuple[str, ...] = ()   # evacuation tiles only: who issued the notices
    more_places: int = 0           # communities beyond the ones named in ``places``
    updated: str = ""              # evacuation tiles only: date of the newest notice

    def summary(self) -> str:
        """The whole tile as one line of text (used by the AI assistant's context)."""
        parts = [self.sub]
        if self.places:
            where = ", ".join(self.places)
            parts.append(f"{where} + {self.more_places} more" if self.more_places else where)
        if self.updated:
            parts.append(f"last updated {self.updated}")
        return f"{self.label}: {self.value} ({'; '.join(parts)})"


def fmt_int(value) -> str:
    if value is None or pd.isna(value):
        return DASH
    return f"{int(round(float(value))):,}"


def fmt_hectares(value) -> str:
    if value is None or pd.isna(value):
        return DASH
    value = float(value)
    if value >= 1_000_000:
        return f"{value / 1_000_000:.2f} M ha"
    return f"{value:,.0f} ha"


def _evac_kpi(key: str, label: str, rows: pd.DataFrame, status_if_any: str, action: str) -> Kpi:
    """One evacuation tile: how many notices, what people were told, where, and how old."""
    if rows.empty:
        return Kpi(key, label, "0", "None in effect", status="good")
    homes = float(rows["homes"].fillna(0).sum())
    who = f"About {fmt_int(homes)} {'home' if round(homes) == 1 else 'homes'}" if homes >= 1 else "Residents"
    # Most homes first, so the communities most affected are the ones named on the tile.
    by_place = (rows.assign(place=rows["agency"].where(rows["agency"].fillna("") != "", rows["name"]),
                            homes=rows["homes"].fillna(0))
                .groupby("place", sort=False)["homes"].sum()
                .sort_values(ascending=False, kind="stable"))
    places = [p for p in by_place.index if p]
    newest = rows["modified"].max()
    return Kpi(key, label, fmt_int(len(rows)), f"{who} {action}", status=status_if_any,
               places=tuple(places[:PLACES_SHOWN]), more_places=max(len(places) - PLACES_SHOWN, 0),
               updated="" if pd.isna(newest) else format_date(newest))


def compute_kpis(points: pd.DataFrame, evac: pd.DataFrame, hotspot_count: int | None,
                 hotspots_as_of: datetime | None = None) -> list[Kpi]:
    """``hotspots_as_of``: when the hotspot data was saved, if it is a snapshot rather than
    live. Without it the tile would claim "last 24 hours" for data that can be weeks old."""
    have_points = len(points) > 0
    active = int(points["is_active"].sum()) if have_points else None
    ooc = int((points["status"] == "Out of Control").sum()) if have_points else None
    hectares = float(points["size_ha"].fillna(0).sum()) if have_points else None

    # No data yet -> no status (there is nothing to flag good or bad about a dash).
    ooc_status = None if ooc is None else ("critical" if ooc > 0 else "good")

    orders_label, alerts_label = "Evacuation orders (wildfire)", "Evacuation alerts (wildfire)"
    if len(evac):
        wild = evac[evac["is_wildfire"]]
        # "Told to leave", never "leave now": the feed keeps notices listed for months, some
        # after their fire is declared out, so the tile gives the date instead of urgency.
        orders = _evac_kpi("orders", orders_label, wild[wild["status"] == "Order"],
                           "critical", "told to leave")
        alerts = _evac_kpi("alerts", alerts_label, wild[wild["status"] == "Alert"],
                           "warning", "told to be ready to leave")
    else:
        orders = Kpi("orders", orders_label, DASH, "No data yet")
        alerts = Kpi("alerts", alerts_label, DASH, "No data yet")

    if hotspot_count is None:
        hotspots_sub = "No data yet"
    elif hotspots_as_of is not None:
        hotspots_sub = f"24 hours to {format_date(hotspots_as_of)} (latest available)"
    else:
        hotspots_sub = "BC detections, last 24 hours"

    return [
        Kpi("active", "Active fires", fmt_int(active),
            f"of {len(points):,} this season" if have_points else "No data yet"),
        Kpi("ooc", "Out of control", fmt_int(ooc),
            f"of {active:,} active {'fire' if active == 1 else 'fires'}" if have_points else "No data yet",
            status=ooc_status),
        Kpi("hectares", "Area burned this season", fmt_hectares(hectares),
            "current size, all fires" if have_points else "No data yet"),
        orders,
        alerts,
        Kpi("hotspots", "Satellite hotspots", fmt_int(hotspot_count), hotspots_sub),
    ]


EQUITY_TILE_IDS = [
    "isc_fn_evacuees_bc",
    "isc_fn_long_term_evacuees_bc",
    "statcan_indigenous_evac_share_2023",
    "firesmart_funding_dispersed",
    "fness_training_participants",
]


def _fmt_indicator(value: float, unit: str) -> str:
    if unit == "percent":
        return f"{value:g}%"
    if unit == "CAD":
        return f"${value / 1_000_000:g} M"
    return fmt_int(value)


def equity_tiles(indicators: pd.DataFrame) -> list[Kpi]:
    tiles: list[Kpi] = []
    for indicator_id in EQUITY_TILE_IDS:
        rows = indicators[indicators["indicator_id"] == indicator_id]
        if rows.empty:
            continue
        row = rows.iloc[-1]
        sub = f"{row['period']} · {row['source_name']}"
        tiles.append(Kpi(indicator_id, str(row["label"]),
                         _fmt_indicator(float(row["value"]), str(row["unit"])), sub))
    return tiles

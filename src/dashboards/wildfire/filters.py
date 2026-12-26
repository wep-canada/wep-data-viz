"""Filtering of the fire list. Pure functions, no Shiny, easy to test."""

from __future__ import annotations

from dataclasses import dataclass

import pandas as pd

from core.normalize import CAUSES, FIRE_STATUS_ORDER

ALL = "all"   # the "All ..." option of a multi-select: no restriction, like an empty tuple

MIN_SIZE_CHOICES = {
    "0": "Any size",
    "1": "1 hectare or more",
    "10": "10 hectares or more",
    "100": "100 hectares or more",
    "1000": "1,000 hectares or more",
}


@dataclass(frozen=True)
class FireFilters:
    """An empty tuple means "no restriction" for that field."""

    centres: tuple[str, ...] = ()
    statuses: tuple[str, ...] = ()
    causes: tuple[str, ...] = ()
    min_size_ha: float = 0.0
    include_out: bool = False


def resolve_all(selected) -> tuple[str, ...]:
    """What a multi-select holding an "All ..." option should show, given what was just picked.

    ``selected`` is in the order it was picked. "All" and specific options can't both be
    true, so the latest pick wins: choosing "All" clears the rest, choosing anything else
    drops "All" (and any number of specific options can be combined). Removing the last
    option goes back to "All" rather than leaving a blank box that means the same thing.
    """
    selected = tuple(selected or ())
    if not selected or selected[-1] == ALL:
        return (ALL,)
    return tuple(s for s in selected if s != ALL)


def restriction(selected) -> tuple[str, ...]:
    """The same selection as ``FireFilters`` wants it: empty for "All"."""
    resolved = resolve_all(selected)
    return () if resolved == (ALL,) else resolved


def centre_label(code: str, names: dict[str, str]) -> str:
    if not code:
        return "Unknown"
    return names.get(code) or f"Fire centre {code}"


def apply_fire_filters(points: pd.DataFrame, f: FireFilters) -> pd.DataFrame:
    mask = pd.Series(True, index=points.index)
    if not f.include_out:
        mask &= points["status"] != "Out"
    if f.centres:
        mask &= points["centre"].isin(f.centres)
    if f.statuses:
        mask &= points["status"].isin(f.statuses)
    if f.causes:
        mask &= points["cause"].isin(f.causes)
    if f.min_size_ha > 0:
        mask &= points["size_ha"].fillna(0) >= f.min_size_ha
    return points[mask].reset_index(drop=True)


def showing_text(shown: int, total: int, include_out: bool = False) -> str:
    """How many fires the map shows, out of how many it could.

    The page opens filtered, so without the total a visitor who reads "4 active fires" on
    the headline tile and counts one on the map would think fires were missing.
    """
    kind = "fire" if total == 1 else "fires"
    kind = f"{kind} this season" if include_out else f"active {kind}"
    if total == 0:
        return f"No {kind} to show."
    if shown < total:
        return f"Showing {shown:,} of {total:,} {kind}, based on your filters."
    return f"Showing {'' if total == 1 else 'all '}{total:,} {kind}."


def centre_choices(points: pd.DataFrame, names: dict[str, str]) -> dict[str, str]:
    """``{code: label}``: "All centres", then those present in the data, sorted by label."""
    codes = sorted({c for c in points["centre"].tolist() if c})
    choices = {code: centre_label(code, names) for code in codes}
    return {ALL: "All centres", **dict(sorted(choices.items(), key=lambda kv: kv[1]))}


def status_choices() -> dict[str, str]:
    return {ALL: "All statuses", **{s: s for s in FIRE_STATUS_ORDER}}


def cause_choices() -> dict[str, str]:
    return {ALL: "All causes", **{c: c for c in CAUSES}}


def default_selection(points: pd.DataFrame) -> dict:
    """A sensible starting filter instead of "show everything at once".

    A first-time, public visitor is better served by one representative slice than by
    every fire in the province at once, so this picks a narrower Fire status, Fire centre,
    Cause and Minimum size the same way a person would: start with Under Control fires
    (a calmer opening view for the public than leading with Out of Control), find the fire
    centre and cause those fires are most often associated with, and hide anything under
    1 hectare. Each step only narrows what the previous step already left standing, so the
    combination is never empty - a real, visible fire always beats a tidier-looking default.
    Returns ``{"statuses": [...], "centres": [...], "causes": [...], "min_size": "0" | "1"}``,
    each list empty (meaning "no restriction") if that step found nothing to narrow to.
    """
    result: dict = {"statuses": [], "centres": [], "causes": [], "min_size": "0"}
    subset = points[points["status"] == "Under Control"]
    if subset.empty:
        return result
    result["statuses"] = ["Under Control"]

    counts = subset["centre"].value_counts()
    counts = counts[counts.index != ""]
    if not counts.empty:
        top_centre = counts.idxmax()
        subset = subset[subset["centre"] == top_centre]
        result["centres"] = [top_centre]

    counts = subset["cause"].value_counts()
    if not counts.empty:
        top_cause = counts.idxmax()
        subset = subset[subset["cause"] == top_cause]
        result["causes"] = [top_cause]

    if (subset["size_ha"].fillna(0) >= 1).any():
        result["min_size"] = "1"

    return result

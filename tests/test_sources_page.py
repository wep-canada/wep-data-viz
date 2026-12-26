from datetime import datetime, timezone

from dashboards.sources import source_rows

NOW = datetime(2026, 12, 25, 21, 0, tzinfo=timezone.utc)


def rows(**entry):
    manifest = {"sources": {"cwfis_hotspots": {"expected_max_age_hours": 36, "rows": 103, **entry}}}
    return {r["label"]: r for r in source_rows(manifest, NOW)}["Satellite hotspots, last 24 h (BC)"]


def test_a_source_that_is_down_is_explained_without_the_raw_error():
    row = rows(last_success="2026-12-08T02:58:11Z", last_error="FetchError: 502 Bad Gateway for https://x")
    assert row["state"] == "stale"
    assert row["text"] == (
        "Last saved Dec 8, 2026. Natural Resources Canada's feed has been unavailable since then. "
        "We check it every day and will update this once it's back.")
    assert "502" not in str(row)


def test_a_working_source_just_says_when_it_was_saved():
    row = rows(last_success="2026-12-25T12:00:00Z")
    assert (row["state"], row["text"]) == ("fresh", "Saved 9 h ago")


def test_an_old_source_with_no_error_does_not_blame_the_provider():
    assert rows(last_success="2026-12-08T02:58:11Z")["text"] == "Last saved Dec 8, 2026."


def test_a_source_never_fetched_adds_nothing_to_the_no_data_label():
    row = rows()
    assert (row["state"], row["text"]) == ("missing", "")

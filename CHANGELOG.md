# Changelog

All notable changes to this project. Newest first.

## 0.1.0 (unreleased)

First working scaffold.

- Shiny for Python app with a BC wildfire dashboard: headline numbers, map (fires, perimeters,
  evacuation orders and alerts, satellite hotspots), charts, table views, equity and governance
  indicators, a data-gaps page, and a data and sources page. Light and dark mode.
- Live tier: the app fetches BC fire locations, perimeters, evacuation orders and alerts, and
  satellite hotspots, cached for 15 minutes, falling back to the last daily snapshot.
- Pipeline (`python -m pipeline.run`): daily snapshots, freshness manifest, append-only daily history.
- Page watcher (`python -m pipeline.watch`): flags changes to pages that publish numbers as text.
- GitHub Actions: tests, daily refresh, weekly page watch.
- Curated indicators from the BC Wildfire webinar paper, each with its source and whether it was re-checked.

- CARTO basemap key support (`WEPDASH_CARTO_KEY`), so the map tiles are not watermarked in production.
- `data/curated/fire_centre_codes.csv` populated (BC fire-centre code -> name), so the dashboard
  shows real fire-centre names instead of "Fire centre <code>". There is no reliable API that maps
  these codes to names (see `docs/sources.md`), so the six rows were hand-verified by cross-checking
  each code's live fire locations against BC Wildfire Service's published fire-centre boundaries.
  `pipeline.verify_fire_centre_codes` re-checks this against each new snapshot.

The live endpoints have been confirmed working against the real government servers (daily refresh
runs green in GitHub Actions).

- Fires are coloured by their real status (out of control / being held / under control) instead of
  a binary "out-of-control vs. everything else" grey bucket, on the map, the legend, and its CSS.
- Fixed the map sometimes going blank after toggling a "Map layers" checkbox off and back on. The
  map used to be torn down and rebuilt from scratch (a brand-new `ipyleaflet.Map`) on every filter
  or layer change; Leaflet can fail to reinitialize a new map into a browser element that still
  holds a previous one, especially across two rebuilds in quick succession, leaving frozen tiles
  and no overlay layers. The map is now built once per session and its layers are updated in place
  (`mapview.new_map` / `mapview.update_layers`) - this also means the map no longer resets to the
  province view on every filter change, since the underlying Leaflet map is never recreated.

- Optional AI assistant: a floating "Ask a question" widget (`dashboards/assistant.py`), answering
  only from the dashboard's own current data and docs (live wildfire numbers, equity/governance
  indicators, data gaps, source registry) via a system prompt built by `build_context()` - not the
  model's own general knowledge, which could be stale or wrong for a specific, fast-moving
  wildfire. Uses chatlas against Groq's free API tier, so there's no cost to run; off by default
  until a free `GROQ_API_KEY` is set, with no effect on the rest of the dashboard either way (see
  README's "AI assistant" section).

- Added a "Reset map view" link under the map. Clicking a fire marker shows its details and never
  cleared on its own, and nothing ever moved the map back to the province-wide starting view either
  - a visitor who clicked around and zoomed in had no way back short of reloading the page. The new
  link clears the selected fire and flies the same `Map` widget back to its starting centre/zoom.

- Colour-coded the two headline KPI tiles that have a real good/bad direction: "Out of control" and
  "Wildfire evacuation orders" now carry a green check or red "!" badge (the project's existing
  reserved status colours) depending on whether that count is zero or not, so a visitor can tell
  at a glance whether either needs attention instead of reading five identical plain numbers. The
  other three tiles (Active fires, Area burned, Satellite hotspots) are plain magnitudes with no
  inherent good/bad direction, so they stay neutral. The badge carries the colour, never the number
  itself, and is always paired with the tile's own label and value text, not colour alone.

- Made "Reset map view" an outline button instead of a plain text link - under a map full of
  colour and markers, the link was easy to miss - and added a reset icon before the label.
- Switched the "Fires by cause" / "Fires by fire centre" bars and the trend line to a new,
  softer "ember" token (`core/theme.py`): a milder, more golden orange than the categorical
  `orange` used elsewhere in the app for literal fire status (the map, the legend, the AI
  assistant button), which read too vivid/saturated for plain data bars.

- Reworded the freshness pill shown when a live feed is down and the dashboard falls back to
  its last saved snapshot. It used to say "Snapshot. Updated 17 d ago (live fetch failed)" -
  accurate, but it reads like our own system broke, buries the one fact a visitor actually
  needs (how old is this?) in a relative "d ago", and never says whose fault it is. It now
  says, for example: "Showing data from Dec 8, 2026. Natural Resources Canada's feed has been
  unavailable since then. We'll refresh automatically once it's back." - the real calendar
  date, attributed plainly to the actual outside source (new `SourceSpec.provider` field, one
  per source), with a reassurance that nothing needs to be done about it. Added
  `freshness.format_date()` for the calendar-date formatting.

- Reworked the headline tiles so the small print always describes the big number above it.
  "Out of control: 0" used to be followed by "1 fires of note", and "Evacuation orders: 2" by
  "1 alerts", which are different counts. Evacuation alerts now have their own tile, and "fires of
  note" is gone from the row: BC defines it as a fire drawing increased interest, so it measures
  attention, not danger, and needed a glossary to read.
- The two evacuation tiles now say what people were told, where (the communities that issued the
  notices, most homes first), and when the newest notice was updated. They say "told to leave", not
  "leave now", because the BC feed keeps notices listed for months, some after the fire behind them
  is declared out. "See on map" zooms to those areas and pins them by name, since many are too small
  to see at any zoom that fits more than one; "Reset map view" clears the pins.
- The hotspots tile no longer claims "last 24 hours" when the feed is down and the number comes from
  an older snapshot. It gives the snapshot's date instead.
- The headline tiles lay out as 6, 3+3, 2+2+2 or 1 per row, so none is left alone on a second row.

- Replaced the grey page background, borders and filter tags with a warm sand theme (and a matching
  warm dark mode), defined in `core/theme.py` like every other colour. Text and chart colours keep
  the same contrast checks as before.
- The fire centre, status and cause filters now have an "All centres" / "All statuses" / "All causes"
  option, to match "Any size". They are still multi-selects: picking specific options replaces "All",
  picking "All" clears them, and removing the last option goes back to "All".

- The line under the map now says how many fires the filters are hiding ("Showing 1 of 4 active
  fires, based on your filters") with its own "Show all fires" link. The page opens filtered on
  purpose, but the headline tile counts the whole province, so the two could look contradictory.

- The Data and sources page no longer shows raw errors to visitors. A source that is down says when it
  was last saved, whose feed is unavailable, and that it is checked daily; the technical error stays in
  `data/freshness.json` and the failure email. "Features" is now "Records", and licence comes last.
- Freshness labels are now "Up to date", "Not updating" and "Last update missed" (were "Fresh", "Stale"
  and "Last refresh failed"), on this page and on the Overview pills.
- "See on map" is also on the Active fires and Out of control tiles. It changes the filters to match
  the tile, so the map shows every fire the number counts, and names the fires while there are six or
  fewer. The link is hidden when the count is zero.

- The hotspots feed also tries the layer's new name, `public:hotspots_24h`, if the server no longer knows
  the old one, because NRCan is renaming it as part of a move to a new system. See `docs/sources.md`.

- Table column headings use a sand tint (`table_head` in `core/theme.py`) instead of the data grid's
  default grey, which was blue-grey in dark mode, and every card has a lighter tinted title strip.

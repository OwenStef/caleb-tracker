# Caleb Stefanakos race tracker

A static page (`index.html`), its data (`data.json`) and a calendar feed (`caleb.ics`), refreshed by
`update.py` on a GitHub Actions schedule. Standard library only.

- `update.py` reads FIS (results, points list, calendar) and Bates Athletics (carnivals).
- `forecast.py` simulates races and the season. `livefeed.py` reads FIS live timing for start lists and unofficial points.
- `points.json` and `fields.json` are caches: the current FIS points list and the fields that stand in for missing start lists.

The points estimate follows the FIS rule for 2026/27: the average of a season's best three slalom or
giant slalom results replaces the base figure only when it is lower. Results count with the category adder of 8.

Each new season, update the constants at the top of `update.py`, and the adder and minimum penalty in `forecast.py`
(they are on the first page of each FIS points list).

# Caleb Stefanakos race tracker

A static page (`index.html`), its data (`data.json`) and a calendar feed (`caleb.ics`).
`update.py` refreshes the last two from FIS and Bates Athletics; GitHub Actions runs it on a schedule.

The points estimate follows the FIS rule for 2026/27: the average of a season's best three slalom or
giant slalom results replaces the base figure only when it is lower.
Each new season, change `BATES` and `SEASON_START` in `update.py`.

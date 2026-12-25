# Ski race tracker

A static site for the Bates College alpine team, a list of favorites, and benchmark racers for Caleb Stefanakos.
`index.html` shows one racer and `compare.html` any two side by side; they share `common.js` and `style.css`. `update.py` refreshes the data
on a GitHub Actions schedule. Standard library only.

- `racers.json` lists who is followed, matched by FIS code so nobody appears twice. To add someone, add a line with their
  FIS code and competitor id (the `competitorid` in their FIS page address). `carnivals` says whether they race the EISA
  college carnivals. The first run after that reads their whole history.
- `racers/<slug>.json` and `racers/<slug>.ics` are each racer's page data and calendar feed. `caleb.ics` is a copy of
  Caleb's feed at its original address. `index.json` is the comparison table. `season.json` is the shared race schedule.
- `update.py` reads FIS (results, points list, calendar) and Bates Athletics (carnivals).
- `forecast.py` simulates races and the season. `trends.py` looks for patterns in the results. `livefeed.py` reads FIS
  live timing for start lists and unofficial points.
- `college.py` compares each racer with `college.json`, a finished study of 1,363 past college racers. The study is fixed;
  each racer's current figure moves with every new result.
- `benchmarks.py` looks for racers Caleb should measure himself against, from everyone in his races (`meets.json`). It adds
  them to `racers.json` with a `benchmark` date, two per run and eight at most, and retires one only for a much better
  candidate. To keep one for good, delete its `benchmark` field. Entries without that field are never touched.
- `watch.py` lists where to follow each race. Guesses are marked unconfirmed until a school or FIS posts a link.
- `points.json` and `fields.json` are caches: the current FIS points list and the fields that stand in for missing start lists.

The points estimate follows the FIS rule for 2026/27: the average of a season's best three slalom or giant slalom
results replaces the base figure only when it is lower. Results count with the category adder of 8 (none for NorAm).

Each new season, update the constants at the top of `update.py`, and the adder and minimum penalty in `forecast.py`
(they are on the first page of each FIS points list).

The numbers in `forecast.py` come from a back-test on 471 races (November 2024 to December 2026), each forecast from only
the points list and results known before it. They were tuned on 2024/25 and kept where they also helped on later races.

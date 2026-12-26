# DraftReserve
## Tagline
Which Game 4 draft leaves five roles for Game 5?

## Inspiration
A single-game pick assistant can recommend a familiar champion today and leave two players counting on the same flex pick tomorrow. A coach needs to see which legal lineups survive a change in bans.

## What it does
Category 2 • League of Legends draft management. After three games, 30 champions are locked for both teams. Compare three Game 4 plans on one screen. Branch A leaves 540 distinct assignments against 432 for the opponent. Branch C leaves 360 and only two BOT picks. Toggle Sivir. It hurts A, while C has already spent it. The desk flags the redundant ban and reranks the plans. Reset and export a Markdown brief or JSON with a concrete lineup.

## How we built it
Python tracks both teams across the series. The solver matches roles to available champions without double-counting flex picks within a lineup. Reserve counts valid assignments, and delta subtracts the opponent's reserve. Color, text alerts and per-role lists show why the score changed. A coach can challenge a ban assumption before sharing an offline plan.

## JetBrains Tooling & AI Workflow
On December 26, 2026 the initial PyCharm run was inconclusive. The follow-up native PyCharm 2026.3.2 run passed 24/24 in 228 ms on Python 3.15.3. JetBrains AI Assistant spotted a gap in the flex test. Correct counts could conceal an invalid sample_assignment. The strengthened tests/test_engine.py checks five role keys and five distinct champions before and after consuming Jayce, then excludes banned and spent champions. The expanded command-line suite passed 32/32.

## Methodology & Data Ethics
The recorded 728-series evaluation used 509 history and 219 future series with history.timestamp < target.timestamp. Across 728 series, 287 held-out Games 2–5 contributed to pick recall. DraftReserve returned 100.00% legal top-five recommendations at 1.23 ms median versus 62.23% legality for unfiltered Greedy. Fearless-filtered Global Recent-Frequency also reached 100.00%. Player-conditioned Recall@5 was 13.62% versus global 13.28%, a gain of 0.34 percentage points.

Strict five-role feasibility after committing the top three fell to 98.72% versus global 99.09% across 548 eligible team-games. A familiar pick in Game 3 or 4 can use up a player's last flexible option, while a popular pick outside that pool can leave it intact for Game 5. This is a plausible explanation for the trade-off. The observational comparison establishes neither the cause nor an effect on wins.

The public server uses only synthetic fixtures. Docker copies two synthetic rosters. No licensed rows, identifiers or trained weights are redistributed. The repository guard checks tracked files. Only aggregate results are published.

## What we learned
A thin BOT pool can matter more than hundreds of permutations elsewhere. Showing the remaining names makes the risk actionable.

## What's next
Evaluate how often coaches change their Game 4 plan after seeing the bottleneck.

## Built With
Python, unittest, PyCharm, JetBrains AI, JavaScript, HTML, CSS, Docker, Render

## Testing note
Live synthetic demo is hosted on Render's free tier; initial wake-up after inactivity can take around 50 seconds or more.

## Links
[Live desk](https://draftreserve.onrender.com/) · [MIT source](https://github.com/Aarush2099/draftreserve) · [Workflow](https://github.com/Aarush2099/draftreserve/blob/main/docs/JETBRAINS_WORKFLOW.md) · [Methodology](https://github.com/Aarush2099/draftreserve/blob/main/docs/chronological_eval_report.md)

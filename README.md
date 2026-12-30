# RaceWerks results

Custom points and standings for the RaceWerks iRacing league, published at https://results.biggwizurd.com.

- `tools/score.py seasons/<season>` scores the iRacing result files in `seasons/<season>/races/` using `season.json`.
- The generated page is copied to `/<season>/index.html`.

## Publishing a race
Add the iRacing result file as `seasons/<season>/races/round-NN.json` (or `.csv`) and push to main.
The "Publish results" GitHub Action rebuilds the pages and posts the new round to Discord.
Discord webhook URLs live only in repository secrets (Settings > Secrets and variables > Actions),
e.g. `DISCORD_WEBHOOK_PISTON_CUP`, named in each season.json. To post an announcement, run the
workflow by hand (Actions > Publish results > Run workflow) with a file from `announcements/`.

Right after the results, a second message lists the BiggWizurd TV clips from that series since the last round
(`tools/post_videos.py`). With no new clips, or if the list can't be read, only the results are posted.
For results posted by hand (an announcement run), fill in `clips` with the series name, such as Piston Cup, and the clips follow it.

## Heat-format seasons (Open Wheel / SFL)
Seasons with `"format": "heat"` in season.json are scored by `tools/score_heat.py`: qualifying, sprint and feature
each have their own points table and bonuses, set up to match SimRacerHub's Open Wheel schemes.
Round files hold the three sessions in a compact form (see the top of score_heat.py); driver names are in
`drivers.json`. A season with no `discord_webhook_secret` is published to the site without a Discord post.
Each season page takes its colors from `"theme"` in season.json. Every season header shares the home page's layout
(`header_css` / `header_html` in score_heat.py); optional theme keys for it are `kick`, `on_accent` and `stripes`.

Replay links: give a round `"youtube": "<video id>"` in season.json (the id from its scheduled YouTube stream, or a full URL).
Once that round has results, its heading shows a "Watch the replay" button and the Discord results post adds the link.
Rounds without one show no button. An optional `"tagline": "<text>"` on the round shows that text after the button (site only, not Discord). The home page "Next races" box (tools/home_upcoming.py, run by publish.py) lists the next 5 unscored rounds from all seasons with their stream links, plus the no-points fun races in `seasons/fun-races.json` (never scored, hidden the day after they run); `race_time` (when drivers join in iRacing) and `stream_time` (when the broadcast starts) in season.json are shown with the date. Set only `stream_time` when both are the same. biggwizurd.com reads `stream_time` too.

Position changes: each driver's place in the championship standings shows the places gained or lost since the previous
scored round (`add_moves` in score_heat.py, used by every season format). It starts with a season's second scored round;
a driver who was not in the standings before the latest round shows no marker.

Progress line: "X of Y races completed" beside "Championship standings" is counted from the rounds with results (`progress_html` in
score_heat.py, used by every season format).

## Live play-by-play

`playbyplay/` calls a live iRacing race in YouTube chat and out loud. See `playbyplay/SETUP.md`.

## Racer bios
`racer-bios/index.html` is an unlisted form (not linked from the site, marked noindex) where drivers give Arthur, the AI
co-commentator, facts to use on stream. Answers never go in this repository, which is public.

## Champions page
`champions/champions.json` lists the past champions of RaceWerks, East 2 West Racing and Last Man Standing Motorsports.
When a season ends, add it at the top of its series, run `python tools/champions.py`, and commit both files.

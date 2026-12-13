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

## Live play-by-play

`playbyplay/` calls a live iRacing race in YouTube chat and out loud. See `playbyplay/SETUP.md`.

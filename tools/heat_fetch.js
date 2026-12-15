// Paste into a signed-in members-ng.iracing.com tab (or run via the browser tool).
// Set SUB to the subsession id; returns the compact round JSON used by tools/score_heat.py.
// Find the subsession: /bff/pub/proxy/data/league/season_sessions?league_id=10330&season_id=<iracing_season_id from season.json>&results_only=true
// Output: {round, names, track, start_time}. Save .round as seasons/<season>/races/round-NN.json and add new names to drivers.json.
const SUB = 0;
let j = await fetch('/bff/pub/proxy/data/results/get?subsession_id=' + SUB).then(r => r.json());
if (j.link) j = await fetch(j.link).then(r => r.json());
const MAP = {QUALIFY: 'qualify', 'HEAT 1': 'sprint', FEATURE: 'feature'};
const sessions = {};
for (const s of j.session_results) {
  const k = MAP[s.simsession_name];
  if (!k) continue;
  sessions[k] = s.results.map(r => [r.cust_id, r.finish_position + 1, k === 'qualify' ? 0 : r.starting_position + 1,
    r.laps_complete, r.incidents, r.best_lap_time, r.reason_out === 'Running' ? 0 : 1]);
}
const names = Object.fromEntries(j.session_results.flatMap(s => s.results.map(r => [r.cust_id, r.display_name])));
JSON.stringify({round: {subsession_id: j.subsession_id, columns: ['cust_id','finish','start','laps','inc','best_lap','dnf'], sessions}, names, track: j.track.track_name, start_time: j.start_time});

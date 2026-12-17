# RaceWerks Button Box

A small window that switches iRacing's camera and car and controls the
replay, so the iRacing overlay never shows up on stream.

## Start it

1. Open iRacing on the streaming PC and join the session (spectating is fine).
2. Double-click **7 - Button box.bat**.

To try the buttons without iRacing, double-click
**8 - Try the button box (no iRacing).bat** (a pretend race).

Drag the box wherever you like. It stays on top and remembers its spot.

## The buttons

| Button | What it does |
|---|---|
| Camera ◀ ▶ or the list | Next/previous camera (TV1, Cockpit, Chase...) |
| Driver ◀ ▶ or the list | Car ahead/behind the one you're watching, or pick anyone |
| Most Exciting / Leader / Incidents | iRacing picks the car for you (orange = on) |
| ◀◀ | Rewind: 1 click 2x, 2 clicks 4x, then 8x, 16x |
| ❚❚ | Pause |
| ▶ | Play at normal speed |
| ▶▶ | Fast forward: 1 click 2x, 2 clicks 4x, then 8x, 16x |
| LIVE | Jump back to live at normal speed |
| ◀ Lap − / Lap + ▶ | Jump back or forward one lap (of the car you're watching) |
| ★ Merlin moments | List of tonight's big moments from Merlin's log; click one and the replay jumps there (5s early) on that driver |
| Back 10s | Replay the last 10 seconds |
| ◀ Incident / Incident ▶ | Jump to the previous/next incident |

The top shows the session, the clock (time gone / session length, like
RaceLab, with time left under it), the leader's lap, LIVE or how far behind live you are,
and the car on screen.

## Keep it off the stream

In OBS, show iRacing with **Game Capture** or **Window Capture** of the
iRacing window, not Display Capture. Then the box never appears.

"Keep iRacing in front when I click" stops a full-screen iRacing from
minimising when you click the box. If the lists don't open properly,
untick it.

## Note for the caster

While you rewind or watch a replay, the caster goes quiet. When you
press LIVE it picks up the live race again.

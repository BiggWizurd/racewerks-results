# RaceWerks live play-by-play: setup

This program runs on the PC that spectates the race and streams it. It reads the live
race from iRacing, then calls the key moments (green flag, lead changes, passes for the
podium, battles, cars going off, pit stops, white flag, the win and the podium):

- out loud, with the free Windows voice, which your stream picks up like any other PC sound
- in your YouTube live chat, posted by a "RaceWerks Bot" account
- optionally in a Discord channel too

Part 1 is enough for the voice. Parts 2 and 3 add the YouTube chat. You only do this once.

---

## Part 1: Python and the voice (about 10 minutes)

1. Go to **python.org/downloads** and click the big yellow download button. It gives
   you the **Python install manager** (python-manager). That's the right one.
2. Run it and click through with the defaults. If a black window asks questions
   afterwards, answer **y** (yes) to each.
3. Open the **RaceWerks Caster** folder and double-click **install.bat**. The first
   time, it downloads Python itself, which takes a minute or two. Wait for
   "All set", then press any key.
4. Double-click **1 - Practice race.bat**. A made-up race runs about 10 times faster
   than real life, and you should hear the calls and see them in the window.

**Getting the voice into your stream:** if your stream already captures your PC's sound
(Desktop Audio in OBS), you're done. If not, in OBS click **+** under Sources, choose
**Audio Output Capture**, and pick your speakers or headset.

**Other voices:** Windows comes with a few (for example David and Zira). To pick one, edit
the race-night launcher and add `--voice-name Zira` after `--voice`.

---

## Part 2: a bot account and a Google key for the chat (about 20 minutes)

YouTube only lets a program post in chat if you give it a key. You make the key once,
in Google's developer site. It's free.

### 2a. Make the bot account
1. In a private browser window, create a new Google account, for example
   **RaceWerks Bot**. Do this yourself; I never need its password.
2. Signed in as the bot, go to **youtube.com**, click the profile circle, choose
   **Create a channel**, and name it **RaceWerks Bot**.
3. Make the bot a moderator on your channel, so slow mode and filters never block it:
   **YouTube Studio** (your own channel) > **Settings** > **Community** >
   **Moderators**, paste the bot channel's link, **Save**.

### 2b. Make the Google key (do this signed in as YOU or as the bot, either works)
1. Go to **console.cloud.google.com**. Accept the terms if asked.
2. At the top left, click the project picker, then **New project**. Name it
   **RaceWerks Caster**, click **Create**, and make sure it's selected.
3. In the search bar at the top, type **YouTube Data API v3**, open it, and click
   **Enable**.
4. In the search bar, type **Google Auth Platform** (it may be called
   **OAuth consent screen**) and open it. Click **Get started**.
   - App name: **RaceWerks Caster**. Support email: yours. **Next**.
   - Audience: **External**. **Next**.
   - Contact email: yours. **Next**, tick the agreement, **Create**.
5. Click **Audience** on the left. Under **Publishing status**, click
   **Publish app**, then **Confirm**. (If you skip this, Google makes you sign in again
   every 7 days.)
6. Click **Clients** on the left, then **Create client**.
   - Application type: **Desktop app**. Name: **RaceWerks Caster**. **Create**.
7. In the box that pops up, click **Download JSON**. Rename the downloaded file to
   exactly **client_secret.json** and move it into the **RaceWerks Caster** folder.

Keep client_secret.json private. Don't post it in Discord.

---

## Part 3: test the chat (about 10 minutes)

1. Start a test live stream on YouTube (set it to **Unlisted** so nobody gets a
   notification). Copy its link.
2. Double-click **2 - Practice race in YouTube chat.bat** and paste the link.
3. A browser opens. **Sign in as the RaceWerks Bot account.** Google will say
   *"Google hasn't verified this app"*. That's expected because it's your own app:
   click **Advanced**, then **Go to RaceWerks Caster (unsafe)**, then **Continue**.
4. The practice race runs at 5x speed and the calls appear in your stream chat.

After this the bot stays signed in. The sign-in is saved in youtube_token.json in the
folder; delete that file if you ever want to sign in as a different account.

---

## Part 4: a natural announcer voice (free, about 15 minutes)

The Windows voice is robotic. Microsoft's Azure neural voices sound like a real person
and can read in an "excited" style. The free tier covers 500,000 characters a month; a
race uses about 5,000, so it stays free.

### 4a. Get a free Azure Speech key
1. Go to **azure.microsoft.com/free** and click **Start free** (or **Try Azure for free**).
   Sign in with a Microsoft account (an Outlook, Hotmail or Xbox login works).
   Azure asks for a credit card to prove you're a person. The free Speech tier below
   never charges it.
2. When you reach the Azure portal (**portal.azure.com**), type **Speech** in the
   search bar at the top and choose **Speech services** (it may be listed under
   **Azure AI services**). Click **+ Create**.
3. Fill in:
   - Subscription: the one you just made.
   - Resource group: **Create new**, name it **racewerks**.
   - Region: **East US**.
   - Name: something unique, for example **racewerks-voice-ron**.
   - Pricing tier: **Free F0**. (This is the important one.)
4. Click **Review + create**, then **Create**. Wait about a minute, then click
   **Go to resource**.
5. On the left, click **Keys and Endpoint** (sometimes under **Resource Management**).
   You'll see **KEY 1** and **Location/Region** (for example **eastus**).

### 4b. Put the key in the caster
1. Double-click **4 - Set up natural voice.bat**.
2. Copy **KEY 1** from the Azure page, right-click in the black window to paste it,
   and press Enter. Then type the region (for example **eastus**) and press Enter.
3. It checks the key and saves it in voice_settings.ini. Keep that file private.
4. Double-click **5 - Pick a voice.bat**. You'll hear every announcer voice that can sound excited read the
   same call. Type the number of the one you like.

From now on the practice race and race night use that voice. If the internet or Azure
ever has a problem mid-race, it switches to the Windows voice by itself. To go back to the
Windows voice for good, delete voice_settings.ini.

---

## Race night

1. Start the stream.
2. On this PC, join the race session in iRacing (spectating is fine).
3. Double-click **3 - RACE NIGHT.bat** and paste the stream link (or just press Enter
   for voice only).
4. It stays quiet in practice. In qualifying it calls the first benchmark lap, every new
   provisional pole, big jumps into the top five, and the final pole and top five. Then it
   calls the race from the green flag.
   Close the window when the race is done.
5. Camera: in practice and qualifying Merlin points the camera at cars worth watching
   (close together, or on a quick run), about 20 seconds each. When a race session starts
   he switches to Most Exciting and leaves it there. If you pick a camera or driver
   yourself (in iRacing or with the button box), he stays out of it for 2 minutes.

## Highlights
Each race gets its own folder in **Highlights**, for example "2026-12-19 Race at
Paul Ricard" for a league race or "2026-12-13 Test at Lime Rock" for anything else.
The caster makes it when the session starts and writes
**Caster log.txt** there, listing every call with the lap, race time and time left
as the replay shows it. Lines marked CLIP are worth a look. Save your OBS clips into
the same folder. The pre-race show will play the videos from the newest folder and
ignore the log.

### Merlin shows last race's highlights (OBS)
One-time setup:
1. In OBS: **Tools > WebSocket Server Settings**, tick **Enable WebSocket server**,
   click **Show Connect Info** and copy the password.
2. Double-click **9 - Set up OBS highlights.bat** and paste the password. It adds a
   scene called **RW Highlights** to OBS.
3. Double-click **10 - Try highlights now.bat** to see and hear a run right away.

On race night Merlin does it by himself once, during a quiet moment in practice
(or qualifying): he recaps last race (winner, podium, lead changes), switches OBS
to RW Highlights, plays up to 8 clips from the newest *previous* race folder, then
switches back to your scene. Name a clip what happens in it, like
"Lap 8 lead change.mkv", and Merlin says that before it plays. Clips that keep
OBS's date-and-time name play without a comment. Live calls are only logged while
clips are playing, and nothing starts while a replay is being scrubbed.

## Sharing a sample
Double-click **6 - Save practice race as audio.bat**. It records a whole practice race's
commentary, in whichever voice you've set up, to **Practice race commentary.wav** in this
folder. Drag that file into Discord to share it. Run it again after changing voices to
make a new one.

## Good to know
- Chat posts go out at most one every 20 seconds, except big moments (green, lead
  changes, white flag, the win), which go straight away. The voice says every call.
- YouTube's free allowance is 10,000 units a day and each chat post costs 20, so about
  450 posts a day. A race uses 40 to 80.
- To also post to Discord, add `--discord <webhook link>` to the race-night launcher.
- Run `py rw_caster.py --help` in the folder to see every option.

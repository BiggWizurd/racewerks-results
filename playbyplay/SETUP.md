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

## Race night

1. Start the stream.
2. On this PC, join the race session in iRacing (spectating is fine).
3. Double-click **3 - RACE NIGHT.bat** and paste the stream link (or just press Enter
   for voice only).
4. It waits quietly through practice and qualifying and starts calling at the green flag.
   Close the window when the race is done.

## Good to know
- Chat posts go out at most one every 20 seconds, except big moments (green, lead
  changes, white flag, the win), which go straight away. The voice says every call.
- YouTube's free allowance is 10,000 units a day and each chat post costs 20, so about
  450 posts a day. A race uses 40 to 80.
- To also post to Discord, add `--discord <webhook link>` to the race-night launcher.
- Run `py rw_caster.py --help` in the folder to see every option.

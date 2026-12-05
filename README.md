# Clipper

Long video → best moments → vertical 9:16 clips with face tracking and animated captions.

## Start
Double-click **`start.bat`**. The dashboard opens at http://127.0.0.1:8765.

1. Paste a link (YouTube / Twitch VOD / Kick…) or drop a video file → **Find clips**
2. Review the moments: preview, edit the hook title or the start/end times, delete the bad ones
3. Tick the moments you want → **Render selected** (or **Render all**)
4. Finished clips land in `Videos\Clipper Exports\<video title>\`

**Manual mode:** play the source video, press **Set IN** / **Set OUT**, type a hook title, **Add manual clip**, then render it.

## Style Lab (Phase 2)
Open the **Style Lab** tab, name the style, paste 3–12 links to the best-performing clips in a campaign or niche
(or add video files) → **Analyze style**. For each video it records views/likes, length, words per second,
cuts per minute, the first 3 seconds of speech (the hook) and 5 frames. With an API key, Claude looks at all of it
(including the frames) and writes a style profile: moment types, hook patterns, example hook titles, caption look,
framing, ideal length, audio/visual notes, post caption + hashtags, do/don't.

Use it: **Clip with this style** (or pick it in the *Style* dropdown on the Clip Engine tab). The profile sets clip
length, caption colour/position/case/words, framing and hook title, and feeds the moment picker a style guide so it
picks and titles moments the same way. **Make default** saves it as your normal settings.
Without an API key you get a stats-only profile (length, pace, captions per pace).

## Whop Scout (Phase 3)
Finds and ranks clipping campaigns on **Content Rewards** (Whop's clipping marketplace, contentrewards.com).

- **Scan campaigns** opens the public Discover pages in a hidden Microsoft Edge, scrolls them at a human pace and
  reads every campaign (≈300 per scan, ~1 min). It does not call the site's `/api/` directly (their robots.txt asks
  bots not to) and it never joins, posts or submits anything.
- **Score (0–100)** = CPM 30% · budget left 20% · budget left per creator 20% · average views per approved clip
  (virality) 20% · freshness 10%. Flags: *apply first*, *almost out of budget*, *few days of budget left*, *crowded*,
  *prize pool*, *new since last scan*.
- **Details** reads the campaign page: description, payout per clip, and any source-video links (with *Clip this*
  and *Study these in Style Lab* buttons). Rules and reference files appear after you join.
- **Sign in** opens a visible Edge window with Clipper's own profile (`browser_profile/`). You log in yourself
  (e.g. "Continue with Whop"); the session is saved so details of joined campaigns can be read.
- **★ Watchlist** keeps campaigns you care about at the top of the Campaign picker on the Clip Engine tab.
- **Post & submit** (Clip Engine, per job): pick a campaign when you start the job (or later), render clips, then
  **Write post captions** for a caption + hashtags + YouTube title per clip (follows the campaign rules when the API
  key is set). Post from your own accounts, then **Open campaign in Edge to submit** and paste your links yourself.

- **Cards view** (default) shows each campaign's own thumbnail and brand logo from Content Rewards, the score, CPM,
  **est. $ per clip** (average views per approved clip × CPM, capped at the max payout), budget left, runway and
  creators. Click the picture, the name or **Open on Content Rewards ↗** to go straight to the campaign page.
  **Top picks right now** = the 3 best-scored campaigns that are open to everyone and not crowded. Sort by score,
  $ per clip, CPM, budget left, least competition, newest or views per clip. **Table** view is still there.

Scans are saved in `workspace/scout/` (`latest.json` + history).

## B-roll library + trending music
- **B-roll tab**: search free stock video on Pixabay (Pixabay Content License: free for your videos, no credit
  needed), hover to preview, **+ Add** saves an HD copy into `broll/<topic>/` with tags. Drop your own clips in too.
  Edit a clip's tags (the words that trigger it) or switch it off for cutaways.
- **Settings → B-roll cutaways** (off / light / normal / heavy): when the speaker says a word matching a clip's tags
  ("money", "car", "gym"…), the clip cuts to that shot for ~1.6 s, under the captions, voice still playing. Never
  while the hook title is up.
- **Sounds → Music → Trending free music**: Pixabay tracks ranked by downloads per day, with mood buttons
  (motivational, phonk, epic…). ⚠ **Content ID** tracks can get an automatic claim on YouTube – tick
  "hide Content ID tracks" for YouTube clips. TikTok / Reels trending sounds are copyrighted: add those inside the app
  when you post (link in "Free music sites"), don't bake them into the video.
- Searches open Pixabay's public search pages once in a hidden Edge (no login); only the search paths that
  Pixabay's robots.txt allows are used.

## Raw clips (edit it yourself)
Every moment card has **⬇ Raw clip**:
- **Raw cut**: the moment straight from the source video – original size, framing and sound, no edits.
- **Raw + 2 s extra**: the same with 2 seconds before and after, as handles for trimming.
- **Clean 9:16**: Clipper's crop / face tracking only – no captions, title, effects, SFX or music.
Files download and are also saved in the export folder's `raw` subfolder. Green badges on the card
(⬇ RAW, ⬇ RAW +2s, ⬇ CLEAN 9:16) mean that file is ready for the moment's current times (click to download again);
a grey "(old times)" badge means you changed the start/end since, so export it again. Raw cuts run even while
another render is going; Clean 9:16 waits its turn.

## Using your library in CapCut
Every sound effect, music track and B-roll clip has:
- **⧉ CapCut**: copies the file itself to the Windows clipboard (like Ctrl+C in Explorer). In CapCut, click the
  timeline or the Media panel and press **Ctrl+V**.
- **📂**: opens Explorer with the file selected, so you can drag it into CapCut.
- Rows can also be dragged straight out of the browser (works where the drop target accepts browser drags).
Clipper's own CapCut drafts (**Send to CapCut**) now also get the background music on its own track, at the music
volume from Settings (CapCut doesn't duck it under the voice automatically: use CapCut's own ducking if you want).

## Sound effects + CapCut Bridge (Phase 4)
- **Sound effects** (Settings → on by default): a whoosh when the hook title appears plus at most 2 accents
  (boom / ding / pop / scratch / riser) where a real beat lands — picked by Claude when the API key is set,
  otherwise by simple rules. Mixed at `SFX volume` × voice, then loudness-normalised.
- **Sound library** (Settings → Sound library…): a royalty-free starter pack is generated on first run in `sfx/`.
  Drop your own .wav/.mp3 into a category folder, switch sounds on/off, or add a free `FREESOUND_API_KEY` to `.env`
  to search and download public-domain (CC0) sounds from Freesound.
- **Send to CapCut** (per clip or all): writes a new CapCut desktop project "Clipper - <title>" with the reframed
  clip, one caption layer per word (active word highlighted), the hook title and the SFX on their own audio track —
  so you can restyle, swap sounds or add CapCut effects before exporting. Turn on "Also make an editable CapCut
  project" in Settings to do this for every render.
- CapCut can stay open: it notices the new project folder by itself within a few seconds (Clipper builds the
  project in `Projects\clipper-staging` and moves it in at once). Only if it doesn't, the dashboard shows
  **Add to CapCut** — close CapCut fully (tray icon → Exit) and press it.
- Safety: Clipper only creates new project folders, never edits your existing drafts. It edits CapCut's project
  list only while CapCut is closed, only to add or de-duplicate its own "Clipper - …" entries, and backs the list
  up first (`root_meta_info.clipper-original.json` = before Clipper ever touched it, `…clipper-backup.json` = last).

## Live Clipper (Phase 5)
Open the **Live Clipper** tab, paste a channel link (Twitch, Kick or a YouTube live link) → **Start watching**.

- **Recording:** yt-dlp finds the live stream and ffmpeg copies it (no re-encode, almost no CPU) into 10-second pieces,
  keeping a rolling buffer (30 min / 60 min ≈ 0.8 GB at 720p / 2 h). Pieces are cut by the clock, so Twitch's
  stitched-in ads (which break the stream's timestamps) don't derail it. If the stream drops or goes offline, it keeps
  checking and resumes by itself. When you stop, the buffer is deleted; marked moments are kept.
- **Marks** — moments worth clipping:
  - *Twitch chat spikes*: reads chat anonymously (read-only, no login) and marks when messages per 5 s jump well above
    the usual rate, boosted by hype words (KEKW, LUL, W, 💀, ?, …). Looks back 25 s, because chat reacts late.
  - *Loudness spikes*: sudden loud seconds in the stream audio (screams, hype). For Kick / YouTube, which have no chat
    reader yet. Leave it off for music streams.
  - *Clip that* (button or the **C** key): marks the last 30 seconds by hand.
  - Sensitivity: Low / Normal / High. Marks close together merge into one.
- Each mark is cut out as soon as it's recorded, with a preview. **Make clip** sends it to the Clip Engine
  (transcribe → hook title → 9:16 face-tracked render with captions + SFX); **Auto** mode does that for every mark.
  The finished clip shows up in the Clip Engine's Recent list and in `Videos\Clipper Exports`.
- At most 2 streams at once (this laptop). Sessions live in `workspace\live\`.

## Analytics (Phase 6)
The **Analytics** tab tracks how your posted clips do — like a social media manager.

- **Accounts:** add your YouTube channel or TikTok profile. Clipper reads the last 30 posts (public numbers via yt-dlp —
  no login, no API keys) and keeps adding new ones. Link the account to the campaign its clips are for.
- **Single posts:** paste any YouTube / TikTok link. Instagram and Facebook can't be read without a login: add the link and
  press **Enter #** to type views / likes / comments in yourself.
- Every refresh saves a snapshot, so you see growth (trend line, views gained in the last 24 h, views per day, engagement
  = likes + comments + shares ÷ views). It refreshes every 3 hours while Clipper is open, or press **Refresh now**.
  Posts older than 120 days stop being checked.
- **Earnings estimate** per post and per campaign = views ÷ 1000 × CPM, capped at the campaign's max per clip (campaign
  data comes from Whop Scout). Only approved views get paid, so treat it as an upper bound.
- **What's working:** median views by clip length, platform, hook style (question / number / story / statement) and
  posting time, plus your top posts. Small groups aren't proof yet.
- **Manager report** (needs the API key): Claude reads all your numbers and writes what's working, what isn't, what to
  replicate, 5 clips to make next, a posting schedule and the next steps.
- **Replicate my top posts:** sends your best 8 posts to the Style Lab, which builds a style from them — then
  *Clip with this style* makes new clips the same way.
- Data lives in `workspace\analytics\data.json`.

## Clipper 2.0: sounds, editing, inspiration, AI helpers
- **Sounds tab:** search MyInstants (meme / brainrot) and Freesound (CC0, needs a free Freesound key), one-click
  packs (Meme, Brainrot, Editing essentials), 15 categories (whoosh, boom, meme, brainrot, cash, glitch…), your own
  files by drag and drop. **Music:** free CC0 tracks or your own files, sorted by mood; ducked under the voice.
- **Editing effects** (Settings → Editing / Sound): zoom punch-ins, jump cuts, flashes, progress bar, 7 caption
  presets (Beast, Karaoke, Boxed…), SFX density from *light* to *brainrot*, background music volume and mood.
- **Format Copier:** measures the edit of example clips (zooms, shakes, flashes, jump cuts, SFX hits, music) and
  turns it into an editable recipe.
- **Inspiration tab:** YouTube Shorts by topic/hashtag, a creator's top clips (YouTube / TikTok) or pasted links,
  with outlier badges (3×+ the usual views). Pick posts → *Copy this format* or save them to a board.
- **Better moments:** the picker also listens for loud/high-energy lines and dramatic pauses, picks SFX + a music
  mood per clip, and takes a *Looking for* instruction ("funniest roasts"). **Moment Hunter** finds more clips like
  that in a video you already processed.
- **AI Helpers tab:** Hook Writer, Post Writer (TikTok / Reels / YouTube A/B titles + tags), Edit Doctor (watches a
  rendered clip and applies better settings), Moment Hunter, Campaign Matcher, Trend Scout and Clip Coach (chat).
  Each clip card has a ✨ AI button that opens them for that clip.

## Style Lab: break down an edit
Paste one or more example links and press **Break it down**. Each video gets an **Edit timeline**:
- the video player, with lanes under it: **Shots** (every cut / white flash / whip pan / blur / glitch / fade),
  **Text** (on-screen captions and titles), **Sounds** (sound-effect hits; a green glow means it matches a sound
  in your library, hover to see which), **Music** (background-music level over time, the beat grid and where it
  drops or kicks in), **Speech** (the words) and **Zoom** (punch-ins), plus a thumbnail strip.
- click any marker, thumbnail or step to jump the video there. While it plays, a red playhead moves across the
  lanes and the current step lights up.
- **Music** (genre and mood, BPM, how many cuts land on the beat, how to set it up), **Text style** (fonts, colours,
  animation) and **Do this with your clip** (a checklist).
- **Step by step:** every beat of the edit with what's on screen, the exact text, the transition in, effects,
  sounds with their seconds, and the CapCut steps to rebuild it. **Copy guide** puts it all on the clipboard.

The kick drum of the music is told apart from sound effects (hits on the beat grid are the music).
Styles made before this update: open **Auto-apply to my clips** → **Re-measure** to build the timeline.

### Auto-apply to my clips
Under the timeline, the style also keeps the settings Clipper applies when you clip with it:
- **Colour grade:** brightness, contrast, black/white points, saturation and white balance. White balance is
  read from neutral pixels only, so a red shirt doesn't count as a warm grade. Every clip you render is
  matched to that look (*Colour grade match* slider: 0 = original colours, 1 = full match).
- **Transitions:** each scene change and how it's done (cut, white flash, whip pan, blur, glitch, dip to
  black) and how often. Clipper puts the main transition type on your clips at the same pace.
- **Transition sounds:** whether a sound lands on each transition, and what kind (whoosh / boom / pop).
- Zoom punch-ins, flashes, sound-effect density, music bed and pause tightness (as before).

The **Blueprint** card shows the top reference's timeline (every transition with its time and sound), the
look in words, and rough CapCut *Adjust* values to get the same grade by hand. Claude's *edit notes* list
what still has to be done by hand in CapCut (stickers, slow-mo, one section with a different grade), with
timestamps. Styles made before this update: press **Re-measure** to add the grade and transitions.

## Clipper 2.1: autopilot + polish
- **Today tab:** daily goal (Settings → daily goal), streak, this week's posts, tracked earnings, and an inbox of
  clips the Auto-Clipper made in the last 7 days. Press **Mark posted** on a clip card to count it.
- **Auto-Clipper:** watch a YouTube channel or Twitch VODs page with a style, an optional campaign and a *Looking
  for* instruction. Every few hours (Settings → auto check hours) it clips new uploads (videos of 3 min or more, up to
  2 per check). Older uploads are skipped when you add a channel; **Check now** clips the newest one straight away.
- **Caption fixer:** ✏ Captions on a clip card. Click words to fix spelling, empty a word to delete it, or let
  **AI fix** correct names and slang. Save, or save and re-render.
- **Rule Checker** (AI Helpers): checks a clip against its linked campaign's rules (length, required tags,
  swearing…). Open the campaign's *Details* in Whop Scout first so the full rules are saved.
- **A/B hooks:** in Hook Writer, tick 2–4 hooks and press *Render A/B* to get `01A`, `01B`… versions of the clip.
- **Emoji pops:** 😂💀🤯💰 overlays on the SFX hits (Settings → Editing; *auto* turns on for heavy/brainrot SFX).
- **Split-screen:** layout *split* (or *auto* when two people sit far apart) stacks both speakers top and bottom.
- YouTube auto-upload was left out on purpose: Google keeps videos from unaudited API apps private, and every friend
  would need their own Google Cloud app.

## Connecting Claude (free with a Claude plan)
**Settings → AI → Sign in with my Claude plan** uses Claude Code (bundled with the Claude desktop app) signed in with
your Pro/Max plan, so no API credits are needed; requests count toward your plan's usage limits. In the sign-in
window, authorize in the browser, then paste the code it shows (all of it, including the # in the middle) and press
Enter. Each friend signs in with their own account. An API key (below) is used instead when one is set.

## API keys
Add keys in **Settings → Keys** (saved to `.env`, never shown again):
- **Anthropic** – AI moment picking, Format Copier profiles and all AI Helpers (Claude Opus 5.5, a few cents per
  video). Without it, offline versions are used where possible.
- **Freesound** (free at freesound.org/apiv2/apply) – Freesound search for SFX and music.

## Command line
```
.venv\Scripts\python cli.py "C:\path\video.mp4" --clips 5 --min 20 --max 45
.venv\Scripts\python cli.py https://www.youtube.com/watch?v=... --analyze-only
```

## How it works
| Step | File | Tech |
|---|---|---|
| Download / import | `clipper/media.py` | yt-dlp, ffmpeg |
| Transcribe (word timestamps) | `clipper/transcribe.py` | faster-whisper (CPU, int8) |
| Pick moments | `clipper/moments.py` | Claude API (structured JSON) or offline heuristic |
| 9:16 reframe | `clipper/reframe.py` | OpenCV YuNet face detection → smoothed crop path → ffmpeg `sendcmd` |
| Captions + hook title | `clipper/captions.py` | ASS subtitles, word-by-word highlight |
| Encode | `clipper/render.py` | ffmpeg, Intel Quick Sync (falls back to x264), loudness -14 LUFS |
| Dashboard | `app.py`, `static/` | FastAPI + vanilla JS |

Framing modes (Settings): **Auto** follows the face when one is visible ≥35% of the clip, otherwise uses
blur-fit (whole frame over a blurred background). Speed on this laptop: transcription ≈ 1/4 of video length
with the `base` model; rendering ≈ 1× clip length.

## Sharing with friends
Every person runs their own copy, with their own channels, logins and key. Nothing is shared between copies.

1. Double-click **`make_share_copy.bat`**. It makes two files on your Desktop, both **without** your API key
   (`.env`), your Whop / Content Rewards login (`browser_profile`), your clips, live sessions, linked channels and
   analytics (`workspace`), your settings or your sound / music / B-roll libraries:
   - **`Clipper Setup.bat`**: one file. Your friend double-clicks it and that's it: it unpacks Clipper to
     `C:\Users\<them>\Clipper` (outside OneDrive) and runs the installer. A newer Setup file updates their copy
     and keeps their clips, settings and logins.
   - **`Clipper.zip`**: backup for apps that won't send a .bat: Extract All, then `Install Clipper.bat`.
   Gmail blocks both: send via Google Drive, Discord or WhatsApp.
2. The installer gets Python 3.12 (winget, or python.org if winget is missing) and FFmpeg (winget, or a direct
   download into `Clipper\ffmpeg`), installs Clipper's packages, makes a **Clipper** desktop + Start-menu icon and
   opens the app. SmartScreen may ask once ("More info" → "Run anyway"). First run ≈ 5–15 min. Running it again
   repairs a broken install.
3. In their copy they sign in to AI with their own Claude plan (Settings → AI) or own API key, sign in to Content
   Rewards in Whop Scout, and link their own channels in **Analytics → Your channels**. `START HERE.txt` in the zip
   walks them through it.

## Roadmap
~~Phase 2 Style Lab~~ · ~~Phase 3 Whop Scout~~ · ~~Phase 4 CapCut Bridge + SFX~~ · ~~Phase 5 Live Clipper~~ · ~~Phase 6 Analytics~~ — all planned phases done.

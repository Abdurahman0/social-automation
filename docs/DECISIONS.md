# Decisions

Decisions taken for the owner (laws in CLAUDE.md; tasks in docs/TASK_01_BUILD.md and docs/TASK_02_OWNER_VOICE.md).
Each can be changed; the config line or file is named.

## Product flow
- **One pipeline per video:** idea → Approval 1 (full transcript + "what this video is about") → the owner records the
  voice → render → quality gate → Approval 2 (video + both covers + title/caption/hashtags) → both platforms.
- **Approval 1 Regenerate = a new idea** (the old topic is excluded); **Edit = the same idea rewritten** from the
  owner's note. **Approval 2 Regenerate = new images, same voice**; **Approval 2 Edit = new title/caption/hashtags/
  visuals, same voice** (changing the words needs a new recording, which the owner can send any time before approving).
- **Reject asks for an optional reason**, stored as a lesson that feeds the next prompts.
- `final_check = true` by default; with `false` the script approval plus a passed quality gate schedules the post.
- **One idea in the pipeline at a time:** a new idea is proposed automatically when nothing is active and the next
  free slot is within `schedule.propose_lead_hours` (30 h). `/new [topic]` proposes at once.
- **Slot:** each video holds the next free slot (19:00 Tashkent daily). If it is not ready at that time it quietly
  moves to the next free slot. "Post now" bypasses the slot.

## Owner's voice (law 14, Task 02)
- **No TTS in real videos.** Kokoro is only a dev dependency that makes `tests/fixtures/sample_voice_*.wav`.
- **Cleanup chain:** silence trim at both ends → highpass 80 Hz / lowpass 12 kHz → `afftdn` light denoise →
  two-pass `loudnorm` to −14 LUFS, −1.5 dBTP. No pitch or other effects.
- **Transcription:** faster-whisper `base`, int8 on CPU (~150 MB model, a few seconds per 40 s clip). The audio is
  decoded by our own ffmpeg (faster-whisper's PyAV path broke with the installed PyAV). Captions come from the
  transcription of the *cleaned* file that goes into the video, so they are in sync by construction; the gate still
  measures it.
- **Comparison:** word alignment (difflib) against the approved script. Ask the owner when coverage < 75 %, a run of
  6+ script words is missing, or the take is longer than 59 s / shorter than 3 s. "Continue" with a slightly long
  take speeds it up at most 1.15× (atempo, pitch kept); longer takes must be re-recorded.
- **Routing:** exactly one video waiting → assigned automatically; otherwise buttons (newest first) plus
  "make a new video from this voice". The newest voice wins and supersedes older renders/approvals.
- **Reminder:** one reminder ~3 h before the slot, ever, per video; then quiet slot moves.

## Content
- Claude Code CLI, account 1 (`~/.claude`), `--safe-mode --effort medium`, empty sandbox, only WebSearch allowed for the
  idea step (facts are checked), no API key (law 8). Usage ledger + one pause on a usage limit with the reopen time in
  Tashkent time (copied from ytauto, single account).
- Niche/style/audience/length are config values; the prompts are built from them (`socialauto/content.py`).
- Scripts are written to be read aloud (no symbols, short sentences) and are self-checked (word count, length,
  hashtags, readability) with one corrective redraft; failures become lessons.

## Visuals and render
- Free Pollinations images (no key, ~1 image / 45 s per IP, badge cropped), Ken Burns moves + crossfades (ytauto
  pipeline), captions burned in with the spoken word highlighted, synthesized ambient music bed (or files in
  `assets/music/`), voice ducking, −14 LUFS. Video length = voice length + 0.9 s.
- Covers: YouTube 1280×720 (blurred background + framed vertical scene + headline), Instagram 1080×1920 with the
  headline inside the centre square (the feed's 1:1 crop).
- **Quality gate** (all must pass): format, duration, loudness, true peak, voice not clipped/too quiet, caption sync
  (cross-correlation of the clean voice vs the video's audio, ±80 ms), captions on speech, no black frames, cover
  sizes/bytes, headline size, headline contrast ≥ 4.5:1 on the real background, Instagram safe zone. A failed gate
  re-renders with new images (max 3 tries) and records lessons.

## Posting
- Each platform is its own durable job with exponential back-off; one failing never blocks the other.
- **YouTube:** private + `publishAt` for future slots, public for "Post now"; hidden marker tag searched before any
  upload (no duplicates); custom thumbnail after processing (a refusal, e.g. unverified channel, is logged, the post
  continues); a later check confirms the video is public, then the link is sent.
- **Instagram:** official Graph API (Facebook Login) v27.0, Reels container → poll `status_code` → `media_publish` →
  permalink. The public video URL comes from a free Cloudflare quick tunnel serving only that post's two files under
  random paths, torn down right after (tested live: 200 while open, 530 after). Duplicate guard: stored container/
  media id + exact-caption check of recent posts. Publishing limit read from `content_publishing_limit` (50/24 h).
- Tokens: long-lived user token auto-refreshed when < 10 days remain; calls use the non-expiring Page token.
- **Law 4:** posts carry the approval's mode; a dry-run approval meeting live clients is cancelled and re-asked.
- **Law 5:** Telegram gets only approvals, the voice request/reminder/check, posted links and must-act alerts (auth
  expired, limits with the reopen time in Tashkent time — at most once a day per problem). Everything else is logged.

## Analytics + dashboard
- Totals every 30 min (≈3 YouTube quota units), reports every 6 h (YouTube Analytics day + per-video + retention;
  Instagram day insights). Metric names per the 2026 docs (`views`, not the removed `impressions`/`plays`).
- Daily snapshots (one row per platform per Tashkent day) make history charts work where APIs only give totals;
  where the platform reports day values those win, and unreported newest days stay empty (no guesses).
- Engagement = (likes + comments + shares + saves) / views. Growth = now − snapshot N days ago (shown "—" until that
  much history exists).
- FastAPI + hand-written HTML/CSS/JS (no build step, ~60 MB RAM). HMAC-signed HttpOnly SameSite=Strict cookie, login
  rate limit. Dark theme; platform colours validated for colour-blind safety (YouTube #e66767, Instagram #9085e9).
  Handmade date-range picker, select and checkbox. Before accounts are connected: connect cards with steps, no numbers.
- Visual QA: `scripts/screenshots.py` (Playwright, installed Chrome, one worker, memory-capped) checks phone/tablet/
  desktop for horizontal overflow, overlapping cards, console errors and text contrast. Layout-test screenshots use a
  temporary fixture database and are stored separately (`proof/layout-test/`); the real dashboard never shows fixture
  data.

## Operations
- Two systemd **user** units (`social-automation.service` capped at 3 GB, `social-automation-web.service` at 600 MB).
- SQLite (WAL) in `data/`; jobs and outbox are durable; on start, running jobs are re-queued and any video whose next
  step was lost is resumed.
- Secrets only in `.env` and `secrets/` (chmod 600, gitignored); logs redact Telegram/Google/Meta tokens.

## Task 04 — the owner's reel flow (default pipeline, `flow = "owner_reel"`)
- **Kept:** Telegram approvals with versioned buttons, the owner's voice intake, the analytics site, dry-run, lessons.
  The earlier English "facts" flow (AI images, FFmpeg montage, direct posting) stays selectable with `flow = "facts"`;
  the test suite keeps covering it.
- **Research:** Buffer statistics (personal API key; averages of views/shares/comments/averageTimeWatched) + Claude with
  WebSearch/WebFetch. Topics are kept only when in scope (water/wastewater word list), sourced (every fact has an http
  source) and not similar to the last 30 posts or earlier research files (token overlap ≥ 0.5 = duplicate).
  `research/<date>-<topic>.md`, 3–5 topics strongest first; the owner picks one (or "boshqa mavzular").
- **Script:** 8 parts (hook · lead · body1 · loop1 · body2 · loop2 · body3 · cta), 45–60 s at 2.2 words/s for Uzbek,
  `key_fact` must appear in the first 5 s of words, every listed term must be followed by "ya'ni" within ~140
  characters. One corrective redraft; failures become lessons. The owner can paste a full edited script (≥ 40 words
  = replacement, split by labels or blank lines, else Claude splits it without changing words).
- **B-roll:** real footage/photos only. Wikimedia Commons (no key; CC0/PD/CC BY/CC BY-SA only, NC/ND refused) and Pexels
  / Pixabay when their free keys are set. Titles that suggest animation/3D/maps/illustrations are refused. Mixkit has no
  API (not scraped); UzA needs permission (not used). Source + licence per clip in `broll/sources.json` + SOURCES.md.
  Work folder `~/MediaBuffer/_work/<date>-<topic>/` (configurable, outside cloud-synced folders).
- **Design:** Remotion 4 composition (`remotion/`): real media with slow moves, infographic card, title at the top,
  subtitles at eye level with the current word highlighted. Text boxes are computed in Python (`reel/layout.py`) and
  passed to Remotion, so the safe-zone check (nothing in the bottom 20 %, nothing under the 150 px right-side buttons,
  subtitles centred at 45–68 % height) measures exactly what is drawn. Remotion renders silent (concurrency 2, 3 GB
  cap); ffmpeg muxes the audio.
- **STT + alignment:** NavaiSTT v1 was withdrawn by its author; its successor **rubaiSTT v2** (Whisper-medium for Uzbek,
  Apache-2.0, WER ~17 %) runs locally as a CTranslate2 int8 build through faster-whisper. The voice is split at pauses
  (silencedetect, ≤ 25 s chunks), transcribed with word timestamps, and aligned to the approved script (Cyrillic →
  Latin, apostrophes unified, word-level sequence alignment, interpolation by word length). The MMS forced aligner was
  rejected (CC-BY-NC weights); wav2vec2-uz CTC aligners need PyTorch (~2 GB RAM) — not worth it since the text is known.
- **Voice chain:** trim → highpass 80 Hz → light denoise → compressor (−20 dB, 3:1) → loudnorm; music ducks under the
  voice (sidechain); final −14 LUFS.
- **Versions:** `exports/<date>-<topic>_vN.mp4`; N comes from existing files and a marker, so a number is never reused.
- **Checklist:** `docs/reel-mistakes-checklist.md` = fixed rules + lessons, rewritten on every render; checked before
  (script rules, B-roll licences/realness, safe zones, text fit, voice length/coverage) and after (format, loudness,
  peak, sync, black frames, and the 8 section-boundary frames: not black/flat/blurry). A failure re-renders (new
  version) and is recorded as a lesson.
- **Fixes:** the owner's fix note (text, or a voice note transcribed with rubaiSTT) → Claude turns it into a plan (new
  B-roll words / infographic / title / subtitle spelling per part) → only those parts get new footage → `_v(N+1)`.
- **Cover:** never made by the bot in this flow; after approval the bot asks for it in Telegram.
- **Publishing:** `reels/<date>-<topic>/` (video, cover, research, script, sources) committed with `git commit -- <paths>`
  (never sweeps other changes), Git LFS for files > 50 MB (`bin/git-lfs`), pushed to `main` only when a remote exists
  (no force). Buffer drafts (`createPost`, `saveToDraft: true`, `mode: addToQueue`, no `dueAt`) for Instagram (reel),
  YouTube (title, category 27) and LinkedIn; captions in the owner's style (style file learned from previous Buffer
  posts). Buffer fetches the video from a temporary Cloudflare quick-tunnel URL. While `dry_run` is on, drafts go to
  `data/dryrun_posts.json` only. Direct YouTube/Instagram posting stays as a fallback (`publish_direct = false`).
- **Live + story:** every 15 min the bot checks Buffer for the Instagram draft becoming `sent` (with `externalLink`).
  Then a Buffer story draft (the cover image, the link in the reminder sticker field — Buffer has no link-sticker field
  and Instagram's API cannot publish link stickers) and a Telegram message with the image, link and one-line
  instructions; "Storyni joyladim" closes the reel.
- **Naming:** everything is named by the publish date; when it changes (a quiet slot move) `rename_all` moves the work
  folder, all exports, the research file and the `reels/` folder (git mv when tracked) and the YouTube draft title is
  edited in Buffer.
- **Demo voice:** Kokoro has no Uzbek voice; the demo's stand-in narration is made with the espeak-ng library's Uzbek
  voice (`scripts/make_test_voice_uz.py`, saved as `tests/fixtures/sample_voice_*.wav`). Real reels use only the owner's
  recordings.

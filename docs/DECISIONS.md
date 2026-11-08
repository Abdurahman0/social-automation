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

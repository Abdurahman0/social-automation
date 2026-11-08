# Social Automation

One Telegram bot that makes short vertical reels **with the owner's own voice** about **water and wastewater** (Uzbek by
default), gets the owner's approval at every owner step, and prepares each approved reel for **Instagram, YouTube and
LinkedIn as Buffer drafts** (the owner schedules them). A local website shows live statistics and the pipeline.

## The owner's reel flow (default, `flow = "owner_reel"`)

| # | Stage | Bot does | You do (Telegram) |
|---|---|---|---|
| 1 | Tadqiqot va mavzu | Buffer stats → what format works; latest Uzbekistan + world water news (every number sourced); dedupe vs last 30 posts; `research/<date>-<topic>.md` | pick a topic (or "boshqa mavzular") |
| 2 | Ssenariy va ovoz | 8-part Uzbek script (hook · lead · body · loop · body · loop · body · CTA), 45–60 s, fact in the first 5 s, "ya'ni" after every term | edit (note or pasted full script) / approve; record and send the voice |
| 3 | B-roll va dizayn | real licensed footage/photos (Wikimedia Commons; Pexels/Pixabay with free keys), sources + licences recorded; Remotion layout inside IG safe zones | — |
| 4 | Ovoz va montaj | rubaiSTT (NavaiSTT v2) + alignment to the script, voice chain (highpass 80 Hz, compressor), ducked music, −14 LUFS, `exports/<date>-<topic>_vN.mp4`, checklist before/after + 8 section frames | watch; send fixes (text or voice note → `_v(N+1)`) or approve |
| 5 | Tasdiq va joylash | `reels/<date>-<topic>/` in git (LFS > 50 MB), Buffer drafts with captions in your style | send the cover; approve & schedule in Buffer |
| 6 | Efirdan keyin | detects "live", story draft (cover + link reminder) | publish the story |

Everything is named by the publish date and renamed if it changes. The earlier English facts flow (AI images, direct
YouTube/Instagram posting) is still available with `flow = "facts"` in `config.toml`.

Laws: [CLAUDE.md](CLAUDE.md) · owner steps: [docs/OWNER_TODO.md](docs/OWNER_TODO.md) (Uzbek) ·
decisions: [docs/DECISIONS.md](docs/DECISIONS.md) · proof: [proof/REPORT.md](proof/REPORT.md)

## How it works

```
Claude (CLI, account 1) ── idea + full script
        │
Telegram Approval 1 ── transcript + "what this video is about"   [✅ Approve] [🔄 Regenerate] [✏️ Edit] [❌ Reject]
        │ approve
"Ovoz kutilmoqda" ── the owner reads the transcript and sends a voice message / audio / video (≤ 20 MB)
        │
ffmpeg cleanup (trim, denoise, −14 LUFS) → faster-whisper word timestamps → compare with the script
        │                                              (big gap / too long → [▶️ Continue] [🎙 Re-record])
render 1080×1920: free images, captions from the spoken words, music under the voice; 2 covers
        │
quality gate (format, duration, loudness, clipping, caption sync, black frames, cover readability)
        │
Telegram Approval 2 ── video + YouTube cover + Reels cover + title/caption/hashtags
        │                               [✅ Approve (slot)] [🚀 Post now] [🔄 Regenerate] [✏️ Edit] [❌ Reject]
YouTube (private + publishAt → verified public)   +   Instagram Reel (Graph API via a temporary Cloudflare link)
        │
Telegram: both links
```

Default niche: "surprising facts & mini-stories", English, 30–45 s, one video a day at 19:00 Tashkent
(`config.toml`). `dry_run = true` until the owner connects the accounts and switches it off: "posts" then go to
`data/dryrun_posts.json`.

## Dashboard sections

Umumiy (overview) · Videolar · Tahlil (insights) · Jarayon (pipeline, incl. "Ovoz kutilmoqda") ·
**Ko'nikmalar** — the Claude skills installed for account 1 (personal, project and plugin skills/commands, how to call
each, search; read-only, names/descriptions only) · **GitHub** — whether a remote is connected, what the next push
sends (unpushed commits and uncommitted files by category), what never leaves this computer (from `.gitignore`), and
the recent history (read-only git; credentials stripped; never fetches or pushes). Dark and light themes (toggle).

## Setup

```bash
cd ~/Desktop/social-automation
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt   # + requirements-dev.txt for tests/demo
cp .env.example .env && chmod 600 .env                               # fill in: see docs/OWNER_TODO.md
scripts/install_cloudflared.sh                                       # free quick-tunnel binary into ./bin
scripts/install_git_lfs.sh                                           # Git LFS into ./bin (reels > 50 MB)
(cd remotion && npm install && npx remotion browser ensure)          # Remotion + its headless Chrome
.venv/bin/python -m socialauto check                                 # what is configured / missing
scripts/install_services.sh                                          # systemd user units: bot + website
```

Models: rubaiSTT (Uzbek Whisper-medium, int8 CTranslate2 build, ~775 MB) goes to `models/rubaistt-medium-int8-ct2/`:
`.venv/bin/python -c "from huggingface_hub import snapshot_download as s; s('Mavlyudabegim/rubaistt-medium-int8-ct2', local_dir='models/rubaistt-medium-int8-ct2')"`.
faster-whisper `base` (facts flow) downloads itself into `models/whisper/`. Kokoro (English) and espeak-ng (Uzbek)
only make test voice fixtures.

## Commands

| Where | Command | What |
|---|---|---|
| Telegram | `/new [topic]` | propose a video now |
| | `/queue` · `/status` | pipeline with the "Ovoz kutilmoqda" stage · mode, accounts, Claude, counts |
| | `/stats` | short statistics + dashboard link |
| | `/pause` · `/resume` | stop / continue all automatic work |
| | `/lessons` · `/usage` | what the bot learned from its mistakes · Claude usage |
| Terminal | `python -m socialauto run` / `web` | the bot service / the dashboard (http://localhost:8090) |
| | `python -m socialauto youtube-auth` / `instagram-connect` | connect the accounts (once) |
| | `python -m socialauto refresh-analytics` | fetch statistics now |

## Layout

```
socialauto/
  config.py db.py jobs.py outbox.py store.py      settings, SQLite schema, durable jobs/outbox, pipeline records
  claude_client.py claude_budget.py lessons.py    Claude CLI (sandboxed), usage ledger + limit pause, lessons
  content.py                                      niche-driven prompts, script checks (facts flow)
  reel/   flow.py research.py writer.py script.py broll.py align.py layout.py render.py checklist.py
          publish.py buffer.py naming.py           the owner's reel flow (Task 04)
  voice.py                                        owner's voice: intake, cleanup, Whisper, script comparison
  video/  render.py captions.py thumbnails.py quality.py ffmpeg.py images.py audio.py
  publishing/  youtube.py instagram.py tunnel.py publisher.py slots.py dryrun.py
  analytics/   collector.py metrics.py summary.py
  workflow.py scheduler.py telegram_bot.py app.py __main__.py
  web/  server.py skills.py repo.py static/ (index.html, app.css, app.js — no build step)
remotion/ src/Reel.tsx (Remotion composition) package.json
scripts/  demo.py demo_reel.py screenshots.py make_test_voice.py make_test_voice_uz.py install_services.sh
          install_cloudflared.sh install_git_lfs.sh
systemd/  social-automation.service social-automation-web.service
tests/    pytest suite (fixtures: tests/fixtures/sample_voice_*.wav — Kokoro test clips only)
```

## Tests and proof

Heavy commands always run memory-capped (law 9):

```bash
CAP="systemd-run --user --scope -q -p MemoryMax=3G -p MemorySwapMax=1G -p OOMPolicy=continue --"
$CAP .venv/bin/pytest -q                       # tests: approvals, voice, posting, scheduling, quality, analytics, dashboard, skills, repo, reel flow
$CAP .venv/bin/python scripts/demo_reel.py     # the owner's reel flow, real end-to-end dry run → proof/reel/
$CAP .venv/bin/python scripts/demo.py          # the facts flow dry run → proof/
$CAP .venv/bin/python scripts/screenshots.py   # dashboard on phone/tablet/desktop + layout check → proof/
```

## Safety

- Nothing is posted without the owner's Approve; dry-run approvals never authorize a real post.
- Secrets live only in `.env` and `secrets/` (chmod 600, gitignored); logs redact tokens; Claude calls run in an empty
  sandbox with no access to them.
- Official APIs only (YouTube Data/Analytics, Instagram Graph). No passwords, no unofficial Instagram APIs.

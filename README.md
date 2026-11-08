# Social Automation

One Telegram bot that makes short vertical reels **with the owner's own voice** about **water and wastewater** (Uzbek by
default), asks the owner at every owner step, and prepares each approved reel as **Buffer drafts** for Instagram,
YouTube and LinkedIn. A local website shows live statistics and the pipeline.

**Two owner laws shape everything** ([CLAUDE.md](CLAUDE.md) 15 and 16):
- the bot **never publishes or schedules anything** — it only creates Buffer drafts and a story draft; you approve and
  schedule in Buffer and publish the story yourself ("Buffer'da qoralama tayyor — tasdiqlab rejalashtirish sizda");
- the bot **never makes a cover** — it asks for yours and uses it as is.

Owner steps: [docs/OWNER_TODO.md](docs/OWNER_TODO.md) (Uzbek) · decisions: [docs/DECISIONS.md](docs/DECISIONS.md) ·
proof: [proof/REPORT.md](proof/REPORT.md), [proof/TASK_05_REPORT.md](proof/TASK_05_REPORT.md)

## The flow

| # | Stage | Bot does | You do (Telegram) |
|---|---|---|---|
| 1 | Tadqiqot va mavzu | Buffer stats → what format works; latest Uzbekistan + world water news (every number sourced); dedupe vs last 30 posts; `research/<date>-<topic>.md` | pick a topic (or "boshqa mavzular") |
| 2 | Ssenariy va ovoz | 8-part Uzbek script (hook · lead · body · loop · body · loop · body · CTA), 45–60 s, fact in the first 5 s, "ya'ni" after every term | edit (note or pasted full script) / approve; record and send the voice |
| 3 | B-roll va dizayn | real licensed footage/photos (Wikimedia Commons; Pexels/Pixabay with free keys), sources + licences recorded; Remotion layout inside IG safe zones | — |
| 4 | Ovoz va montaj | rubaiSTT (NavaiSTT v2) + alignment to the script, voice chain (highpass 80 Hz, compressor), ducked music, −14 LUFS, `exports/<date>-<topic>_vN.mp4`, checklist before/after + 8 section frames | watch; send fixes (text or voice note → `_v(N+1)`) or approve |
| 5 | Tasdiq va Buffer | asks for your cover; `reels/<date>-<topic>/` in git (LFS > 50 MB); Buffer **drafts** with captions in your style | make and send the cover; approve & schedule in Buffer |
| 6 | Efirdan keyin | reads Buffer: has your scheduled post gone live? → story **draft** (your cover + link reminder) | publish the story |

Everything is named by the planned publish date and renamed if it changes. `dry_run = true` (default) means even the
Buffer drafts are only recorded in `data/dryrun_posts.json`.

## Dashboard (http://localhost:8090, password in `.env`)

Umumiy · Videolar · Tahlil (read-only statistics from YouTube/Instagram) · **Jarayon** (the six stages with
"Siz"/"Bot", version vN, the research with sources, B-roll sources, the checklist and the section frames) ·
**Ko'nikmalar** (Claude skills of account 1) · **GitHub** (what the next push sends, what never leaves the computer).
Dark and light themes.

## Setup

```bash
cd ~/Desktop/social-automation
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt   # + requirements-dev.txt for tests/demo
cp .env.example .env && chmod 600 .env                               # fill in: see docs/OWNER_TODO.md
scripts/install_cloudflared.sh                                       # temporary links for Buffer drafts (./bin)
scripts/install_git_lfs.sh                                           # Git LFS into ./bin (reels > 50 MB)
(cd remotion && npm install && npx remotion browser ensure)          # Remotion + its headless Chrome
.venv/bin/python -c "from huggingface_hub import snapshot_download as s; s('Mavlyudabegim/rubaistt-medium-int8-ct2', local_dir='models/rubaistt-medium-int8-ct2')"
.venv/bin/python -m socialauto check                                 # what is configured / missing
scripts/install_services.sh                                          # systemd user units: bot + website
```

## Commands

| Where | Command | What |
|---|---|---|
| Telegram | `/new [topic]` | start research now |
| | `/queue` · `/status` | the reels in the pipeline · mode, Buffer/statistics connections, Claude |
| | `/stats` | short statistics + dashboard link |
| | `/pause` · `/resume` | stop / continue all automatic work |
| | `/lessons` · `/usage` | what the bot learned from its mistakes · Claude usage |
| Terminal | `python -m socialauto run` / `web` | the bot service / the dashboard |
| | `python -m socialauto youtube-auth` / `instagram-connect` | connect read-only statistics (once) |
| | `python -m socialauto refresh-analytics` | fetch statistics now |

## Layout

```
socialauto/
  workflow.py                                     the flow (research → … → Buffer drafts → story draft)
  reel/   research.py writer.py script.py broll.py align.py layout.py render.py checklist.py
          publish.py buffer.py naming.py state.py the reel steps; buffer.py = drafts only
  platforms/ youtube.py instagram.py              READ-ONLY statistics clients
             tunnel.py dryrun.py                  temporary links for Buffer · the dry-run record
  voice.py                                        the owner's voice: intake, cleanup, script comparison
  video/  ffmpeg.py audio.py quality.py           ffmpeg helpers, music bed, sync/loudness measurements
  analytics/ collector.py metrics.py summary.py   statistics, daily snapshots, dashboard numbers
  config.py db.py jobs.py outbox.py store.py slots.py claude_client.py claude_budget.py lessons.py
  scheduler.py telegram_bot.py app.py __main__.py
  web/  server.py skills.py repo.py static/       the dashboard (no build step)
remotion/ src/Reel.tsx                            the Remotion composition
scripts/  demo_reel.py demo_common.py screenshots.py make_test_voice*.py install_*.sh
tests/    pytest (incl. tests/test_guards.py — laws 15 and 16)
```

## Tests and proof

Heavy commands always run memory-capped (law 9):

```bash
CAP="systemd-run --user --scope -q -p MemoryMax=3G -p MemorySwapMax=1G -p OOMPolicy=continue --"
$CAP .venv/bin/pytest -q                       # all tests, incl. the guard tests
PATH=$PWD/bin:$PATH $CAP .venv/bin/python scripts/demo_reel.py     # a full dry-run reel → proof/reel/
$CAP .venv/bin/python scripts/screenshots.py   # dashboard on phone/tablet/desktop + layout check → proof/
```

## Safety

- The bot cannot publish, upload or schedule: no such code exists (guard test), platform clients are read-only, every
  Buffer create is a draft.
- The bot never makes a cover; yours is used unchanged.
- Secrets live only in `.env` and `secrets/` (chmod 600, gitignored); logs redact tokens; Claude calls run in an empty
  sandbox with no access to them.

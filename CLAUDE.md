# Social Automation: project laws

A local service with ONE Telegram bot that makes short videos, gets the owner's approval, and posts each approved
video to BOTH YouTube and Instagram. A website shows live statistics and analytics for both channels.

## Owner laws (never break)
1. **Completion law:** finish every item fully. No stubs, TODOs, placeholders, fake data in the UI, or skipped
   parts. Check the spec item by item before calling it done. Only a real external gap may stay open (for example
   an account the owner still has to connect). It goes into `docs/OWNER_TODO.md` and is never faked.
2. **Owner time is scarce.** Decide sensible defaults yourself, finish end to end, ask only owner-only things,
   batched, in `docs/OWNER_TODO.md`.
3. **Approval first:** nothing is ever posted without the owner pressing Approve in Telegram.
4. **Safe by default:** `dry_run = true` until the owner connects real accounts and switches it off. Dry-run
   approvals never authorize a real post.
5. **Telegram is quiet:** the owner gets only approval requests, posted links, and alerts they must act on
   (auth expired, limit reached with the reopen time in Tashkent time). Errors go to logs.
6. **UI law (website + Telegram):** never show raw backend JSON, error codes, UUIDs or internal ids. Show names,
   titles, thumbnails, numbers. Beautiful, creative design. No scroll/layout bugs. Good on phone, tablet and
   desktop. Handmade date picker / select / checkbox controls (no raw browser ones).
7. **Secrets:** tokens and OAuth files live in `.env` and `secrets/` (gitignored, chmod 600). Never print,
   log, commit or send them.
8. **Free only:** no paid APIs or services without the owner's OK. Claude runs through the Claude Code
   subscription login (CLI), never an API key.
9. **Memory (7.4 GB machine):** wrap every heavy command (video render, browser, npm build, tests that render) in
   `systemd-run --user --scope -q -p MemoryMax=3G -p MemorySwapMax=1G -p OOMPolicy=continue -- <cmd>`.
   One dev server at a time. Run `free -h` first.
10. **Do not touch** `~/youtube-automation` (live bot), `~/telegram-ai-agent`, `~/.claude-youtube`. You may
    read `~/youtube-automation` and copy code from it into this repo.
11. **Lessons:** every failure and its fix is recorded (lessons store) and fed into later generation prompts so
    the same mistake is never repeated.
12. **Git:** commit in small steps with clear messages. No remote exists yet; when the owner gives a GitHub
    repo, push to main (never force-push).
13. Owner talks in Uzbek or English; Telegram texts to the owner are in Uzbek unless config says otherwise.
    Video content is in English (configurable).
14. **Owner's voice:** the narration is always the owner's own recording uploaded to the Telegram bot. Never
    TTS for real videos. Details: `docs/TASK_02_OWNER_VOICE.md`.

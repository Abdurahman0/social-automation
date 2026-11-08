# Hisobot: Social Automation (holat: Task 01–05)

**Holat:** loyiha sizning reel oqimingiz bo'yicha to'liq ishlaydi, **sinov rejimida (dry-run)**. Bot:
- **hech qachon o'zi joylamaydi yoki rejalashtirmaydi** — faqat Buffer qoralamalari va story qoralamasini tayyorlaydi;
  tasdiqlab rejalashtirish sizda (qonun 15);
- **muqova qilmaydi** — muqovani siz tayyorlaysiz, bot so'raydi va o'zgartirmasdan ishlatadi (qonun 16);
- ovoz — faqat sizning yozuvingiz (qonun 14).
Task 05 bo'yicha batafsil: `proof/TASK_05_REPORT.md`. Sizni kutayotgan ishlar: `docs/OWNER_TODO.md`.

## 1. Ishga tushirish
```
cd ~/Desktop/social-automation
.venv/bin/python -m socialauto check          # nima tayyor, nima yetishmaydi
scripts/install_services.sh                   # bot + sayt (sayt allaqachon ishlayapti)
# Sayt: http://localhost:8090   ·   Telegram: botga /help yozing
```
Testlar va demo (xotira cheklovi bilan):
```
systemd-run --user --scope -q -p MemoryMax=3G -p MemorySwapMax=1G -p OOMPolicy=continue -- .venv/bin/pytest -q
PATH=$PWD/bin:$PATH systemd-run --user --scope -q -p MemoryMax=3G -p MemorySwapMax=1G -p OOMPolicy=continue -- .venv/bin/python scripts/demo_reel.py
```

## 2. Task 04 — sizning reel oqimingiz (yagona oqim)

Bot endi sizning qo'lda qilgan oqimingiz bo'yicha ishlaydi: suv va oqova suv mavzusi, o'zbek tilida, haqiqiy B-roll,
Remotion montaj, sizning ovozingiz va muqovangiz, Buffer qoralamalari (bot hech narsani o'zi joylamaydi). «Men» qadamlarini bot qiladi, «Siz» qadamlari
Telegram'da bitta xabar va tugmalar bilan keladi. To'liq sinov (dry-run) natijalari: `proof/reel/`.

**Haqiqiy sinov natijasi** (`scripts/demo_reel.py`, `proof/reel/demo_log.txt`):
- Tadqiqot: Claude internetdan qidirib, 5 ta mavzu topdi, har bir raqam manbasi bilan
  (`proof/reel/2026-11-08-suv-qarzingiz-bormi-2027-yildan-elektr.md`). Birinchi mavzu tanlandi.
- Ssenariy: «Suv qarzi bo'lsa, elektr to'lovi cheklanadi», 8 qism, ~58 soniya, barcha qoidalar o'tdi (`proof/reel/script.md`).
- Ovoz: **sinov ovozi** (espeak-ng o'zbekcha, robotcha — faqat sinov uchun, `tests/fixtures/sample_voice_demo_uz.wav`).
  rubaiSTT (NavaiSTT v2) so'zlarning 83% ini matnga mosladi; yozuv 64 s bo'lgani uchun bot «Shu holicha davom etaymi?»
  deb so'radi (to'g'ri ishlash), «davom et» bosildi.
- B-roll: 8 ta haqiqiy rasm/video Wikimedia Commons'dan, har birining muallifi va litsenziyasi bilan (`proof/reel/SOURCES.md`).
- Remotion render: `proof/reel/2026-11-08-suv-qarzingiz-bormi-2027-yildan-elektr_v1.mp4` (1080×1920, 61,6 s, −14,1 LUFS,
  subtitr sinxroni 0 ms). Reel xatolari ro'yxati: **22/22 o'tdi** (`proof/reel/checklist_v1.json`), 8 ta bo'lim kadri
  `proof/reel/frames/`.
- Muqova: sinov rasmi (siz o'zingiz qilasiz). GitHub: `reels/2026-11-08-.../` ga commit qilindi, 61,8 MB video **Git LFS**
  orqali (`proof/reel/git_commit.txt`); repo ulanmagani uchun «kutilmoqda».
- Buffer: Instagram, YouTube, LinkedIn qoralamalari (sinov rejimida faqat yozib qo'yildi: `proof/reel/dryrun_posts.json`).
- Efirga chiqish sinov uchun qo'lda belgilandi → story qoralamasi va Telegram xabari keldi (`proof/reel/telegram_messages.md`).

### Har bir qadam → qayerda → test / isbot

| Oqim qadami | Kim | Qayerda (kod) | Test / isbot |
|---|---|---|---|
| Buffer'dan IG statistikasi (ko'rish, ulashish, izoh, o'rtacha tomosha) | Bot | `reel/buffer.py` (`sent_posts`, `metric_summary`), `workflow.py` `buffer_insight` | `tests/test_reel.py` (Buffer mock), OWNER_TODO 9 (kalit) |
| O'zbekiston suv/oqova suv yangiliklari, har raqam manbali | Bot | `reel/research.py`, `reel/writer.py` `research` (WebSearch) | `proof/reel/*-*.md` (tadqiqot fayli) |
| Oxirgi 30 post va oldingi tadqiqotlar bilan takrorlanmaslik, faqat suv mavzusi | Bot | `research.dedupe`, `earlier_research_titles` | `test_research_dedupe_against_last_30_posts` |
| `research/<sana>-....md`, 3–5 mavzu | Bot | `research.write_markdown` | `test_research_file_round_trip`, `proof/reel/` |
| Mavzu tanlash (tugmalar + «boshqa mavzular») | Siz | `telegram_bot.topic_message/topic_keyboard`, `workflow.topic_decision` | `test_full_owner_flow`, `proof/reel/telegram_messages.md` |
| 8 qismli ssenariy, 45–60 s, 5 s qoidasi, «ya'ni» qoidasi, o'zbekcha | Bot | `reel/script.py` (`problems`), `reel/writer.py` | `test_script_validator_*`, `proof/reel/script.md` |
| Ssenariyni tahrirlash (izoh yoki to'liq matn joylash) | Siz | `workflow.script_decision`, `script.parse_pasted` | `test_pasted_script_is_split_into_8_parts` |
| Ovoz yozib yuborish | Siz | `telegram_bot.handle_upload`, `workflow.route_voice` | `tests/test_voice.py` |
| Haqiqiy B-roll + manba/litsenziya yozuvi, multfilm/3D/AI yo'q | Bot | `reel/broll.py` | `test_broll_licence_and_realness_filter`, `test_collect_records_source_and_licence`, `proof/reel/SOURCES.md` |
| `work/<sana>-<mavzu>/` (sozlanadi, bulutdan tashqarida) | Bot | `config [reel] work_base`, `reel/naming.py` | `test_full_owner_flow` |
| Remotion: haqiqiy media + infografika, sarlavha tepada, subtitr ko'z darajasida | Bot | `remotion/src/Reel.tsx`, `reel/render.py` | `proof/reel/*_v1.mp4`, `proof/reel/frames/` |
| Xavfsiz zona tekshiruvi (pastki 20%, o'ng chet) | Bot | `reel/layout.py`, checklist | `test_safe_zone_check` |
| Pauzalarda bo'lish, NavaiSTT (rubaiSTT), matnga moslash | Bot | `reel/align.py` | `test_alignment_survives_mishearings_and_cyrillic`, `proof/reel/voice_alignment.json` |
| Ovoz: highpass 80 Hz, kompressor, musiqa pasayishi, −14 LUFS | Bot | `voice.clean(compressor=True)`, `video/ffmpeg.mix_audio` | checklist «Ovoz balandligi» |
| `exports/<sana>-<mavzu>_vN.mp4`, eski versiya o'chmaydi | Bot | `naming.Places.next_export` | `test_versions_never_overwrite` |
| Reel xatolari ro'yxati (oldin va keyin), 8 bo'lim kadri | Bot | `reel/checklist.py`, `docs/reel-mistakes-checklist.md` | `proof/reel/checklist_v*.json`, `proof/reel/frames/` |
| Videoni ko'rish, tuzatish (matn yoki ovozli xabar) → `_v(N+1)` | Siz | `workflow.video_decision/job_reel_fix/fix_from_voice` | `test_full_owner_flow` (v2), `test_voice_note_fix_on_finished_reel` |
| Muqova — siz tayyorlaysiz, bot so'raydi va o'zgartirmaydi | Siz | `workflow.receive_cover`, Telegram «Muqova kerak» | `test_full_owner_flow` |
| `reels/<sana>-<mavzu>/` GitHub'ga (50 MB+ → LFS), repo yo'q bo'lsa «kutilmoqda» | Bot | `reel/publish.publish_git`, `scripts/install_git_lfs.sh` | `test_publish_git_commits_only_reel_files`, `proof/reel/git_commit.txt` |
| Buffer qoralamalari IG/YT/LinkedIn, sizning uslubingizda | Bot | `reel/publish.create_drafts/learn_style/write_captions` | `test_buffer_draft_payloads_are_drafts_never_scheduled`, `proof/reel/dryrun_posts.json` |
| Buffer'da tasdiqlash va rejalashtirish | Siz | Telegram «Buffer'da qoralama tayyor — tasdiqlab rejalashtirish sizda» | `proof/reel/telegram_messages.md` |
| Efirga chiqqanini aniqlash → story qoralamasi (muqova + havola) | Bot | `workflow.check_live`, `publish.create_story_draft` | `test_story_step_draft_with_link_reminder`, `test_full_owner_flow` |
| Storyni joylash | Siz | Telegram «Storyni joylang» + «✅ Storyni joyladim» | `test_full_owner_flow` |
| Sana bo'yicha nomlash va sana o'zgarsa hammasini qayta nomlash | Bot | `naming.rename_all`, `workflow.set_publish_date` | `test_date_rename_moves_everything`, `test_publish_date_change_renames_everything` |
| Sayt: 6 bosqich, «Siz/Bot», vN, tadqiqot, B-roll manbalari, checklist, kadrlar | — | `web/server.py` (`/api/pipeline`, `/api/reels/{key}`), `web/static/app.js` | `proof/dashboard/pipeline_*.png`, `proof/dashboard/reel_*.png` |

## 3. Sayt: Ko'nikmalar va GitHub bo'limlari (Task 03)
- **Ko'nikmalar:** Claude akkauntingizdagi barcha ko'nikmalar (hozir 38 ta: 15 shaxsiy, 23 ta Caveman plagini) — oddiy
  nom, qisqa tavsif (bosilsa to'liq), qayerdan kelgani va qanday chaqiriladi (`/nom`). Qidiruv bor. Bot o'z ishida
  ko'nikma ishlatmaydi (Claude xavfsiz rejimda chaqiriladi) — sahifada shuni ochiq yozadi.
- **GitHub:** repo ulanganmi, keyingi yuklashda nima ketadi (turlari bo'yicha: Kod, Sayt, Hujjatlar, Testlar,
  Sozlamalar, Media), nima **hech qachon** yuklanmaydi (parollar, tokenlar, ovozlaringiz, jurnal, render fayllari —
  faqat so'z bilan, fayl nomlarisiz) va oxirgi o'zgarishlar tarixi.
- Sayt endi **yorug' va qorong'i** rejimda (tugma bilan almashtiriladi). Har ikki rejim telefon/planshet/kompyuterda
  avtomatik tekshirildi: barcha sahifalar — siljish, ustma-ust tushish va past kontrast yo'q.
- Sayt xizmati o'rnatildi va ishlayapti (kompyuter qayta yoqilsa ham). **Bot xizmati hali yoqilmadi:** `.env` dagi
  `TELEGRAM_BOT_TOKEN` va `TELEGRAM_ALLOWED_USER_IDS` bo'sh turibdi. Ularni to'ldirib, `scripts/install_services.sh`
  ni qayta ishga tushiring.


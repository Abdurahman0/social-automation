# Hisobot: Social Automation (Task 01 + Task 02)

**Holat:** loyiha to'liq qurildi va **sinov rejimida (dry-run)** boshidan oxirigacha ishlaydi. Faqat sizning
hisoblaringiz ulanishi kutilmoqda (pastda, 3-bo'lim). Hech qanday soxta raqam yo'q, hech narsa tasdiqsiz joylanmaydi.

## 1. Nima ishlaydi (tekshirilgan)

**Video tayyorlash zanjiri** — `scripts/demo.py` bilan haqiqiy komponentlarda sinab ko'rildi:
1. **G'oya va ssenariy:** Claude (Claude Code CLI, 1-akkaunt, API kalitsiz) faktni internetda tekshirib, to'liq matn yozdi
   («Oxford elektr qo'ng'irog'i 1840-yildan beri chalinmoqda»).
2. **1-tasdiq (Telegram):** to'liq matn + «Bu video nima haqida» (mavzu, hook, kim uchun, uzunlik, sarlavha, heshteglar,
   chiqish vaqti, manba). Tugmalar: ✅ Tasdiqlash · 🔄 Qayta yaratish · ✏️ Tahrirlash · ❌ Rad etish.
3. **Ovoz kutilmoqda:** tasdiqdan keyin bot o'qiladigan matnni, mo'ljal uzunlikni va yozish maslahatlarini yuboradi.
4. **Sizning ovozingiz:** ovozli xabar / audio / fayl / dumaloq video / video (20 MB gacha) qabul qilinadi;
   ffmpeg bilan tozalanadi (jimlik kesiladi, shovqin kamaytiriladi, −14 LUFS), **faster-whisper** bilan har bir so'z vaqti
   aniqlanadi, ssenariy bilan solishtiriladi (demo: 96% mos). Katta farq bo'lsa — «Shu holicha davom et / Qayta yozib
   yuboraman» tugmalari. Demo uchun ovoz sifatida **faqat sinov klipi** ishlatildi (`tests/fixtures/sample_voice_demo.wav`, Kokoro bilan
   yasalgan) — haqiqiy videolarda faqat sizning ovozingiz bo'ladi.
5. **Video:** 1080×1920, bepul rasmlar, subtitrlar **siz aytgan so'zlardan** (aytilayotgan so'z sariq rangda), ovoz ostida
   musiqa; video uzunligi ovoz uzunligiga teng. Ikkita muqova: YouTube 1280×720 va Instagram Reels 1080×1920.
6. **Sifat tekshiruvi — 17/17 o'tdi** (`quality_gate.json`): format, uzunlik, ovoz balandligi ≈ −14 LUFS, cho'qqi,
   ovoz "yorilmagan"/past emas, **subtitr va ovoz farqi 0 ms**, qora kadr yo'q, muqova matni o'qiladigan (kontrast 15–17:1),
   Instagram markaziy kvadrat qoidasi.
7. **2-tasdiq:** video + ikki muqova + sarlavha/matn/heshteglar. Tugmalar: ✅ Tasdiqlash (vaqtida) · 🚀 Hozir joylash ·
   🔄 Qayta yaratish · ✏️ Tahrirlash · ❌ Rad etish.
8. **Joylash:** «Hozir joylash» → YouTube va Instagram'ga (sinov rejimida `dryrun_posts.json` ga) yozildi, keyin
   Telegram'ga natija xabari keldi.

**Joylash mexanizmi (haqiqiy rejim uchun tayyor):** YouTube — private + `publishAt`, marker orqali dublikatga qarshi
himoya, muqova, «public bo'ldimi» tekshiruvi. Instagram — rasmiy Graph API (Reels), video uchun vaqtinchalik bepul
Cloudflare havolasi (jonli sinaldi: ochiq paytda ishladi, yopilgach o'chdi), konteyner holati → publish → havola.
Bir platformaning xatosi ikkinchisini to'xtatmaydi; qayta urinish, dublikat yo'q.

**Dashboard** (http://localhost:8090, parol bilan): umumiy ko'rsatkichlar (obunachi, ko'rish, qamrov, faollik, kun/hafta/oy
o'sishi), vaqt bo'yicha grafiklar, har bir video jadvali va tafsilot sahifasi (YouTube va Instagram yonma-yon, ushlab
qolinish), eng yaxshi joylash vaqti, eng yaxshi videolar, platformalar taqqoslovi, jarayon («Ovoz kutilmoqda» bosqichi bilan).
Hisoblar ulanmaguncha — faqat «ulang» kartalari va qadamlar, raqam yo'q.
Telefon, planshet va kompyuter kengligida Playwright bilan tekshirildi: **27/27 sahifa — gorizontal siljish, ustma-ust
tushish, konsol xatosi va past kontrast yo'q** (`layout_check.json`).

**Telegram buyruqlari:** /new [mavzu], /queue, /status, /stats, /pause, /resume, /lessons, /usage, /help, /cancel.
Telegram jim: faqat tasdiqlar, ovoz so'rovi/eslatmasi, joylangan havolalar va siz hal qilishingiz kerak bo'lgan ogohlantirishlar.

**Testlar:** 95 ta pytest testi — hammasi o'tdi (tasdiq oqimi va tugmalar, ovoz qabul qilish/turlari/20 MB/eng oxirgi ovoz/
so'ralmagan ovoz/eslatma va vaqt surish/Whisper sinxroni/farq tugmalari, ikki platformaga idempotent joylash, qisman xato
va qayta urinish, rejalashtirish va DST, sifat tekshiruvi, analitika va snapshot hisob-kitobi, dashboard API va himoya,
ruxsat tugashi, ko'nikmalar ro'yxati, GitHub bo'limi va maxfiy fayllar hech qachon ko'rsatilmasligi).

## 1b. Yangi bo'limlar (Task 03)
- **Ko'nikmalar:** Claude akkauntingizdagi barcha ko'nikmalar (hozir 38 ta: 15 shaxsiy, 23 ta Caveman plagini) — oddiy
  nom, qisqa tavsif (bosilsa to'liq), qayerdan kelgani va qanday chaqiriladi (`/nom`). Qidiruv bor. Bot o'z ishida
  ko'nikma ishlatmaydi (Claude xavfsiz rejimda chaqiriladi) — sahifada shuni ochiq yozadi.
- **GitHub:** repo ulanganmi, keyingi yuklashda nima ketadi (turlari bo'yicha: Kod, Sayt, Hujjatlar, Testlar,
  Sozlamalar, Media), nima **hech qachon** yuklanmaydi (parollar, tokenlar, ovozlaringiz, jurnal, render fayllari —
  faqat so'z bilan, fayl nomlarisiz) va oxirgi o'zgarishlar tarixi.
- Sayt endi **yorug' va qorong'i** rejimda (tugma bilan almashtiriladi). Har ikki rejim telefon/planshet/kompyuterda
  avtomatik tekshirildi: 75/75 sahifa — siljish, ustma-ust tushish va past kontrast yo'q.
- Sayt xizmati o'rnatildi va ishlayapti (kompyuter qayta yoqilsa ham). **Bot xizmati hali yoqilmadi:** `.env` dagi
  `TELEGRAM_BOT_TOKEN` va `TELEGRAM_ALLOWED_USER_IDS` bo'sh turibdi. Ularni to'ldirib, `scripts/install_services.sh`
  ni qayta ishga tushiring.

## 2. Isbot fayllari (shu papkada)
| Fayl | Nima |
|---|---|
| `demo.mp4` | tayyor video (ovoz bilan sinxron subtitrlar) |
| `thumb_youtube.jpg`, `cover_instagram.jpg` | ikki muqova |
| `telegram_messages.md`, `telegram_chat.png` | bot yuborgan barcha xabarlar va tugmalar: «ovoz yozing» xabari, ovoz qabul qilingani, 2-tasdiq, natija |
| `frames/` | videodan kadrlar (subtitr o'sha paytda aytilayotgan so'z bilan) |
| `voice_transcript.json` | Whisper natijasi: har so'z vaqti, moslik, ovoz darajalari |
| `quality_gate.json` | sifat tekshiruvi natijasi |
| `dryrun_posts.json` | sinov rejimidagi YouTube va Instagram «joylashlari» |
| `dashboard/` | dashboardning **haqiqiy** holati (hisoblar ulanmagan), shu jumladan `skills_*` va `repo_*` sahifalari — telefon/planshet/kompyuter, qorong'i va `_light` (yorug') |
| `layout-test/` | dizayn tekshiruvi uchun **sinov ma'lumotlari** bilan to'ldirilgan dashboard (faqat vaqtinchalik test bazasida; haqiqiy saytda hech qachon ko'rinmaydi) |
| `layout_check.json` | avtomatik dizayn tekshiruvi natijasi |

## 3. Sizni kutayotgan ishlar (faqat siz qila olasiz)
Batafsil, bosqichma-bosqich: **`docs/OWNER_TODO.md`**.
1. @BotFather'dan yangi bot tokeni + Telegram ID'ingiz → `.env`.
2. `scripts/install_services.sh` — bot va sayt doimiy ishga tushadi.
3. YouTube: qaysi kanal (yangi yoki mavjud) + Google Cloud OAuth → `python -m socialauto youtube-auth`.
4. Instagram: Business/Creator hisob + Facebook sahifa + Meta ilova + token → `python -m socialauto instagram-connect`.
5. Mavzu (niche) tanlash — `config.toml` da bitta qator (hozircha «qiziqarli faktlar va mini-hikoyalar»).
6. Hammasi ulangach, `config.toml` da `dry_run = false`.
7. GitHub repo havolasi (men `main` ga push qilaman).

Dashboard paroli allaqachon yaratilgan: `grep DASHBOARD_PASSWORD .env`.

## 4. Qanday ishga tushiriladi
```
cd ~/Desktop/social-automation
.venv/bin/python -m socialauto check          # nima tayyor, nima yetishmaydi
scripts/install_services.sh                   # bot + sayt (systemd user xizmatlari)
# Sayt: http://localhost:8090   ·   Telegram: botga /help yozing
```
Testlar va demo (xotira cheklovi bilan):
```
systemd-run --user --scope -q -p MemoryMax=3G -p MemorySwapMax=1G -p OOMPolicy=continue -- .venv/bin/pytest -q
systemd-run --user --scope -q -p MemoryMax=3G -p MemorySwapMax=1G -p OOMPolicy=continue -- .venv/bin/python scripts/demo.py
```

## 5. Task 04 — sizning reel oqimingiz (asosiy oqim)

Bot endi sizning qo'lda qilgan oqimingiz bo'yicha ishlaydi: suv va oqova suv mavzusi, o'zbek tilida, haqiqiy B-roll,
Remotion montaj, sizning ovozingiz va muqovangiz, Buffer qoralamalari. «Men» qadamlarini bot qiladi, «Siz» qadamlari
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
| Buffer'dan IG statistikasi (ko'rish, ulashish, izoh, o'rtacha tomosha) | Bot | `reel/buffer.py` (`sent_posts`, `metric_summary`), `reel/flow.py` `buffer_insight` | `tests/test_reel.py` (Buffer mock), OWNER_TODO 9 (kalit) |
| O'zbekiston suv/oqova suv yangiliklari, har raqam manbali | Bot | `reel/research.py`, `reel/writer.py` `research` (WebSearch) | `proof/reel/*-*.md` (tadqiqot fayli) |
| Oxirgi 30 post va oldingi tadqiqotlar bilan takrorlanmaslik, faqat suv mavzusi | Bot | `research.dedupe`, `earlier_research_titles` | `test_research_dedupe_against_last_30_posts` |
| `research/<sana>-....md`, 3–5 mavzu | Bot | `research.write_markdown` | `test_research_file_round_trip`, `proof/reel/` |
| Mavzu tanlash (tugmalar + «boshqa mavzular») | Siz | `telegram_bot.topic_message/topic_keyboard`, `flow.topic_decision` | `test_full_owner_flow`, `proof/reel/telegram_messages.md` |
| 8 qismli ssenariy, 45–60 s, 5 s qoidasi, «ya'ni» qoidasi, o'zbekcha | Bot | `reel/script.py` (`problems`), `reel/writer.py` | `test_script_validator_*`, `proof/reel/script.md` |
| Ssenariyni tahrirlash (izoh yoki to'liq matn joylash) | Siz | `flow.script_decision`, `script.parse_pasted` | `test_pasted_script_is_split_into_8_parts` |
| Ovoz yozib yuborish | Siz | `telegram_bot.handle_upload`, `workflow.route_voice` | `tests/test_voice.py` |
| Haqiqiy B-roll + manba/litsenziya yozuvi, multfilm/3D/AI yo'q | Bot | `reel/broll.py` | `test_broll_licence_and_realness_filter`, `test_collect_records_source_and_licence`, `proof/reel/SOURCES.md` |
| `work/<sana>-<mavzu>/` (sozlanadi, bulutdan tashqarida) | Bot | `config [reel] work_base`, `reel/naming.py` | `test_full_owner_flow` |
| Remotion: haqiqiy media + infografika, sarlavha tepada, subtitr ko'z darajasida | Bot | `remotion/src/Reel.tsx`, `reel/render.py` | `proof/reel/*_v1.mp4`, `proof/reel/frames/` |
| Xavfsiz zona tekshiruvi (pastki 20%, o'ng chet) | Bot | `reel/layout.py`, checklist | `test_safe_zone_check` |
| Pauzalarda bo'lish, NavaiSTT (rubaiSTT), matnga moslash | Bot | `reel/align.py` | `test_alignment_survives_mishearings_and_cyrillic`, `proof/reel/voice_alignment.json` |
| Ovoz: highpass 80 Hz, kompressor, musiqa pasayishi, −14 LUFS | Bot | `voice.clean(compressor=True)`, `video/ffmpeg.mix_audio` | checklist «Ovoz balandligi» |
| `exports/<sana>-<mavzu>_vN.mp4`, eski versiya o'chmaydi | Bot | `naming.Places.next_export` | `test_versions_never_overwrite` |
| Reel xatolari ro'yxati (oldin va keyin), 8 bo'lim kadri | Bot | `reel/checklist.py`, `docs/reel-mistakes-checklist.md` | `proof/reel/checklist_v*.json`, `proof/reel/frames/` |
| Videoni ko'rish, tuzatish (matn yoki ovozli xabar) → `_v(N+1)` | Siz | `flow.video_decision/job_reel_fix/fix_from_voice` | `test_full_owner_flow` (v2), `test_voice_note_fix_on_finished_reel` |
| Muqova — siz qilasiz, bot so'raydi | Siz | `flow.receive_cover`, Telegram «Muqova kerak» | `test_full_owner_flow` |
| `reels/<sana>-<mavzu>/` GitHub'ga (50 MB+ → LFS), repo yo'q bo'lsa «kutilmoqda» | Bot | `reel/publish.publish_git`, `scripts/install_git_lfs.sh` | `test_publish_git_commits_only_reel_files`, `proof/reel/git_commit.txt` |
| Buffer qoralamalari IG/YT/LinkedIn, sizning uslubingizda | Bot | `reel/publish.create_drafts/learn_style/write_captions` | `test_buffer_draft_payloads_are_drafts_never_scheduled`, `proof/reel/dryrun_posts.json` |
| Buffer'da tasdiqlash va rejalashtirish | Siz | Telegram «Buffer'da tasdiqlang» | `proof/reel/telegram_messages.md` |
| Efirga chiqqanini aniqlash → story qoralamasi (muqova + havola) | Bot | `flow.check_live`, `publish.create_story_draft` | `test_story_step_draft_with_link_reminder`, `test_full_owner_flow` |
| Storyni joylash | Siz | Telegram «Storyni joylang» + «✅ Storyni joyladim» | `test_full_owner_flow` |
| Sana bo'yicha nomlash va sana o'zgarsa hammasini qayta nomlash | Bot | `naming.rename_all`, `flow.set_publish_date` | `test_date_rename_moves_everything`, `test_publish_date_change_renames_everything` |
| Sayt: 6 bosqich, «Siz/Bot», vN, tadqiqot, B-roll manbalari, checklist, kadrlar | — | `web/server.py` (`/api/pipeline`, `/api/reels/{key}`), `web/static/app.js` | `proof/dashboard/pipeline_*.png`, `proof/dashboard/reel_*.png` |

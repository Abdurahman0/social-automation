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

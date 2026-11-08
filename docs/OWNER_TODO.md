# Egasi qiladigan ishlar (faqat siz qila oladigan qadamlar)

Qolgan hamma narsa tayyor va sinov rejimida (dry-run) ishlab turibdi. Har bir qadam — "shuni bosing / shuni joylang".
Terminal buyruqlari `~/Desktop/social-automation` papkasida yoziladi.

**Muhim qonunlar (siz belgilagansiz):** bot **hech qachon o'zi joylamaydi yoki rejalashtirmaydi** — faqat Buffer'da
qoralama (va story qoralamasi) tayyorlaydi; tasdiqlab rejalashtirish sizda. Bot **muqova qilmaydi** — muqovani siz
tayyorlaysiz, bot uni so'raydi va o'zgartirmasdan ishlatadi.

---

## 1. Yangi Telegram bot tokeni (5 daqiqa) — ⚠️ hali bajarilmagan
> 8-noyabr holatiga `.env` da `TELEGRAM_BOT_TOKEN` va `TELEGRAM_ALLOWED_USER_IDS` bo'sh (fayl saqlanmagan bo'lishi mumkin).
> Sayt allaqachon ishlayapti; bot token kiritilgach yoqiladi.
1. Telegram'da **@BotFather** → `/newbot` → bot nomi (masalan `Social Automation`) → username (masalan `my_social_auto_bot`).
2. BotFather bergan tokenni nusxalang (`123456:ABC...`). **YouTube botining tokenini ishlatmang.**
3. **@userinfobot** ga `/start` yozing — u sizning raqamli ID'ingizni beradi.
4. `.env` faylini oching (`nano .env`) va to'ldiring, so'ng **saqlang** (nano'da Ctrl+O, Enter, Ctrl+X):
   ```
   TELEGRAM_BOT_TOKEN=<BotFather bergan token>
   TELEGRAM_ALLOWED_USER_IDS=<sizning ID raqamingiz>
   ```
5. Yangi botingizga Telegram'da `/start` yozing.

## 2. Botni ishga tushirish (1 daqiqa)
```
scripts/install_services.sh
```
Sayt (`social-automation-web`) allaqachon yoqilgan; token kiritilgan bo'lsa, skript botni (`social-automation`) ham yoqadi.
Tekshirish: `.venv/bin/python -m socialauto check`

## 3. Dashboard paroli
Parol `.env` faylida turibdi: `grep DASHBOARD_PASSWORD .env`. Sayt: **http://localhost:8090**.
O'zgartirish: `.env` dagi qatorni tahrirlab, `systemctl --user restart social-automation-web`.

## 4. Buffer API kaliti (5 daqiqa) — asosiy qadam
Bot Buffer'da Instagram, YouTube va LinkedIn uchun **qoralama** yaratadi, statistikani o'qiydi va siz rejalashtirgan reel
efirga chiqqanini aniqlaydi (story qoralamasi uchun). U hech narsani o'zi rejalashtirmaydi yoki chiqarmaydi.
1. https://publish.buffer.com → **Settings → API** → **Create API key** (personal key). Bepul tarifda ham bor.
2. `.env` ga yozing: `BUFFER_API_KEY=<kalit>`
3. Buffer'da **Instagram (Business/Creator)**, **YouTube** va **LinkedIn** kanallari ulangan bo'lsin (Buffer → Channels).
4. `systemctl --user restart social-automation`
Kalit bo'lmasa: tadqiqot statistikasiz ishlaydi va qoralamalar yaratilmaydi.

## 5. Sinov rejimini o'chirish (Buffer ulangandan keyin)
Sinov rejimida (`dry_run = true`) Buffer qoralamalari haqiqatda yaratilmaydi — faqat `data/dryrun_posts.json` ga
yoziladi. Buffer'da haqiqiy **qoralamalar** paydo bo'lishini xohlasangiz:
1. `config.toml` da: `dry_run = false`
2. `systemctl --user restart social-automation`
Shunda ham bot hech narsani rejalashtirmaydi yoki chiqarmaydi — qoralamani ochib, tasdiqlab rejalashtirish sizda.

## 6. YouTube statistikasi (ixtiyoriy, 15 daqiqa) — faqat o'qish
Saytdagi YouTube raqamlari uchun. Ruxsat faqat **o'qish** uchun so'raladi (yuklash ruxsati yo'q).
1. https://console.cloud.google.com → **New project** → nom: `social-automation` → **Create**.
2. **APIs & Services → Library**: **"YouTube Data API v3"** → **Enable**; **"YouTube Analytics API"** → **Enable**.
3. **OAuth consent screen** → **External** → app nomi, emailingiz → **Test users** ga o'z emailingiz → oxirida
   **"Publish app" → "In production"** (aks holda ruxsat har 7 kunda tugaydi; "tasdiqlanmagan ilova" ogohlantirishida
   **Advanced → Continue**).
4. **Credentials → Create credentials → OAuth client ID** → **Desktop app** → **Create** → **Download JSON**.
5. `mv ~/Downloads/client_secret_*.json secrets/youtube_client_secret.json && chmod 600 secrets/youtube_client_secret.json`
6. `.venv/bin/python -m socialauto youtube-auth` → brauzerda kanalingizni tanlang → **Allow**.

## 7. Instagram statistikasi (ixtiyoriy, 15 daqiqa) — faqat o'qish
1. Instagram → **Settings → Account type and tools → Switch to professional account** → **Creator** yoki **Business**,
   va Facebook sahifangizga bog'lang.
2. https://developers.facebook.com → **My Apps → Create app** (Business) → **App settings → Basic**: App ID va App Secret
   ni `.env` ga: `META_APP_ID=...`, `META_APP_SECRET=...`
3. https://developers.facebook.com/tools/explorer → ilovangiz → **Get User Access Token** → faqat shu ruxsatlar:
   `instagram_basic`, `instagram_manage_insights`, `pages_show_list`, `pages_read_engagement` → **Generate** → nusxalang.
4. `.venv/bin/python -m socialauto instagram-connect` → tokenni qo'ying. Token o'zi yangilanib turadi.

## 8. Bepul video manbalari kalitlari (ixtiyoriy, 5 daqiqa)
Hozir B-roll Wikimedia Commons'dan olinadi (kalitsiz, litsenziyasi yozib boriladi). Ko'proq vertikal videolar uchun:
- Pexels: https://www.pexels.com/api/ → `.env`: `PEXELS_API_KEY=...`
- Pixabay: https://pixabay.com/api/docs/ → `.env`: `PIXABAY_API_KEY=...`
Mixkit ishlatilmaydi (API yo'q). UzA rasmlari ishlatilmaydi (ruxsat kerak) — kelishuvingiz bo'lsa, ayting.

## 9. Ovozni qanday yozish (o'zbekcha matn, 45–60 soniya)
- Jim xonada, telefonni og'izdan 15–20 sm uzoqlikda, tabiiy ovozda o'qing; boshida 1 soniya jim turing.
- Botga **ovozli xabar** sifatida yuboring (audio fayl, dumaloq video yoki video ham bo'ladi, 20 MB gacha).
- Yangi ovoz yuborsangiz (video tasdiqlanmaguncha), eng oxirgisi ishlatiladi.

## 10. Muqova (har bir reel uchun)
Videoni tasdiqlaganingizdan keyin bot muqovani so'raydi. Muqovani o'zingiz tayyorlang (1080×1920, JPG/PNG) va
**fayl sifatida** yuboring (Telegram "rasm" sifatida yuborilsa, uni siqib yuboradi). Bot uni o'zgartirmaydi. Muqova
kelmaguncha reel "Muqova kutilmoqda" holatida turadi.

## 11. NavaiSTT va `align_voice.py` (agar sizda bo'lsa)
Bot hozir **rubaiSTT** (NavaiSTT'ning yangi nomi, o'sha muallif, o'zbekcha Whisper-medium, bepul) bilan ishlaydi. O'z
modelingiz yoki `align_voice.py` faylingiz bo'lsa, `~/Desktop/social-automation/owner_files/` ga tashlang — ulayman.

## 12. Caption uslubi
Bot uslubingizni Buffer'dagi oldingi postlaringizdan o'rganadi. Tezroq o'rgatish uchun 3–5 ta caption'ingizni
`data/style/caption_style.md` ga joylang.

## 13. Remotion litsenziyasi (bitta savol)
Remotion yakka shaxs va 3 kishigacha kompaniyalar uchun bepul. Kanal 4+ xodimli kompaniyaniki bo'lsa, ayting
(unda pullik litsenziya kerak; roziligingizsiz hech narsa sotib olinmaydi).

## 14. GitHub repo
Bo'sh repo oching va havolasini yuboring. Har tasdiqlangan reel `reels/<sana>-<mavzu>/` ga (video, muqovangiz,
tadqiqot, ssenariy, manbalar) yuklanadi; 50 MB dan katta video Git LFS bilan. Repo ulanguncha bular shu kompyuterda
saqlanadi va saytda "kutilmoqda" deb ko'rinadi.

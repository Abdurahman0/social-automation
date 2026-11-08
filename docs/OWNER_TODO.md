# Egasi qiladigan ishlar (faqat siz qila oladigan qadamlar)

Qolgan hamma narsa tayyor va sinov rejimida (dry-run) ishlab turibdi. Har bir qadam — "shuni bosing / shuni joylang".
Terminal buyruqlari `~/Desktop/social-automation` papkasida yoziladi.

---

## 1. Yangi Telegram bot tokeni (5 daqiqa) — ⚠️ hali bajarilmagan
> 8-noyabr holatiga `.env` da `TELEGRAM_BOT_TOKEN` va `TELEGRAM_ALLOWED_USER_IDS` bo'sh (fayl saqlanmagan bo'lishi mumkin). Sayt allaqachon ishlayapti; bot token kiritilgach yoqiladi.

1. Telegram'da **@BotFather** ni oching → `/newbot` yozing.
2. Bot nomini yozing (masalan `Social Automation`), keyin username (masalan `my_social_auto_bot`).
3. BotFather bergan tokenni nusxalang (`123456:ABC...` ko'rinishida). **YouTube botining tokenini ishlatmang.**
4. **@userinfobot** ga `/start` yozing — u sizning raqamli ID'ingizni beradi.
5. `.env` faylini oching (`nano .env`) va to'ldiring:
   ```
   TELEGRAM_BOT_TOKEN=<BotFather bergan token>
   TELEGRAM_ALLOWED_USER_IDS=<sizning ID raqamingiz>
   ```
6. Yangi botingizga Telegram'da `/start` yozing (bot sizga yozishi uchun shu kerak).

## 2. Bot va saytni ishga tushirish (1 daqiqa)
```
scripts/install_services.sh
```
Bu ikki xizmatni yoqadi: `social-automation` (bot) va `social-automation-web` (sayt). Sayt allaqachon yoqilgan; token bo'sh bo'lsa, skript faqat saytni yoqadi. Kompyuter qayta yonganda o'zi ishga tushadi.
Tekshirish: `.venv/bin/python -m socialauto check`

## 3. Dashboard paroli
Parol allaqachon yaratilgan va `.env` faylida turibdi: `grep DASHBOARD_PASSWORD .env`.
Sayt: **http://localhost:8090**. Parolni o'zgartirmoqchi bo'lsangiz, `.env` dagi shu qatorni tahrirlang va
`systemctl --user restart social-automation-web` bajaring.

## 4. YouTube kanalini ulash (15 daqiqa)
**Qaror:** qaysi kanalga joylanadi — yangi kanal ochasizmi yoki mavjudi? (Yangi kanal: youtube.com → profil → "Kanal yaratish".)
1. https://console.cloud.google.com → yuqorida **"Select a project" → "New project"** → nom: `social-automation` → **Create**.
2. Chap menyu **APIs & Services → Library**: **"YouTube Data API v3"** → **Enable**; keyin **"YouTube Analytics API"** → **Enable**.
3. **APIs & Services → OAuth consent screen** → **External** → app nomi, emailingiz → **Save and continue** (scope qo'shish shart emas) →
   **Test users** ga o'z Google emailingizni qo'shing → oxirida **"Publish app" → "In production"** ni bosing
   (aks holda Google ruxsati har 7 kunda tugaydi; "tasdiqlanmagan ilova" ogohlantirishi chiqadi — o'zingiz uchun bu normal, **Advanced → Continue**).
4. **APIs & Services → Credentials → Create credentials → OAuth client ID** → Application type: **Desktop app** → **Create** → **Download JSON**.
5. Yuklangan faylni shu nom bilan ko'chiring:
   ```
   mv ~/Downloads/client_secret_*.json secrets/youtube_client_secret.json && chmod 600 secrets/youtube_client_secret.json
   ```
6. Ulang: `.venv/bin/python -m socialauto youtube-auth` → brauzer ochiladi → **kerakli kanalni tanlang** → **Allow**.
   Bot shu kanalni eslab qoladi va boshqa kanalga hech qachon yuklamaydi.
7. Maxsus muqova (thumbnail) uchun kanal tasdiqlangan bo'lishi kerak: https://www.youtube.com/verify (telefon raqami orqali, 2 daqiqa).

## 5. Instagram'ni ulash (20 daqiqa)
1. Instagram ilovasi → **Profil → ☰ → Settings → Account type and tools → Switch to professional account** → **Creator** yoki **Business**.
2. Facebook sahifasi kerak (yo'q bo'lsa: facebook.com/pages/create). Instagram → **Settings → Accounts Center → Accounts → Add accounts** →
   Facebook sahifangizni bog'lang (yoki Facebook sahifa sozlamalari → **Linked accounts → Instagram → Connect**).
3. https://developers.facebook.com → **My Apps → Create app** → turi **Business** (yoki "Other → Business") → nom → **Create**.
4. Ilova ichida **Add product / Use cases** → **"Instagram API" (Instagram API with Facebook login)** ni qo'shing.
5. **App settings → Basic**: **App ID** va **App Secret** ni `.env` ga yozing:
   ```
   META_APP_ID=<App ID>
   META_APP_SECRET=<App Secret>
   ```
6. https://developers.facebook.com/tools/explorer → o'ng tomonda ilovangizni tanlang → **User or Page: Get User Access Token** →
   ruxsatlarni belgilang: `instagram_basic`, `instagram_content_publish`, `instagram_manage_insights`, `pages_show_list`,
   `pages_read_engagement` → **Generate Access Token** → Facebook'da sahifangiz va Instagram'ingizni tanlab ruxsat bering → tokenni nusxalang.
7. Ulang: `.venv/bin/python -m socialauto instagram-connect` → tokenni joylang (ekranda ko'rinmaydi) → Enter.
   Bot uzoq muddatli token oladi va uni **o'zi yangilab turadi**. (Ilova "Development" rejimida qolaveradi — o'z hisobingiz uchun app review kerak emas.)
8. `systemctl --user restart social-automation social-automation-web`

## 6. Mavzu (niche) tanlash (1 daqiqa)
Hozir: **"surprising facts & mini-stories"** (inglizcha, 30–45 soniya, har kuni 19:00 Toshkent).
O'zgartirish uchun `config.toml` dagi bitta qator: `[content] niche = "..."` (masalan `"space and astronomy facts"`).
Keyin: `systemctl --user restart social-automation`.

## 7. Ovozni qanday yozish va yuborish (o'zbekcha matn, 45–60 soniya)
Har bir tasdiqlangan ssenariydan keyin bot sizga o'qiladigan matnni yuboradi. Shunchaki:
- **Jim xonada** (eshik-deraza yopiq, TV/konditsioner o'chiq) yozing.
- Telefonni og'izdan **15–20 sm** uzoqlikda tuting, baqirmang va pichirlamang.
- Boshida **1 soniya jim** turing, keyin **tabiiy, jonli** ovozda o'qing. Xato qilsangiz — gapni boshidan qayta o'qing.
- Botga **ovozli xabar** sifatida yuboring (eng oson). Audio fayl (mp3/m4a/wav/ogg), fayl sifatida audio, dumaloq video yoki video ham bo'ladi. **20 MB gacha.**
- Yangi ovoz yuborsangiz (video tasdiqlanmaguncha), **eng oxirgisi** ishlatiladi.
- Ssenariysiz ovoz yuborsangiz, bot "shu ovozdan yangi video yasaymi?" deb so'raydi.

## 8. Sinov rejimini o'chirish (hisoblar ulangandan keyin)
1. Avval sinov rejimida 1–2 videoni tasdiqlab, Telegram va saytda hammasi to'g'ri ekanini ko'ring.
2. `config.toml` da: `dry_run = false`
3. `systemctl --user restart social-automation`
Sinov rejimida berilgan tasdiqlar haqiqiy joylashga **o'tmaydi** — bot ularni qayta tasdiqlashga yuboradi.

## 9. Buffer API kaliti (5 daqiqa) — reel oqimi uchun
Bot Buffer'da Instagram, YouTube va LinkedIn uchun **qoralama** (draft) yaratadi, statistikani o'qiydi va reel efirga
chiqqanini aniqlaydi. U hech narsani o'zi joylamaydi yoki vaqt belgilamaydi.
1. https://publish.buffer.com → **Settings → API** → **Create API key** (personal key). Buffer'ning bepul tarifida ham bor.
2. `.env` ga yozing: `BUFFER_API_KEY=<kalit>`
3. Buffer'da **Instagram (Business/Creator)**, **YouTube** va **LinkedIn** kanallari ulangan bo'lsin (Buffer → Channels).
4. `systemctl --user restart social-automation`
Kalit bo'lmasa: tadqiqot statistikasiz ishlaydi va qoralamalar yaratilmaydi (bot buni Telegram'da aytadi).
Sinov rejimida (`dry_run = true`) qoralamalar Buffer'ga yuborilmaydi — faqat `data/dryrun_posts.json` ga yoziladi.

## 10. Bepul video manbalari kalitlari (ixtiyoriy, 5 daqiqa)
Hozir B-roll Wikimedia Commons'dan olinadi (kalitsiz, litsenziyasi yozib boriladi). Ko'proq va sifatliroq vertikal
videolar uchun ikkita bepul kalit qo'shing:
- Pexels: https://www.pexels.com/api/ → **Your API Key** → `.env`: `PEXELS_API_KEY=...`
- Pixabay: https://pixabay.com/api/docs/ (kirgandan keyin sahifada kalit ko'rinadi) → `.env`: `PIXABAY_API_KEY=...`
Mixkit ishlatilmaydi (API yo'q, avtomatik yuklab olishga ruxsat aniq emas). UzA rasmlari ishlatilmaydi (ruxsat kerak) —
agar UzA bilan kelishuvingiz bo'lsa, ayting.

## 11. NavaiSTT va `align_voice.py` (agar sizda bo'lsa)
Bu kompyuterda ular yo'q edi. Bot hozir **rubaiSTT** (NavaiSTT'ning yangi nomi, o'sha muallif, o'zbekcha Whisper-medium,
bepul, Apache-2.0) bilan ishlaydi va so'zlarni tasdiqlangan matnga moslaydi. Agar sizda o'zingizning NavaiSTT modelingiz
yoki `align_voice.py` faylingiz bo'lsa, ularni `~/Desktop/social-automation/owner_files/` papkasiga tashlang — men
ularni ulayman (modelni `config.toml` dagi `[reel] stt_model` qatoriga yozish kifoya).

## 12. Caption uslubi (Buffer ulanmaguncha)
Bot sizning uslubingizni Buffer'dagi oldingi postlaringizdan o'rganadi. Buffer ulanguncha umumiy uslub ishlatiladi. Tezroq
o'rgatmoqchi bo'lsangiz, 3–5 ta yoqqan caption'ingizni `data/style/caption_style.md` ga joylang.

## 13. Remotion litsenziyasi (bitta savol)
Remotion yakka shaxs va 3 kishigacha bo'lgan kompaniyalar uchun bepul. Agar bu kanal 4+ xodimli kompaniyaniki bo'lsa,
ayting — unda Remotion Company License kerak bo'ladi (pullik; sizning roziligingizsiz hech narsa sotib olinmaydi).

## 14. GitHub repo
GitHub'da bo'sh repo oching va havolasini yuboring (masalan `git@github.com:<siz>/social-automation.git`).
Men `main` ga push qilaman (force-push hech qachon). Tasdiqlangan har bir reel `reels/<sana>-<mavzu>/` papkasiga
(video, muqova, tadqiqot, ssenariy, manbalar) yuklanadi; 50 MB dan katta video Git LFS bilan. Repo ulanguncha bular shu
kompyuterda saqlanadi va saytda «kutilmoqda» deb ko'rinadi.

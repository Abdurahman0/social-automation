# Task 05 hisoboti: bot hech qachon joylamaydi, muqovani siz qilasiz

Ikki qonun **CLAUDE.md** ga 15- va 16-qonun bo'lib yozildi, `docs/DECISIONS.md` ga tushuntirildi. Kod **o'chirib
qo'yilmadi, butunlay olib tashlandi**. Sinov rejimi (`dry_run = true`) yoqiq qoldi.

## 1. Nima olib tashlandi
- **To'g'ridan-to'g'ri joylash:** `publishing/publisher.py`; YouTube'ga yuklash (`videos.insert`, `thumbnails.set`);
  Instagram konteyner/`media_publish`; `publish_direct` sozlamasi; «🚀 Hozir joylash» / «Vaqtida» tugmalari,
  `post_now`, slot band qilish; bazadagi `posts` jadvallari (eski bazadan ham o'chiriladi).
- **Bot qiladigan muqovalar:** `video/thumbnails.py` va unga bog'liq hamma joy (render, demo, sifat tekshiruvi,
  skrinshotlar), bazadagi bot-muqova ustunlari. Hech qanday zaxira muqova yo'q.
- **Eski "facts" oqimi** (inglizcha, AI rasmlar, to'g'ridan-to'g'ri joylash) — u joylashsiz ishlay olmasdi, shuning uchun
  butunlay olib tashlandi (`video/render.py`, `video/images.py`, `video/captions.py`, `content.py`, `scripts/demo.py`).
  Endi yagona oqim — sizning reel oqimingiz (`socialauto/workflow.py`).
- **Eski isbot fayllari** bot qilgan muqovalar bilan (`proof/thumb_youtube.jpg`, `proof/cover_instagram.jpg`, eski
  demo videosi va kadrlari, eski skrinshotlar) o'chirildi va qaytadan yaratildi.

## 2. Nima qoldi (faqat xavfsiz qismlar)
- **YouTube va Instagram mijozlari faqat o'qiydi** (statistika uchun): YouTube ruxsatlari `youtube.readonly` +
  `yt-analytics.readonly`; Instagram faqat GET so'rovlar, ruxsatlar `instagram_basic`, `instagram_manage_insights`,
  `pages_show_list`, `pages_read_engagement` (joylash ruxsati so'ralmaydi).
- **Buffer — faqat qoralama:** yagona `createPost` kirishi `draft_input()` — `saveToDraft: true` oxirida qo'yiladi,
  hech qanday parametr uni o'chira olmaydi, vaqt (`dueAt`) yuborilmaydi, rejalashtirish/ulashish rejimlari yo'q.
  `editPost` faqat hali qoralama bo'lgan postga. Efirga chiqqanini aniqlash — faqat holatni o'qish.
- **Muqova:** video tasdiqlangach bot muqovani so'raydi va kutadi. Sizning faylingiz **baytma-bayt o'zgarmasdan**
  ishlatiladi (JPG/PNG); boshqa formatdagi rasm faqat formati PNG ga o'tkaziladi va bu sizga aytiladi. Story qoralamasi
  ham faqat sizning muqovangiz bilan. Remotion/ffmpeg videoga muqova kadri qo'shmaydi.
- **Matnlar:** Telegram, sayt, README, OWNER_TODO — «Buffer'da qoralama tayyor — tasdiqlab rejalashtirish sizda».
  «Joylandi / joylanadi / hozir joylash» so'zlari bot uchun ishlatilmaydi. Sinov rejimi endi faqat «Buffer
  qoralamalari haqiqatda yaratilmaydi, faqat yozib qo'yiladi» degani.

## 3. Testlar
`pytest`: **118 passed** (hammasi yashil), shu jumladan ikkita qo'riqchi test
(`tests/test_guards.py`, 18 ta tekshiruv):
- kodda (Python, skriptlar, Remotion, sayt) joylash/yuklash/rejalashtirish endpointlari va muqova generatori yo'qligini
  qidiradi (`videos.insert`, `media_publish`, Buffer share/schedule, `post_now`, `publish_direct`, ...);
- har bir Buffer create chaqiruvida `saveToDraft: true` borligini va uni o'chirib bo'lmasligini tekshiradi.

## 4. grep natijasi
```
$ grep -rnE "videos\(\)\.insert|videos\.insert|media_publish|shareNow|shareNext|customScheduled|post_now|publish_direct|youtube\.upload|instagram_content_publish|thumbnails\(\)\.set|MediaFileUpload" socialauto scripts remotion/src
socialauto/db.py:226:    legacy = {"videos": ("post_now", "announced_at"), "approvals": ("post_now",),
(natija: 0)

$ ls socialauto/video/thumbnails.py socialauto/publishing socialauto/video/render.py socialauto/video/images.py socialauto/content.py
ls: cannot access 'socialauto/video/thumbnails.py': No such file or directory
ls: cannot access 'socialauto/publishing': No such file or directory
ls: cannot access 'socialauto/video/render.py': No such file or directory
ls: cannot access 'socialauto/video/images.py': No such file or directory
ls: cannot access 'socialauto/content.py': No such file or directory

$ grep -rnE "youtube_thumbnail|instagram_cover|make_thumbnail|pollinations" socialauto scripts remotion/src
(yo'q — o'chirildi)
(natija: 0)
```
Yagona topilgan qator — `db.py` dagi migratsiya, u eski bazadan shu ustunlarni **o'chirish** uchun ularning nomini
aytadi (qo'riqchi test aynan shu joyga ruxsat beradi).

## 5. Bitta reel boshidan oxirigacha (sinov rejimi)
`scripts/demo_reel.py` → `proof/reel/`:
1. Tadqiqot (Claude + internet): 5 mavzu → «Jo'mrak suvi: 63% dan 83% ga».
2. 8 qismli o'zbekcha ssenariy (~51 s, barcha qoidalar o'tdi) → tasdiq → ovoz (espeak-ng **sinov ovozi**).
3. rubaiSTT + moslash (79%), haqiqiy B-roll, Remotion `_v1`, reel xatolari ro'yxati **22/22**.
4. Video tasdiqlandi → **bot muqovani so'radi** (joylash tugmasi yo'q) → egasi muqovasi (sinov rasmi, «TEST MUQOVA»
   deb yozilgan — buni siz qilasiz) → o'zgartirilmasdan qabul qilindi.
5. Buffer qoralamalari: Instagram (reel), YouTube, LinkedIn — `proof/reel/dryrun_posts.json` da har birida
   `"saveToDraft": true`, `dueAt` yo'q, rejalashtirilgan/chop etilgan yozuv **yo'q**.
6. (Sinov uchun) efirga chiqdi deb belgilandi → story qoralamasi **sizning muqovangiz** bilan
   (`schedulingType: notification`, `saveToDraft: true`) → «Story qoralamasi tayyor — joylash sizda».

Isbot fayllari: `proof/reel/telegram_chat.png` (video tasdig'idan keyingi qadam: muqova so'raladi, «joylash» tugmasi
yo'q), `proof/reel/telegram_messages.md`, `proof/dashboard/reel_phone.png`, `proof/dashboard/reel_desktop.png`
(+ planshet va yorug' rejim), `proof/reel/dryrun_posts.json`.

## 6. Demo'dan keyingi kichik yaxshilanish
Demo'da ba'zi B-roll kliplar mavzudan uzoq chiqdi (masalan hook uchun «Food demo — sweet potato» rasmi; haqiqiy va
litsenziyali, lekin mos emas). Shundan keyin B-roll tanlashga **mavzuga moslik** qo'shildi (sarlavhada qidiruv so'zlari
bo'lgan kliplar ustun, test bilan). Demo videosi bu o'zgarishdan oldin yaratilgan — keyingi reellarda tanlov aniqroq bo'ladi.

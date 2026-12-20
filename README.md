# חדר המסחר של הסוכנים

אתר שמריץ צוות סוכני AI (בהשראת TradingAgents): אסטרטג עולמי + 4 אנליסטים ← ויכוח שור/דוב ← סוחר + 3 מנהלי סיכונים ← מנהל תיק שמאשר או פוסל.
בכל יום נסרק היקום (קרנות סל ומניות), מדורגים מועמדים לפי "ציון לפני פריצה", ורק המובילים עוברים חקירה מלאה. התוצאות נשמרות ב-Firebase ומוצגות באתר, עם טווח קצר וארוך ומחירי כניסה/יציאה/סטופ.

**איך זה בנוי:** האתר (`index.html`) הוא סטטי וקורא מ-Firestore. הסוכנים (`agents/run.py`) רצים ב-GitHub Actions: כל יום בשעה 04:00 UTC (בישראל בדרך כלל 06:00 בחורף ו־07:00 בקיץ; תזמון GitHub עשוי להתעכב) אוטומטית. להרצה יזומה פותחים את מסך GitHub Actions ומאשרים Run workflow; אתר GitHub Pages סטטי אינו מחזיק סוד מאובטח ולכן אינו מפעיל את GitHub ישירות. המערכת משתמשת ב-Gemini ובשירותי free tier, בכפוף למכסות ולתנאי הספקים.

## הקמה, שלב אחרי שלב

**1. מאגר GitHub.** פתחו https://github.com/new ושם `stock-agents` (אם תבחרו שם אחר, עדכנו אותו ב-`config.js`). העלו אליו את כל הקבצים מהתיקייה הזו.

**2. Firebase.**
1. היכנסו ל-https://console.firebase.google.com ← Add project.
2. בתפריט: Build ← Firestore Database ← Create database ← Production mode ← בחרו אזור (eur3 מתאים לישראל).
3. Firestore ← לשונית Rules ← הדביקו את תוכן `firestore.rules` ← Publish.
4. Project settings (גלגל שיניים) ← General ← Your apps ← אייקון `</>` ← Register app ← העתיקו את `firebaseConfig` לקובץ `config.js`.

**3. מפתח שירות לכתיבה מהסוכנים.** https://console.firebase.google.com ← Project settings ← Service accounts ← Generate new private key. יורד קובץ JSON.

**4. מפתח Gemini (מסלול חינמי).** https://aistudio.google.com/app/apikey ← Create API key. אין צורך במפתח Claude.

**5. סודות ב-GitHub.** במאגר: Settings ← Secrets and variables ← Actions (https://github.com/YOUR_USER/stock-agents/settings/secrets/actions) ← New repository secret:
- `GEMINI_API_KEY` = המפתח משלב 4
- `FIREBASE_SERVICE_ACCOUNT` = כל תוכן קובץ ה-JSON משלב 3

**6. אירוח האתר.** במאגר: Settings ← Pages (https://github.com/YOUR_USER/stock-agents/settings/pages) ← Source: Deploy from a branch ← main / root. האתר יעלה בכתובת `https://YOUR_USER.github.io/stock-agents/`. ב-Firebase: Authentication ← Settings ← Authorized domains לא נדרש, כי האתר רק קורא.

**7. הרצה יזומה.** באתר לחצו על כפתור ההרצה, פתחו את GitHub Actions, בחרו `Run workflow` והגדירו `scan` לסריקת שוק או `ticker` לניתוח סימול. אין להדביק PAT באתר או לשמור אותו בדפדפן.

**8. בדיקה ראשונה.** במאגר: Actions ← Stock Agents ← Run workflow ← mode=scan.

## עלויות וכוונון (משתנים ב-`analyze.yml`, תחת `env`)
- `SCAN_DEPTH` (ברירת מחדל 3 ב־Workflow): כמה מועמדים עוברים חקירה מלאה. אפשר לשנות את משתנה הסביבה ב־Workflow.
- `DEBATE_ROUNDS` (ברירת מחדל 1 ב־Workflow): מספר סבבי הדיון בין השור לדוב.
- `GEMINI_DELAY` (12 שניות ב־Workflow): השהיה שמרנית בין קריאות כדי לצמצם חריגה ממכסות חינמיות.
- הרשימה שנסרקת היא `UNIVERSE` ב-`run.py`, אפשר להוסיף ולהסיר סימולים.

## מקורות ואיכות נתונים
- כל חקירה אוספת עד 36 פריטים, ובסריקה גם 24 פריטי מאקרו, מתקשורת כלכלית בישראל (גלובס, כלכליסט, דהמרקר, ביזפורטל, טיימס אוף ישראל), בעולם (Reuters, FT, WSJ, Bloomberg, CNBC, MarketWatch) ומסקירות מומחים (Seeking Alpha, Morningstar, Barron's, בנקי השקעות ומוסדות כמו Goldman Sachs, JPMorgan, IMF).
- ניתוח החברה כולל מדדים פיננסיים ודוחות רבעוניים כש־Yahoo Finance מספק אותם; ניתוח קרנות סל כולל החזקות וחשיפות סקטוריאליות כשנתונים אלה זמינים.
- האיסוף מבוסס Google News RSS ומקורות ציבוריים. המערכת מנסה לקרוא טקסט מלא בעד 10 כתבות לכל ניתוח (ועד 8 במאקרו); כשגישה נחסמת, היא מסמנת שהמידע מבוסס תקציר או כותרת בלבד. גם טקסט מלא אינו תחליף לקריאת דוח מקורי. מקור שנכשל מדולג ומופיע בלוג של ההרצה. הרשימות בראש `agents/sources.py` ניתנות לעריכה.
- יש הגבלה של 3 כתבות לכל כלי תקשורת, כדי שמקור אחד לא ישלוט.
- הסוכנים נדרשים לצטט מקורות בצורה [מספר], לציין סתירות בין מקורות ולא להמציא. באתר, כל [מספר] בשיחה הוא קישור למקור, ובסוף החקירה יש רשימה מלאה, מחירי יעד ושדרוגים/הורדות של אנליסטים.

## בדיקות קוד
ה־Workflow `Validate Stock Agents` בודק בכל שינוי ל־main את תחביר קובצי Python ואת תחביר JavaScript שבדף.

## מגבלות ששווה להכיר
- נתוני שוק מ־yfinance (חינמי ולא רשמי; ייתכנו עיכובים, חוסרים או תיקונים). Gemini free tier ו־Firebase Spark כפופים למכסות ולשינויים של הספקים. אין התחייבות לזמינות חינמית ללא הגבלה. סנטימנט נגזר מכותרות ומומנטום ולא מרשתות חברתיות.
- הציון "לפני פריצה" הוא סינון כמותי (התכווצות תנודתיות, צבירת נפחים, חוזק יחסי), לא תחזית. הסוכנים עוזרים לחקור ולהפריך, והחלטת ההשקעה שלכם.

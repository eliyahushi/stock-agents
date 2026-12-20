# חדר המסחר של הסוכנים

אתר שמריץ צוות סוכני AI (בהשראת TradingAgents): אסטרטג עולמי + 4 אנליסטים ← ויכוח שור/דוב ← סוחר + 3 מנהלי סיכונים ← מנהל תיק שמאשר או פוסל.
כל בוקר נסרק היקום (קרנות סל ומניות), מדורגים מועמדים לפי "ציון לפני פריצה", ורק המובילים עוברים חקירה מלאה. התוצאות נשמרות ב-Firebase ומוצגות באתר, עם טווח קצר וארוך ומחירי כניסה/יציאה/סטופ.

**איך זה בנוי:** האתר (`index.html`) הוא סטטי וקורא מ-Firestore. הסוכנים (`agents/run.py`) רצים ב-GitHub Actions: כל בוקר אוטומטית, ובלחיצת כפתור באתר. אין שרת לתחזק והכול חינמי חוץ מקריאות ה-API של Claude.

## הקמה, שלב אחרי שלב

**1. מאגר GitHub.** פתחו https://github.com/new ושם `stock-agents` (אם תבחרו שם אחר, עדכנו אותו ב-`config.js`). העלו אליו את כל הקבצים מהתיקייה הזו.

**2. Firebase.**
1. היכנסו ל-https://console.firebase.google.com ← Add project.
2. בתפריט: Build ← Firestore Database ← Create database ← Production mode ← בחרו אזור (eur3 מתאים לישראל).
3. Firestore ← לשונית Rules ← הדביקו את תוכן `firestore.rules` ← Publish.
4. Project settings (גלגל שיניים) ← General ← Your apps ← אייקון `</>` ← Register app ← העתיקו את `firebaseConfig` לקובץ `config.js`.

**3. מפתח שירות לכתיבה מהסוכנים.** https://console.firebase.google.com ← Project settings ← Service accounts ← Generate new private key. יורד קובץ JSON.

**4. מפתח Claude.** https://console.anthropic.com/settings/keys ← Create key.

**5. סודות ב-GitHub.** במאגר: Settings ← Secrets and variables ← Actions (https://github.com/YOUR_USER/stock-agents/settings/secrets/actions) ← New repository secret:
- `ANTHROPIC_API_KEY` = המפתח משלב 4
- `FIREBASE_SERVICE_ACCOUNT` = כל תוכן קובץ ה-JSON משלב 3

**6. אירוח האתר.** במאגר: Settings ← Pages (https://github.com/YOUR_USER/stock-agents/settings/pages) ← Source: Deploy from a branch ← main / root. האתר יעלה בכתובת `https://YOUR_USER.github.io/stock-agents/`. ב-Firebase: Authentication ← Settings ← Authorized domains לא נדרש, כי האתר רק קורא.

**7. כפתורי ההרצה באתר.** באתר לחצו "הגדרות" והדביקו טוקן: https://github.com/settings/personal-access-tokens/new ← Only select repositories ← stock-agents ← Repository permissions ← Actions: Read and write.

**8. בדיקה ראשונה.** במאגר: Actions ← Stock Agents ← Run workflow ← mode=scan.

## עלויות וכוונון (משתנים ב-`analyze.yml`, תחת `env`)
- `SCAN_DEPTH` (ברירת מחדל 5): כמה מועמדים עוברים חקירה מלאה. כל חקירה ≈ 14 קריאות Claude.
- `DEBATE_ROUNDS` (ברירת מחדל 2): סבבי שור/דוב.
- `MODEL`: ברירת מחדל `claude-sonnet-4-6`.
- הרשימה שנסרקת היא `UNIVERSE` ב-`run.py`, אפשר להוסיף ולהסיר סימולים.

## מקורות ואיכות נתונים
- כל חקירה אוספת עד 36 פריטים, ובסריקה גם 24 פריטי מאקרו, מתקשורת כלכלית בישראל (גלובס, כלכליסט, דהמרקר, ביזפורטל, טיימס אוף ישראל), בעולם (Reuters, FT, WSJ, Bloomberg, CNBC, MarketWatch) ומסקירות מומחים (Seeking Alpha, Morningstar, Barron's, בנקי השקעות ומוסדות כמו Goldman Sachs, JPMorgan, IMF).
- האיסוף דרך חיפוש Google News RSS, מקור שנכשל מדולג ומופיע בלוג של ההרצה. הרשימות בראש `agents/sources.py` ניתנות לעריכה.
- יש הגבלה של 3 כתבות לכל כלי תקשורת, כדי שמקור אחד לא ישלוט.
- הסוכנים נדרשים לצטט מקורות בצורה [מספר], לציין סתירות בין מקורות ולא להמציא. באתר, כל [מספר] בשיחה הוא קישור למקור, ובסוף החקירה יש רשימה מלאה, מחירי יעד ושדרוגים/הורדות של אנליסטים.

## מגבלות ששווה להכיר
- נתוני השוק והחדשות מ-yfinance (חינמי, לא רשמי, לפעמים חסר). סנטימנט נגזר מכותרות ומומנטום ולא מרשתות חברתיות.
- הציון "לפני פריצה" הוא סינון כמותי (התכווצות תנודתיות, צבירת נפחים, חוזק יחסי), לא תחזית. הסוכנים עוזרים לחקור ולהפריך, והחלטת ההשקעה שלכם.

#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""جولة واحدة من بوت عروض Jumia - نسخة GitHub Actions.

التحويل عن النسخة الأصلية (بدون تغيير الأقسام ولا الفلاتر ولا الكابشن ولا بارامترات الأفلييت):
1. جولة واحدة لكل تشغيل بدل اللوب الانهائي: السكربت بيخلص ويقفل.
2. الأقسام متقسمة 4 مجموعات (a,b,c,d) وكل تشغيل بياخد مجموعة واحدة، عشان التشغيل يخلص بسرعة.
3. ذاكرة عدم التكرار بقت في ملف JSON جوه المستودع (jumia_seen_<group>.json) بدل الرام، ومدتها 24 ساعة زي الأصل.
4. التوكن ومعرّف الشات من أسرار المستودع (BOT_TOKEN و CHAT_ID) مش من ملف .env.
5. إصلاح تسريب التوكن: أي رسالة خطأ بتتطبع بتمر على redact() اللي بيمسح التوكن من النص.
6. السحب بقى requests + BeautifulSoup بدل متصفح: جميا نفسها في robots.txt بتسمح بالسكرابينج
   لو الـ user-agent معرّف نفسه كبوت ومالكه واضح، وبتمنع الـ user-agents المزيفة.
   عشان كده البوت بيعلن نفسه بـ BOT_UA بدل ما يتنكر كروم.

التشغيل:
  python jumia_round.py --group a
  python jumia_round.py --group a --dry-run
"""

import argparse
import json
import os
import re
import sys
import threading
import time

import requests
from bs4 import BeautifulSoup

try:  # محليًا بس؛ على GitHub Actions القيم بتيجي من الأسرار
    from dotenv import load_dotenv

    load_dotenv()
except Exception:
    pass

AFFILIATE_PARAMS = "utm_source=JFORCE&utm_medium=JF_Affiliate&utm_campaign=JF_Affiliate_EG&adj_label=casid*fae27863-85d1-4160-9596-b24228dd5e34%5Etype*jforce"

EXCLUDED_WORDS = ["biker", "leggings", "bottom", "belt", "carpi", "collection", "shorts", "مجموعة", "شورت", "حزام"]

TARGETS = [
    {
        "name": "DeFacto Jackets",
        "url": "https://www.jumia.com.eg/ar/defacto/?q=defacto+jackect&sort=highest-price&shop_premium_services=shop_express",
        "max_pages": 4,
    },
    {
        "name": "DeFacto Jeans",
        "url": "https://www.jumia.com.eg/ar/defacto/?q=defacto+jeans&sort=highest-price&shop_premium_services=shop_express",
        "max_pages": 9,
    },
    {
        "name": "Colins Jackets",
        "url": "https://www.jumia.com.eg/ar/colin-s/?q=colins+jacket&sort=lowest-price&shop_premium_services=shop_express",
        "max_pages": 2,
    },
    {
        "name": "DeFacto Pajama",
        "url": "https://www.jumia.com.eg/ar/catalog/?q=defacto+pajama&sort=highest-price&shop_premium_services=shop_express",
        "max_pages": 2,
    },
    {
        "name": "DeFacto Women's Dress",
        "url": "https://www.jumia.com.eg/ar/defacto/?q=defacto+women+s+dress&sort=highest-price&shop_premium_services=shop_express",
        "max_pages": 3,
    },
    {
        "name": "LC Waikiki Women's Jackets",
        "url": "https://www.jumia.com.eg/ar/mlp-lc-waikiki-store/womens-coats-jackets-vests/?sort=lowest-price",
        "max_pages": 3,
        "max_price": 650,
    },
    {
        "name": "LC Waikiki Girl's Jackets",
        "url": "https://www.jumia.com.eg/ar/girl-jackets-coats/lc-waikiki-marketplace/?sort=lowest-price",
        "max_pages": 3,
        "max_price": 650,
    },
    {
        "name": "LC Waikiki Men's Jackets",
        "url": "https://www.jumia.com.eg/ar/mens-jackets-coats/lc-waikiki/?sort=lowest-price",
        "max_pages": 3,
        "max_price": 650,
    },
    {
        "name": "LC Waikiki Boy's Jackets",
        "url": "https://www.jumia.com.eg/ar/boys-coats-jackets-gilets/lc-waikiki/?sort=lowest-price",
        "max_pages": 3,
        "max_price": 650,
    },
]

SITE_ROOT = "https://www.jumia.com.eg"

# هوية البوت: جميا في robots.txt بتسمح بالسكرابينج للبوتات اللي معرّفة نفسها ومالكها واضح
# وبتمنع الـ user-agents المزيفة، فالبوت بيعلن نفسه بدل ما يتنكر كمتصفح.
BOT_UA = "JumiaDealRadar/1.0 (+https://github.com/fayzamustafa/jumia-radar)"

# الحد الأدنى للخصم في الأقسام اللي مالهاش سعر أقصى
MIN_DISCOUNT_PERCENT = 70

# مدة عدم تكرار إرسال نفس الرابط
SEEN_TTL_SECONDS = 86400

TELEGRAM_TIMEOUT_SECONDS = 20
TELEGRAM_MAX_ATTEMPTS = 5

# robots.txt بتسمح بـ 200 طلب في الدقيقة: بنحط فاصل آمن بين الطلبات
MIN_REQUEST_INTERVAL_SECONDS = 0.5
PAGE_DELAY_SECONDS = 1.5

HEADERS = {
    "User-Agent": BOT_UA,
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "ar-EG,ar;q=0.9,en-US;q=0.8,en;q=0.7",
}

# تقسيم الأقسام لمجموعات. كل مجموعة بتشتغل في جوب لوحدها عشان التشغيل يخلص بسرعة.
GROUPS = {
    "a": ["DeFacto Jackets", "Colins Jackets", "DeFacto Pajama"],
    "b": ["DeFacto Jeans"],
    "c": ["DeFacto Women's Dress", "LC Waikiki Women's Jackets", "LC Waikiki Girl's Jackets"],
    "d": ["LC Waikiki Men's Jackets", "LC Waikiki Boy's Jackets"],
}

BOT_TOKEN = ""
CHAT_ID = ""
DRY_RUN = False

sent = {}
lock = threading.Lock()
telegram_lock = threading.Lock()
stats = {}
stats_lock = threading.Lock()
request_lock = threading.Lock()
last_request_at = [0.0]


def redact(text):
    """تمسح توكن البوت من أي نص قبل طبعه."""
    out = str(text)
    if BOT_TOKEN:
        out = out.replace(BOT_TOKEN, "***")
    return out


def load_config():
    """تقرأ التوكن ومعرّف المحادثة من البيئة وتفشل برسالة واضحة لو ناقصين."""
    token = os.getenv("BOT_TOKEN", "").strip()
    chat_id = os.getenv("CHAT_ID", "").strip()

    missing = [name for name, value in (("BOT_TOKEN", token), ("CHAT_ID", chat_id)) if not value]
    if missing:
        raise SystemExit(
            "❌ إعدادات ناقصة: " + " و ".join(missing) + "\n"
            "على GitHub Actions لازم يكون فيه سيكرت JUMIA_TELEGRAM_TOKEN و JUMIA_CHAT_ID، "
            "والووركفلو بيحطهم في BOT_TOKEN و CHAT_ID. محليًا حطهم في .env."
        )

    return token, chat_id


def extract_price(text):
    match = re.search(r"(\d+(?:,\d+)*(?:\.\d+)?)", text)
    if not match:
        return None
    return int(float(match.group(1).replace(",", "")))


def fetch(url):
    """طلب واحد بفاصل آمن بين الطلبات. يرجع (html, error)."""
    with request_lock:
        wait = MIN_REQUEST_INTERVAL_SECONDS - (time.time() - last_request_at[0])
        if wait > 0:
            time.sleep(wait)
        last_request_at[0] = time.time()

    try:
        res = requests.get(url, headers=HEADERS, timeout=30)
    except requests.RequestException as e:
        return None, f"network: {type(e).__name__}: {redact(e)}"

    if res.status_code != 200:
        head = (res.text or "")[:100].replace("\n", " ")
        return None, f"HTTP {res.status_code}: {head}"

    return res.text, None


def send_telegram(photo_url, caption):
    with telegram_lock:
        if DRY_RUN:
            print("🧪 DRY RUN: كان هيتبعت " + redact(photo_url))
            print("🧪 DRY RUN caption:\n" + redact(caption))
            return True

        for attempt in range(1, TELEGRAM_MAX_ATTEMPTS + 1):
            try:
                res = requests.post(
                    f"https://api.telegram.org/bot{BOT_TOKEN}/sendPhoto",
                    data={
                        "chat_id": CHAT_ID,
                        "photo": photo_url,
                        "caption": caption,
                    },
                    timeout=TELEGRAM_TIMEOUT_SECONDS,
                )

            except requests.RequestException as e:
                # ⚠️ نص الاستثناء فيه الرابط اللي جواه التوكن، فبيمر على redact قبل الطباعة
                print(f"❌ Telegram network error (attempt {attempt}/{TELEGRAM_MAX_ATTEMPTS}):", redact(e))
                time.sleep(5)
                continue

            if res.status_code == 200:
                print("✅ تم الإرسال إلى تلجرام بنجاح!")
                time.sleep(2)
                return True

            if res.status_code == 429:
                retry_after = 5
                try:
                    retry_after = int(res.json().get("parameters", {}).get("retry_after", 5))
                except ValueError:
                    pass
                print(f"⏳ تلجرام يطلب الانتظار: {retry_after} ثانية...")
                time.sleep(retry_after + 1)
                continue

            print(f"❌ Telegram Error: {redact(res.text)}")
            return False

        print(f"❌ Telegram: تعذّر الإرسال بعد {TELEGRAM_MAX_ATTEMPTS} محاولات.")
        return False


def run_scraper(target):
    base_url = target["url"]
    max_pages = target["max_pages"]
    target_name = target["name"]
    max_price = target.get("max_price")
    sep = "&" if "?" in base_url else "?"

    scan_sent = 0
    page_errors = 0
    empty_pages = 0
    pages_read = 0
    requests_made = 0

    try:
        # تنظيف الروابط الأقدم من 24 ساعة
        current_time = time.time()
        with lock:
            expired_links = [link for link, timestamp in sent.items() if current_time - timestamp > SEEN_TTL_SECONDS]
            for link in expired_links:
                del sent[link]

        for page_num in range(1, max_pages + 1):
            page_url = f"{base_url}{sep}page={page_num}"
            print(f"\n[{target_name}] Scanning page {page_num}")

            html, err = fetch(page_url)
            requests_made += 1

            if html is None:
                page_errors += 1
                print(f"[{target_name}] Page {page_num}: {err}")
                if "403" in (err or ""):
                    print(f"[{target_name}] 403 غالبًا كلاودفلير: إما البوت مش معرّف نفسه أو الـ IP محجوب.")
                continue

            pages_read += 1
            soup = BeautifulSoup(html, "html.parser")
            products = soup.select("article.prd")
            print(f"[{target_name}] Products found: {len(products)}")

            if not products:
                empty_pages += 1
                print(f"[{target_name}] Page {page_num}: مفيش كروت منتجات، غالبًا دي آخر صفحة - بنوقف هنا.")
                break

            for p_elem in products:
                try:
                    name_tag = p_elem.select_one("h3.name")
                    price_tag = p_elem.select_one(".prc")

                    if not name_tag or not price_tag:
                        continue

                    name = name_tag.text.strip()

                    # استبعاد الكلمات المحظورة
                    if any(word in name.lower() for word in EXCLUDED_WORDS):
                        continue

                    price = extract_price(price_tag.text)
                    if price is None:
                        continue

                    discount_tag = p_elem.select_one(".bdg._dsct")
                    discount_percent = 0
                    if discount_tag:
                        discount_text = discount_tag.text.strip()
                        match = re.search(r"(\d+)", discount_text)
                        if match:
                            discount_percent = int(match.group(1))

                    if max_price is not None:
                        if price > max_price:
                            continue
                    else:
                        if discount_percent < MIN_DISCOUNT_PERCENT:
                            continue

                    link_tag = p_elem.select_one("a.core")
                    if not link_tag:
                        continue

                    link = link_tag.get("href", "")
                    if not link:
                        continue

                    if link.startswith("//"):
                        link = "https:" + link
                    elif not link.startswith("http"):
                        link = SITE_ROOT + link

                    img_tag = p_elem.select_one("img")
                    if not img_tag:
                        continue

                    img = img_tag.get("data-src") or img_tag.get("src")
                    if not img or img.startswith("data:"):
                        continue

                    # منع التكرار بين الـ Threads: نحجز الرابط قبل الإرسال
                    with lock:
                        if link in sent:
                            continue
                        sent[link] = time.time()

                    separator = "&" if "?" in link else "?"
                    affiliate_link = f"{link}{separator}{AFFILIATE_PARAMS}"

                    caption = (
                        f"🔥 خصم جامد\n\n"
                        f"🛍 الاسم:\n{name}\n\n"
                        f"💰 السعر:\n{price} جنيه\n\n"
                        f"🏷 الخصم:\n{discount_percent}%\n\n"
                        f"🔗 الرابط:\n{affiliate_link}"
                    )

                    print(f"[{target_name}] FOUND {discount_percent}% -> {name}")

                    if send_telegram(img, caption):
                        scan_sent += 1
                    else:
                        # الإرسال فشل: نرفع الحجز عشان نحاول تاني في الجولة الجاية
                        with lock:
                            sent.pop(link, None)

                    time.sleep(2)

                except Exception as e:
                    print(f"[{target_name}] Product error:", e)

            time.sleep(PAGE_DELAY_SECONDS)

    finally:
        with stats_lock:
            stats[target_name] = {
                "pages": max_pages,
                "pages_read": pages_read,
                "page_errors": page_errors,
                "empty_pages": empty_pages,
                "requests": requests_made,
                "sent": scan_sent,
            }
        print(
            f"[{target_name}] جولة واحدة خلصت: {scan_sent} رسالة، {page_errors} خطأ صفحة، "
            f"{empty_pages} صفحة فاضية، {requests_made} طلب."
        )


def load_seen(path):
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        raw = data.get("seen") if isinstance(data, dict) else None
        if isinstance(raw, dict):
            return {str(k): float(v) for k, v in raw.items()}
    except FileNotFoundError:
        pass
    except Exception as e:
        print("⚠️ مقدرتش أقرأ ملف الذاكرة:", redact(e))
    return {}


def save_seen(path):
    now = time.time()
    fresh = {link: ts for link, ts in sent.items() if now - ts <= SEEN_TTL_SECONDS}
    with open(path, "w", encoding="utf-8") as f:
        json.dump({"saved_at": int(now), "ttl_seconds": SEEN_TTL_SECONDS, "seen": fresh}, f, ensure_ascii=False, indent=1)
    print(f"💾 ذاكرة عدم التكرار: {len(fresh)} رابط محفوظ في {path}")


def main():
    global BOT_TOKEN, CHAT_ID, DRY_RUN

    ap = argparse.ArgumentParser()
    ap.add_argument("--group", default="a", choices=sorted(GROUPS), help="مجموعة الأقسام المطلوبة")
    ap.add_argument("--seen-file", default=None, help="ملف ذاكرة عدم التكرار (افتراضي jumia_seen_<group>.json)")
    ap.add_argument("--dry-run", action="store_true", help="يعرض اللي هيتبعت من غير ما يبعت")
    args = ap.parse_args()

    DRY_RUN = args.dry_run
    seen_path = args.seen_file or f"jumia_seen_{args.group}.json"

    BOT_TOKEN, CHAT_ID = load_config()

    wanted = set(GROUPS[args.group])
    targets = [t for t in TARGETS if t["name"] in wanted]
    missing = wanted - {t["name"] for t in targets}
    if missing:
        raise SystemExit("❌ أقسام مش موجودة في TARGETS: " + ", ".join(sorted(missing)))

    seen = load_seen(seen_path)
    sent.update(seen)
    print(f"🤖 جولة واحدة - المجموعة {args.group} - {len(targets)} قسم - ذاكرة {len(seen)} رابط"
          + (" - DRY RUN" if DRY_RUN else ""))
    print(f"🪪 الهوية: {BOT_UA}")

    threads = []
    for target in targets:
        t = threading.Thread(target=run_scraper, args=(target,), name=target["name"])
        t.start()
        threads.append(t)
    for t in threads:
        t.join()

    if DRY_RUN:
        print("🧪 DRY RUN: مش هحفظ الذاكرة.")
    else:
        save_seen(seen_path)

    total_sent = sum(s["sent"] for s in stats.values())
    total_requests = sum(s["requests"] for s in stats.values())
    total_errors = sum(s["page_errors"] for s in stats.values())
    print("\n===== ملخص الجولة =====")
    for name, s in stats.items():
        print(f"  {name}: صفحات مقروءة {s['pages_read']} | مرسَل {s['sent']} | أخطاء {s['page_errors']} | فاضية {s['empty_pages']} | طلبات {s['requests']}")
    print(f"الإجمالي: {total_requests} طلب، {total_sent} رسالة، {total_errors} خطأ صفحة.")
    return 0


if __name__ == "__main__":
    sys.exit(main())

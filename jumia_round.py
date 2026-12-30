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
7. قائمة «ابعت كل جولة» في ملف jumia_always_send.json: منتجات معيّنة بتتبعت في كل جولة
   بتظهر فيها من غير انتظار الـ24 ساعة (بطلب المستخدم، 15 ديسمبر 2026).
8. منع التكرار بقى بيمسك نفس المنتج حتى لو جوميا نزّلته بـid تاني (28 ديسمبر 2026):
   بصمة المنتج = الاسم بعد التطبيع + السعر. نفس الاسم ونفس السعر = نفس المنتج،
   حتى لو اللينك ورقم المنتج مختلفين.
9. نسخة القناة بعد 180 ثانية، وطابورها محفوظ لكل مجموعة بين الجولات في jumia_channel_queue_<group>.json.


التشغيل:
  python jumia_round.py --group a
  python jumia_round.py --group a --dry-run
"""

import argparse
import uuid
import json
import os
import re
import sys
import threading
import time
from urllib.parse import urlsplit

import requests
from bs4 import BeautifulSoup

try:  # محليًا بس؛ على GitHub Actions القيم بتيجي من الأسرار
    from dotenv import load_dotenv

    load_dotenv()
except Exception:
    pass

AFFILIATE_PARAMS = "utm_source=JFORCE&utm_medium=JF_Affiliate&utm_campaign=JF_Affiliate_EG&adj_label=casid*39d654ef-50fb-4271-90c2-0b5c903dc1c1%5Etype*jforce"

EXCLUDED_WORDS = ["biker", "leggings", "bottom", "belt", "carpi", "collection", "shorts", "مجموعة", "شورت", "حزام", "تي شيرت", "تنورة", "جيبة", "جيبه", "skirt", "bermuda", "برمودا"]

# كلمات مستبعدة زيادة على أقسام البحث الجديدة بس (بوت / سنيكرز): عايزين أحذية بس،
# مفيش شرابات ولا شباشب ولا صنادل ولا سلايدات - عربي وإنجليزي.
FOOTWEAR_EXCLUDED_WORDS = [
    "sock", "slipper", "sandal", "flip flop", "flip-flop", "flipflop",
    "slide", "mule", "clog", "house boot", "house shoe",
    "جوارب", "شراب", "سليبر", "شبشب", "شباشب", "صندل", "صنادل", "سلايد", "منزلي",
    # البحث بيرجع كمان هدوم وأطقم فيها حذاء، فبنستبعدها هي كمان
    "set of", "outlet set", "pants", "jeans", "jumpsuit", "dress", "shirt", "jacket", "pyjama", "pajama",
    "بنطلون", "جينز", "جمبسوت", "بدلة", "طقم", "أطقم", "تيشيرت", "فستان", "قميص", "بيجاما", "جاكيت", "ملابس",
]

# استبعاد منتجات الأطفال والبيبي من قسم البوتات بس (بطلب المستخدم)
KIDS_EXCLUDED_WORDS = [
    "baby", "kids", "kid", "boy", "girl", "infant", "toddler", "pre-walker", "prewalker",
    "newborn", "child", "junior",
    "أطفال", "اطفال", "طفل", "بيبي", "ولاد", "بنات", "رضع", "مولود", "صغار", "هوم بوت",
]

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
    {
        "name": "LC Waikiki Sneakers",
        "url": "https://www.jumia.com.eg/ar/sneakers/lc-waikiki/?sort=lowest-price",
        "max_pages": 3,
        # قاعدة القسم ده لوحده: سعر أقل من 600 جنيه أو خصم أعلى من 60% (أي واحدة فيهم تكفي)
        "rule": {"price_under": 600, "discount_over": 60},
    },
    {
        # بحث جوميا عن بوتات إل سي وايكيكي: 6 صفحات دلوقتي، السقف 8 لو النتايج زادت
        "name": "LC Waikiki Boots",
        "url": "https://www.jumia.com.eg/ar/lc-waikiki/?q=lc+waikiki+boots&sort=lowest-price",
        "max_pages": 8,
        "rule": {"price_under": 600, "discount_over": 60},
        "exclude": FOOTWEAR_EXCLUDED_WORDS + KIDS_EXCLUDED_WORDS,
    },
    {
        # بحث جوميا عن سنيكرز إل سي وايكيكي: 10 صفحات دلوقتي، السقف 12 لو النتايج زادت
        "name": "LC Waikiki Sneaker Search",
        "url": "https://www.jumia.com.eg/ar/lc-waikiki/?q=lc+waikiki+sneaker&sort=lowest-price",
        "max_pages": 12,
        "rule": {"price_under": 600, "discount_over": 60},
        "exclude": FOOTWEAR_EXCLUDED_WORDS,
    },
    {
        # قسم ترينديول (بطلب المستخدم، 13 ديسمبر 2026): صفحة واحدة كل جولة بس
        # عشان ميعملش زحمة. الشرط جاي من فلتر ماركة ترينديول فوق: خصم فوق 80% أو سعر أقل من 300 جنيه.
        "name": "Trendyol",
        "url": "https://www.jumia.com.eg/ar/catalog/?q=trendyol&sort=lowest-price",
        "max_pages": 1,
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
CHANNEL_DELAY_SECONDS = 180

# robots.txt بتسمح بـ 200 طلب في الدقيقة: بنحط فاصل آمن بين الطلبات
MIN_REQUEST_INTERVAL_SECONDS = 0.5
PAGE_DELAY_SECONDS = 0.5
# لما جوميا ترد 403 (تحدي كلاودفلير) بنستنى شوية ونحاول نفس الصفحة مرة واحدة كمان
RETRY_403_PAUSE_SECONDS = 12

HEADERS = {
    "User-Agent": BOT_UA,
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "ar-EG,ar;q=0.9,en-US;q=0.8,en;q=0.7",
}

# تقسيم الأقسام لمجموعات. كل مجموعة بتشتغل في جوب لوحدها عشان التشغيل يخلص بسرعة.
GROUPS = {
    "a": ["DeFacto Jackets", "Colins Jackets", "DeFacto Pajama", "LC Waikiki Boots"],
    "b": ["DeFacto Jeans", "Trendyol"],
    "c": ["DeFacto Women's Dress", "LC Waikiki Women's Jackets", "LC Waikiki Girl's Jackets"],
    "d": ["LC Waikiki Men's Jackets", "LC Waikiki Boy's Jackets", "LC Waikiki Sneakers", "LC Waikiki Sneaker Search"],
}

# منتجات معيّنة اختارها المستخدم (13 ديسمبر): مش هتتكرر حتى لو جاكيت أو سنيكر.
# المطابقة بالـ id اللي في آخر لينك المنتج (مثال: ...-134689105.html أو ...-mpg3963696.html).
NEVER_REPEAT_PRODUCT_IDS = {
    "134689105", "135074812", "mpg3963696", "134688546", "mpg3971780",
    "134691266", "134772275", "135146419", "134692263", "134770890",
    "135341472", "130594739", "135541550", "135543536", "134043053",
    "134566399", "135410577", "mpg3969083", "130207514",
    "130616874", "134069537", "130207522", "134689568",
    "135127491", "135173980", "135410757", "134082372",
    "135127154", "134085344", "130207513", "130207582",
    "130207583", "130207580", "130207550", "130207509",
    "130207531", "130207541", "130207556", "130207510",
    "134169805", "135150131",
    "129189984", "130207589", "134015953", "134085217",
    "134085803", "134089579", "134204373", "134373581",
    "134390414", "134508498", "134689428", "134689429",
    "134875134", "135065751", "135067607", "135127155",
    "135127272", "135127299", "135149306", "135150448",
    "135150930", "135304812", "135305730", "135336328",
    "135357562", "135410606",
}


# ===== منع بالعنوان (25 ديسمبر 2026) =====
# جوميا بتنزّل نفس المنتج بأكتر من id، فمنع الـ id لوحده بيسيب نسخة تانية من نفس
# المنتج (نفس الاسم والسعر) تعدّي وتتبعت تاني. القايمة دي بتقفل النسخ دي بالعنوان.
BLOCKED_TITLES = [
    "Colins جاكيت حريمي - Isla Wash - أزرق غامق",
    "Colins جاكيت رجالي - أسود",
    "Colins جاكيت رجالي - رمادي فاتح",
    "Culotte High Waist Crop Fit Crop Jean Snow Washed Pants",
    "Defacto 100% Cotton Cropped Fit Pocketed Denim Shirt",
    "Defacto 100% Cotton Cropped Fit Pocketed Jeans Shirt",
    "Defacto Basic Mini Summer Dress",
    "Defacto Bodycon Body Wrapping Polo Neck Striped Ribbed Short Sleeve Mini Dress",
    "Defacto Boys' Regular Fit Mid-Rise Standard Fit Straight Leg Jeans",
    "Defacto Fall In Love Regular Fit Crew Neck Short Sleeve Pajamas Top",
    "Defacto Girl Kids Embroidered Jean Cap Hat",
    "Defacto Girl Regular Fit Short Sleeve Knitted Pyjamas - Anthra",
    "Defacto Paperbag High Waist Solid Leg Jean Pants",
    "Defacto Patterned Linen Blend Floral Strappy Midi Dress",
    "Defacto Square Neck Linen Blend Short Sleeve Midi Summer Dress",
    "Defacto Straight Fit Solid Leg Basic Jean Pants Men Kids",
    "Defacto V Neck Floral Short Sleeve Midi Dress",
    "Defacto V-neck Gofre Textured Sleeveless Dress",
    "Defacto Wide Leg Comfortable and Relaxed Wide Leg Jeans - Girls",
    "Defacto Woman C Neck Regular Fit Long Sleeve Woven Dress - Beige",
    "Defacto Woman Denim Short - Black",
    "Defacto Woman Knitted Dress - Yellow",
    "Defacto Woman Shirt Neck A Line Short Sleeve Woven Dress - Black",
    "Defacto Woman Square Neck Fit And Flare Short Sleeve Woven Dress - Brown",
    "Defacto Woman Square Neck Fit And Flare Short Sleeve Woven Dress - Navy",
    "Defacto بنطال جينز مستقيم للنساء من ديفكتو",
    "Defacto بنطال جينز ناعم من ديفاكتو، مصنوع من القطن بنسبة 100%، بخصر عالٍ وطول يصل إلى الكاحل",
    "Defacto بنطلون جينز عالي الخصر بطول الكاحل من ديفاكتو",
    "Defacto بنطلون جينز مريح للنساء من ديفاكتو",
    "Defacto بنطلون جينز واسع الساق للفتيات - ديفكتو",
    "Defacto بيجامة بناتية ذات أكمام طويلة من ديفاكٹو بتصميم ضيق",
    "Defacto بيجامة بناتية طويلة الأكمام بتصميم مريح من ديفكتو",
    "Defacto بيجامة ديفكتو للفتيات بقصة عادية وأكمام طويلة",
    "Defacto ديفاكتو جينز Lina مام فيت بتفاصيل ممزقة وخصر عالٍ بطول الكاحل",
    "Defacto سروال جينز نسائي مريح مستقيم من ديفكتو",
    "Defacto فستان تريكو بولو عنق مزود بأكمام قصيرة من ديفاكتو للنساء",
    "Defacto فستان جسم ضيق للنساء من ديفكتو برقبة دائرية وأكمام قصيرة",
    "Defacto فستان ديفكتو للنساء بتصميم ضيق مع حمالات ونسج",
    "Defacto فستان قصير الأكمام بياقة على شكل حرف V وقصة عادية",
    "Defacto فستان قصير للحوامل بنقشة مربعات وقصة عادية من ديفاكتو",
    "Defacto فستان قميص نسائي قصير الأكمام من ديفاكتو - مقاس عادي",
    "Defacto فستان نسائي ضيق من ديفكتو بكتف واحد بدون أكمام",
    "Defacto فستان نسائي من دي فاكتو بقصة منتظمة بياقة قميص وأكمام قصيرة",
    "Defacto قميص بيجاما واسع وذو تصميم مميز من ديفاكتو كول، بأكمام قصيرة وياقة بيجاما منقوشة.",
    "Girl Regular Fit Short Sleeve Knitted Pyjamas - Anthra",
    "High Waist Pocket Jean Pants - Defacto",
    "LC Waikiki Hook and Loop Baby Boy's First Step Shoes",
    "LC Waikiki Laced Boy's Soccer Shoes",
    "LC Waikiki Suede Look Girls' Sneakers",
    "LC Waikiki U Neck Jersey Men's Vest 3-Pack",
    "LC Waikiki جاكيت بناتي بغطاء رأس من إل سي وايكيكي",
    "LC Waikiki حذاء رياضي للأطفال الرضع من إل سي وايكيكي مزود بشريط لاصق",
    "LC Waikiki حذاء رياضي للأولاد من إل سي وايكيكي مطبوع",
    "LC Waikiki حذاء رياضي مطبوع عليه صورة تويتي من إل سي وايكيكي للأطفال الرضع قبل المشي",
    "LC Waikiki سترة نسائية من إل سي وايكيكي بياقة على شكل حرف V",
    "LC Waikiki صدرية بدون أكمام برقبة دائرية للأولاد",
    "Lace-Up Boy's Sneakers - LC Waikiki",
    "Paperbag High Waist Solid Leg Jean Pants - Defacto",
    "Trendyol بلوزة نسائية بتصميم بولو من ترينديول باللون الفوشيا",
    "Trendyol تيشيرت ترينديول أسود واسع مخطط بأكمام قصيرة، مقاس XS",
    "V-neck Gofre Textured Sleeveless Dress - Defacto",
    "بنطلون جينز عالي الخصر بطول الكاحل من ديفاكتو - Defacto",
    "جاكيت بناتي بغطاء رأس من إل سي وايكيكي - LC Waikiki",
    "جاكيت حريمي - Joan Wash - أسود - Colins",
    "جاكيت حريمي - أوف وايت - Colins",
    "جاكيت رجالي - رمادي ميلانج - Colins",
    "جاكيت قميص حمل من الفلانيل بأكمام طويلة ونقشة مربعات - LC",
]

def _title_tokens(value):
    text = str(value or "").lower()
    text = re.sub(r"[^0-9a-z\u0600-\u06FF]+", " ", text)
    return {token for token in text.split() if token}

BLOCKED_TITLE_TOKENS = [_title_tokens(title) for title in BLOCKED_TITLES]
print(f"🔒 عناوين ممنوعة: {len(BLOCKED_TITLES)}")

def is_blocked_title(name):
    tokens = _title_tokens(name)
    if not tokens:
        return False
    for blocked_tokens in BLOCKED_TITLE_TOKENS:
        if not blocked_tokens:
            continue
        shared = len(tokens & blocked_tokens)
        union = len(tokens | blocked_tokens)
        if union and shared / union >= 0.8:
            return True
    return False


def product_signature(name, price):
    """بصمة المنتج اللي بتتكسر لو الـid اتغير.

    جوميا بتنزّل نفس المنتج بأكتر من id ولينك، فمفتاح الذاكرة باللينك لوحده بيسيب
    النسخة التانية تعدّي وتتبعت تاني في نفس الـ24 ساعة. البصمة دي بتجمع الاسم بعد
    التطبيع (نفس ترتيب الكلمات مش مهم) مع السعر، عشان الألوان والمقاسات اللي
    بتفرق في الاسم أو السعر تفضل منتجات مختلفة زي ما هي.
    """
    tokens = sorted(_title_tokens(name))
    if not tokens:
        return None
    return "sig:" + " ".join(tokens) + "|" + str(price)
PRODUCT_ID_RE = re.compile(r"-((?:mpg)?\d+)\.html(?:$|[?#])")

# ===== قائمة «ابعت كل جولة» (بطلب المستخدم، 15 ديسمبر 2026) =====
# المنتجات اللي في الملف ده بتتبعت في كل جولة بتظهر فيها، من غير انتظار الـ24 ساعة.
# شرط القسم (السعر/الخصم) وفلتر المخزون لسه شغالين عليها زي أي منتج تاني.
# القايمة في ملف إعدادات منفصل عشان تتعدل من غير ما نلمس السكربت.
ALWAYS_SEND_CONFIG_PATH = "jumia_always_send.json"


def load_always_send(path=ALWAYS_SEND_CONFIG_PATH):
    """أرقام المنتجات اللي المفروض تتبعت كل جولة، من ملف الإعدادات."""
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except FileNotFoundError:
        print(f"ℹ️ مفيش ملف {path}: مفيش استثناءات «ابعت كل جولة».")
        return set()
    except Exception as e:
        print(f"⚠️ مقدرتش أقرأ {path}:", e)
        return set()
    raw = data.get("product_ids") if isinstance(data, dict) else data
    if not isinstance(raw, list):
        return set()
    return {str(x).strip() for x in raw if str(x).strip()}


ALWAYS_SEND_PRODUCT_IDS = load_always_send()

PRODUCT_RULES_CONFIG_PATH = "jumia_product_rules.json"


def load_product_rules(path=PRODUCT_RULES_CONFIG_PATH):
    """Load direct product-page rules; invalid entries are skipped without stopping a round."""
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except FileNotFoundError:
        print(f"ℹ️ مفيش ملف {path}: مفيش فحوص مباشرة لمنتجات مخصوصة.")
        return {}
    except Exception as e:
        print(f"⚠️ مقدرتش أقرأ {path}: {type(e).__name__}")
        return {}

    if not isinstance(data, dict):
        print(f"⚠️ ملف {path} لازم يكون كائن JSON.")
        return {}

    rules = {}
    for raw_product_id, raw_rule in data.items():
        product_id = str(raw_product_id).strip()
        if not product_id or not isinstance(raw_rule, dict):
            print(f"⚠️ قاعدة منتج غير صالحة في {path}.")
            continue

        discount_over = raw_rule.get("discount_over")
        max_price = raw_rule.get("max_price")
        if (discount_over is None) == (max_price is None):
            print(f"⚠️ لازم تحدد قاعدة واحدة فقط، خصم أو حد سعر، للمنتج {product_id}.")
            continue
        if discount_over is not None and (
            isinstance(discount_over, bool) or not isinstance(discount_over, int) or not 0 <= discount_over <= 100
        ):
            print(f"⚠️ حد الخصم غير صالح للمنتج {product_id}.")
            continue
        if max_price is not None and (
            isinstance(max_price, bool) or not isinstance(max_price, int) or max_price <= 0
        ):
            print(f"⚠️ حد السعر غير صالح للمنتج {product_id}.")
            continue

        url = str(raw_rule.get("url", "")).strip()
        parsed_url = urlsplit(url)
        match = PRODUCT_ID_RE.search(parsed_url.path)
        if (
            parsed_url.scheme != "https"
            or parsed_url.netloc.lower() != "www.jumia.com.eg"
            or not match
            or match.group(1) != product_id
        ):
            print(f"⚠️ رابط صفحة المنتج غير صالح للمنتج {product_id}.")
            continue

        rule = {"url": url}
        if discount_over is not None:
            rule["discount_over"] = discount_over
        if max_price is not None:
            rule["max_price"] = max_price
        rules[product_id] = rule
    return rules


PRODUCT_RULES = load_product_rules()


SIZE_GATE_CONFIG_PATH = "jumia_size_gate.json"


def normalize_size_label(value):
    """Normalize a Jumia variant label such as 'EU 40' to '40'."""
    match = re.search(r"(\d+(?:\.\d+)?)", str(value or ""))
    if not match:
        return ""
    size = match.group(1)
    return size[:-2] if size.endswith(".0") else size


def load_size_gates(path=SIZE_GATE_CONFIG_PATH):
    """Load required in-stock sizes by product ID; fail closed if config is invalid."""
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except FileNotFoundError:
        raise SystemExit(f"❌ ملف قواعد المقاسات غير موجود: {path}")
    except Exception as e:
        raise SystemExit(f"❌ مقدرتش أقرأ ملف قواعد المقاسات {path}: {e}")

    if not isinstance(data, dict):
        raise SystemExit(f"❌ ملف قواعد المقاسات {path} لازم يكون كائن JSON")

    rules = {}
    for product_id, raw_sizes in data.items():
        if not isinstance(raw_sizes, list):
            raise SystemExit(f"❌ قائمة المقاسات غير صالحة للمنتج {product_id}")
        sizes = [normalize_size_label(size) for size in raw_sizes]
        sizes = [size for size in sizes if size]
        if not sizes:
            raise SystemExit(f"❌ مفيش مقاسات صالحة للمنتج {product_id}")
        rules[str(product_id).strip()] = sizes
    return rules


SIZE_GATE_RULES = load_size_gates()
ROUND_STARTED_AT = time.time()

# منتجات معيّنة بتفضل ممنوعة من التكرار، إلا لو السعر نزل لحد السعر ده أو أقل (بطلب المستخدم، 13 ديسمبر).
# 799 معناها "أقل من 800" لأن الأسعار أعداد صحيحة.
PRICE_UNLOCK_PRODUCT_IDS = {
    "135305752": 800,
    "135305767": 800,
    "134692254": 799,
}


# ===== ماركة ترينديول (بطلب المستخدم، 13 ديسمبر 2026) =====
# أي منتج ماركته ترينديول بيتبعت لو الخصم فوق 80% أو السعر أقل من 300 جنيه،
# بدل شرط القسم اللي ظهر فيه. باقي الفلاتر شغالة عليه زي أي منتج تاني:
# قايمة NEVER_REPEAT_PRODUCT_IDS، وقاعدة PRICE_UNLOCK_PRODUCT_IDS، وفلتر التكرار، والمخزون.
TRENDYOL_BRANDS = {"trendyol", "trendyolmilla"}
TRENDYOL_DISCOUNT_OVER = 80
TRENDYOL_PRICE_UNDER = 300
BRAND_ATTRS = ("data-ga4-item_brand", "data-moengage-brand_name")


def brand_from_card(p_elem):
    """ماركة المنتج من كارت القائمة: data-ga4-item_brand أو data-moengage-brand_name."""
    for tag in [p_elem] + p_elem.find_all(True):
        for attr in BRAND_ATTRS:
            value = tag.get(attr)
            if value and str(value).strip():
                return str(value).strip()
    return ""


def is_trendyol_brand(brand):
    """ترينديول من خانة الماركة بس، مش من اسم المنتج."""
    low = (brand or "").strip().lower().replace(" ", "")
    return low in TRENDYOL_BRANDS or low.startswith("trendyol")


def product_id_from_link(link):
    """الـ id الرقمي اللي في آخر لينك المنتج، أو نص فاضي لو مش موجود."""
    match = PRODUCT_ID_RE.search(link or "")
    return match.group(1) if match else ""


def product_link_from_card(p_elem):
    """Normalized product link from a Jumia listing card."""
    link_tag = p_elem.select_one("a.core")
    if not link_tag:
        return ""
    link = link_tag.get("href", "")
    if not link:
        return ""
    if link.startswith("//"):
        return "https:" + link
    if not link.startswith("http"):
        return SITE_ROOT + link
    return link


BOT_TOKEN = ""
CHAT_TARGETS = []
CHANNEL_QUEUE = None
DRY_RUN = False
chat_stats = {}
chat_fail_stats = {}

sent = {}
# الروابط اللي كانت محفوظة من جولات سابقة (قبل ما الجولة دي تحجز أي حاجة)
# بقت بتستخدم في قاعدة الـ 800 جنيه بس: المنتج اللي اتبعت قبل كده مبيتبعتش تاني إلا لو نزل سعره.
carried = set()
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
    """Read the bot token and the two ordered Telegram destinations."""
    token = os.getenv("BOT_TOKEN", "").strip()
    group_chat_id = os.getenv("JUMIA_GROUP_CHAT_ID", "").strip()
    channel_chat_id = os.getenv("JUMIA_CHAT_ID", "").strip()

    missing = []
    if not token:
        missing.append("BOT_TOKEN")
    if not group_chat_id:
        missing.append("JUMIA_GROUP_CHAT_ID")
    if not channel_chat_id:
        missing.append("JUMIA_CHAT_ID")
    if missing:
        raise SystemExit(
            "❌ إعدادات ناقصة: " + " و ".join(missing) + "\n"
            "على GitHub Actions لازم يكون فيه سيكرت JUMIA_TELEGRAM_TOKEN و "
            "JUMIA_GROUP_CHAT_ID و JUMIA_CHAT_ID. محليًا حطهم في .env."
        )

    return token, [group_chat_id, channel_chat_id]


def telegram_api(method, params=None):
    """نداء واحد لواجهة تليجرام (قراءة زي getChat مثلًا). يرجع (result, error)."""
    url = f"https://api.telegram.org/bot{BOT_TOKEN}/{method}"
    try:
        res = requests.post(url, data=params or {}, timeout=TELEGRAM_TIMEOUT_SECONDS)
    except requests.RequestException as e:
        return None, f"network: {type(e).__name__}: {redact(e)}"

    try:
        data = res.json()
    except ValueError:
        return None, f"HTTP {res.status_code}: {redact(res.text)[:120]}"

    if not data.get("ok"):
        return None, str(data.get("description") or f"HTTP {res.status_code}")
    return data.get("result"), None


def preflight_chats(chat_ids):
    """يتأكد من كل شات بـ getChat قبل أي إرسال، ويصلّح صيغة آيدي القناة لو ناقصها السالب."""
    targets = []
    for raw in chat_ids:
        result, err = telegram_api("getChat", {"chat_id": raw})
        used = raw
        if result is None and re.fullmatch(r"100\d{10}", raw or ""):
            alt = "-" + raw
            result2, err2 = telegram_api("getChat", {"chat_id": alt})
            if result2 is not None:
                result = result2
                used = alt
                print(f"💬 {raw}: اتقبل بصيغة {alt}")
            else:
                err = err2

        if result is None:
            print(f"⚠️ شات {raw}: getChat فشل ({err}) - هنستبعده من الجولة")
            targets.append({"id": raw, "ok": False, "label": raw})
            continue

        label = result.get("title") or result.get("username") or result.get("first_name") or used
        print(f"💬 شات {used}: تمام - {label} ({result.get('type')})")
        targets.append({"id": str(result.get("id", used)), "ok": True, "label": str(label)})
    return targets


def extract_price(text):
    match = re.search(r"(\d+(?:,\d+)*(?:\.\d+)?)", text)
    if not match:
        return None
    return int(float(match.group(1).replace(",", "")))


def fetch_once(url):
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


def fetch(url):
    """زي fetch_once، بس لو جوميا ردت 403 بنستنى ونحاول نفس الصفحة مرة واحدة كمان."""
    html, err = fetch_once(url)
    if err and err.startswith("HTTP 403"):
        print(f"\u23f3 403 على الصفحة - هستنى {RETRY_403_PAUSE_SECONDS} ثانية وأحاول تاني: {url}")
        time.sleep(RETRY_403_PAUSE_SECONDS)
        html, err = fetch_once(url)
        if err:
            print(f"\u274c 403 تاني بعد المحاولة التانية: {url}")
        else:
            print(f"\u2705 المحاولة التانية نجحت: {url}")
    return html, err


def normalize_stock_text(text):
    """Normalize Arabic stock labels so spacing and diacritics don't hide them."""
    text = str(text or "").translate(str.maketrans({"أ": "ا", "إ": "ا", "آ": "ا", "ى": "ي"}))
    text = re.sub(r"[\u064b-\u065f\u0670\u0640]", "", text)
    return re.sub(r"\s+", " ", text).strip()


def product_in_stock(url, html=None):
    """Return whether the product page clearly offers an enabled add-to-cart button.

    Fail closed for a missing button, its disabled attribute, or Arabic sold-out
    labels on the button/page. Unknown button markup also fails closed.
    """
    if html is None:
        html, err = fetch(url)
        if html is None:
            return False, f"الصفحة مش راضية تفتح ({err})"

    soup = BeautifulSoup(html, "html.parser")
    box = soup.find(id="add-to-cart")
    if box is None:
        return False, "مفيش زرار إضافة للسلة في الصفحة"

    button = box if box.name == "button" else box.find("button")
    if button is None:
        return False, "مفيش زرار إضافة للسلة جوّه خانة الشراء"

    if button.has_attr("disabled"):
        return False, "خلص من المخزن (زرار الإضافة معطّل)"

    button_text = normalize_stock_text(button.get_text(" ", strip=True))
    button_unavailable = ("تم البيع بالكامل", "المنتج غير متوفر")
    if any(label in button_text for label in button_unavailable):
        return False, f"خلص من المخزن (نص الزرار: {button_text})"

    page_text = normalize_stock_text(soup.get_text(" ", strip=True))
    page_unavailable = ("لقد نفذ المخزون", "لا يتوفر المنتج حاليا")
    if any(label in page_text for label in page_unavailable):
        return False, "خلص من المخزن (نص الصفحة يعلن عدم التوفر)"

    classes = [str(c) for c in (button.get("class") or [])]
    if "disabled" in classes:
        return False, "خلص من المخزن (زرار الإضافة معطّل)"
    if "add" not in classes:
        return False, f"زرار الإضافة مش واضح (class: {' '.join(classes)})"
    return True, ""



def product_sizes_in_stock(url):
    """Return currently available simpleSku sizes from a Jumia product page."""
    html, err = fetch(url)
    if html is None:
        return None, f"الصفحة مش راضية تفتح ({err})"

    soup = BeautifulSoup(html, "html.parser")
    options = soup.select('input[name="simpleSku"][type="radio"]')
    if not options:
        return None, "مفيش محدد مقاسات في الصفحة"

    available = set()
    labels_found = 0
    for option in options:
        option_id = option.get("id")
        label = soup.find("label", attrs={"for": option_id}) if option_id else None
        if label is None:
            continue
        size = normalize_size_label(label.get_text(" ", strip=True))
        if not size:
            continue
        labels_found += 1

        classes = set(str(c) for c in (option.get("class") or []))
        unavailable = (
            option.has_attr("disabled")
            or "disabled" in classes
            or "_dis" in classes
        )
        if not unavailable:
            available.add(size)

    if not labels_found:
        return None, "مفيش أسماء مقاسات مقروءة في المحدد"
    return available, ""


def parse_product_page(html):
    """Read the displayed product name, price, discount badge and image from a Jumia page."""
    soup = BeautifulSoup(html, "html.parser")
    name_tag = soup.select_one("main h1") or soup.find("h1")
    price_tag = soup.find(class_="-prxs")
    discount_tag = soup.find(class_="_dsct")
    image_tag = soup.find("meta", property="og:image")
    if not name_tag or not price_tag or not image_tag:
        return None, "missing product name, price or image"

    name = name_tag.get_text(" ", strip=True)
    price = extract_price(price_tag.get_text(" ", strip=True))
    if price is None:
        return None, "unreadable product price"

    discount_percent = 0
    if discount_tag:
        match = re.search(r"(\d+)", discount_tag.get_text(" ", strip=True))
        if match:
            discount_percent = int(match.group(1))

    image = str(image_tag.get("content", "")).strip()
    if not image or image.startswith("data:"):
        return None, "unreadable product image"
    return {
        "name": name,
        "price": price,
        "discount_percent": discount_percent,
        "image": image,
    }, None


def run_direct_product_checks():
    """Check explicitly ruled products once per workflow dispatch, outside category targets."""
    summary = {"sent": 0, "requests": 0, "errors": 0}
    for pid, rule in sorted(PRODUCT_RULES.items()):
        link = rule["url"]
        reserved = False
        price = "n/a"
        discount_percent = "n/a"
        stock_status = "out"
        excluded_word = None
        decision = "skip:page-fetch"
        try:
            html, err = fetch(link)
            summary["requests"] += 1
            if html is None:
                summary["errors"] += 1
                print(f"[Direct product {pid}] Page fetch failed: {err}")
                decision = "skip:page-fetch"
                continue

            details, parse_error = parse_product_page(html)
            if details is None:
                summary["errors"] += 1
                print(f"[Direct product {pid}] Page parse failed: {parse_error}")
                decision = "skip:page-parse"
                continue

            discount_percent = details["discount_percent"]
            price = details["price"]
            name = details["name"]
            in_stock, stock_note = product_in_stock(link, html=html)
            stock_status = "in" if in_stock else "out"
            excluded_word = next((word for word in EXCLUDED_WORDS if word in name.lower() and not (word == "belt" and pid in {"135173129", "135173130"})), None)
            decision = "skip:criteria"
            if "max_price" in rule:
                print(
                    f"[Direct product {pid}] Parsed price {price} EGP, discount {discount_percent}%; "
                    f"required price <= {rule['max_price']} EGP."
                )
            else:
                print(
                    f"[Direct product {pid}] Parsed price {price} EGP, discount {discount_percent}%; "
                    f"required discount > {rule['discount_over']}%."
                )

            if any(word in name.lower() for word in EXCLUDED_WORDS if not (word == "belt" and pid in {"135173129", "135173130"})):
                print(f"[Direct product {pid}] Skipped by excluded words: {name}")
                decision = "skip:excluded-word"
                continue
            if "max_price" in rule and price > rule["max_price"]:
                print(f"[Direct product {pid}] Not eligible at {price} EGP.")
                decision = "skip:price"
                continue
            if "discount_over" in rule and discount_percent <= rule["discount_over"]:
                print(f"[Direct product {pid}] Not eligible at {discount_percent}%.")
                decision = "skip:discount"
                continue

            if pid in NEVER_REPEAT_PRODUCT_IDS and pid not in ALWAYS_SEND_PRODUCT_IDS:
                print(f"[Direct product {pid}] Skipped by the never-repeat rule.")
                decision = "skip:never-repeat"
                continue

            if pid not in ALWAYS_SEND_PRODUCT_IDS and is_blocked_title(name):
                print(f"[Direct product {pid}] Skipped by the blocked-title rule: {name}")
                decision = "skip:blocked-title"
                continue

            price_limit = PRICE_UNLOCK_PRODUCT_IDS.get(pid)
            if price_limit is not None and link in carried and price > price_limit:
                print(f"[Direct product {pid}] Skipped by the existing price-unlock rule.")
                decision = "skip:price-unlock"
                continue

            signature = product_signature(name, price)

            if pid in ALWAYS_SEND_PRODUCT_IDS:
                with lock:
                    if sent.get(link, 0.0) < ROUND_STARTED_AT:
                        sent.pop(link, None)
                    if signature and sent.get(signature, 0.0) < ROUND_STARTED_AT:
                        sent.pop(signature, None)

            if link in sent or (signature and signature in sent):
                print(f"[Direct product {pid}] Skipped as already sent this round or within the repeat window.")
                decision = "skip:repeat-window"
                continue

            if pid in SIZE_GATE_RULES:
                required_sizes = SIZE_GATE_RULES[pid]
                summary["requests"] += 1
                available_sizes, size_note = product_sizes_in_stock(link)
                if available_sizes is None:
                    print(f"[Direct product {pid}] Skipped because size check failed: {size_note}")
                    decision = "skip:size-check"
                    continue
                matching_sizes = [size for size in required_sizes if size in available_sizes]
                if not matching_sizes:
                    print(f"[Direct product {pid}] Skipped because no required size is in stock.")
                    decision = "skip:size-unavailable"
                    continue

            summary["requests"] += 1
            in_stock, stock_note = product_in_stock(link)
            stock_status = "in" if in_stock else "out"
            if not in_stock:
                print(f"[Direct product {pid}] Skipped because stock check failed: {stock_note}")
                decision = "skip:stock"
                continue

            with lock:
                if link in sent or (signature and signature in sent):
                    decision = "skip:repeat-race"
                    continue
                sent[link] = time.time()
                if signature:
                    sent[signature] = sent[link]
            reserved = True

            separator = "&" if "?" in link else "?"
            affiliate_link = f"{link}{separator}{AFFILIATE_PARAMS}"
            caption, fallback_caption, reply_markup = build_offer_message(
                name, price, discount_percent, affiliate_link
            )
            print(f"[Direct product {pid}] FOUND {discount_percent}% -> {name}")
            if send_telegram(
                details["image"], caption,
                fallback_caption=fallback_caption,
                reply_markup=reply_markup,
            ):
                decision = "send"
                summary["sent"] += 1
            else:
                decision = "skip:send-failed"
                with lock:
                    sent.pop(link, None)
                    if signature:
                        sent.pop(signature, None)
                reserved = False
        except Exception as e:
            decision = "skip:error"
            summary["errors"] += 1
            if reserved:
                with lock:
                    sent.pop(link, None)
                    if signature:
                        sent.pop(signature, None)
            print(f"[Direct product {pid}] Check failed; continuing: {type(e).__name__}")
        finally:
            print(f"DIRECT id={pid} price={price} discount={discount_percent}% stock={stock_status} excluded={excluded_word or 'none'} decision={decision}")
    return summary


class PersistentChannelQueue:
    """Persist delayed channel copies so short workflow runs cannot drop them."""

    def __init__(self, target, path):
        self.target = target
        self.path = path
        self.lock = threading.Lock()
        self.pending = self._load()
        if not os.path.exists(self.path):
            self._save_locked()

    def _load(self):
        try:
            with open(self.path, encoding="utf-8") as f:
                data = json.load(f)
        except FileNotFoundError:
            return []
        if not isinstance(data, dict) or data.get("version") != 1:
            raise ValueError(f"Unsupported channel queue format: {self.path}")
        items = data.get("items")
        if not isinstance(items, list):
            raise ValueError(f"Invalid channel queue items: {self.path}")
        for item in items:
            if not isinstance(item, dict) or not all(
                key in item for key in ("id", "group_sent_at", "due_at", "photo_url", "caption")
            ):
                raise ValueError(f"Invalid item in channel queue: {self.path}")
            item["group_sent_at"] = float(item["group_sent_at"])
            item["due_at"] = float(item["due_at"])
            item["photo_url"] = str(item["photo_url"])
            item["caption"] = str(item["caption"])
            if "fallback_caption" in item:
                item["fallback_caption"] = str(item["fallback_caption"])
            if "reply_markup" in item and not isinstance(item["reply_markup"], dict):
                raise ValueError(f"Invalid reply_markup in channel queue: {self.path}")
        return items

    def _save_locked(self):
        temp_path = self.path + f".{os.getpid()}.tmp"
        try:
            with open(temp_path, "w", encoding="utf-8") as f:
                json.dump({"version": 1, "items": self.pending}, f, ensure_ascii=False, indent=1)
                f.write("\n")
            os.replace(temp_path, self.path)
        finally:
            if os.path.exists(temp_path):
                os.remove(temp_path)

    def enqueue(
        self,
        photo_url,
        caption,
        delay_seconds,
        group_sent_at=None,
        reply_markup=None,
        fallback_caption=None,
    ):
        group_sent_at = time.time() if group_sent_at is None else float(group_sent_at)
        item = {
            "id": uuid.uuid4().hex,
            "group_sent_at": group_sent_at,
            "due_at": group_sent_at + max(0, float(delay_seconds)),
            "photo_url": photo_url,
            "caption": caption,
        }
        if reply_markup is not None:
            item["reply_markup"] = reply_markup
        if fallback_caption is not None:
            item["fallback_caption"] = str(fallback_caption)
        with self.lock:
            old_pending = self.pending
            self.pending = old_pending + [item]
            try:
                self._save_locked()
            except Exception:
                self.pending = old_pending
                raise
        print(
            f"⏱️ قناة: اتجدول id={item['id']}؛ الجروب={item['group_sent_at']:.3f}، "
            f"القناة بعد {max(0, int(delay_seconds))} ثانية عند {item['due_at']:.3f}."
        )
        return item["id"]

    def flush_due(self, now=None):
        now = time.time() if now is None else float(now)
        with self.lock:
            due_items = [item for item in self.pending if item["due_at"] <= now]
            waiting = len(self.pending) - len(due_items)
        if waiting:
            print(f"📥 طابور القناة: {waiting} نسخة لسه ميعادها مجاش.")
        if not due_items:
            return 0

        delivered = 0
        for item in due_items:
            if not self.target["ok"]:
                _record_chat_failure(self.target)
                print(f"❌ قناة جوميا غير متاحة؛ الطابور محتفظ بـ id={item['id']}.")
                continue
            try:
                if item.get("reply_markup") is not None:
                    ok, _used_button = _send_photo_with_button_fallback(
                        self.target,
                        item["photo_url"],
                        item["caption"],
                        item.get("fallback_caption", item["caption"]),
                        item["reply_markup"],
                    )
                else:
                    ok = _send_photo_to_target(self.target, item["photo_url"], item["caption"])
            except Exception as e:
                print(f"❌ فشل تصريف id={item['id']}؛ هيفضل محفوظ: {type(e).__name__}: {redact(e)}")
                ok = False
            if not ok:
                print(f"⚠️ القناة ما استلمتش id={item['id']}؛ هيتعاد في جولة لاحقة.")
                continue
            with self.lock:
                old_pending = self.pending
                self.pending = [queued for queued in old_pending if queued["id"] != item["id"]]
                try:
                    self._save_locked()
                except Exception:
                    self.pending = old_pending
                    print(f"❌ الإرسال تم لكن تعذر حفظ حالة الطابور لـ id={item['id']}؛ قد يعاد الإرسال لاحقاً.")
                    raise
            sent_at = time.time()
            print(
                f"✅ القناة استلمت id={item['id']}؛ الاستحقاق={item['due_at']:.3f}، "
                f"الإرسال={sent_at:.3f}، التأخير الفعلي={sent_at - item['group_sent_at']:.1f} ثانية."
            )
            delivered += 1
        return delivered

def build_offer_message(name, price, discount_percent, affiliate_link):
    """Build the link-in-caption message and matching inline button."""
    caption = (
        f"🔥 خصم جامد\n\n"
        f"🛍 الاسم:\n{name}\n\n"
        f"💰 السعر:\n{price} جنيه\n\n"
        f"🏷 الخصم:\n{discount_percent}%\n\n"
        f"🔗 الرابط:\n{affiliate_link}"
    )
    fallback_caption = caption
    reply_markup = {
        "inline_keyboard": [[{"text": "شوف العرض على جوميا", "url": affiliate_link}]]
    }
    return caption, fallback_caption, reply_markup


def _record_chat_success(target):
    with stats_lock:
        chat_stats[target["id"]] = chat_stats.get(target["id"], 0) + 1


def _record_chat_failure(target):
    with stats_lock:
        label = target["label"]
        chat_fail_stats[label] = chat_fail_stats.get(label, 0) + 1


def _send_photo_to_target(target, photo_url, caption, reply_markup=None, record_stats=True):
    if not target["ok"]:
        if record_stats:
            _record_chat_failure(target)
        print(f"❌ الشات مش صالح للإرسال: {target['label']}")
        return False

    data = {
        "chat_id": target["id"],
        "photo": photo_url,
        "caption": caption,
    }
    if reply_markup is not None:
        data["reply_markup"] = json.dumps(reply_markup, ensure_ascii=False)

    with telegram_lock:
        for attempt in range(1, TELEGRAM_MAX_ATTEMPTS + 1):
            try:
                res = requests.post(
                    f"https://api.telegram.org/bot{BOT_TOKEN}/sendPhoto",
                    data=data,
                    timeout=TELEGRAM_TIMEOUT_SECONDS,
                )
            except requests.RequestException as e:
                print(
                    f"❌ Telegram network error {target['label']} "
                    f"(attempt {attempt}/{TELEGRAM_MAX_ATTEMPTS}):",
                    redact(e),
                )
                time.sleep(5)
                continue

            if res.status_code == 200:
                if reply_markup is not None:
                    try:
                        message = res.json().get("result", {})
                        rows = message.get("reply_markup", {}).get("inline_keyboard", [])
                        expected = reply_markup.get("inline_keyboard", [])
                        returned_button = rows[0][0] if rows and rows[0] else {}
                        expected_button = expected[0][0] if expected and expected[0] else {}
                        confirmed = (
                            returned_button.get("text") == expected_button.get("text")
                            and returned_button.get("url") == expected_button.get("url")
                        )
                    except Exception:
                        confirmed = False
                    if not confirmed:
                        print(f"⚠️ Telegram ردّ بنجاح لكن لم يؤكد زرار الرابط لـ {target['label']}.")
                        return False
                if record_stats:
                    _record_chat_success(target)
                time.sleep(2)
                return True

            if res.status_code == 429:
                retry_after = 5
                try:
                    retry_after = int(res.json().get("parameters", {}).get("retry_after", 5))
                except Exception:
                    pass
                print(f"⏳ تلجرام يطلب الانتظار ({target['label']}): {retry_after} ثانية...")
                time.sleep(retry_after + 1)
                continue

            print(f"❌ Telegram Error {target['label']}: {redact(res.text)}")
            break

        if record_stats:
            _record_chat_failure(target)
        print(f"❌ مقدرتش أبعت لـ {target['label']}")
        return False


def _send_photo_with_button_fallback(target, photo_url, caption, fallback_caption, reply_markup):
    """Try the inline button first, then send the original caption if it fails."""
    if _send_photo_to_target(
        target,
        photo_url,
        caption,
        reply_markup=reply_markup,
        record_stats=False,
    ):
        _record_chat_success(target)
        print(f"✅ Telegram أكد زرار الرابط في صورة العرض لـ {target['label']}.")
        return True, True

    print(f"⚠️ زرار الرابط ما اتأكدش لـ {target['label']}؛ هبعت نص الرسالة باللينك من غير زرار.")
    fallback_sent = _send_photo_to_target(target, photo_url, fallback_caption)
    if fallback_sent:
        print(f"✅ رسالة اللينك وصلت لـ {target['label']} من غير زرار.")
    return fallback_sent, False


def send_telegram(photo_url, caption, fallback_caption=None, reply_markup=None):
    if len(CHAT_TARGETS) != 2:
        print("⚠️ لازم يكون فيه وجهة للجروب ووجهة للقناة.")
        return False

    group_target, channel_target = CHAT_TARGETS
    legacy_caption = fallback_caption or caption
    if DRY_RUN:
        if group_target["ok"]:
            print(f"🧪 DRY RUN: الجروب فوراً لـ {group_target['label']} ({group_target['id']}) " + redact(photo_url))
        if channel_target["ok"]:
            print(
                f"🧪 DRY RUN: نسخة القناة لـ {channel_target['label']} بعد "
                f"{CHANNEL_DELAY_SECONDS} ثانية " + redact(photo_url)
            )
        print("🧪 DRY RUN caption:\n" + redact(caption))
        if reply_markup is not None:
            button = reply_markup["inline_keyboard"][0][0]
            print(f"🧪 DRY RUN button: {button['text']} -> {redact(button['url'])}")
            print("🧪 DRY RUN fallback caption:\n" + redact(legacy_caption))
        return group_target["ok"] or channel_target["ok"]

    if reply_markup is None:
        group_sent = _send_photo_to_target(group_target, photo_url, caption)
        group_used_button = False
    else:
        group_sent, group_used_button = _send_photo_with_button_fallback(
            group_target, photo_url, caption, legacy_caption, reply_markup
        )
    if not group_sent:
        print("⚠️ إرسال الجروب فشل، هبعت العرض للقناة فورًا بدل ما يسقط.")
        if reply_markup is None:
            return _send_photo_to_target(channel_target, photo_url, caption)
        channel_sent, _channel_used_button = _send_photo_with_button_fallback(
            channel_target, photo_url, caption, legacy_caption, reply_markup
        )
        return channel_sent

    queued_caption = caption if group_used_button else legacy_caption
    queued_markup = reply_markup if group_used_button else None
    queued_fallback = legacy_caption if group_used_button else None
    if CHANNEL_QUEUE is None:
        print("❌ طابور القناة مش متجهز؛ هبعت نسخة القناة فوراً عشان العرض ما يضيعش.")
        if queued_markup is None:
            return _send_photo_to_target(channel_target, photo_url, queued_caption)
        channel_sent, _channel_used_button = _send_photo_with_button_fallback(
            channel_target, photo_url, queued_caption, queued_fallback, queued_markup
        )
        return channel_sent
    group_sent_at = time.time()
    try:
        CHANNEL_QUEUE.enqueue(
            photo_url,
            queued_caption,
            CHANNEL_DELAY_SECONDS,
            group_sent_at=group_sent_at,
            reply_markup=queued_markup,
            fallback_caption=queued_fallback,
        )
    except Exception as e:
        print(f"❌ تعذر حفظ طابور القناة؛ هبعت النسخة فوراً عشان العرض ما يضيعش: {type(e).__name__}: {redact(e)}")
        if queued_markup is None:
            return _send_photo_to_target(channel_target, photo_url, queued_caption)
        channel_sent, _channel_used_button = _send_photo_with_button_fallback(
            channel_target, photo_url, queued_caption, queued_fallback, queued_markup
        )
        return channel_sent
    return True


def run_scraper(target):
    base_url = target["url"]
    max_pages = target["max_pages"]
    target_name = target["name"]
    max_price = target.get("max_price")
    custom_rule = target.get("rule")
    excluded_words = EXCLUDED_WORDS + list(target.get("exclude") or [])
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
                    if any(word in name.lower() for word in excluded_words):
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

                    link = product_link_from_card(p_elem)
                    if not link:
                        continue
                    pid = product_id_from_link(link)
                    product_rule = PRODUCT_RULES.get(pid)
                    brand = brand_from_card(p_elem)
                    if product_rule is not None:
                        if discount_percent <= product_rule["discount_over"]:
                            continue
                    elif is_trendyol_brand(brand):
                        # ترينديول: خصم فوق 80% أو سعر أقل من 300 جنيه
                        if not (
                            discount_percent > TRENDYOL_DISCOUNT_OVER
                            or price < TRENDYOL_PRICE_UNDER
                        ):
                            continue
                    elif custom_rule is not None:
                        price_ok = (
                            "price_under" in custom_rule
                            and price < custom_rule["price_under"]
                        )
                        discount_ok = (
                            "discount_over" in custom_rule
                            and discount_percent > custom_rule["discount_over"]
                        )
                        if not (price_ok or discount_ok):
                            continue
                    elif max_price is not None:
                        if price > max_price:
                            continue
                    else:
                        if discount_percent < MIN_DISCOUNT_PERCENT:
                            continue

                    img_tag = p_elem.select_one("img")
                    if not img_tag:
                        continue

                    img = img_tag.get("data-src") or img_tag.get("src")
                    if not img or img.startswith("data:"):
                        continue

                    # المنتجات اللي في NEVER_REPEAT_PRODUCT_IDS اتبعتت قبل كده والمستخدم
                    # مش عايزها تتكرر تاني نهائيًا: بتتخطى على طول، مفيش استثناء ومفيش
                    # صلاحية 24 ساعة زي باقي المنتجات.
                    if pid in NEVER_REPEAT_PRODUCT_IDS and pid not in ALWAYS_SEND_PRODUCT_IDS:
                        print(f"[{target_name}] ⛔ id {pid} ممنوع من التكرار نهائيًا - مش هيتبعت: {name}")
                        continue

                    if pid not in ALWAYS_SEND_PRODUCT_IDS and is_blocked_title(name):
                        print(f"[{target_name}] ⛔ عنوان في قايمة المنع - مش هيتبعت: {name}")
                        continue

                    # منع التكرار بين الـ Threads: نحجز الرابط قبل الإرسال.
                    # مفيش استثناء للجواكت والسنيكرز خلاص (بطلب المستخدم، 13 ديسمبر 2026):
                    # كل منتج بيتبعت مرة واحدة في مدة الذاكرة زي باقي الأقسام.
                    # منتجات PRICE_UNLOCK_PRODUCT_IDS لسه ممنوعة من التكرار إلا لو السعر نزل.
                    # والتكرار جوه الجولة نفسها ممنوع لكل حاجة.
                    price_limit = PRICE_UNLOCK_PRODUCT_IDS.get(pid)
                    if price_limit is not None and link in carried and price > price_limit:
                        print(f"[{target_name}] ⛔ id {pid} - السعر {price} أعلى من {price_limit}، مش هيتبعت تاني: {name}")
                        continue

                    # استثناء «ابعت كل جولة» (بطلب المستخدم، 15 ديسمبر 2026): المنتجات اللي
                    # في jumia_always_send.json بتتشال من ذاكرة الـ24 ساعة قبل فحص التكرار
                    # عشان تتبعت في كل جولة. اللي اتبعت خلاص في الجولة دي نفسها بيفضل محجوز،
                    # يعني مرة واحدة في الجولة كحد أقصى مش مرة واحدة في العمر.
                    signature = product_signature(name, price)

                    if pid in ALWAYS_SEND_PRODUCT_IDS:
                        with lock:
                            if sent.get(link, 0.0) < ROUND_STARTED_AT:
                                sent.pop(link, None)
                            if signature and sent.get(signature, 0.0) < ROUND_STARTED_AT:
                                sent.pop(signature, None)

                    if link in sent or (signature and signature in sent):
                        continue

                    # المخزون: بنسأل صفحة المنتج بس للحاجات اللي وصلت لهنا وهتتبعت فعلاً
                    if pid in SIZE_GATE_RULES:
                        required_sizes = SIZE_GATE_RULES[pid]
                        available_sizes, size_note = product_sizes_in_stock(link)
                        if available_sizes is None:
                            print(
                                f"[{target_name}] ⛔ id {pid} مش هيتبعت - "
                                f"فشل فحص المقاسات ({size_note}): {name}"
                            )
                            continue

                        matching_sizes = [
                            size for size in required_sizes if size in available_sizes
                        ]
                        if not matching_sizes:
                            required_text = " أو ".join(required_sizes)
                            available_text = ", ".join(sorted(available_sizes)) or "لا يوجد"
                            print(
                                f"[{target_name}] ⛔ id {pid} مش هيتبعت - "
                                f"مفيش مقاس مطلوب متاح ({required_text})، "
                                f"المتاح: {available_text}: {name}"
                            )
                            continue

                    in_stock, stock_note = product_in_stock(link)
                    if not in_stock:
                        print(f"[{target_name}] ⛔ مش هيتبعت - {stock_note}: {name}")
                        continue

                    with lock:
                        if link in sent or (signature and signature in sent):
                            continue
                        sent[link] = time.time()
                        if signature:
                            sent[signature] = sent[link]

                    separator = "&" if "?" in link else "?"
                    affiliate_link = f"{link}{separator}{AFFILIATE_PARAMS}"

                    caption, fallback_caption, reply_markup = build_offer_message(
                        name, price, discount_percent, affiliate_link
                    )

                    print(f"[{target_name}] FOUND {discount_percent}% -> {name}")

                    if send_telegram(
                        img, caption,
                        fallback_caption=fallback_caption,
                        reply_markup=reply_markup,
                    ):
                        scan_sent += 1
                    else:
                        # الإرسال فشل: نرفع الحجز عشان نحاول تاني في الجولة الجاية
                        with lock:
                            sent.pop(link, None)
                            if signature:
                                sent.pop(signature, None)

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
    global BOT_TOKEN, DRY_RUN, CHANNEL_QUEUE

    ap = argparse.ArgumentParser()
    ap.add_argument("--group", default="a", choices=sorted(GROUPS), help="مجموعة الأقسام المطلوبة")
    ap.add_argument("--seen-file", default=None, help="ملف ذاكرة عدم التكرار (افتراضي jumia_seen_<group>.json)")
    ap.add_argument("--queue-file", default=None, help="ملف طابور القناة (افتراضي jumia_channel_queue_<group>.json)")
    ap.add_argument("--dry-run", action="store_true", help="يعرض اللي هيتبعت من غير ما يبعت")
    args = ap.parse_args()

    DRY_RUN = args.dry_run
    seen_path = args.seen_file or f"jumia_seen_{args.group}.json"
    queue_path = args.queue_file or f"jumia_channel_queue_{args.group}.json"

    global CHAT_TARGETS
    BOT_TOKEN, chat_ids = load_config()
    CHAT_TARGETS = preflight_chats(chat_ids)
    if not DRY_RUN:
        CHANNEL_QUEUE = PersistentChannelQueue(CHAT_TARGETS[1], queue_path)
        CHANNEL_QUEUE.flush_due()

    wanted = set(GROUPS[args.group])
    targets = [t for t in TARGETS if t["name"] in wanted]
    missing = wanted - {t["name"] for t in targets}
    if missing:
        raise SystemExit("❌ أقسام مش موجودة في TARGETS: " + ", ".join(sorted(missing)))

    seen = load_seen(seen_path)
    sent.update(seen)
    carried.update(seen)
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

    direct_stats = {"sent": 0, "requests": 0, "errors": 0}
    if args.group == "a":
        direct_stats = run_direct_product_checks()

    if DRY_RUN:
        print("🧪 DRY RUN: مش هحفظ الذاكرة.")
    else:
        save_seen(seen_path)

    total_sent = sum(s["sent"] for s in stats.values()) + direct_stats["sent"]
    total_requests = sum(s["requests"] for s in stats.values()) + direct_stats["requests"]
    total_errors = sum(s["page_errors"] for s in stats.values()) + direct_stats["errors"]
    print("\n===== ملخص الجولة =====")
    for name, s in stats.items():
        print(f"  {name}: صفحات مقروءة {s['pages_read']} | مرسَل {s['sent']} | أخطاء {s['page_errors']} | فاضية {s['empty_pages']} | طلبات {s['requests']}")
    if direct_stats["requests"] or PRODUCT_RULES:
        print(f" المنتجات المباشرة: مرسَل {direct_stats['sent']} | أخطاء {direct_stats['errors']} | طلبات {direct_stats['requests']}")
    print(f"الإجمالي: {total_requests} طلب، {total_sent} رسالة، {total_errors} خطأ صفحة.")
    print("حسب الوجهة:")
    for target in CHAT_TARGETS:
        print(f"  {target['label']}: {chat_stats.get(target['id'], 0)} رسالة وصلت")
    if chat_fail_stats:
        print("إخفاقات الإرسال:")
        for label, count in chat_fail_stats.items():
            print(f"  {label}: {count}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

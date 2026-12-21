from __future__ import annotations

from pathlib import Path

from app.config import PROJECT_ROOT
from app.rag.store import HybridRAGStore

SAMPLE_POLICY_DOC = """# آیین‌نامه قیمت‌گذاری و گارانتی سازمانی

## ۱. قوانین قیمت‌گذاری B2C و B2B
تمام فروشگاه‌های خرده‌فروشی آنلاین (دیجی‌کالا، تکنولایف و ترب) موظف به رعایت قیمت مصوب مصرف‌کننده هستند.
اگر قیمت مشاهده‌شده در هر فروشگاه بیشتر از ۳ درصد زیر قیمت مصوب باشد، سیستم پایش به صورت خودکار هشدار زیرفروشی (Underpricing Alert) صادر می‌کند.

## ۲. سقف تخفیف همکار (B2B)
حداکثر تخفیف مجاز برای همکاران عمده‌فروش و نمایندگان رسمی ۸ درصد نسبت به قیمت مصوب است. اعمال هرگونه تخفیف بالاتر منوط به تایید کتبی مدیر واحد فروش خواهد بود.

## ۳. شرایط گارانتی و خدمات پس از فروش
کلیه تجهیزات گیمینگ، پاور و لوازم جانبی دارای ۱۸ ماه گارانتی تعویض شرکتی هستند.
در صورت بروز نقص فنی در ۶ ماه اول، قطعه بدون هزینه تعمیر یا تعویض می‌شود.
"""

SAMPLE_CATALOG_DOC = """# راهنمای کاتالوگ فنی محصولات

## کیبورد مکانیکال گیمینگ GK-101 (کد کالا: TS-KM-101)
سوییچ مکانیکی Red با عمر ۵۰ میلیون کلیک، نورپردازی RGB و بدنه آلومینیومی مقاوم. مناسب تایپ طولانی و گیمینگ حرفه‌ای.

## پاور کامپیوتر 650 وات GP-650 (کد کالا: TS-PW-404)
منبع تغذیه ۶۵۰ وات استاندارد 80Plus Bronze با فن سایلنت ۱۲۰ میلی‌متری، محافظت کامل در برابر نوسان برق (OVP/UVP/SCP) و کابل‌های تمام مشکی.

## هدست گیمینگ فراگیر GH-303 (کد کالا: TS-HS-303)
صدای فراگیر مجازی ۷.۱ کاناله، میکروفون با قابلیت حذف نویز محیطی و گوشی‌های چرمی تنفس‌پذیر.

## میکروفون استریمر کاندنسر GM-010 (کد کالا: TS-MIC-010)
الگوی قطبی کاردیوید، اتصال مستقیم USB-C بدون نیاز به کارت صدا، همراه با پایه رومیزی ضد لرزش.
"""


def seed_sample_documents(store: HybridRAGStore | None = None) -> list[dict]:
    """Write sample enterprise Markdown docs and ingest them into HybridRAGStore."""
    target_store = store if store is not None else HybridRAGStore()
    docs_dir = PROJECT_ROOT / "data" / "sample_docs"
    docs_dir.mkdir(parents=True, exist_ok=True)

    files = {
        "pricing_and_warranty_policy.md": SAMPLE_POLICY_DOC,
        "product_catalog_guide.md": SAMPLE_CATALOG_DOC,
    }

    results: list[dict] = []
    for name, content in files.items():
        path: Path = docs_dir / name
        path.write_text(content, encoding="utf-8")
        results.append(target_store.ingest_file(path))
    return results

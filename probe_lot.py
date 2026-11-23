"""
Проверка таймера abetter.bid на эталонных лотах Copart.
Только разрешённые robots.txt пути (/year-2020-2022, /page-N), пауза 3–5 с.
"""
import json
import random
import re
import time
from datetime import datetime, timedelta, timezone

import requests

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")
H = {"User-Agent": UA, "Accept-Language": "en-US,en;q=0.9"}
BASE = "https://abetter.bid/en/car-finder/type-automobiles/make-honda/model-cr-v/year-2020-2022"
BISHKEK = timezone(timedelta(hours=6))
# эталон от пользователя: лот Copart -> время старта (Бишкек)
EXPECTED = {"76187726": "2026-11-24 21:00", "64161916": "2026-11-24 21:00",
            "48842326": "2026-11-24 08:00", "76573376": "2026-11-24 02:00"}

CARD_RE = re.compile(r'<div\s+class="car-card"(.*?)>', re.S)
ATTR_RE = re.compile(r'data-([a-z0-9-]+)="([^"]*)"')

cards = []
for page in range(1, 13):
    url = BASE if page == 1 else f"{BASE}/page-{page}"
    r = requests.get(url, headers=H, timeout=30)
    found = [dict(ATTR_RE.findall(m)) for m in CARD_RE.findall(r.text)]
    print(f"page {page}: {r.status_code}, cards {len(found)}")
    cards += found
    time.sleep(random.uniform(3, 5))

json.dump(cards, open("cards.json", "w", encoding="utf-8"), ensure_ascii=False, indent=1)

# гипотеза: data-id = "10" + номер лота Copart, маска data-lot совпадает с началом
ok = sum(1 for c in cards if c.get("id", "")[2:6] == c.get("lot", "")[:4])
print(f"\nid[2:6] == lot mask prefix: {ok}/{len(cards)}")

print("\nЛот | ожидалось (Бишкек) | abetter.bid timestamp (Бишкек) | совпадает")
for lot, exp in EXPECTED.items():
    c = next((c for c in cards if c.get("id") == "10" + lot), None)
    if not c:
        print(f"{lot} | {exp} | НЕ НАЙДЕН в списке |")
        continue
    ts = c.get("sale-date-timestamp")
    got = datetime.fromtimestamp(int(ts), BISHKEK).strftime("%Y-%m-%d %H:%M") if ts else "нет"
    print(f"{lot} | {exp} | {got} (mask {c.get('lot')}, {c.get('title')}, {c.get('color')}) | {got == exp}")

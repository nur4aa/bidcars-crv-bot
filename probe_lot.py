"""Проба страницы лота abetter.bid (обычный requests.get)."""
import re, requests
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")
H = {"User-Agent": UA, "Accept-Language": "en-US,en;q=0.9"}
lst = requests.get("https://abetter.bid/en/car-finder/type-automobiles/make-honda/model-cr-v/year-2020-2022/page-2",
                   headers=H, timeout=30)
urls = list(dict.fromkeys(re.findall(r'"url":"(https://abetter\.bid/en/\d+-[^"]+)"', lst.text)))
print("page-2:", lst.status_code, "lots:", len(urls))
r = requests.get(urls[0], headers=H, timeout=30)
body = re.sub(r"<(script|style)\b.*?</\1>", "", r.text, flags=re.S | re.I)
txt = re.sub(r"(\s*¦\s*)+", " | ", re.sub(r"<[^>]+?>", " ¦ ", body, flags=re.S))
print("lot:", r.status_code, urls[0], "cloudflare:", "challenge-platform" in r.text or "Just a moment" in r.text)
for k in ("Secondary", "Sale Date", "Sale date", "Auction", "Copart", "IAAI", "Color", "Fuel", "Drive",
          "Odometer", "Primary", "Current bid", "Location", "Highlights", "Estimated"):
    for m in list(re.finditer(re.escape(k), txt))[:2]:
        print(f"  [{k}] {txt[m.start():m.start()+110]}")

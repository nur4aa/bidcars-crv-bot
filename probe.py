"""Проверка: отдаёт ли bid.cars страницы с раннера GitHub."""
import os, re, sys
import requests

URL = ("https://bid.cars/ru/search/results?search-type=filters&status=Active&type=Automobile"
       "&make=Honda&model=CR-V&year-from=2020&year-to=2022&auction-type=All"
       "&odometer-to=100000&drive-type=AWD")
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")
os.makedirs("out", exist_ok=True)

def report(tag, status, text, headers):
    title = re.search(r"<title>(.*?)</title>", text, re.S | re.I)
    cf = any(s in text for s in ("cf-chl", "Just a moment", "challenge-platform", "Attention Required"))
    lots = set(re.findall(r'/ru/lot/[\w-]+', text))
    print(f"[{tag}] status={status} len={len(text)} cf_challenge={cf} "
          f"title={title.group(1).strip()[:100] if title else None!r} lot_links={len(lots)} "
          f"server={headers.get('server')} cf-mitigated={headers.get('cf-mitigated')}")
    for l in list(lots)[:5]:
        print("   ", l)
    with open(f"out/{tag}.html", "w", encoding="utf-8") as f:
        f.write(text)
    return lots

r = requests.get(URL, headers={"User-Agent": UA, "Accept-Language": "ru,en;q=0.8"}, timeout=40)
lots = report("requests_search", r.status_code, r.text, r.headers)

try:
    from curl_cffi import requests as cr
    s = cr.Session(impersonate="chrome")
    r2 = s.get(URL, timeout=40)
    lots |= report("cffi_search", r2.status_code, r2.text, r2.headers)
    if lots:
        lot = "https://bid.cars" + sorted(lots)[0]
        r3 = s.get(lot, timeout=40)
        report("cffi_lot", r3.status_code, r3.text, r3.headers)
        r4 = requests.get(lot, headers={"User-Agent": UA}, timeout=40)
        report("requests_lot", r4.status_code, r4.text, r4.headers)
except Exception as e:
    print("curl_cffi error:", e)

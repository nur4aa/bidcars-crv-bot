"""
Проба: какие агрегаторы аукционов Copart/IAAI отдают данные обычному запросу
с раннера GitHub. Только requests.get с обычным User-Agent — никаких обходов защит.

Для каждого сайта:
  1. robots.txt
  2. главная страница -> ищем на ней ссылки на Honda CR-V (так узнаём формат URL поиска)
  3. кандидаты URL поиска Honda CR-V 2020–2022 (мои догадки + найденные на главной)
  4. по каждому ответу: HTTP-код, Cloudflare/капча, лоты в HTML/JSON, какие поля видны
Итог -> таблица в Summary запуска + out/report.json + сохранённый HTML.
"""
import json
import os
import re
import time
from urllib.parse import urljoin, urlparse

import requests

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")
HEADERS = {"User-Agent": UA, "Accept-Language": "en-US,en;q=0.9,ru;q=0.8",
           "Accept": "text/html,application/xhtml+xml,application/json;q=0.9,*/*;q=0.8"}

SITES = {
    "autoastat.com": ["https://autoastat.com/en/search?make=honda&model=cr-v&year_from=2020&year_to=2022",
                      "https://autoastat.com/en/honda/cr-v"],
    "stat.vin": ["https://stat.vin/cars/honda/cr-v?year_from=2020&year_to=2022",
                 "https://stat.vin/search?make=honda&model=cr-v&year_from=2020&year_to=2022"],
    "carsfromwest.com": ["https://carsfromwest.com/en/search?make=honda&model=cr-v&year_from=2020&year_to=2022",
                         "https://carsfromwest.com/en/honda/cr-v"],
    "autobidmaster.com": ["https://www.autobidmaster.com/en/carfinder-online-auto-auctions/honda-cr-v/",
                          "https://www.autobidmaster.com/en/search/?q=honda%20cr-v&year=2020-2022"],
    "salvagebid.com": ["https://www.salvagebid.com/honda-cr-v-salvage-cars-for-sale",
                       "https://www.salvagebid.com/search?make=honda&model=cr-v"],
    "abetter.bid": ["https://abetter.bid/en/car-finder/type-automobiles/make-honda/model-cr-v/year-2020-2022",
                    "https://abetter.bid/en/car-finder/type-automobiles/make-honda/model-cr-v"],
    "dreambid.pl": ["https://dreambid.pl/en/lots?make=Honda&model=CR-V&year_from=2020&year_to=2022",
                    "https://dreambid.pl/en/lots/honda/cr-v"],
    "importer.company": ["https://importer.company/en/search?make=honda&model=cr-v&year_from=2020&year_to=2022",
                         "https://importer.company/en/honda/cr-v"],
    "bidinfo.app": ["https://bidinfo.app/honda/cr-v?year=2021"],
}

# VIN-префиксы Honda CR-V 2017+ (по ним считаем, сколько CR-V реально в ответе)
CRV_VIN = re.compile(r"\b(?:2HKRW|5J6RW|7FARW|7FART|7FARS)[A-HJ-NPR-Z0-9]{12}\b", re.I)
BLOCK_SIGNS = {
    "cloudflare": re.compile(r"Just a moment|cf-chl|challenge-platform|Attention Required|cf-mitigated", re.I),
    "captcha": re.compile(r"g-recaptcha|hcaptcha|turnstile|captcha-delivery|px-captcha|are you a robot", re.I),
}
JSON_SIGNS = {
    "__NEXT_DATA__": "__NEXT_DATA__", "__NUXT__": "__NUXT", "INITIAL_STATE": "__INITIAL_STATE__",
    "ld+json": "application/ld+json", "inertia": "data-page=",
}
FIELDS = {
    "цвет": r"\bcolou?r\b|цвет",
    "привод": r"\bdrive\b|drivetrain|\bAWD\b|\b4WD\b|привод",
    "топливо": r"\bfuel\b|hybrid|gasoline|топливо|гибрид",
    "пробег": r"odometer|mileage|\bmiles\b|пробег",
    "повреждения": r"damage|повреждени",
    "дата торгов": r"sale date|auction date|auction start|дата (?:торгов|аукциона|продажи)",
    "ставка": r"current bid|\bbid\b.{0,20}\$|текущая ставка",
    "ссылка": r"/lot/|/lots/|/cars/",
}


def get(url):
    try:
        r = requests.get(url, headers=HEADERS, timeout=30, allow_redirects=True)
        return r
    except Exception as e:
        print(f"   ERR {url}: {e}")
        return None


def analyse(r):
    t = r.text
    block = [k for k, rx in BLOCK_SIGNS.items() if rx.search(t) or rx.search(json.dumps(dict(r.headers)))]
    vins = sorted(set(v.upper() for v in CRV_VIN.findall(t)))
    lot_links = sorted(set(re.findall(r'href="([^"]*/(?:lot|lots|cars)/[^"]+)"', t)))
    json_inline = [k for k, s in JSON_SIGNS.items() if s in t]
    is_json = "json" in (r.headers.get("content-type") or "")
    fields = [k for k, rx in FIELDS.items() if re.search(rx, t, re.I)] if vins else []
    title = re.search(r"<title[^>]*>(.*?)</title>", t, re.S | re.I)
    return {
        "status": r.status_code, "final_url": r.url, "len": len(t),
        "title": title.group(1).strip()[:90] if title else "",
        "block": block, "crv_vins": len(vins), "vin_sample": vins[:3],
        "lot_links": len(lot_links), "lot_sample": lot_links[:3],
        "json": json_inline + (["JSON response"] if is_json else []),
        "fields": fields,
    }


def discover(home_html, base):
    """Ссылки на CR-V на главной -> подсказка о формате URL поиска."""
    out = []
    for href in re.findall(r'href="([^"#]+)"', home_html):
        if re.search(r"honda", href, re.I) and re.search(r"cr[-_]?v", href, re.I):
            out.append(urljoin(base, href))
    return list(dict.fromkeys(out))[:3]


def main():
    os.makedirs("out", exist_ok=True)
    report = {}
    for site, candidates in SITES.items():
        print(f"\n=== {site}")
        base = "https://" + (urlparse(candidates[0]).netloc)
        entry = {"robots": None, "home": None, "pages": {}}
        rb = get(base + "/robots.txt")
        if rb is not None:
            entry["robots"] = {"status": rb.status_code, "text": rb.text[:3000]}
        home = get(base + "/")
        urls = list(candidates)
        if home is not None:
            entry["home"] = analyse(home)
            found = discover(home.text, home.url)
            print("   discovered:", found)
            urls += [u for u in found if u not in urls]
        for i, u in enumerate(urls):
            r = get(u)
            if r is None:
                continue
            a = analyse(r)
            entry["pages"][u] = a
            with open(f"out/{site}_{i}.html", "w", encoding="utf-8") as f:
                f.write(r.text)
            print(f"   {a['status']} block={a['block']} vins={a['crv_vins']} links={a['lot_links']} "
                  f"json={a['json']} fields={a['fields']} | {u}")
            time.sleep(1.5)
        report[site] = entry
    with open("out/report.json", "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=1)

    # сводная таблица -> Summary запуска
    lines = ["| Сайт | HTTP (главная/поиск) | Cloudflare/капча | CR-V VIN в ответе | JSON | Поля |",
             "|---|---|---|---|---|---|"]
    for site, e in report.items():
        pages = list(e["pages"].values())
        best = max(pages, key=lambda p: (p["crv_vins"], p["status"] == 200), default=None)
        hs = e["home"]["status"] if e["home"] else "ERR"
        if not best:
            lines.append(f"| {site} | {hs}/ERR | | | | |")
            continue
        blk = sorted(set(sum((p["block"] for p in pages), [])))
        lines.append(f"| {site} | {hs}/{best['status']} | {', '.join(blk) or 'нет'} | {best['crv_vins']} "
                     f"| {', '.join(best['json']) or '—'} | {', '.join(best['fields']) or '—'} |")
    table = "\n".join(lines)
    print("\n" + table)
    if os.getenv("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as f:
            f.write(table + "\n")


if __name__ == "__main__":
    main()

"""
CR-V bot: подборка лотов Copart (Honda CR-V 2020–2022) из abetter.bid в Telegram.

Как работает (по шагам):
  1. fetch_lots()  — раз в день (22:00 по Бишкеку) проходит страницы списка abetter.bid.
                     Только разрешённые robots.txt пути: /year-2020-2022 и /page-N,
                     без ?параметров, пауза 3–5 с между страницами.
  2. parse_card()  — берёт поля из data-атрибутов карточки (цвет, привод, топливо,
                     пробег, повреждение, время торгов, ставка…)
  3. passes()      — фильтр: белый/серый/серебристый, AWD, пробег ≤ 100 000 миль,
                     основное повреждение не FLOOD/WATER, HAIL, ALL OVER
  4. подборка      — лоты с торгами в ближайшие 24 часа: гибриды отдельно, бензин отдельно
  5. напоминания   — каждые 30 минут, БЕЗ запросов к сайту: по времени из state.json,
                     если до старта ≤ 60 минут — «⏰ Торги через N мин» + «Ставки до HH:MM»
                     (старт − 30 мин, предварительные ставки Copart), один раз на лот
  Лоты Copart Canada (локация «ON - …», «BC - …» и т.п.) не исключаются, помечаются 🇨🇦.
  6. state.json    — лоты подборки и отправленные напоминания (коммитится из Actions)
"""

import json
import os
import random
import re
import sys
import time
from datetime import datetime, timedelta, timezone
from html import escape, unescape

import requests

# ─────────────────────────── настройки ───────────────────────────

BASE = "https://abetter.bid/en/car-finder/type-automobiles/make-honda/model-cr-v/year-2020-2022"
HEADERS = {
    "User-Agent": ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                   "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"),
    "Accept-Language": "en-US,en;q=0.9",
}
BISHKEK = timezone(timedelta(hours=6))
TOKEN = (os.getenv("TELEGRAM_BOT_TOKEN") or "").strip()
CHAT_ID = re.sub(r"[^\d-]", "", os.getenv("TELEGRAM_CHAT_ID") or "")
STATE_FILE = os.getenv("STATE_FILE", "state.json")
MODE = (os.getenv("MODE") or "auto").lower()        # auto | digest | test
DRY_RUN = os.getenv("DRY_RUN", "").lower() == "true"  # печатать вместо отправки

DIGEST_HOUR = 22                 # подборка в 22:00 по Бишкеку
REMIND_BEFORE = timedelta(minutes=60)
PREBID_CLOSE = timedelta(minutes=30)   # предварительные ставки закрываются за 30 мин до старта
CANADA = {"AB", "BC", "MB", "NB", "NL", "NS", "NT", "NU", "ON", "PE", "QC", "SK", "YT"}
MAX_PAGES = 20                   # предохранитель; сейчас страниц 12
PAGE_SIZE = 24
ODOMETER_MAX = int(os.getenv("ODOMETER_MAX", "100000"))   # мили
COLORS = {"white", "gray", "grey", "silver"}
BAD_DAMAGE = {"WATER/FLOOD", "FLOOD", "HAIL", "ALL OVER"}

CARD_RE = re.compile(r'<div\s+class="car-card"(.*?)>', re.S)
ATTR_RE = re.compile(r'data-([a-z0-9-]+)="([^"]*)"')

# ─────────────────────────── 1–2. загрузка и разбор ───────────────────────────


def copart_number(abetter_id, mask):
    """
    id abetter.bid = «10» + (номер Copart − 1): 1076187725 → 76187726.
    Проверено на эталонных лотах; маска data-lot («7618****») — дополнительная сверка.
    """
    if not re.fullmatch(r"10\d{8}", abetter_id or ""):
        return None
    num = str(int(abetter_id[2:]) + 1)
    prefix = (mask or "").rstrip("*")
    return num if prefix and num.startswith(prefix) else None


def _int(s):
    digits = re.sub(r"[^\d]", "", s or "")
    return int(digits) if digits else None


def parse_card(attrs):
    a = {k: unescape(v).strip() for k, v in attrs.items()}
    if not a.get("id"):
        return None                      # не лот (рекламная карточка и т.п.)
    lot = copart_number(a["id"], a.get("lot"))
    if not lot:
        print(f"  ! не удалось получить номер Copart: id={a.get('id')} mask={a.get('lot')}")
        return None
    fuel = a.get("fuel", "")
    return {
        "lot": lot,
        "title": re.sub(r"(?i)cr-v", "CR-V", a.get("title", "")),
        "color": a.get("color", ""),
        "fuel": fuel,
        "hybrid": "hybrid" in fuel.lower(),
        "drive": a.get("drive", ""),
        "odometer": _int(a.get("odometer")),
        "damage": a.get("primary-damage", ""),
        "doc": a.get("doc-type", ""),
        "location": a.get("location", ""),
        "status": a.get("sale-status", ""),
        "ts": _int(a.get("sale-date-timestamp")),
        "bid": _int(a.get("current-bid")),
    }


def fetch_page(page):
    url = BASE if page == 1 else f"{BASE}/page-{page}"
    r = requests.get(url, headers=HEADERS, timeout=30)
    r.raise_for_status()
    return r.text


def parse_page(html):
    lots = [parse_card(dict(ATTR_RE.findall(m))) for m in CARD_RE.findall(html)]
    return [l for l in lots if l]


def fetch_lots():
    lots = {}
    for page in range(1, MAX_PAGES + 1):
        if page > 1:
            time.sleep(random.uniform(3, 5))
        html = fetch_page(page)
        found = parse_page(html)
        print(f"страница {page}: лотов {len(found)}")
        for l in found:
            lots[l["lot"]] = l
        if len(found) < PAGE_SIZE or f"/page-{page + 1}" not in html:
            break
    return list(lots.values())

# ─────────────────────────── 3. фильтр ───────────────────────────


def passes(l):
    drive = l["drive"].lower()
    return (l["color"].lower() in COLORS
            and ("all wheel" in drive or "4x4" in drive or "four wheel" in drive or drive == "awd")
            and l["odometer"] is not None and l["odometer"] <= ODOMETER_MAX
            and l["damage"].upper() not in BAD_DAMAGE)


def in_window(l, start, end):
    return l["ts"] is not None and start.timestamp() <= l["ts"] < end.timestamp()

# ─────────────────────────── 4. сообщения ───────────────────────────


def is_canada(l):
    """Copart Canada: локация вида «ON - TORONTO» (код провинции)."""
    return l.get("location", "").split(" - ")[0].strip().upper() in CANADA


def fmt_time(ts):
    return datetime.fromtimestamp(ts, BISHKEK).strftime("%d.%m %H:%M")


def fmt_lot(l, bid_note="Ставка"):
    km = round(l["odometer"] * 1.609344) if l["odometer"] else None
    odo = f"{l['odometer']:,} mi ({km:,} км)".replace(",", " ") if km else "—"
    bid = f"${l['bid']:,}".replace(",", " ") if l["bid"] is not None else "—"
    e = escape
    ca = is_canada(l)
    return "\n".join([
        f"🚙 {'🇨🇦 ' if ca else ''}<b>{e(l['title'])}</b> · Copart #{l['lot']}",
        f"🎨 {e(l['color'])} · ⛽ {e(l['fuel'])} · {e(l['drive'])}",
        f"📏 Пробег: {odo}",
        f"💥 Основное повреждение: {e(l['damage'])}",
        "⚠️ Вторичное повреждение — проверь по ссылке",
        f"📄 Документ: {e(l['doc'])}",
        f"💵 {bid_note}: {bid} · {e(l['status'])}",
        f"🕒 Торги: {fmt_time(l['ts'])} (GMT+6)",
        f"📍 {e(l['location'])} · {'🇨🇦 Copart Canada' if ca else 'Copart'}",
        f"🔗 https://www.copart.com/lot/{l['lot']}",
    ])


def order(lots):
    """Гибриды первыми, внутри — по времени торгов."""
    return sorted(lots, key=lambda l: (not l["hybrid"], l["ts"] or 0))


def plural_lots(n):
    if n % 10 == 1 and n % 100 != 11:
        return f"{n} лот"
    if 2 <= n % 10 <= 4 and not 12 <= n % 100 <= 14:
        return f"{n} лота"
    return f"{n} лотов"


def build_digest(lots, start, end):
    """
    Готовые сообщения подборки (каждое ≤ 4096 символов, режем только между карточками):
    шапка в первом сообщении, «Гибриды» и «Бензин» — отдельными сообщениями,
    нумерация карточек сквозная.
    """
    if not lots:
        return ["Сегодня подходящих лотов нет."]
    hyb = order([l for l in lots if l["hybrid"]])
    gas = order([l for l in lots if not l["hybrid"]])
    head = (f"🚗 <b>Подборка на 24 часа: {plural_lots(len(lots))} "
            f"(гибридов {len(hyb)}, бензин {len(gas)})</b>\n"
            f"Honda CR-V 2020–2022 AWD · торги {start:%d.%m %H:%M} → {end:%d.%m %H:%M} (GMT+6)")
    messages, n = [], 0
    for title, group in (("🔋 <b>Гибриды</b>", hyb), ("⛽ <b>Бензин</b>", gas)):
        if not group:
            continue
        cards = []
        for l in group:
            n += 1
            cards.append(f"<b>{n}.</b> " + fmt_lot(l))
        first = [head] if not messages else []
        parts = chunks(first + [f"{title} ({len(group)})"] + cards)
        parts = [parts[0]] + [f"{title} — продолжение\n\n{p}" for p in parts[1:]]
        messages += parts
    return messages


def chunks(blocks, limit=3800):
    """Telegram режет сообщения > 4096 символов — склеиваем блоки до лимита."""
    out, cur = [], ""
    for b in blocks:
        if cur and len(cur) + len(b) + 2 > limit:
            out.append(cur)
            cur = ""
        cur = f"{cur}\n\n{b}" if cur else b
    if cur:
        out.append(cur)
    return out


TG_ATTEMPTS = 3          # сколько раз пробуем отправить одно сообщение
TG_BACKOFF = (3, 10)     # пауза (сек) перед 2-й и 3-й попыткой


def send(text):
    if DRY_RUN:
        print("----- [DRY RUN] -----\n" + text)
        return
    if not TOKEN or not CHAT_ID:
        sys.exit("Нет TELEGRAM_BOT_TOKEN или TELEGRAM_CHAT_ID")
    body = {"chat_id": CHAT_ID, "text": text, "parse_mode": "HTML", "disable_web_page_preview": True}
    # Повторы: обрыв связи, таймаут, 429 и 5xx — пробуем ещё раз (до 3 попыток).
    # 4xx (кроме 429) — ошибка в самом запросе, повтор не поможет.
    for attempt in range(1, TG_ATTEMPTS + 1):
        last = attempt == TG_ATTEMPTS
        try:
            r = requests.post(f"https://api.telegram.org/bot{TOKEN}/sendMessage", timeout=30, json=body)
        except (requests.ConnectionError, requests.Timeout) as e:
            if last:
                sys.exit(f"Telegram: {type(e).__name__} после {TG_ATTEMPTS} попыток")
            print(f"Telegram: {type(e).__name__}, попытка {attempt}/{TG_ATTEMPTS}, повторяю…")
            time.sleep(TG_BACKOFF[attempt - 1])
            continue
        if r.ok:
            break
        if (r.status_code == 429 or r.status_code >= 500) and not last:
            wait = TG_BACKOFF[attempt - 1]
            if r.status_code == 429:  # Telegram сам говорит, сколько ждать
                try:
                    wait = max(wait, int(r.json()["parameters"]["retry_after"]))
                except (ValueError, KeyError, TypeError):
                    pass
            print(f"Telegram: {r.status_code}, попытка {attempt}/{TG_ATTEMPTS}, жду {wait} с…")
            time.sleep(wait)
            continue
        sys.exit(f"Telegram: {r.status_code} {r.text[:300]}")
    time.sleep(1)

# ─────────────────────────── 5–6. состояние и запуск ───────────────────────────


def load_state():
    try:
        with open(STATE_FILE, encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return {}


def save_state(state):
    with open(STATE_FILE, "w", encoding="utf-8") as f:
        json.dump(state, f, ensure_ascii=False, indent=1, sort_keys=True)
        f.write("\n")


def run_digest(state, now):
    end = now + timedelta(hours=24)
    picked = [l for l in fetch_lots() if passes(l) and in_window(l, now, end)]
    for msg in build_digest(picked, now, end):
        send(msg)
    state["digest_date"] = digest_day(now)
    state["fetched_at"] = int(now.timestamp())
    state.setdefault("lots", {}).update({l["lot"]: l for l in picked})
    print(f"подборка: {len(picked)} лотов")


def run_test(now):
    lots = [l for l in fetch_lots() if passes(l) and l["ts"] and l["ts"] > now.timestamp()]
    sample = order(lots)[:3]
    send("🧪 <b>Тестовое сообщение CR-V бота</b> (2–3 лота, расписание пока выключено)\n\n"
         + "\n\n".join(fmt_lot(l) for l in sample) if sample else "🧪 Тест: подходящих лотов нет")


def reminder_text(l, now, note="Ставка"):
    close = l["ts"] - PREBID_CLOSE.total_seconds()
    left = int((l["ts"] - now.timestamp()) // 60)
    bids = (f"Ставки до {datetime.fromtimestamp(close, BISHKEK):%H:%M}" if now.timestamp() < close
            else "Предварительные ставки закрыты, только live-торги")
    return f"⏰ <b>Торги через {left} мин</b>\n{bids}\n\n" + fmt_lot(l, note)


def run_reminders(state, now):
    """Без запросов к сайту: время и ставка — из state.json (проход 22:00)."""
    reminded = state.setdefault("reminded", {})
    fetched = state.get("fetched_at")
    note = f"Ставка на {fmt_time(fetched)}" if fetched else "Ставка"
    for lot, l in sorted(state.get("lots", {}).items(), key=lambda kv: kv[1]["ts"] or 0):
        key = f"{lot}@{l['ts']}"
        left = l["ts"] - now.timestamp()
        if 0 < left <= REMIND_BEFORE.total_seconds() and key not in reminded:
            send(reminder_text(l, now, note))
            reminded[key] = int(now.timestamp())
            print("напоминание:", key)


def cleanup(state, now):
    t = now.timestamp()
    state["lots"] = {k: v for k, v in state.get("lots", {}).items() if (v["ts"] or 0) > t - 86400}
    state["reminded"] = {k: v for k, v in state.get("reminded", {}).items() if v > t - 3 * 86400}


def digest_day(now):
    """«День подборки»: с 22:00 — сегодня; до 02:00 (опоздавший cron) — ещё вчера."""
    return (now.date() if now.hour >= DIGEST_HOUR else (now - timedelta(hours=3)).date()).isoformat()


def digest_due(state, now):
    if not (now.hour >= DIGEST_HOUR or now.hour < 2):
        return False
    return state.get("digest_date") != digest_day(now)


def main():
    now = datetime.now(BISHKEK)
    print("сейчас (Бишкек):", now.strftime("%d.%m %H:%M"), "режим:", MODE)
    if MODE == "test":
        run_test(now)
        return
    state = load_state()
    if MODE == "digest" or digest_due(state, now):
        run_digest(state, now)
    run_reminders(state, now)
    cleanup(state, now)
    if not DRY_RUN:
        save_state(state)


if __name__ == "__main__":
    main()

"""Проверки разбора и фильтров без сети: python -m unittest test_bot"""
import re
import unittest
from datetime import datetime, timedelta

import bot

CARD = '''<div
    class="car-card"
        data-id="1076187725"
        data-lot="7618****"
        data-title="2022 Honda Cr-V"
        data-doc-type="MT - Clean Title"
        data-odometer="45120 miles"
        data-primary-damage="FRONT END"
        data-location="FL - MIAMI NORTH"
        data-sale-date-timestamp="1795532400"
        data-sale-status="Pure Sale"
        data-drive="All Wheel Drive"
        data-fuel="Electric And Gas Hybrid"
        data-color="White"
        data-current-bid="$1,250 "
        >
<div class="car-card" data-promo="1">'''


class T(unittest.TestCase):
    def setUp(self):
        self.lot = bot.parse_page(CARD)[0]

    def test_parse(self):
        l = self.lot
        self.assertEqual(l["lot"], "76187726")          # эталон пользователя
        self.assertEqual(l["odometer"], 45120)
        self.assertEqual(l["bid"], 1250)
        self.assertTrue(l["hybrid"])
        self.assertEqual(bot.fmt_time(l["ts"]), "24.11 21:00")   # эталон: 24.11 21:00 GMT+6
        self.assertEqual(len(bot.parse_page(CARD)), 1)   # карточка без id пропущена

    def test_copart_number(self):
        for aid, mask, exp in [("1064161915", "6416****", "64161916"), ("1048842325", "4884****", "48842326"),
                               ("1076573375", "7657****", "76573376"), ("1076573375", "9999****", None)]:
            self.assertEqual(bot.copart_number(aid, mask), exp)

    def test_filter(self):
        self.assertTrue(bot.passes(self.lot))
        for k, v in [("color", "Black"), ("drive", "FRONT WHEEL DRIVE"), ("odometer", 100001),
                     ("damage", "WATER/FLOOD"), ("damage", "HAIL"), ("damage", "ALL OVER")]:
            self.assertFalse(bot.passes({**self.lot, k: v}), (k, v))

    def test_order_and_digest(self):
        gas = {**self.lot, "lot": "1", "hybrid": False, "fuel": "Gasoline", "ts": self.lot["ts"] - 3600}
        self.assertEqual([l["lot"] for l in bot.order([gas, self.lot])], ["76187726", "1"])
        now = datetime.fromtimestamp(self.lot["ts"], bot.BISHKEK) - timedelta(hours=5)
        msgs = bot.build_digest([gas, self.lot], now, now + timedelta(hours=24))
        self.assertEqual(len(msgs), 2)                       # гибриды и бензин — отдельно
        self.assertIn("Подборка на 24 часа: 2 лота (гибридов 1, бензин 1)", msgs[0])
        self.assertIn("Гибриды", msgs[0])
        self.assertTrue(msgs[1].startswith("⛽ <b>Бензин</b> (1)"))
        self.assertIn("<b>1.</b> 🚙", msgs[0])
        self.assertIn("<b>2.</b> 🚙", msgs[1])
        self.assertIn("https://www.copart.com/lot/76187726", msgs[0])
        self.assertIn("Вторичное повреждение — проверь по ссылке", msgs[0])

    def test_long_digest(self):
        lots = ([{**self.lot, "lot": str(i)} for i in range(25)]
                + [{**self.lot, "lot": str(100 + i), "hybrid": False} for i in range(30)])
        now = datetime.fromtimestamp(self.lot["ts"], bot.BISHKEK) - timedelta(hours=5)
        msgs = bot.build_digest(lots, now, now + timedelta(hours=24))
        self.assertGreater(len(msgs), 4)
        self.assertTrue(all(len(m) <= 4096 for m in msgs))
        self.assertIn("Подборка на 24 часа: 55 лотов (гибридов 25, бензин 30)", msgs[0])
        self.assertEqual(sum("Подборка на 24 часа" in m for m in msgs), 1)
        text = "\n\n".join(msgs)
        nums = [int(x) for x in re.findall(r"<b>(\d+)\.</b>", text)]
        self.assertEqual(nums, list(range(1, 56)))            # сквозная нумерация, без потерь
        for m in msgs:                                        # каждая карточка целиком
            self.assertEqual(m.count("🚙"), m.count("🔗 https://www.copart.com/lot/"))
        gas_start = next(i for i, m in enumerate(msgs) if m.startswith("⛽ <b>Бензин</b> (30)"))
        self.assertFalse(any("Бензин" in m for m in msgs[:gas_start]))
        self.assertTrue(all("Бензин" in m and "Гибриды" not in m for m in msgs[gas_start:]))

    def test_empty_digest(self):
        now = datetime.now(bot.BISHKEK)
        self.assertEqual(bot.build_digest([], now, now), ["Сегодня подходящих лотов нет."])
        self.assertEqual(bot.plural_lots(1), "1 лот")
        self.assertEqual(bot.plural_lots(11), "11 лотов")
        self.assertEqual(bot.plural_lots(22), "22 лота")

    def test_reminder_once(self):
        sent = []
        bot.send = sent.append
        now = datetime.fromtimestamp(self.lot["ts"] - 45 * 60, bot.BISHKEK)
        state = {"lots": {self.lot["lot"]: self.lot}, "fetched_at": self.lot["ts"] - 23 * 3600}
        bot.run_reminders(state, now)
        bot.run_reminders(state, now + timedelta(minutes=30))
        self.assertEqual(len(sent), 1)
        self.assertTrue(sent[0].startswith("⏰ <b>Торги через 45 мин</b>\nСтавки до 20:30\n\n"))
        far = {"lots": {self.lot["lot"]: self.lot}}
        bot.run_reminders(far, now - timedelta(hours=2))
        self.assertEqual(len(sent), 1)

    def test_reminder_prebid_closed(self):
        now = datetime.fromtimestamp(self.lot["ts"] - 18 * 60, bot.BISHKEK)
        self.assertTrue(bot.reminder_text(self.lot, now).startswith(
            "⏰ <b>Торги через 18 мин</b>\nПредварительные ставки закрыты, только live-торги\n\n"))

    def test_canada(self):
        ca = {**self.lot, "location": "ON - TORONTO"}
        self.assertTrue(bot.is_canada(ca))
        self.assertFalse(bot.is_canada(self.lot))          # FL - MIAMI NORTH
        self.assertTrue(bot.passes(ca))                    # не исключаем
        text = bot.fmt_lot(ca)
        self.assertIn("🚙 🇨🇦 <b>", text)
        self.assertIn("📍 ON - TORONTO · 🇨🇦 Copart Canada", text)
        self.assertNotIn("🇨🇦", bot.fmt_lot(self.lot))

    def test_digest_due(self):
        at = lambda d, h, m=7: datetime(2026, 11, d, h, m, tzinfo=bot.BISHKEK)
        self.assertFalse(bot.digest_due({}, at(24, 21)))
        self.assertTrue(bot.digest_due({"digest_date": "2026-11-23"}, at(24, 22)))
        self.assertFalse(bot.digest_due({"digest_date": "2026-11-24"}, at(24, 23)))
        self.assertTrue(bot.digest_due({"digest_date": "2026-11-23"}, at(25, 0, 40)))  # cron опоздал
        self.assertFalse(bot.digest_due({"digest_date": "2026-11-24"}, at(25, 1)))
        self.assertFalse(bot.digest_due({"digest_date": "2026-11-23"}, at(25, 3)))

    def test_chunks(self):
        parts = bot.chunks(["x" * 1500] * 6)
        self.assertTrue(all(len(p) <= 3800 for p in parts))
        self.assertEqual(sum(p.count("x") for p in parts), 9000)


if __name__ == "__main__":
    unittest.main()

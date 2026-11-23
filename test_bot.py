"""Проверки разбора и фильтров без сети: python -m unittest test_bot"""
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
        text = "\n\n".join(bot.build_digest([gas, self.lot], now, now + timedelta(hours=24)))
        self.assertLess(text.index("ГИБРИДЫ"), text.index("БЕНЗИН"))
        self.assertIn("https://www.copart.com/lot/76187726", text)
        self.assertIn("Вторичное повреждение — проверь по ссылке", text)

    def test_reminder_once(self):
        sent = []
        bot.send = sent.append
        now = datetime.fromtimestamp(self.lot["ts"] - 45 * 60, bot.BISHKEK)
        state = {"lots": {self.lot["lot"]: self.lot}, "fetched_at": self.lot["ts"] - 23 * 3600}
        bot.run_reminders(state, now)
        bot.run_reminders(state, now + timedelta(minutes=30))
        self.assertEqual(len(sent), 1)
        self.assertIn("Через час торги", sent[0])
        far = {"lots": {self.lot["lot"]: self.lot}}
        bot.run_reminders(far, now - timedelta(hours=2))
        self.assertEqual(len(sent), 1)

    def test_chunks(self):
        parts = bot.chunks(["x" * 1500] * 6)
        self.assertTrue(all(len(p) <= 3800 for p in parts))
        self.assertEqual(sum(p.count("x") for p in parts), 9000)


if __name__ == "__main__":
    unittest.main()

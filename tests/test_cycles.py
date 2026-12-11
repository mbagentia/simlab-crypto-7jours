"""Contrats de la simulation par cycles, avec prix et horloge explicitement fictifs."""
from contextlib import closing
from datetime import datetime, timedelta, timezone
from decimal import Decimal as D, ROUND_CEILING, ROUND_FLOOR
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from simlab import cycles, week
from tests.test_week import FakeClient


UTC = timezone.utc
START = datetime(2026, 12, 11, 14, 0, tzinfo=UTC)
FIRST = START + timedelta(minutes=1)
END = datetime(2026, 12, 16, 20, 27, 48, 892379, tzinfo=UTC)
SYMBOLS = ("BTCEUR", "ETHEUR", "SOLEUR")


class CyclesTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="cycles_test_", dir=Path(__file__).resolve().parents[1])
        self.addCleanup(self.temp.cleanup)
        self.directory = Path(self.temp.name) / "cycles"

    def record(self):
        with closing(sqlite3.connect(self.directory / "week.sqlite")) as connection:
            row = connection.execute("SELECT freeze,state FROM experiment WHERE id=1").fetchone()
            return tuple(map(json.loads, row))

    def events(self, kind=None):
        with closing(sqlite3.connect(self.directory / "week.sqlite")) as connection:
            events = [json.loads(row[0]) for row in connection.execute("SELECT event_json FROM events ORDER BY id")]
        return events if kind is None else [event for event in events if event["kind"] == kind]

    def change_state(self, callback):
        with closing(sqlite3.connect(self.directory / "week.sqlite")) as connection:
            state = json.loads(connection.execute("SELECT state FROM experiment WHERE id=1").fetchone()[0])
            callback(state)
            connection.execute("UPDATE experiment SET state=? WHERE id=1", (json.dumps(state),))
            connection.commit()

    def buy(self):
        cycles.initialize(self.directory, now=START, client=FakeClient())
        return cycles.tick(self.directory, now=FIRST, client=FakeClient())

    def test_bootstrap_has_three_capitals_and_fixed_deadline_without_initial_trade(self):
        result = cycles.initialize(self.directory, now=START, client=FakeClient())
        self.assertEqual(result["started_at"], START.isoformat())
        self.assertEqual(result["ends_at"], END.isoformat())
        self.assertEqual(set(result["assets"]), set(SYMBOLS))
        for asset in result["assets"].values():
            self.assertEqual(D(asset["initial_cash_eur"]), D("100"))
            self.assertEqual(D(asset["cash_eur"]), D("100"))
            self.assertEqual(asset["buys"], 0)
            self.assertEqual(D(asset["position_quantity"]), 0)
        self.assertFalse(self.events("achat_simule"))

    def test_repeated_initialize_never_resets_live_positions_or_uses_network(self):
        before = self.buy()
        records_before = self.record()
        events_before = self.events()
        client = FakeClient(fail="BTCEUR")
        after = cycles.initialize(self.directory, now=START + timedelta(days=1), client=client)
        self.assertEqual(after, before)
        self.assertEqual(client.calls, [])
        self.assertEqual(self.record(), records_before)
        self.assertEqual(self.events(), events_before)

    def test_first_tick_buys_all_three_with_exact_costs_and_risk_limits(self):
        result = self.buy()
        buys = self.events("achat_simule")
        self.assertEqual({event["symbol"] for event in buys}, set(SYMBOLS))
        self.assertEqual(len(buys), 3)
        _, state = self.record()
        for event in buys:
            symbol = event["symbol"]
            quantity, price, costs = D(event["quantity"]), D(event["price"]), D(event["fee"])
            notional = quantity * price
            expected_price = (D("111") * D("1.0005") / D("0.01")).to_integral_value(rounding=ROUND_CEILING) * D("0.01")
            expected_fee = (notional * D("0.001") / D("0.01")).to_integral_value(rounding=ROUND_CEILING) * D("0.01")
            self.assertEqual(price, expected_price)
            self.assertEqual(costs, expected_fee)
            self.assertGreaterEqual(notional, D("5"))
            self.assertLessEqual(notional, D("25"))
            self.assertLessEqual(D(event["estimated_loss_eur"]), D("1"))
            self.assertEqual(D(result["assets"][symbol]["cash_eur"]), D("100") - notional - costs)
            self.assertEqual(D(event["slippage_eur"]), quantity * (price - D("111")))
            stop = (price * D("0.95") / D("0.01")).to_integral_value(rounding=ROUND_FLOOR) * D("0.01")
            self.assertEqual(D(state["assets"][symbol]["position"]["stop"]), stop)
            self.assertEqual(event["observed_at"], FIRST.isoformat())
            self.assertEqual(event["quote_at"], FIRST.isoformat())
            self.assertEqual(result["assets"][symbol]["buys"], 1)
            self.assertEqual(result["assets"][symbol]["sales"], 0)

    def test_repeated_ticks_and_restart_do_not_duplicate_a_slot(self):
        self.buy()
        for minutes in (1, 15, 29):
            cycles.tick(self.directory, now=FIRST + timedelta(minutes=minutes), client=FakeClient())
        summary = cycles.status(self.directory)
        self.assertEqual(len(self.events("achat_simule")), 3)
        self.assertTrue(all(asset["buys"] == 1 for asset in summary["assets"].values()))
        self.assertFalse(self.events("vente_simulee"))

    def test_sale_after_four_hours_then_next_six_hour_slot_reenters(self):
        self.buy()
        before_due = cycles.tick(self.directory, now=FIRST + timedelta(hours=4) - timedelta(seconds=1), client=FakeClient())
        self.assertTrue(all(asset["closed_trades"] == 0 for asset in before_due["assets"].values()))
        sold = cycles.tick(self.directory, now=FIRST + timedelta(hours=4), client=FakeClient())
        self.assertTrue(all(asset["closed_trades"] == 1 for asset in sold["assets"].values()))
        self.assertTrue(all(D(asset["position_quantity"]) == 0 for asset in sold["assets"].values()))
        next_cycle = cycles.tick(self.directory, now=START + timedelta(hours=6), client=FakeClient())
        self.assertTrue(all(asset["buys"] == 2 for asset in next_cycle["assets"].values()))
        self.assertEqual(len(self.events("achat_simule")), 6)
        self.assertEqual(len(self.events("vente_simulee")), 3)

    def test_observed_gap_stop_sells_at_received_price_without_same_slot_reentry(self):
        self.buy()
        result = cycles.tick(self.directory, now=FIRST + timedelta(minutes=15), client=FakeClient(price="80"))
        for event in self.events("vente_simulee"):
            self.assertLess(D(event["price"]), D("80"))
            self.assertLess(D(event["pnl_eur"]), D("-1"))
            self.assertEqual(event["observed_at"], (FIRST + timedelta(minutes=15)).isoformat())
        self.assertEqual(len(self.events("vente_simulee")), 3)
        self.assertTrue(all(asset["buys"] == 1 and asset["sales"] == 1 for asset in result["assets"].values()))
        again = cycles.tick(self.directory, now=FIRST + timedelta(minutes=20), client=FakeClient(price="81"))
        self.assertTrue(all(asset["buys"] == 1 for asset in again["assets"].values()))

    def test_failed_initialization_keeps_evidence_without_partial_capital(self):
        with self.assertRaises((ValueError, OSError)):
            cycles.initialize(self.directory, now=START, client=FakeClient(fail="ETHEUR"))
        self.assertEqual(cycles.status(self.directory)["status"], "not_initialized")
        with closing(sqlite3.connect(self.directory / "week.sqlite")) as connection:
            self.assertEqual(connection.execute("SELECT COUNT(*) FROM experiment").fetchone()[0], 0)
            self.assertGreaterEqual(connection.execute("SELECT COUNT(*) FROM observations").fetchone()[0], 2)

    def test_one_asset_failure_does_not_invent_trade_or_reset_other_assets(self):
        cycles.initialize(self.directory, now=START, client=FakeClient())
        result = cycles.tick(self.directory, now=FIRST, client=FakeClient(fail="ETHEUR"))
        self.assertEqual(result["last_tick_errors"], 1)
        self.assertTrue(result["quality_incomplete"])
        self.assertEqual(result["assets"]["ETHEUR"]["buys"], 0)
        self.assertEqual(D(result["assets"]["ETHEUR"]["cash_eur"]), D("100"))
        self.assertEqual(result["assets"]["BTCEUR"]["buys"], 1)
        self.assertEqual(result["assets"]["SOLEUR"]["buys"], 1)
        recovered = cycles.tick(self.directory, now=FIRST + timedelta(minutes=15), client=FakeClient())
        self.assertTrue(all(asset["buys"] == 1 for asset in recovered["assets"].values()))

    def test_stale_price_cannot_buy_or_sell(self):
        cycles.initialize(self.directory, now=START, client=FakeClient())
        blocked_buy = cycles.tick(self.directory, now=FIRST, client=FakeClient(stale=True))
        self.assertEqual(blocked_buy["last_tick_errors"], 3)
        self.assertFalse(self.events("achat_simule"))
        cycles.tick(self.directory, now=FIRST + timedelta(minutes=15), client=FakeClient())
        blocked_sale = cycles.tick(self.directory, now=FIRST + timedelta(hours=4, minutes=15), client=FakeClient(stale=True, price="80"))
        self.assertEqual(blocked_sale["last_tick_errors"], 3)
        self.assertFalse(self.events("vente_simulee"))

    def test_missed_slots_are_not_replayed_as_retroactive_purchases(self):
        cycles.initialize(self.directory, now=START, client=FakeClient())
        missed = cycles.tick(self.directory, now=START + timedelta(hours=13), client=FakeClient())
        self.assertTrue(all(asset["buys"] == 0 for asset in missed["assets"].values()))
        next_slot = cycles.tick(self.directory, now=START + timedelta(hours=18), client=FakeClient())
        self.assertTrue(all(asset["buys"] == 1 for asset in next_slot["assets"].values()))
        self.assertEqual(len(self.events("achat_simule")), 3)

    def test_holding_exit_requires_a_quote_at_or_after_due_time(self):
        self.buy()
        due = FIRST + timedelta(hours=4)
        client = FakeClient()
        original = client.snapshot

        def pre_due(symbol, when):
            raw = original(symbol, when)
            raw["trade"]["T"] = int((due - timedelta(seconds=10)).timestamp() * 1000)
            return raw

        client.snapshot = pre_due
        result = cycles.tick(self.directory, now=due + timedelta(seconds=10), client=client)
        self.assertTrue(all(asset["closed_trades"] == 0 for asset in result["assets"].values()))
        result = cycles.tick(self.directory, now=due + timedelta(minutes=15), client=FakeClient())
        self.assertTrue(all(asset["closed_trades"] == 1 for asset in result["assets"].values()))

    def test_drawdown_halts_future_entries_and_liquidates_position(self):
        self.buy()
        self.change_state(lambda state: [asset.update(peak="120") for asset in state["assets"].values()])
        halted = cycles.tick(self.directory, now=FIRST + timedelta(minutes=15), client=FakeClient())
        self.assertTrue(all(asset["halted"] for asset in halted["assets"].values()))
        self.assertTrue(all(D(asset["position_quantity"]) == 0 for asset in halted["assets"].values()))
        later = cycles.tick(self.directory, now=START + timedelta(hours=6), client=FakeClient())
        self.assertTrue(all(asset["buys"] == 1 for asset in later["assets"].values()))

    def test_clock_rollback_and_source_drift_fail_without_changing_trades(self):
        self.buy()
        before = self.record()
        with self.assertRaises(ValueError):
            cycles.tick(self.directory, now=START, client=FakeClient())
        with patch("simlab.cycles._fingerprint", return_value={"changed": "different"}):
            with self.assertRaises(ValueError):
                cycles.tick(self.directory, now=FIRST + timedelta(minutes=15), client=FakeClient())
        self.assertEqual(self.record(), before)
        self.assertEqual(len(self.events("achat_simule")), 3)

    def test_no_new_purchase_at_or_after_deadline(self):
        cycles.initialize(self.directory, now=END - timedelta(minutes=1), client=FakeClient())
        result = cycles.tick(self.directory, now=END + timedelta(seconds=1), client=FakeClient())
        self.assertTrue(all(asset["buys"] == 0 for asset in result["assets"].values()))
        self.assertFalse(self.events("achat_simule"))

    def test_deadline_is_checked_at_receipt_not_only_before_network(self):
        cycles.initialize(self.directory, now=END - timedelta(minutes=1), client=FakeClient())
        client = FakeClient()
        original = client.snapshot
        client.snapshot = lambda symbol, when: original(symbol, when + timedelta(seconds=10))
        result = cycles.tick(self.directory, now=END - timedelta(seconds=5), client=client)
        self.assertTrue(all(asset["buys"] == 0 for asset in result["assets"].values()))
        self.assertFalse(self.events("achat_simule"))

    def test_final_window_retries_failed_liquidation_instead_of_terminating_early(self):
        self.buy()
        first = cycles.tick(self.directory, now=END + timedelta(minutes=1), client=FakeClient(fail="ETHEUR"))
        self.assertNotIn(first["status"], ("completed", "completed_incomplete"))
        self.assertGreater(D(first["assets"]["ETHEUR"]["position_quantity"]), 0)
        self.assertEqual(D(first["assets"]["BTCEUR"]["position_quantity"]), 0)
        second = cycles.tick(self.directory, now=END + timedelta(minutes=16), client=FakeClient())
        self.assertIn(second["status"], ("completed", "completed_incomplete"))
        self.assertTrue(all(D(asset["position_quantity"]) == 0 for asset in second["assets"].values()))
        self.assertEqual(len(self.events("vente_simulee")), 3)
        client = FakeClient(fail="BTCEUR")
        terminal = cycles.tick(self.directory, now=END + timedelta(days=2), client=client)
        self.assertEqual(client.calls, [])
        self.assertEqual(terminal, second)

    def test_missed_final_window_keeps_unresolved_position_without_fake_sale(self):
        self.buy()
        client = FakeClient()
        result = cycles.tick(self.directory, now=END + timedelta(minutes=30, seconds=1), client=client)
        self.assertEqual(result["status"], "completed_incomplete")
        self.assertEqual(client.calls, [])
        self.assertTrue(all(D(asset["position_quantity"]) > 0 for asset in result["assets"].values()))
        self.assertFalse(self.events("vente_simulee"))

    def test_bootstrap_has_common_start_after_all_three_validated_receptions(self):
        client = FakeClient()
        original = client.snapshot
        client.snapshot = lambda symbol, when: original(symbol, when + timedelta(seconds=(SYMBOLS.index(symbol) + 1) * 5))
        result = cycles.initialize(self.directory, now=START, client=client)
        self.assertEqual(result["started_at"], (START + timedelta(seconds=15)).isoformat())
        self.assertEqual(result["ends_at"], END.isoformat())

    def test_exports_and_cash_accounting_match_durable_events(self):
        self.buy()
        result = cycles.tick(self.directory, now=FIRST + timedelta(hours=4), client=FakeClient(price="111.10"))
        freeze, state = self.record()
        self.assertEqual(json.loads((self.directory / "freeze.json").read_text(encoding="utf-8")), freeze)
        self.assertEqual(json.loads((self.directory / "state.json").read_text(encoding="utf-8")), state)
        self.assertEqual(json.loads((self.directory / "status.json").read_text(encoding="utf-8")), result)
        exported = [json.loads(line) for line in (self.directory / "events.jsonl").read_text(encoding="utf-8").splitlines()]
        self.assertEqual(exported, self.events())
        for symbol in SYMBOLS:
            cash, fees, slippage, realized = D("100"), D("0"), D("0"), D("0")
            for event in self.events():
                if event.get("symbol") != symbol or event["kind"] not in ("achat_simule", "vente_simulee"):
                    continue
                amount = D(event["quantity"]) * D(event["price"])
                fee = D(event["fee"])
                cash += -amount - fee if event["kind"] == "achat_simule" else amount - fee
                fees += fee
                slippage += D(event["slippage_eur"])
                if event["kind"] == "vente_simulee":
                    realized += D(event["pnl_eur"])
            asset = result["assets"][symbol]
            self.assertEqual(D(asset["cash_eur"]), cash)
            self.assertEqual(D(asset["total_fees_eur"]), fees)
            self.assertEqual(D(asset["total_slippage_eur"]), slippage)
            self.assertEqual(D(asset["realized_pnl_eur"]), realized)
            self.assertEqual(D(asset["net_pnl_marked_eur"]), cash - D("100"))
            self.assertEqual(asset["operations"], 2)

    def test_cycles_do_not_modify_the_original_experiment(self):
        original_dir = Path(self.temp.name) / "original"
        week.initialize(original_dir, now=START, client=FakeClient())
        original_files = {path.relative_to(original_dir): path.read_bytes() for path in original_dir.rglob("*") if path.is_file()}
        self.buy()
        cycles.tick(self.directory, now=FIRST + timedelta(hours=4), client=FakeClient())
        self.assertEqual(original_files, {path.relative_to(original_dir): path.read_bytes() for path in original_dir.rglob("*") if path.is_file()})

    def test_next_slot_reports_current_retry_window_and_none_after_termination(self):
        initialized = cycles.initialize(self.directory, now=START, client=FakeClient())
        self.assertTrue(all(asset["next_slot_at"] == START.isoformat() for asset in initialized["assets"].values()))
        partial = cycles.tick(self.directory, now=FIRST, client=FakeClient(fail="ETHEUR"))
        self.assertEqual(partial["assets"]["ETHEUR"]["next_slot_at"], START.isoformat())
        self.assertEqual(partial["assets"]["BTCEUR"]["next_slot_at"], (START + timedelta(hours=6)).isoformat())
        expired = cycles.tick(self.directory, now=START + timedelta(minutes=31), client=FakeClient())
        self.assertEqual(expired["assets"]["ETHEUR"]["buys"], 0)
        self.assertEqual(expired["assets"]["ETHEUR"]["next_slot_at"], (START + timedelta(hours=6)).isoformat())
        terminal = cycles.tick(self.directory, now=END + timedelta(minutes=1), client=FakeClient())
        self.assertIn(terminal["status"], ("completed", "completed_incomplete"))
        self.assertTrue(all(asset["next_slot_at"] is None for asset in terminal["assets"].values()))

    def test_entry_costs_crossing_drawdown_threshold_trigger_immediate_sale_and_halt(self):
        cycles.initialize(self.directory, now=START, client=FakeClient())
        # 100 EUR is just above 90% of 111.10 EUR; entry costs take equity below it.
        self.assertLess((D("111.10") - D("100")) / D("111.10"), D("0.10"))
        self.change_state(lambda state: [asset.update(peak="111.10") for asset in state["assets"].values()])
        result = cycles.tick(self.directory, now=FIRST, client=FakeClient())
        self.assertEqual(len(self.events("achat_simule")), 3)
        sales = self.events("vente_simulee")
        self.assertEqual(len(sales), 3)
        for event in sales:
            self.assertEqual(event["reason"], "arret_drawdown_apres_frais")
            self.assertEqual(event["observed_at"], FIRST.isoformat())
            self.assertLess(D(event["pnl_eur"]), 0)
        for asset in result["assets"].values():
            self.assertTrue(asset["halted"])
            self.assertEqual(D(asset["position_quantity"]), 0)
            self.assertEqual((asset["buys"], asset["sales"], asset["operations"]), (1, 1, 2))
            self.assertEqual(D(asset["total_fees_eur"]), D("0.04"))
            self.assertGreater(D(asset["total_slippage_eur"]), 0)
            self.assertEqual(D(asset["realized_pnl_eur"]), D(asset["cash_eur"]) - D("100"))
            self.assertGreaterEqual(D(asset["max_drawdown_observed_fraction"]), D("0.10"))
        next_cycle = cycles.tick(self.directory, now=START + timedelta(hours=6), client=FakeClient())
        self.assertTrue(all(asset["buys"] == 1 and asset["sales"] == 1 for asset in next_cycle["assets"].values()))


if __name__ == "__main__":
    unittest.main()

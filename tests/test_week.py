"""Suivi prospectif : tests locaux avec marché et horloge explicitement injectés."""
from contextlib import closing
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from decimal import Decimal as D
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from simlab.week import SYMBOLS, initialize, tick, status, decode_snapshot, PublicClient

UTC = timezone.utc
START = datetime(2026, 12, 9, 23, 59, tzinfo=UTC)
SIGNAL = datetime(2026, 12, 10, 0, 7, tzinfo=UTC)


class FakeClient:
    def __init__(self, *, crossing=False, price="111", fail=None, stale=False, future=False):
        self.crossing, self.price, self.fail = crossing, price, fail
        self.stale, self.future, self.calls = stale, future, []

    def snapshot(self, symbol, now):
        self.calls.append(symbol)
        if symbol == self.fail:
            raise OSError("Réseau indisponible pour le test")
        midnight = now.replace(hour=0, minute=0, second=0, microsecond=0)
        rows = []
        for i in range(60):
            ts = midnight - timedelta(days=60 - i)
            close = "110" if self.crossing and i == 59 else "100"
            stamp = int(ts.timestamp() * 1000)
            rows.append([stamp, "100", "112", "99", close, "100000", stamp + 86400000 - 1,
                         "10000000", 100, "10", "1000", "0"])
        quote_at = now - timedelta(seconds=121) if self.stale else now + timedelta(seconds=6) if self.future else now
        return {"symbol": symbol, "server_time_ms": int(now.timestamp() * 1000),
                "server_received_at": now.isoformat(), "received_at": now.isoformat(),
                "klines": rows, "trade": {"p": self.price, "T": int(quote_at.timestamp() * 1000)}}


class WeekTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="week_test_", dir=Path(__file__).resolve().parents[1])
        self.addCleanup(self.temp.cleanup)
        self.directory = Path(self.temp.name)

    def state(self):
        with closing(sqlite3.connect(self.directory / "week.sqlite")) as c:
            return json.loads(c.execute("SELECT state FROM experiment").fetchone()[0])

    def events(self):
        with closing(sqlite3.connect(self.directory / "week.sqlite")) as c:
            return [json.loads(row[0]) for row in c.execute("SELECT event_json FROM events ORDER BY id")]

    def update_state(self, callback):
        with closing(sqlite3.connect(self.directory / "week.sqlite")) as c:
            state = json.loads(c.execute("SELECT state FROM experiment").fetchone()[0])
            callback(state)
            c.execute("UPDATE experiment SET state=?", (json.dumps(state),))
            c.commit()

    def test_initialization_isolated_capitals_no_historical_buy_and_no_reset(self):
        first = initialize(self.directory, now=START, client=FakeClient(crossing=True))
        second_client = FakeClient(fail="BTCEUR")
        second = initialize(self.directory, now=START + timedelta(days=1), client=second_client)
        self.assertEqual(second_client.calls, [])
        self.assertEqual(first, second)
        self.assertEqual(set(first["assets"]), set(SYMBOLS))
        for asset in first["assets"].values():
            self.assertEqual(asset["cash_eur"], "100.00")
            self.assertEqual(asset["buys"], 0)
        self.assertEqual(first["ends_at"], (START + timedelta(days=7)).isoformat())
        self.assertTrue((self.directory / "frozen_source" / "simlab" / "week.py").is_file())

    def test_next_observed_quote_sizing_and_restart_idempotence(self):
        initialize(self.directory, now=START, client=FakeClient())
        result = tick(self.directory, now=SIGNAL, client=FakeClient(crossing=True))
        events_before = self.events()
        tick(self.directory, now=SIGNAL + timedelta(minutes=15), client=FakeClient(crossing=True))
        self.assertEqual(events_before, self.events())
        buys = [e for e in events_before if e["kind"] == "achat_simule"]
        self.assertEqual(len(buys), 3)
        for event in buys:
            self.assertGreater(D(event["price"]), D("111"))
            self.assertNotEqual(D(event["price"]), D("100"))
            self.assertLessEqual(D(event["quantity"]) * D(event["price"]), D("25"))
            self.assertLessEqual(D(event["estimated_loss_eur"]), D("1"))
            self.assertGreaterEqual(event["quote_at"], event["signal_close_at"])
        for asset in result["assets"].values():
            self.assertEqual(asset["buys"], 1)
            self.assertGreaterEqual(D(asset["cash_eur"]), 0)

    def test_expired_signal_is_not_backfilled_after_long_restart(self):
        initialize(self.directory, now=START, client=FakeClient())
        later = SIGNAL + timedelta(hours=2)
        result = tick(self.directory, now=later, client=FakeClient(crossing=True))
        self.assertTrue(result["quality_incomplete"])
        self.assertTrue(all(a["buys"] == 0 for a in result["assets"].values()))
        self.assertEqual(sum(e["kind"] == "entree_expiree" for e in self.events()), 3)

    def test_stale_price_blocks_asset_without_resetting_other_assets(self):
        initialize(self.directory, now=START, client=FakeClient())
        result = tick(self.directory, now=SIGNAL, client=FakeClient(crossing=True, fail="ETHEUR"))
        self.assertTrue(result["quality_incomplete"])
        self.assertEqual(result["assets"]["ETHEUR"]["cash_eur"], "100.00")
        self.assertEqual(result["assets"]["ETHEUR"]["buys"], 0)
        self.assertEqual(result["assets"]["BTCEUR"]["buys"], 1)
        self.assertEqual(result["assets"]["SOLEUR"]["buys"], 1)
        stale = tick(self.directory, now=SIGNAL + timedelta(minutes=15), client=FakeClient(stale=True))
        self.assertEqual(stale["assets"]["BTCEUR"]["closed_trades"], 0)

    def test_observed_gap_stop_uses_received_price_not_ideal_stop(self):
        initialize(self.directory, now=START, client=FakeClient())
        tick(self.directory, now=SIGNAL, client=FakeClient(crossing=True))
        result = tick(self.directory, now=SIGNAL + timedelta(minutes=15), client=FakeClient(crossing=True, price="80"))
        for event in self.events():
            if event["kind"] == "vente_simulee":
                self.assertEqual(event["reason"], "stop_observe")
                self.assertLess(D(event["price"]), D("80"))
                self.assertLess(D(event["pnl_eur"]), D("-1"))
        self.assertTrue(all(a["closed_trades"] == 1 for a in result["assets"].values()))

    def test_end_window_liquidates_at_actual_observation_and_then_stops(self):
        initialize(self.directory, now=START, client=FakeClient())
        tick(self.directory, now=SIGNAL, client=FakeClient(crossing=True))
        end = START + timedelta(days=7)
        self.update_state(lambda s: s.update(last_tick_at=(end - timedelta(minutes=15)).isoformat()))
        final = tick(self.directory, now=end + timedelta(minutes=8), client=FakeClient(price="112"))
        self.assertIn(final["status"], ("completed", "completed_incomplete"))
        self.assertTrue(all(a["position_quantity"] == "0" for a in final["assets"].values()))
        client = FakeClient(fail="BTCEUR")
        frozen = tick(self.directory, now=end + timedelta(days=5), client=client)
        self.assertEqual(client.calls, [])
        self.assertEqual(final, frozen)
        self.assertTrue(all(e["observed_at"] == (end + timedelta(minutes=8)).isoformat()
                            for e in self.events() if e["kind"] == "vente_simulee"))

    def test_missing_final_window_preserves_position_without_fictional_sale(self):
        initialize(self.directory, now=START, client=FakeClient())
        tick(self.directory, now=SIGNAL, client=FakeClient(crossing=True))
        client = FakeClient()
        final = tick(self.directory, now=START + timedelta(days=8), client=client)
        self.assertEqual(final["status"], "completed_incomplete")
        self.assertEqual(client.calls, [])
        self.assertTrue(all(a["unresolved_position"] for a in final["assets"].values()))
        self.assertFalse(any(e["kind"] == "vente_simulee" for e in self.events()))

    def test_mutated_sources_block_existing_state(self):
        initialize(self.directory, now=START, client=FakeClient())
        with patch("simlab.week._fingerprint", return_value={"changed": "different"}):
            with self.assertRaisesRegex(ValueError, "Sources modifiées"):
                tick(self.directory, now=SIGNAL, client=FakeClient())
        self.assertEqual(status(self.directory)["assets"]["BTCEUR"]["cash_eur"], "100.00")

    def test_failed_initialization_preserves_observations_without_partial_capital(self):
        with self.assertRaises(OSError):
            initialize(self.directory, now=START, client=FakeClient(fail="ETHEUR"))
        self.assertEqual(status(self.directory)["status"], "not_initialized")
        with closing(sqlite3.connect(self.directory / "week.sqlite")) as c:
            self.assertEqual(c.execute("SELECT COUNT(*) FROM experiment").fetchone()[0], 0)
            self.assertEqual(c.execute("SELECT COUNT(*) FROM observations").fetchone()[0], 2)

    def test_payload_freshness_ohlc_gaps_and_future_are_rejected(self):
        raw = FakeClient().snapshot("BTCEUR", SIGNAL)
        cases = []
        stale = FakeClient(stale=True).snapshot("BTCEUR", SIGNAL)
        cases.append(stale)
        future = FakeClient(future=True).snapshot("BTCEUR", SIGNAL)
        cases.append(future)
        gap = deepcopy(raw)
        del gap["klines"][20]
        cases.append(gap)
        nan = deepcopy(raw)
        nan["klines"][-1][4] = "NaN"
        cases.append(nan)
        clock = deepcopy(raw)
        clock["server_time_ms"] += 31000
        cases.append(clock)
        for payload in cases:
            with self.subTest(payload=payload):
                with self.assertRaises(ValueError):
                    decode_snapshot(payload, "BTCEUR", SIGNAL)

    def test_public_client_refuses_any_non_market_endpoint(self):
        with self.assertRaisesRegex(ValueError, "non autorisé"):
            PublicClient()._get("order", {"symbol": "BTCEUR"})

    def test_pre_signal_quote_never_sells_or_consumes_daily_signal(self):
        initialize(self.directory, now=START, client=FakeClient())
        tick(self.directory, now=SIGNAL, client=FakeClient(crossing=True))
        before = self.state()
        now = datetime(2026, 12, 11, 0, 0, 10, tzinfo=UTC)
        client = FakeClient(crossing=True, price="120")
        original = client.snapshot

        def pre_signal(symbol, when):
            raw = original(symbol, when)
            raw["trade"]["T"] = int((when - timedelta(seconds=20)).timestamp() * 1000)
            raw["klines"][-1][4] = "112"
            return raw

        client.snapshot = pre_signal
        tick(self.directory, now=now, client=client)
        after = self.state()
        for symbol in SYMBOLS:
            self.assertEqual(after["assets"][symbol]["last_signal_bar"], before["assets"][symbol]["last_signal_bar"])
            self.assertEqual(after["assets"][symbol]["closed_trades"], 0)
        post_client = FakeClient(crossing=True, price="120")
        original_post = post_client.snapshot

        def post_signal(symbol, when):
            raw = original_post(symbol, when)
            raw["klines"][-1][4] = "112"
            return raw

        post_client.snapshot = post_signal
        result = tick(self.directory, now=now + timedelta(minutes=7), client=post_client)
        self.assertTrue(all(a["closed_trades"] == 1 for a in result["assets"].values()))

    def test_daily_drawdown_uses_portfolio_before_later_observed_stop(self):
        initialize(self.directory, now=START, client=FakeClient())
        tick(self.directory, now=SIGNAL, client=FakeClient(crossing=True))
        previous = self.state()["assets"]["BTCEUR"]
        close_equity = D(previous["cash"]) + D(previous["position"]["quantity"]) * D("110")
        expected_dd = (D("100") - close_equity) / D("100")
        tick(self.directory, now=SIGNAL + timedelta(days=1), client=FakeClient(crossing=True, price="80"))
        current = self.state()["assets"]["BTCEUR"]
        self.assertEqual(D(current["max_dd"]), expected_dd)
        self.assertGreater((D("100") - D(current["cash"])) / D("100"), expected_dd)

    def test_deadline_is_checked_at_receipt_not_only_before_network(self):
        started = initialize(self.directory, now=START, client=FakeClient())
        end = datetime.fromisoformat(started["ends_at"])
        now = end - timedelta(seconds=5)
        client = FakeClient(crossing=True)
        original = client.snapshot

        def slow_collection(symbol, when):
            return original(symbol, when + timedelta(seconds=10))

        client.snapshot = slow_collection
        result = tick(self.directory, now=now, client=client)
        self.assertTrue(all(a["buys"] == 0 for a in result["assets"].values()))
        self.assertFalse(any(e["kind"] == "achat_simule" for e in self.events()))

    def test_bootstrap_start_is_after_all_three_validated_receptions(self):
        client = FakeClient()
        original = client.snapshot

        def delayed(symbol, when):
            return original(symbol, when + timedelta(seconds=(SYMBOLS.index(symbol) + 1) * 5))

        client.snapshot = delayed
        result = initialize(self.directory, now=START, client=client)
        self.assertEqual(result["started_at"], (START + timedelta(seconds=15)).isoformat())
        self.assertEqual(result["ends_at"], (START + timedelta(days=7, seconds=15)).isoformat())

    def test_bootstrap_crossing_midnight_does_not_buy_a_pre_start_signal(self):
        start = START.replace(second=50)
        client = FakeClient()
        original = client.snapshot

        def delayed(symbol, when):
            return original(symbol, when + timedelta(seconds=(SYMBOLS.index(symbol) + 1) * 5))

        client.snapshot = delayed
        result = initialize(self.directory, now=start, client=client)
        self.assertEqual(result["started_at"], datetime(2026, 12, 10, 0, 0, 5, tzinfo=UTC).isoformat())
        next_tick = tick(self.directory, now=SIGNAL, client=FakeClient(crossing=True))
        self.assertTrue(all(a["buys"] == 0 for a in next_tick["assets"].values()))

    def test_init_restores_missing_manifest_after_partial_export_without_reset(self):
        first = initialize(self.directory, now=START, client=FakeClient())
        (self.directory / "freeze.json").unlink()
        (self.directory / "frozen_source" / "simlab" / "week.py").unlink()
        client = FakeClient(fail="BTCEUR")
        second = initialize(self.directory, now=START + timedelta(days=3), client=client)
        self.assertEqual(client.calls, [])
        self.assertEqual(first, second)
        self.assertTrue((self.directory / "freeze.json").is_file())
        self.assertTrue((self.directory / "frozen_source" / "simlab" / "week.py").is_file())

    def test_tick_exposes_partial_network_failure_for_scheduler(self):
        initialize(self.directory, now=START, client=FakeClient())
        result = tick(self.directory, now=SIGNAL, client=FakeClient(fail="ETHEUR"))
        self.assertEqual(result["last_tick_errors"], 1)
        self.assertTrue(result["quality_incomplete"])

    def test_asset_decision_error_rolls_back_partial_cash_and_events(self):
        initialize(self.directory, now=START, client=FakeClient())

        def broken(connection, symbol, asset, observed, config):
            asset["cash"] = "0"
            connection.execute("INSERT INTO events(observed_at,symbol,event_json) VALUES(?,?,?)",
                               (SIGNAL.isoformat(), symbol, '{"bad":true}'))
            raise ValueError("Erreur de décision simulée")

        with patch("simlab.week._process", side_effect=broken):
            result = tick(self.directory, now=SIGNAL, client=FakeClient())
        self.assertTrue(all(a["cash_eur"] == "100.00" for a in result["assets"].values()))
        self.assertFalse(any(e.get("bad") for e in self.events()))


if __name__ == "__main__":
    unittest.main()

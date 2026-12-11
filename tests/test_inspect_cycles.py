"""Contrôle indépendant des achats fictifs, coûts et sauvegardes des cycles."""
from contextlib import closing, redirect_stdout
from datetime import datetime, timedelta, timezone
from decimal import Decimal as D
import hashlib
import io
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest

from scripts.inspect_cycles import inspect_cycles, main, markdown, write_monitoring
from simlab.cycles import initialize, tick
from tests.test_week import FakeClient

START = datetime(2026, 12, 11, 14, 0, tzinfo=timezone.utc)
FIRST = START + timedelta(minutes=15)
END = datetime(2026, 12, 16, 20, 27, 48, 892379, tzinfo=timezone.utc)


class InspectCyclesTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="inspect_cycles_", dir=Path(__file__).resolve().parents[1])
        self.addCleanup(self.temp.cleanup)
        self.directory = Path(self.temp.name)
        initialize(self.directory, now=START, client=FakeClient())

    def hashes(self):
        return {str(path.relative_to(self.directory)): hashlib.sha256(path.read_bytes()).hexdigest()
                for path in self.directory.rglob("*") if path.is_file()}

    def change_state(self, callback):
        with closing(sqlite3.connect(self.directory / "week.sqlite")) as connection:
            state = json.loads(connection.execute("SELECT state FROM experiment").fetchone()[0])
            callback(state)
            connection.execute("UPDATE experiment SET state=?", (json.dumps(state),))
            connection.commit()

    def test_read_only_and_only_requested_reports_are_written(self):
        before = self.hashes()
        report = inspect_cycles(self.directory, now=START + timedelta(seconds=5))
        self.assertEqual(self.hashes(), before)
        self.assertEqual(report["current_health"], "ok", report["current_issues"])
        self.assertEqual(set(report["assets"]), {"BTCEUR", "ETHEUR", "SOLEUR"})
        self.assertTrue(all(report["persistence"].values()))
        for asset in report["assets"].values():
            self.assertTrue(asset["accounting"]["consistent"])
            self.assertEqual(D(asset["cash_eur"]), D("100"))
            self.assertEqual(asset["accounting"]["operations"], 0)
        write_monitoring(self.directory, report)
        after = self.hashes()
        self.assertEqual({name: after[name] for name in before}, before)
        self.assertEqual(set(after) - set(before), {"monitoring.json", "monitoring.md"})

    def test_missing_database_does_not_create_directory(self):
        absent = self.directory / "absent"
        with self.assertRaisesRegex(ValueError, "absente"):
            inspect_cycles(absent, now=START)
        self.assertFalse(absent.exists())

    def test_three_first_buys_are_replayed_with_costs_and_marked_loss(self):
        tick(self.directory, now=FIRST, client=FakeClient())
        report = inspect_cycles(self.directory, now=FIRST + timedelta(seconds=5))
        self.assertEqual(report["current_health"], "ok", report["current_issues"])
        for asset in report["assets"].values():
            accounting = asset["accounting"]
            self.assertTrue(accounting["consistent"], accounting["checks"])
            self.assertEqual(accounting["buys"], 1)
            self.assertEqual(accounting["sales"], 0)
            self.assertEqual(accounting["operations"], 1)
            self.assertGreater(D(asset["total_fees_eur"]), 0)
            self.assertGreater(D(asset["total_slippage_eur"]), 0)
            self.assertEqual(D(asset["realized_pnl_eur"]), 0)
            self.assertEqual(D(asset["net_pnl_eur"]), D(asset["unrealized_pnl_eur"]))
            self.assertLess(D(asset["net_pnl_eur"]), 0)
            self.assertEqual(asset["decision_context"]["code"], "achat_simule")
            self.assertEqual(accounting["last_buy"]["observed_at"], FIRST.isoformat())
        self.assertIn("déjà inclus", markdown(report))

    def test_sale_and_next_cycle_keep_realized_and_unrealized_distinct(self):
        tick(self.directory, now=FIRST, client=FakeClient())
        sale_at = FIRST + timedelta(hours=4)
        tick(self.directory, now=sale_at, client=FakeClient())
        closed = inspect_cycles(self.directory, now=sale_at + timedelta(seconds=5))
        self.assertEqual(closed["current_health"], "ok", closed["current_issues"])
        for asset in closed["assets"].values():
            self.assertEqual(asset["accounting"]["operations"], 2)
            self.assertEqual(asset["accounting"]["closed_round_trips"], 1)
            self.assertEqual(D(asset["unrealized_pnl_eur"]), 0)
            self.assertEqual(D(asset["realized_pnl_eur"]), D(asset["net_pnl_eur"]))
        next_at = START + timedelta(hours=6, minutes=15)
        tick(self.directory, now=next_at, client=FakeClient())
        report = inspect_cycles(self.directory, now=next_at + timedelta(seconds=5))
        self.assertEqual(report["current_health"], "ok", report["current_issues"])
        for asset in report["assets"].values():
            self.assertEqual(asset["accounting"]["buys"], 2)
            self.assertEqual(asset["accounting"]["sales"], 1)
            self.assertEqual(D(asset["net_pnl_eur"]), D(asset["realized_pnl_eur"]) + D(asset["unrealized_pnl_eur"]))
            self.assertTrue(asset["accounting"]["consistent"])

    def test_stale_data_and_current_errors_are_reported_without_mutation(self):
        tick(self.directory, now=FIRST, client=FakeClient(fail="ETHEUR"))
        before = self.hashes()
        report = inspect_cycles(self.directory, now=FIRST + timedelta(seconds=5))
        self.assertEqual(report["current_health"], "degraded")
        self.assertIn("erreurs_au_dernier_passage", report["current_issues"])
        self.assertEqual(report["assets"]["ETHEUR"]["accounting"]["buys"], 0)
        self.assertEqual(report["assets"]["BTCEUR"]["accounting"]["buys"], 1)
        stale = inspect_cycles(self.directory, now=FIRST + timedelta(hours=1))
        self.assertIn("dernier_passage_perime_ou_futur", stale["current_issues"])
        self.assertEqual(self.hashes(), before)

    def test_cash_and_slippage_corruption_are_detected(self):
        tick(self.directory, now=FIRST, client=FakeClient())
        self.change_state(lambda state: state["assets"]["BTCEUR"].update(cash="99", slippage="0"))
        report = inspect_cycles(self.directory, now=FIRST + timedelta(seconds=5))
        self.assertEqual(report["current_health"], "degraded")
        checks = report["assets"]["BTCEUR"]["accounting"]["checks"]
        self.assertFalse(checks["cash_matches_events"])
        self.assertFalse(checks["slippage_matches_events"])
        self.assertFalse(report["persistence"]["state_export_matches"])
        self.assertFalse(report["persistence"]["status_export_matches"])

    def test_export_and_frozen_source_tampering_are_detected(self):
        exported = json.loads((self.directory / "status.json").read_text())
        exported["assets"]["BTCEUR"]["net_pnl_marked_eur"] = "123"
        (self.directory / "status.json").write_text(json.dumps(exported))
        frozen = next(path for path in (self.directory / "frozen_source").rglob("*") if path.is_file())
        frozen.write_bytes(frozen.read_bytes() + b"\n# alteration\n")
        report = inspect_cycles(self.directory, now=START + timedelta(seconds=5))
        self.assertEqual(report["current_health"], "degraded")
        self.assertFalse(report["persistence"]["frozen_source_hashes_match"])
        self.assertFalse(report["persistence"]["status_export_matches"])

    def test_sale_pnl_and_fill_costs_are_independently_recomputed(self):
        tick(self.directory, now=FIRST, client=FakeClient())
        tick(self.directory, now=FIRST + timedelta(minutes=15), client=FakeClient(price="80"))
        with closing(sqlite3.connect(self.directory / "week.sqlite")) as connection:
            for event_id, payload in connection.execute("SELECT id,event_json FROM events").fetchall():
                event = json.loads(payload)
                if event["kind"] == "vente_simulee" and event["symbol"] == "BTCEUR":
                    event.update(pnl_eur="123", slippage_eur="0", fee="0")
                    connection.execute("UPDATE events SET event_json=? WHERE id=?", (json.dumps(event), event_id))
            connection.commit()
        report = inspect_cycles(self.directory, now=FIRST + timedelta(minutes=15, seconds=5))
        self.assertEqual(report["current_health"], "degraded")
        checks = report["assets"]["BTCEUR"]["accounting"]["checks"]
        self.assertFalse(checks["fees_and_slippage_calculated"])
        self.assertFalse(checks["sale_pnl_matches_events"])
        self.assertFalse(report["persistence"]["events_export_matches"])

    def test_buy_stop_and_loss_budget_are_independently_recomputed(self):
        tick(self.directory, now=FIRST, client=FakeClient())
        with closing(sqlite3.connect(self.directory / "week.sqlite")) as connection:
            for event_id, payload in connection.execute("SELECT id,event_json FROM events").fetchall():
                event = json.loads(payload)
                if event["kind"] == "achat_simule" and event["symbol"] == "SOLEUR":
                    event.update(estimated_loss_eur="0", stop="1")
                    connection.execute("UPDATE events SET event_json=? WHERE id=?", (json.dumps(event), event_id))
            connection.commit()
        report = inspect_cycles(self.directory, now=FIRST + timedelta(seconds=5))
        self.assertEqual(report["current_health"], "degraded")
        checks = report["assets"]["SOLEUR"]["accounting"]["checks"]
        self.assertFalse(checks["entry_stop_and_risk_limits_valid"])
        self.assertFalse(checks["single_position_and_entry_match"])

    def test_terminal_state_is_not_reported_stale(self):
        tick(self.directory, now=END, client=FakeClient())
        report = inspect_cycles(self.directory, now=END + timedelta(days=3))
        self.assertEqual(report["current_health"], "terminal", report["current_issues"])
        self.assertTrue(all(a["decision_context"]["code"] == "terminee" for a in report["assets"].values()))

    def test_cli_strict_failure_still_writes_diagnostic_only(self):
        before = self.hashes()
        output = io.StringIO()
        with redirect_stdout(output):
            code = main(["--directory", str(self.directory), "--now", (START + timedelta(hours=1)).isoformat(),
                         "--write-monitoring", "--fail-on-unhealthy"])
        self.assertEqual(code, 3)
        self.assertEqual(json.loads(output.getvalue())["current_health"], "degraded")
        after = self.hashes()
        self.assertEqual({name: after[name] for name in before}, before)
        self.assertEqual(set(after) - set(before), {"monitoring.json", "monitoring.md"})


if __name__ == "__main__":
    unittest.main()

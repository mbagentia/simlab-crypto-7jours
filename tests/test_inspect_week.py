"""Le diagnostic conserve l'expérience et distingue fonctionnement, comptes et marché."""
from contextlib import closing, redirect_stdout
from datetime import timedelta
import hashlib
import io
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest

from scripts.inspect_week import inspect_week, main, markdown, write_monitoring
from simlab.week import initialize, tick
from tests.test_week import FakeClient, START, SIGNAL


class InspectWeekTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="inspect_week_", dir=Path(__file__).resolve().parents[1])
        self.addCleanup(self.temp.cleanup)
        self.directory = Path(self.temp.name)
        initialize(self.directory, now=START, client=FakeClient())

    def hashes(self):
        return {str(path.relative_to(self.directory)): hashlib.sha256(path.read_bytes()).hexdigest()
                for path in self.directory.rglob("*") if path.is_file()}

    def test_read_only_and_only_requested_reports_are_written(self):
        before = self.hashes()
        report = inspect_week(self.directory, now=START + timedelta(seconds=5))
        self.assertEqual(self.hashes(), before)
        self.assertEqual(report["current_health"], "ok")
        self.assertEqual(set(report["assets"]), {"BTCEUR", "ETHEUR", "SOLEUR"})
        self.assertTrue(all(report["persistence"].values()))
        self.assertTrue(all(asset["accounting"]["consistent"] for asset in report["assets"].values()))
        write_monitoring(self.directory, report)
        after = self.hashes()
        self.assertEqual({name: after[name] for name in before}, before)
        self.assertEqual(set(after) - set(before), {"monitoring.json", "monitoring.md"})
        self.assertIn("ne prouve pas", " ".join(report["limitations"]))

    def test_missing_database_is_never_created(self):
        absent = self.directory / "absent"
        with self.assertRaisesRegex(ValueError, "absente"):
            inspect_week(absent, now=START)
        self.assertFalse(absent.exists())

    def test_stale_and_future_observation_are_reported_without_reset(self):
        before = self.hashes()
        stale = inspect_week(self.directory, now=START + timedelta(hours=12))
        self.assertEqual(stale["current_health"], "degraded")
        self.assertIn("dernier_passage_perime_ou_futur", stale["current_issues"])
        self.assertTrue(all(asset["last_success_age_seconds"] == 43200 for asset in stale["assets"].values()))
        future = inspect_week(self.directory, now=START - timedelta(minutes=1))
        self.assertEqual(future["current_health"], "degraded")
        self.assertEqual(self.hashes(), before)

    def test_past_gaps_remain_distinct_from_current_health(self):
        later = SIGNAL + timedelta(hours=2)
        tick(self.directory, now=later, client=FakeClient())
        report = inspect_week(self.directory, now=later + timedelta(seconds=5))
        self.assertEqual(report["current_health"], "ok")
        self.assertTrue(report["quality_incomplete"])
        self.assertEqual(report["scheduler_gap_count"], 1)
        for asset in report["assets"].values():
            self.assertEqual(asset["decision_context"]["code"], "pas_de_croisement_haussier")
            self.assertEqual(asset["last_daily_signal"]["cross"], "aucun")

    def test_market_change_is_distinct_from_cash_portfolio(self):
        tick(self.directory, now=SIGNAL, client=FakeClient(price="120"))
        report = inspect_week(self.directory, now=SIGNAL + timedelta(seconds=5))
        for asset in report["assets"].values():
            self.assertEqual(asset["equity_eur"], "100.00")
            self.assertEqual(asset["net_pnl_eur"], "0.00")
            self.assertEqual(asset["accounting"]["operations"], 0)
            self.assertGreater(float(asset["observed_market_variation"]["price_change_percent"]), 8)
        self.assertIn("distincte du portefeuille", markdown(report))

    def test_buy_and_sale_counts_fees_and_ledger_match(self):
        tick(self.directory, now=SIGNAL, client=FakeClient(crossing=True))
        bought = inspect_week(self.directory, now=SIGNAL + timedelta(seconds=5))
        self.assertTrue(all(asset["decision_context"]["code"] == "achat_simule" for asset in bought["assets"].values()))
        stop_at = SIGNAL + timedelta(minutes=15)
        tick(self.directory, now=stop_at, client=FakeClient(crossing=True, price="80"))
        report = inspect_week(self.directory, now=stop_at + timedelta(seconds=5))
        self.assertEqual(report["current_health"], "ok")
        for asset in report["assets"].values():
            self.assertEqual(asset["accounting"]["operations"], 2)
            self.assertEqual(asset["accounting"]["buys"], 1)
            self.assertEqual(asset["accounting"]["sales"], 1)
            self.assertEqual(asset["accounting"]["closed_round_trips"], 1)
            self.assertTrue(asset["accounting"]["consistent"])
            self.assertGreater(float(asset["total_fees_eur"]), 0)
            self.assertLess(float(asset["net_pnl_eur"]), 0)
            self.assertEqual(asset["decision_context"]["code"], "vente_simulee")

    def test_expired_signal_and_collection_error_have_journal_evidence(self):
        later = SIGNAL + timedelta(hours=2)
        tick(self.directory, now=later, client=FakeClient(crossing=True, fail="ETHEUR"))
        report = inspect_week(self.directory, now=later + timedelta(seconds=5))
        self.assertEqual(report["current_health"], "degraded")
        self.assertEqual(report["last_tick_errors"], 1)
        self.assertEqual(report["assets"]["BTCEUR"]["decision_context"]["code"], "entree_expiree")
        self.assertEqual(report["assets"]["ETHEUR"]["decision_context"]["code"], "decision_bloquee")
        self.assertEqual(report["assets"]["ETHEUR"]["failed_observation_count"], 1)

    def test_cash_corruption_and_stale_export_are_detected(self):
        with closing(sqlite3.connect(self.directory / "week.sqlite")) as connection:
            state = json.loads(connection.execute("SELECT state FROM experiment").fetchone()[0])
            state["assets"]["BTCEUR"]["cash"] = "99.00"
            connection.execute("UPDATE experiment SET state=?", (json.dumps(state),))
            connection.commit()
        report = inspect_week(self.directory, now=START + timedelta(seconds=5))
        self.assertEqual(report["current_health"], "degraded")
        self.assertFalse(report["assets"]["BTCEUR"]["accounting"]["consistent"])
        self.assertFalse(report["persistence"]["state_export_matches"])
        self.assertFalse(report["persistence"]["status_export_matches"])

    def test_terminal_state_is_not_flagged_stale(self):
        end = START + timedelta(days=7)
        tick(self.directory, now=end, client=FakeClient())
        report = inspect_week(self.directory, now=end + timedelta(days=3))
        self.assertEqual(report["current_health"], "terminal")
        self.assertTrue(report["quality_incomplete"])
        self.assertTrue(all(asset["decision_context"]["code"] == "terminee" for asset in report["assets"].values()))

    def test_cli_optional_strict_failure_still_exports_report(self):
        output = io.StringIO()
        with redirect_stdout(output):
            code = main(["--directory", str(self.directory), "--now", (START + timedelta(hours=1)).isoformat(),
                         "--write-monitoring", "--fail-on-unhealthy"])
        self.assertEqual(code, 3)
        self.assertEqual(json.loads(output.getvalue())["current_health"], "degraded")
        self.assertTrue((self.directory / "monitoring.md").is_file())


if __name__ == "__main__":
    unittest.main()

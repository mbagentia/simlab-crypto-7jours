"""Diagnostic en lecture seule de la semaine fictive, sans nouveau calcul d'ordre.

python scripts/inspect_week.py --directory remote_state [--write-monitoring]
La lecture utilise SQLite mode=ro. Seuls monitoring.json et monitoring.md peuvent
être écrits, sur demande. Leur présence locale ne prouve pas un git push réussi.
"""
from __future__ import annotations

import argparse
from contextlib import closing
from datetime import datetime, timedelta, timezone
from decimal import Decimal
import json
from pathlib import Path
import sqlite3
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from simlab.week import SYMBOLS, TERMINAL, decode_snapshot

UTC = timezone.utc
NOTICE = "SIMULATION — AUCUN ARGENT RÉEL"
D = Decimal
ZERO = D("0")
NAMES = {"BTCEUR": "Bitcoin", "ETHEUR": "Ethereum", "SOLEUR": "Solana"}


def _dt(value):
    result = datetime.fromisoformat(value.replace("Z", "+00:00")) if isinstance(value, str) else value
    if result.tzinfo is None or result.utcoffset() != timedelta(0):
        raise ValueError("Horodatage UTC explicite requis")
    return result


def _decimal(value):
    result = D(str(value))
    if not result.is_finite():
        raise ValueError("Montant non fini")
    return result


def _read_json(path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _decode(row, symbol):
    raw = json.loads(row["raw_json"])
    return decode_snapshot(raw, symbol, _dt(row["received_at"]))


def _signal(observation, config):
    closes = [bar["close"] for bar in observation["bars"]]
    fast, slow = config["fast_period"], config["slow_period"]
    if len(closes) <= max(fast, slow):
        raise ValueError("Préparation insuffisante pour les moyennes")
    sma_fast, sma_slow = sum(closes[-fast:]) / fast, sum(closes[-slow:]) / slow
    prev_fast = sum(closes[-fast - 1:-1]) / fast
    prev_slow = sum(closes[-slow - 1:-1]) / slow
    cross = ("haussier" if sma_fast > sma_slow and prev_fast <= prev_slow else
             "baissier" if sma_fast < sma_slow and prev_fast >= prev_slow else "aucun")
    if observation["bars"][-1]["volume"] == 0:
        cross = "volume_nul"
    return {"fast_period": fast, "slow_period": slow,
            "sma_fast": str(sma_fast), "sma_slow": str(sma_slow),
            "previous_sma_fast": str(prev_fast), "previous_sma_slow": str(prev_slow),
            "cross": cross,
            "bar_timestamp": observation["bars"][-1]["timestamp"].isoformat(),
            "close_at": (observation["bars"][-1]["timestamp"] + timedelta(days=1)).isoformat(),
            "evidence": "Calcul descriptif à partir de la dernière observation validée conservée ; aucun ordre généré."}


def _ledger(asset, events, initial):
    cash, quantity, fees = initial, ZERO, ZERO
    buys = sells = 0
    valid_events = True
    for event in events:
        if event.get("kind") not in ("achat_simule", "vente_simulee"):
            continue
        qty, price, cost = (_decimal(event[key]) for key in ("quantity", "price", "fee"))
        if qty <= 0 or price <= 0 or cost < 0:
            valid_events = False
        fees += cost
        if event["kind"] == "achat_simule":
            cash -= qty * price + cost
            quantity += qty
            buys += 1
        else:
            cash += qty * price - cost
            quantity -= qty
            sells += 1
        if cash < 0 or quantity < 0:
            valid_events = False
    position = asset.get("position")
    state_quantity = _decimal(position["quantity"]) if position else ZERO
    checks = {"event_amounts_valid": valid_events, "cash_matches_events": cash == _decimal(asset["cash"]),
              "quantity_matches_events": quantity == state_quantity,
              "fees_match_events": fees == _decimal(asset["fees"]),
              "buys_match_events": buys == asset["buys"],
              "sales_match_closed_trades": sells == asset["closed_trades"]}
    return {"checks": checks, "consistent": all(checks.values()), "buys": buys, "sales": sells,
            "operations": buys + sells, "closed_round_trips": sells}


def _reason(asset, signal, events, state, latest_tick, latest_observation):
    recent = [event for event in events if _dt(event["observed_at"]) >= latest_tick]
    for event in reversed(recent):
        if event["kind"] in ("decision_bloquee", "entree_expiree", "entree_refusee", "prix_pre_signal_attente"):
            return {"code": event["kind"], "text": "Le journal du dernier passage indique : " + event["kind"],
                    "event": event}
        if event["kind"] in ("achat_simule", "vente_simulee"):
            return {"code": event["kind"], "text": "Une opération fictive est enregistrée au dernier passage.",
                    "event": event}
    if state["status"] in TERMINAL:
        return {"code": "terminee", "text": "Expérience terminée ; aucun nouvel ordre attendu."}
    if asset["halted"]:
        return {"code": "arret_risque", "text": "Les nouvelles entrées sont arrêtées par la limite de risque."}
    if asset["position"]:
        return {"code": "position_existante", "text": "Une position est déjà détenue ; aucune seconde entrée autorisée."}
    if latest_observation is None or latest_observation < latest_tick or signal is None:
        return {"code": "non_observable", "text": "Observation exploitable du dernier passage absente ; raison non établie."}
    if signal["cross"] in ("aucun", "baissier", "volume_nul"):
        return {"code": "pas_de_croisement_haussier", "text": "La dernière clôture conservée ne présente pas de croisement haussier exploitable."}
    return {"code": "non_observable", "text": "Croisement haussier visible dans la dernière observation, mais motif d'absence d'achat non établi par le journal ; aucune reconstruction d'ordre."}


def inspect_week(directory, *, now=None, stale_after_seconds=1200):
    """Lit un snapshot cohérent de SQLite ; ne crée ni ne modifie aucun fichier."""
    directory = Path(directory)
    now = _dt(now or datetime.now(UTC))
    if stale_after_seconds <= 0:
        raise ValueError("Seuil de fraîcheur positif requis")
    database = directory / "week.sqlite"
    if not database.is_file():
        raise ValueError("Base de semaine absente ; aucune initialisation effectuée")
    with closing(sqlite3.connect(database.resolve().as_uri() + "?mode=ro", uri=True)) as connection:
        connection.row_factory = sqlite3.Row
        connection.execute("BEGIN")
        integrity = [row[0] for row in connection.execute("PRAGMA quick_check")]
        record = connection.execute("SELECT freeze,state FROM experiment WHERE id=1").fetchone()
        if record is None:
            raise ValueError("Expérience non initialisée")
        freeze, state = json.loads(record["freeze"]), json.loads(record["state"])
        events = [json.loads(row[0]) for row in connection.execute("SELECT event_json FROM events ORDER BY id")]
        observations = [dict(row) for row in connection.execute("SELECT id,received_at,symbol,raw_json,error FROM observations ORDER BY id")]
    config = freeze["config"]
    initial = _decimal(config["initial_cash"])
    latest_tick = _dt(state["last_tick_at"])
    terminal = state["status"] in TERMINAL
    issues = []
    tick_age = (now - latest_tick).total_seconds()
    if not terminal and (tick_age < -5 or tick_age > stale_after_seconds):
        issues.append("dernier_passage_perime_ou_futur")
    if state.get("last_tick_errors", 0):
        issues.append("erreurs_au_dernier_passage")
    if set(state["assets"]) != set(SYMBOLS) or set(freeze["symbols"]) != set(SYMBOLS):
        issues.append("ensemble_actifs_incorrect")
    persistence = {"sqlite_integrity_ok": integrity == ["ok"],
                   "freeze_export_matches": _read_json(directory / "freeze.json") == freeze,
                   "state_export_matches": _read_json(directory / "state.json") == state}
    status_export = _read_json(directory / "status.json")
    persistence["status_export_matches"] = isinstance(status_export, dict) and all(
        status_export.get(key) == value for key, value in {
            "experiment_id": freeze["experiment_id"], "status": state["status"],
            "started_at": freeze["started_at"], "ends_at": freeze["ends_at"],
            "last_tick_at": state["last_tick_at"], "quality_incomplete": state["quality_incomplete"],
            "gaps": state["gaps"], "last_tick_errors": state.get("last_tick_errors", 0)}.items())
    try:
        exported_events = [json.loads(line) for line in (directory / "events.jsonl").read_text(encoding="utf-8").splitlines() if line.strip()]
        persistence["events_export_matches"] = exported_events == events
    except (OSError, ValueError):
        persistence["events_export_matches"] = False
    result = {"notice": NOTICE, "inspected_at": now.isoformat(), "experiment_id": freeze["experiment_id"],
              "started_at": freeze["started_at"], "ends_at": freeze["ends_at"], "status": state["status"],
              "last_tick_at": state["last_tick_at"], "last_tick_age_seconds": tick_age,
              "stale_after_seconds": stale_after_seconds, "quality_incomplete": state["quality_incomplete"],
              "scheduler_gap_count": sum(gap.get("reason") == "interruption_ordonnanceur" for gap in state["gaps"]),
              "last_tick_errors": state.get("last_tick_errors", 0), "persistence": persistence,
              "persistence_scope": "Cohérence locale SQLite/exports seulement ; un commit/push GitHub réussi doit être vérifié séparément.",
              "assets": {}, "current_issues": issues,
              "limitations": ["Les interruptions déjà enregistrées ne sont pas effacées.",
                              "La variation du prix de marché n'est pas le rendement du portefeuille.",
                              "L'absence de croisement dans le dernier relevé ne prouve pas l'absence d'opportunités pendant les interruptions."]}
    for symbol in SYMBOLS:
        if symbol not in state["assets"]:
            continue
        asset = state["assets"][symbol]
        symbol_events = [event for event in events if event.get("symbol") == symbol]
        ledger = _ledger(asset, symbol_events, initial)
        if not ledger["consistent"]:
            issues.append(symbol + ":comptabilite_incoherente")
        qty = _decimal(asset["position"]["quantity"]) if asset["position"] else ZERO
        cash, price = _decimal(asset["cash"]), _decimal(asset["last_price"])
        value = cash + qty * price
        rows = [row for row in observations if row["symbol"] == symbol]
        valid = [row for row in rows if row["error"] is None and row["raw_json"] is not None]
        success_at, quote_at = _dt(asset["last_success_at"]), _dt(asset["last_quote_at"])
        success_age, quote_age = (now - success_at).total_seconds(), (now - quote_at).total_seconds()
        if not terminal and (success_age < -5 or success_age > stale_after_seconds):
            issues.append(symbol + ":collecte_perimee_ou_future")
        if not terminal and (success_at - quote_at).total_seconds() > config["quote_max_age_seconds"]:
            issues.append(symbol + ":prix_perime_lors_collecte")
        if not terminal and quote_at > success_at + timedelta(seconds=5):
            issues.append(symbol + ":prix_futur_lors_collecte")
        signal = variation = None
        last_observed_at = None
        if valid:
            try:
                first, last = _decode(valid[0], symbol), _decode(valid[-1], symbol)
                last_observed_at = last["observed_at"]
                signal = _signal(last, config)
                variation = {"first_price_eur": str(first["price"]), "first_quote_at": first["quote_at"].isoformat(),
                             "last_price_eur": str(last["price"]), "last_quote_at": last["quote_at"].isoformat(),
                             "price_change_percent": str((last["price"] / first["price"] - 1) * 100),
                             "notice": "Variation de deux prix observés, sans frais ni portefeuille de référence simulé."}
            except (ValueError, KeyError, TypeError, ArithmeticError) as exc:
                issues.append(symbol + ":observation_non_exploitable:" + str(exc))
        else:
            issues.append(symbol + ":aucune_observation_validee")
        expected_asset = {"initial_cash_eur": "100.00", "cash_eur": asset["cash"],
                          "last_observed_equity_eur": str(value), "last_quote_at": asset["last_quote_at"],
                          "net_pnl_marked_eur": str(value - initial), "position_quantity": str(qty),
                          "unresolved_position": bool(qty), "total_fees_eur": asset["fees"],
                          "closed_trades": asset["closed_trades"], "buys": asset["buys"],
                          "max_drawdown_daily_fraction": asset["max_dd"], "halted": asset["halted"]}
        actual_export = status_export.get("assets", {}).get(symbol) if isinstance(status_export, dict) else None
        persistence["status_export_matches"] &= actual_export == expected_asset
        result["assets"][symbol] = {
            "name": NAMES[symbol], "initial_cash_eur": str(initial), "cash_eur": str(cash),
            "equity_eur": str(value), "net_pnl_eur": str(value - initial),
            "net_pnl_percent": str((value / initial - 1) * 100), "total_fees_eur": asset["fees"],
            "position_quantity": str(qty), "last_price_eur": str(price),
            "last_quote_at": quote_at.isoformat(), "quote_age_seconds": quote_age,
            "last_success_at": success_at.isoformat(), "last_success_age_seconds": success_age,
            "observation_count": len(rows), "validated_observation_count": len(valid),
            "failed_observation_count": sum(row["error"] is not None for row in rows),
            "last_observation_error": rows[-1]["error"] if rows else None,
            "accounting": ledger, "last_daily_signal": signal, "observed_market_variation": variation,
            "decision_context": _reason(asset, signal, symbol_events, state, latest_tick, last_observed_at)}
    if not all(persistence.values()):
        issues.append("persistance_locale_incoherente")
    result["current_health"] = "degraded" if issues else "terminal" if terminal else "ok"
    return result


def markdown(report):
    lines = ["# " + NOTICE, "", "Contrôle du suivi : **" + report["current_health"] + "**.",
             "Inspection UTC : " + report["inspected_at"] + ". Dernier passage : " + report["last_tick_at"] + ".",
             "", "Historique incomplet : **" + str(report["quality_incomplete"]) + "**. Interruptions globales enregistrées : " + str(report["scheduler_gap_count"]) + ".", "",
             "| Actif | Portefeuille | Gain/perte net | Frais | Achats | Ventes | Variation du prix observé |",
             "| --- | ---: | ---: | ---: | ---: | ---: | ---: |"]
    for asset in report["assets"].values():
        variation = asset["observed_market_variation"]
        market = f"{D(variation['price_change_percent']):+.2f} %" if variation else "indisponible"
        lines.append(f"| {asset['name']} | {D(asset['equity_eur']):.2f} € | {D(asset['net_pnl_eur']):+.2f} € ({D(asset['net_pnl_percent']):+.2f} %) | {D(asset['total_fees_eur']):.2f} € | {asset['accounting']['buys']} | {asset['accounting']['sales']} | {market} |")
    lines += ["", "Les frais sont déjà inclus dans le résultat net. La variation du prix est distincte du portefeuille.",
              "Les ventes comptées sont les allers-retours clôturés ; opérations = achats + ventes.", ""]
    for symbol, asset in report["assets"].items():
        lines.append(f"- **{asset['name']}** : dernier prix {asset['last_price_eur']} EUR au {asset['last_quote_at']}, dernière collecte réussie {asset['last_success_at']}. " + asset["decision_context"]["text"])
        signal = asset["last_daily_signal"]
        if signal:
            lines.append(f"  Clôture examinée : {signal['close_at']} ; SMA{signal['fast_period']} = {signal['sma_fast']} ; SMA{signal['slow_period']} = {signal['sma_slow']} ; croisement : {signal['cross']}.")
    lines += ["", "Cohérence de la comptabilité et des exports : " + ("vérifiée" if all(report["persistence"].values()) and all(a["accounting"]["consistent"] for a in report["assets"].values()) else "anomalie détectée") + ".",
              report["persistence_scope"], "", "Anomalies actuelles : " + (", ".join(report["current_issues"]) or "aucune"), ""]
    lines.extend(report["limitations"])
    return "\n".join(lines) + "\n"


def write_monitoring(directory, report):
    directory = Path(directory)
    (directory / "monitoring.json").write_text(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    (directory / "monitoring.md").write_text(markdown(report), encoding="utf-8")


def main(argv=None):
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=NOTICE + " — contrôle indépendant en lecture seule")
    parser.add_argument("--directory", type=Path, default=Path("remote_state"))
    parser.add_argument("--now", help="Horodatage UTC d'inspection, pour vérification reproductible")
    parser.add_argument("--stale-after-seconds", type=int, default=1200)
    parser.add_argument("--write-monitoring", action="store_true")
    parser.add_argument("--fail-on-unhealthy", action="store_true")
    args = parser.parse_args(argv)
    try:
        report = inspect_week(args.directory, now=args.now, stale_after_seconds=args.stale_after_seconds)
        if args.write_monitoring:
            write_monitoring(args.directory, report)
        print(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False))
        return 3 if args.fail_on_unhealthy and report["current_health"] == "degraded" else 0
    except (ValueError, KeyError, TypeError, OSError, ArithmeticError, sqlite3.Error) as exc:
        print("INSPECTION IMPOSSIBLE : " + str(exc), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())

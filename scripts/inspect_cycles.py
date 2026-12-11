"""Contrôle indépendant des cycles fictifs, SQLite en lecture seule.

Seuls monitoring.json et monitoring.md sont écrits avec --write-monitoring.
Le diagnostic ne déclenche aucun achat et ne répare aucun état.
"""
from __future__ import annotations

import argparse
from contextlib import closing
from datetime import datetime, timedelta, timezone
from decimal import Decimal, ROUND_CEILING, ROUND_FLOOR
import hashlib
import json
from pathlib import Path
import sqlite3
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from simlab.week import SYMBOLS, TERMINAL, decode_snapshot

UTC = timezone.utc
D = Decimal
ZERO = D("0")
NOTICE = "SIMULATION — AUCUN ARGENT RÉEL"
NAMES = {"BTCEUR": "Bitcoin", "ETHEUR": "Ethereum", "SOLEUR": "Solana"}


def _dt(value):
    value = datetime.fromisoformat(value.replace("Z", "+00:00")) if isinstance(value, str) else value
    if value.tzinfo is None or value.utcoffset() != timedelta(0):
        raise ValueError("Horodatage UTC explicite requis")
    return value


def _decimal(value):
    value = D(str(value))
    if not value.is_finite():
        raise ValueError("Montant non fini")
    return value


def _read_json(path):
    try:
        return json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return None


def _round_step(value, step, mode):
    return (value / step).to_integral_value(rounding=mode) * step


def _ledger(asset, events, initial, config):
    """Rejoue uniquement les événements comptables, sans appeler le moteur."""
    cash, quantity, fees, slippage, realized = initial, ZERO, ZERO, ZERO, ZERO
    position = None
    buys = sales = 0
    valid = costs_valid = fills_valid = pnl_valid = positions_valid = risk_valid = True
    bought_slots = set()
    last_buy = last_sale = None
    for event in events:
        kind = event.get("kind")
        if kind not in ("achat_simule", "vente_simulee"):
            continue
        qty, price, cost, reference, slip = (_decimal(event[key]) for key in
            ("quantity", "price", "fee", "reference_price", "slippage_eur"))
        if qty <= 0 or price <= 0 or reference <= 0 or cost < 0 or slip < 0:
            valid = False
        expected_fee = _round_step(qty * price * _decimal(config["fee_rate"]) +
            _decimal(config["fixed_fee"]), D("0.01"), ROUND_CEILING)
        expected_fill = _round_step(reference * (1 + _decimal(config["slippage_fraction"]) if
            kind == "achat_simule" else 1 - _decimal(config["slippage_fraction"])),
            _decimal(config["price_tick"]), ROUND_CEILING if kind == "achat_simule" else ROUND_FLOOR)
        costs_valid &= cost == expected_fee and slip == qty * abs(price - reference)
        fills_valid &= price == expected_fill
        fees += cost
        slippage += slip
        if kind == "achat_simule":
            positions_valid &= position is None
            stop = _decimal(event["stop"])
            expected_stop = _round_step(price * (1 - _decimal(config["stop_fraction"])),
                _decimal(config["price_tick"]), ROUND_FLOOR)
            stop_fill = _round_step(stop * (1 - _decimal(config["slippage_fraction"])),
                _decimal(config["price_tick"]), ROUND_FLOOR)
            stop_fee = _round_step(qty * stop_fill * _decimal(config["fee_rate"]) +
                _decimal(config["fixed_fee"]), D("0.01"), ROUND_CEILING)
            estimated_loss = qty * (price - stop_fill) + cost + stop_fee
            quantum = _decimal(config["quantity_step"])
            risk_valid &= (stop == expected_stop and 0 < stop < price and
                qty >= _decimal(config["min_quantity"]) and
                qty / quantum == (qty / quantum).to_integral_value() and
                qty * price >= _decimal(config["min_notional"]) and
                qty * price <= cash * _decimal(config["max_position_equity_fraction"]) and
                qty * price + cost <= cash and
                _decimal(event["equity_before"]) == cash and
                _decimal(event["estimated_loss_eur"]) == estimated_loss and
                estimated_loss <= cash * _decimal(config["max_estimated_loss_at_stop_equity_fraction"]))
            positions_valid &= event["slot_index"] not in bought_slots
            bought_slots.add(event["slot_index"])
            cash -= qty * price + cost
            quantity += qty
            position = event
            buys += 1
            last_buy = event
        else:
            positions_valid &= position is not None
            if position is None:
                pnl_valid = False
            else:
                positions_valid &= qty == _decimal(position["quantity"])
                positions_valid &= event["entry_at"] == position["observed_at"] and event["slot_index"] == position["slot_index"]
                expected_pnl = qty * (price - _decimal(position["price"])) - cost - _decimal(position["fee"])
                pnl_valid &= _decimal(event["pnl_eur"]) == expected_pnl
                realized += expected_pnl
            cash += qty * price - cost
            quantity -= qty
            position = None
            sales += 1
            last_sale = event
        if cash < 0 or quantity < 0:
            valid = False
    state_position = asset.get("position")
    state_qty = _decimal(state_position["quantity"]) if state_position else ZERO
    if state_position and position:
        positions_valid &= all(str(state_position[key]) == str(position[source]) for key, source in
            (("entry_price", "price"), ("entry_fee", "fee"), ("entry_at", "observed_at"),
             ("entry_reference_price", "reference_price"), ("slot_index", "slot_index"), ("stop", "stop")))
    else:
        positions_valid &= (state_position is None) == (position is None)
    checks = {
        "event_amounts_valid": valid,
        "fees_and_slippage_calculated": costs_valid,
        "fills_match_assumptions": fills_valid,
        "single_position_and_entry_match": positions_valid,
        "entry_stop_and_risk_limits_valid": risk_valid,
        "sale_pnl_matches_events": pnl_valid,
        "cash_matches_events": cash == _decimal(asset["cash"]),
        "quantity_matches_events": quantity == state_qty,
        "fees_match_events": fees == _decimal(asset["fees"]),
        "slippage_matches_events": slippage == _decimal(asset["slippage"]),
        "realized_pnl_matches_events": realized == _decimal(asset["realized_pnl"]),
        "buys_match_events": buys == asset["buys"],
        "sales_match_closed_trades": sales == asset["closed_trades"],
    }
    return {"checks": checks, "consistent": all(checks.values()), "buys": buys, "sales": sales,
            "operations": buys + sales, "closed_round_trips": sales,
            "realized_pnl_eur": str(realized), "last_buy": last_buy, "last_sale": last_sale}


def _frozen_copies(directory, freeze):
    root = (directory / "frozen_source").resolve()
    if not freeze.get("source_hashes"):
        return False
    for name, expected in freeze["source_hashes"].items():
        path = (root / name).resolve()
        if not path.is_relative_to(root) or not path.is_file():
            return False
        if hashlib.sha256(path.read_bytes()).hexdigest() != expected:
            return False
    return True


def _reason(asset, events, state, latest_tick, next_slot):
    recent = [event for event in events if _dt(event["observed_at"]) >= latest_tick]
    for event in reversed(recent):
        if event.get("kind") in ("decision_bloquee", "entree_expiree", "entree_refusee"):
            return {"code": event["kind"], "text": "Le journal du dernier passage indique : " + event["kind"], "event": event}
    if state["status"] in TERMINAL:
        return {"code": "terminee", "text": "Expérience terminée ; aucun nouvel achat attendu."}
    if asset["halted"]:
        return {"code": "arret_risque", "text": "Nouveaux achats arrêtés par la limite de risque."}
    for event in reversed(recent):
        if event.get("kind") in ("achat_simule", "vente_simulee"):
            return {"code": event["kind"], "text": "Une opération fictive est enregistrée au dernier passage.", "event": event}
    if asset.get("position"):
        return {"code": "position_existante", "text": "Position détenue : contrôle du stop et de la durée à chaque passage."}
    return {"code": "attente_creneau", "text": "Portefeuille à plat ; prochain créneau indiqué : " + str(next_slot) + "."}


def inspect_cycles(directory, *, now=None, stale_after_seconds=1200):
    directory = Path(directory)
    now = _dt(now or datetime.now(UTC))
    if stale_after_seconds <= 0:
        raise ValueError("Seuil de fraîcheur positif requis")
    database = directory / "week.sqlite"
    if not database.is_file():
        raise ValueError("Base de cycles absente ; aucune initialisation effectuée")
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
    tick_age = (now - latest_tick).total_seconds()
    issues = []
    if initial != D("100.00"):
        issues.append("capital_initial_incorrect")
    if set(state["assets"]) != set(SYMBOLS) or set(freeze["symbols"]) != set(SYMBOLS):
        issues.append("ensemble_actifs_incorrect")
    if not terminal and (tick_age < -5 or tick_age > stale_after_seconds):
        issues.append("dernier_passage_perime_ou_futur")
    if state.get("last_tick_errors", 0):
        issues.append("erreurs_au_dernier_passage")
    status_export = _read_json(directory / "status.json")
    expected_status = {"experiment_id": freeze["experiment_id"], "status": state["status"],
        "started_at": freeze["started_at"], "ends_at": freeze["ends_at"],
        "last_tick_at": state["last_tick_at"], "quality_incomplete": state["quality_incomplete"],
        "gaps": state["gaps"], "last_tick_errors": state.get("last_tick_errors", 0)}
    persistence = {"sqlite_integrity_ok": integrity == ["ok"],
        "freeze_export_matches": _read_json(directory / "freeze.json") == freeze,
        "frozen_source_hashes_match": _frozen_copies(directory, freeze),
        "state_export_matches": _read_json(directory / "state.json") == state,
        "status_export_matches": isinstance(status_export, dict) and all(status_export.get(key) == value
            for key, value in expected_status.items()) and set(status_export.get("assets", {})) == set(SYMBOLS)}
    try:
        exported_events = [json.loads(line) for line in (directory / "events.jsonl").read_text(encoding="utf-8").splitlines() if line.strip()]
        persistence["events_export_matches"] = exported_events == events
    except (OSError, ValueError):
        persistence["events_export_matches"] = False
    result = {"notice": NOTICE, "inspected_at": now.isoformat(), **expected_status,
        "last_tick_age_seconds": tick_age, "stale_after_seconds": stale_after_seconds,
        "scheduler_gap_count": sum(gap.get("reason") == "interruption_ordonnanceur" for gap in state["gaps"]),
        "persistence": persistence,
        "persistence_scope": "Cohérence locale SQLite/exports seulement ; un commit/push GitHub réussi doit être vérifié séparément.",
        "assets": {}, "current_issues": issues,
        "limitations": ["Les frais et le slippage sont déjà inclus dans le résultat net ; ne pas les déduire une seconde fois.",
            "Le résultat latent valorise la position au dernier prix public, sans frais hypothétiques de vente future.",
            "Les interruptions restent visibles ; ce contrôle local ne prouve pas une cadence future.",
            "Les stops sont observés aux passages, sans garantie du prix ni de la perte maximale."]}
    for symbol in SYMBOLS:
        if symbol not in state["assets"]:
            continue
        asset = state["assets"][symbol]
        symbol_events = [event for event in events if event.get("symbol") == symbol]
        ledger = _ledger(asset, symbol_events, initial, config)
        if not ledger["consistent"]:
            issues.append(symbol + ":comptabilite_incoherente")
        position = asset.get("position")
        qty = _decimal(position["quantity"]) if position else ZERO
        cash, price = _decimal(asset["cash"]), _decimal(asset["last_price"])
        equity = cash + qty * price
        realized = _decimal(ledger["realized_pnl_eur"])
        unrealized = qty * (price - _decimal(position["entry_price"])) - _decimal(position["entry_fee"]) if position else ZERO
        if equity - initial != realized + unrealized:
            issues.append(symbol + ":decomposition_pnl_incoherente")
        rows = [row for row in observations if row["symbol"] == symbol]
        valid = [row for row in rows if row["error"] is None and row["raw_json"] is not None]
        success_at, quote_at = _dt(asset["last_success_at"]), _dt(asset["last_quote_at"])
        success_age, quote_age = (now - success_at).total_seconds(), (now - quote_at).total_seconds()
        if not terminal and (success_age < -5 or success_age > stale_after_seconds):
            issues.append(symbol + ":collecte_perimee_ou_future")
        if not terminal and not -5 <= (success_at - quote_at).total_seconds() <= config["quote_max_age_seconds"]:
            issues.append(symbol + ":prix_perime_ou_futur_lors_collecte")
        if valid:
            try:
                row = valid[-1]
                latest = decode_snapshot(json.loads(row["raw_json"]), symbol, _dt(row["received_at"]))
                if latest["observed_at"] == success_at and (latest["price"] != price or latest["quote_at"] != quote_at):
                    issues.append(symbol + ":prix_et_observation_incoherents")
            except (ValueError, KeyError, TypeError, ArithmeticError) as exc:
                issues.append(symbol + ":observation_non_exploitable:" + str(exc))
        else:
            issues.append(symbol + ":aucune_observation_validee")
        actual_export = status_export.get("assets", {}).get(symbol) if isinstance(status_export, dict) else None
        expected_asset = {"initial_cash_eur": "100.00", "cash_eur": asset["cash"],
            "last_observed_equity_eur": str(equity), "net_pnl_marked_eur": str(equity - initial),
            "realized_pnl_eur": str(realized), "unrealized_pnl_eur": str(unrealized),
            "total_fees_eur": asset["fees"], "total_slippage_eur": asset["slippage"],
            "position_quantity": str(qty), "buys": asset["buys"], "sales": asset["closed_trades"],
            "closed_trades": asset["closed_trades"], "operations": asset["buys"] + asset["closed_trades"],
            "max_drawdown_observed_fraction": asset["max_dd"]}
        persistence["status_export_matches"] &= isinstance(actual_export, dict) and all(
            actual_export.get(key) == value for key, value in expected_asset.items())
        next_slot = actual_export.get("next_slot_at") if isinstance(actual_export, dict) else None
        result["assets"][symbol] = {"name": NAMES[symbol], "initial_cash_eur": str(initial),
            "cash_eur": str(cash), "equity_eur": str(equity), "net_pnl_eur": str(equity - initial),
            "net_pnl_percent": str((equity / initial - 1) * 100),
            "realized_pnl_eur": str(realized), "unrealized_pnl_eur": str(unrealized),
            "total_fees_eur": asset["fees"], "total_slippage_eur": asset["slippage"],
            "position_quantity": str(qty), "last_price_eur": str(price),
            "last_quote_at": quote_at.isoformat(), "quote_age_seconds": quote_age,
            "last_success_at": success_at.isoformat(), "last_success_age_seconds": success_age,
            "observation_count": len(rows), "validated_observation_count": len(valid),
            "failed_observation_count": sum(row["error"] is not None for row in rows),
            "last_observation_error": rows[-1]["error"] if rows else None,
            "accounting": ledger, "next_slot_at": next_slot,
            "position": position,
            "decision_context": _reason(asset, symbol_events, state, latest_tick, next_slot)}
    if not all(persistence.values()):
        issues.append("persistance_locale_incoherente")
    result["current_health"] = "degraded" if issues else "terminal" if terminal else "ok"
    return result


def markdown(report):
    lines = ["# " + NOTICE, "", "Contrôle des cycles : **" + report["current_health"] + "**.",
        "Inspection UTC : " + report["inspected_at"] + ". Dernier passage : " + report["last_tick_at"] + ".",
        "Fin : " + report["ends_at"] + ". Historique incomplet : **" + str(report["quality_incomplete"]) + "**.", "",
        "| Actif | Portefeuille | Gain/perte net | Réalisé | Latent | Frais | Slippage et arrondis | Achats | Ventes | Cycles clôturés |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |"]
    for asset in report["assets"].values():
        lines.append(f"| {asset['name']} | {D(asset['equity_eur']):.2f} € | {D(asset['net_pnl_eur']):+.4f} € | {D(asset['realized_pnl_eur']):+.4f} € | {D(asset['unrealized_pnl_eur']):+.4f} € | {D(asset['total_fees_eur']):.2f} € | {D(asset['total_slippage_eur']):.4f} € | {asset['accounting']['buys']} | {asset['accounting']['sales']} | {asset['accounting']['closed_round_trips']} |")
    lines += ["", "Les coûts sont déjà inclus dans le gain/perte net. Opérations = achats + ventes.", ""]
    for asset in report["assets"].values():
        lines += [f"- **{asset['name']}** : {asset['cash_eur']} EUR en liquidités ; quantité détenue {asset['position_quantity']}. Dernier prix {asset['last_price_eur']} EUR au {asset['last_quote_at']}.",
                  "  " + asset["decision_context"]["text"] + " Prochain créneau : " + str(asset["next_slot_at"]) + "."]
        for label, key in (("Dernier achat", "last_buy"), ("Dernière vente", "last_sale")):
            event = asset["accounting"][key]
            if event:
                lines.append(f"  {label} : {event['observed_at']}, quantité {event['quantity']}, prix simulé {event['price']} EUR, frais {event['fee']} EUR.")
    lines += ["", "Cohérence de la comptabilité et des exports : " +
        ("vérifiée" if all(report["persistence"].values()) and all(a["accounting"]["consistent"] for a in report["assets"].values()) else "anomalie détectée") + ".",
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
    parser = argparse.ArgumentParser(description=NOTICE + " — contrôle indépendant des cycles")
    parser.add_argument("--directory", type=Path, default=Path("remote_cycles"))
    parser.add_argument("--now", help="Horodatage UTC d'inspection reproductible")
    parser.add_argument("--stale-after-seconds", type=int, default=1200)
    parser.add_argument("--write-monitoring", action="store_true")
    parser.add_argument("--fail-on-unhealthy", action="store_true")
    args = parser.parse_args(argv)
    try:
        report = inspect_cycles(args.directory, now=args.now, stale_after_seconds=args.stale_after_seconds)
        if args.write_monitoring:
            write_monitoring(args.directory, report)
        print(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False))
        return 3 if args.fail_on_unhealthy and report["current_health"] == "degraded" else 0
    except (ValueError, KeyError, TypeError, OSError, ArithmeticError, sqlite3.Error) as exc:
        print("INSPECTION IMPOSSIBLE : " + str(exc), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())

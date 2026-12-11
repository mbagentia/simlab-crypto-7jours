"""SIMULATION — AUCUN ARGENT RÉEL. Cycles distincts, sans ordre ni compte."""
from __future__ import annotations

import argparse
from contextlib import closing
from datetime import datetime, timedelta
import hashlib
import json
from pathlib import Path
import sqlite3
import sys

from .domain import D, ZERO, NOTICE, floor_step
from .engine import fee, fill_price, size_position
from .week import (UTC, SYMBOLS, PublicClient, _connect, _dt, _event, _fetch,
                   _json, _restore_freeze, _save)

ROOT = Path(__file__).resolve().parents[1]
CONFIG_PATH = ROOT / "configs" / "cycles_v1.json"
PROTOCOL_PATH = ROOT / "docs" / "CYCLES_PROTOCOLE_v1.md"
END_AT = datetime(2026, 12, 16, 20, 27, 48, 892379, tzinfo=UTC)
VERSION = "cycles_6h_hold4h_stop5_prospectif_v1"
TERMINAL = ("completed", "completed_incomplete")


def _fingerprint():
    paths = [Path(__file__), Path(__file__).with_name("week.py"),
             Path(__file__).with_name("engine.py"), Path(__file__).with_name("domain.py"),
             Path(__file__).with_name("__init__.py"), CONFIG_PATH, PROTOCOL_PATH]
    return {str(p.relative_to(ROOT)).replace("\\", "/"): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in paths}


def _config():
    config = json.loads(CONFIG_PATH.read_text(encoding="utf-8-sig"))
    expected = {
        "simulation_only": True, "strategy_version": VERSION, "mode": "paper_observed_cycles",
        "symbols": list(SYMBOLS), "initial_cash": "100.00", "base_currency": "EUR",
        "additional_deposits": False, "long_only": True, "leverage": False,
        "derivatives": False, "paid_services_allowed": False, "max_open_positions": 1,
        "cycle_seconds": 21600, "holding_seconds": 14400, "entry_window_seconds": 1800,
        "final_window_seconds": 1800, "max_operational_gap_seconds": 3600,
        "quote_max_age_seconds": 120, "stop_fraction": "0.05",
        "max_position_equity_fraction": "0.25", "max_estimated_loss_at_stop_equity_fraction": "0.01",
        "halt_drawdown_fraction": "0.10", "fee_rate": "0.001", "fixed_fee": "0.00",
        "slippage_fraction": "0.0005", "quantity_step": "0.00000001", "price_tick": "0.01",
        "min_quantity": "0.00000001", "min_notional": "5.00", "constraints_verified": False,
        "source": "https://data-api.binance.vision",
    }
    for key, value in expected.items():
        if config.get(key) != value or type(config.get(key)) is not type(value):
            raise ValueError(f"Configuration cycles interdite : {key}")
    if _dt(config["ends_at"]) != END_AT:
        raise ValueError("Échéance absolue des cycles modifiée")
    return config


def _record(connection):
    row = connection.execute("SELECT freeze,state FROM experiment WHERE id=1").fetchone()
    if not row:
        return None
    freeze, state = map(json.loads, row)
    if not freeze["experiment_id"].startswith("cycles_") or freeze["config"]["strategy_version"] != VERSION:
        raise ValueError("Ce répertoire appartient à une autre expérience ; aucun changement")
    return freeze, state


def _equity(asset, price):
    return D(asset["cash"]) + (D(asset["position"]["quantity"]) * price if asset["position"] else ZERO)


def _mark(asset, price, config):
    value = _equity(asset, price)
    peak = max(D(asset["peak"]), value)
    drawdown = (peak - value) / peak
    asset["peak"] = str(peak)
    asset["max_dd"] = str(max(D(asset["max_dd"]), drawdown))
    if drawdown >= D(config["halt_drawdown_fraction"]):
        asset["halted"] = True
    return value


def _write(directory, name, content):
    path = Path(directory) / name
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(content, encoding="utf-8")
    temporary.replace(path)


def _export(directory, connection, freeze, state):
    summary = {"notice": NOTICE, "experiment_id": freeze["experiment_id"],
               "strategy_version": VERSION, "status": state["status"],
               "started_at": freeze["started_at"], "ends_at": freeze["ends_at"],
               "last_tick_at": state.get("last_tick_at"), "last_tick_errors": state.get("last_tick_errors", 0),
               "quality_incomplete": state["quality_incomplete"], "gaps": state["gaps"], "assets": {}}
    start, end = _dt(freeze["started_at"]), _dt(freeze["ends_at"])
    config = freeze["config"]
    for symbol, asset in state["assets"].items():
        p = asset["position"]
        qty = D(p["quantity"]) if p else ZERO
        price = D(asset["last_price"])
        value = _equity(asset, price)
        latent = qty * (price - D(p["entry_price"])) - D(p["entry_fee"]) if p else ZERO
        last_tick = _dt(state["last_tick_at"])
        current_slot = max(0, int((last_tick - start).total_seconds()) // config["cycle_seconds"])
        current_start = start + timedelta(seconds=current_slot * config["cycle_seconds"])
        current_available = (not p and asset["last_entry_slot"] < current_slot
                             and last_tick <= current_start + timedelta(seconds=config["entry_window_seconds"])
                             and last_tick + timedelta(seconds=config["holding_seconds"]) <= end)
        next_index = current_slot if current_available else max(current_slot + 1, asset["last_entry_slot"] + 1)
        next_slot = start + timedelta(seconds=next_index * config["cycle_seconds"])
        if next_slot + timedelta(seconds=config["holding_seconds"]) > end or state["status"] in TERMINAL:
            next_slot = None
        summary["assets"][symbol] = {
            "initial_cash_eur": "100.00", "cash_eur": asset["cash"],
            "last_observed_equity_eur": str(value), "last_price_eur": asset["last_price"],
            "last_quote_at": asset["last_quote_at"], "last_success_at": asset["last_success_at"],
            "net_pnl_marked_eur": str(value - D("100.00")),
            "realized_pnl_eur": asset["realized_pnl"], "unrealized_pnl_eur": str(latent),
            "total_fees_eur": asset["fees"], "total_slippage_eur": asset["slippage"],
            "position_quantity": str(qty), "unresolved_position": bool(p),
            "position": p, "buys": asset["buys"], "sales": asset["closed_trades"],
            "closed_trades": asset["closed_trades"], "operations": asset["buys"] + asset["closed_trades"],
            "max_drawdown_observed_fraction": asset["max_dd"], "halted": asset["halted"],
            "exposure_fraction": str(qty * price / value) if value > 0 else "0",
            "next_slot_at": next_slot.isoformat() if next_slot and not asset["halted"] else None,
        }
    for name, value in (("status.json", summary), ("state.json", state)):
        _write(directory, name, _json(value) + "\n")
    events = [json.loads(row[0]) for row in connection.execute("SELECT event_json FROM events ORDER BY id")]
    _write(directory, "events.jsonl", "".join(json.dumps(e, ensure_ascii=False, sort_keys=True) + "\n" for e in events))
    transactions = [e for e in events if e["kind"] in ("achat_simule", "vente_simulee")]
    _write(directory, "transactions.json", _json({"notice": NOTICE, "experiment_id": freeze["experiment_id"],
                                                "transactions": transactions}) + "\n")
    lines = ["# " + NOTICE, "", "Expérience séparée : achats toutes les six heures, détention quatre heures au plus hors retard d'observation.", "",
             f"Statut : **{state['status']}** ; début : {freeze['started_at']} ; fin : {freeze['ends_at']}.",
             f"Dernier passage : {state.get('last_tick_at')} ; erreurs courantes : {state.get('last_tick_errors', 0)}.", "",
             "| Actif | Valeur | Gain/perte net marqué | Réalisé | Latent | Frais | Slippage et arrondi | Achats | Ventes | Opérations |",
             "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |"]
    for symbol, a in summary["assets"].items():
        numbers = [a[k] for k in ("last_observed_equity_eur", "net_pnl_marked_eur", "realized_pnl_eur",
                                  "unrealized_pnl_eur", "total_fees_eur", "total_slippage_eur")]
        lines.append("| " + symbol + " | " + " | ".join(f"{D(v):.4f} EUR" for v in numbers)
                     + f" | {a['buys']} | {a['sales']} | {a['operations']} |")
    lines += ["", "Les frais et le slippage sont déjà déduits du résultat net. Le latent inclut les frais d'entrée, sans frais de vente futurs inventés.",
              "Le slippage indiqué inclut l'arrondi au tick. La valeur d'une position ouverte est marquée au dernier prix observé, pas encaissée.",
              "Les prix de marché, les reçus de collecte et chaque achat/vente sont conservés dans transactions.json et SQLite.",
              "Les stops sont observés uniquement aux passages ; les coûts et lots sont hypothétiques. La référence cash est 100 EUR par actif.",
              f"Qualité incomplète : {state['quality_incomplete']} ; anomalies/périodes manquées : {len(state['gaps'])}."]
    _write(directory, "report.md", "\n".join(lines) + "\n")
    return summary


def initialize(directory, *, now=None, client=None):
    now = _dt(now or datetime.now(UTC))
    client = client or PublicClient()
    with closing(_connect(directory)) as connection:
        connection.execute("BEGIN IMMEDIATE")
        record = _record(connection)
        if record:
            freeze, state = record
            if freeze["source_hashes"] != _fingerprint():
                raise ValueError("Sources modifiées depuis le gel cycles ; aucun reset")
            connection.commit()
            _restore_freeze(directory, freeze)
            return _export(directory, connection, freeze, state)
        config = _config()
        if now >= END_AT:
            raise ValueError("Initialisation après l'échéance refusée")
        fingerprints = _fingerprint()
        snapshots = {}
        try:
            for symbol in SYMBOLS:
                snapshots[symbol] = _fetch(connection, client, symbol, now)
            started = max(o["observed_at"] for o in snapshots.values())
            if started >= END_AT:
                raise ValueError("Préparation terminée après l'échéance")
            if fingerprints != _fingerprint():
                raise ValueError("Sources modifiées pendant la préparation")
        except Exception:
            connection.commit()  # Constats seulement, aucun portefeuille partiel.
            raise
        state = {"status": "running", "last_tick_at": started.isoformat(), "last_tick_errors": 0,
                 "quality_incomplete": False, "gaps": [], "assets": {}}
        for symbol, o in snapshots.items():
            state["assets"][symbol] = {
                "cash": "100.00", "position": None, "fees": "0", "slippage": "0", "realized_pnl": "0",
                "buys": 0, "closed_trades": 0, "peak": "100.00", "max_dd": "0", "halted": False,
                "last_price": str(o["price"]), "last_quote_at": o["quote_at"].isoformat(),
                "last_success_at": o["observed_at"].isoformat(), "last_entry_slot": -1, "last_seen_slot": -1,
            }
            _event(connection, started, symbol, "initialisation_cycles_sans_achat", initial_cash_eur="100.00")
        freeze = {"notice": NOTICE, "started_at": started.isoformat(), "ends_at": END_AT.isoformat(),
                  "symbols": list(SYMBOLS), "config": config, "source_hashes": fingerprints}
        freeze["experiment_id"] = "cycles_" + hashlib.sha256(_json(freeze).encode()).hexdigest()
        connection.execute("INSERT INTO experiment(id,freeze,state) VALUES(1,?,?)", (_json(freeze), _json(state)))
        connection.commit()
        _restore_freeze(directory, freeze)
        return _export(directory, connection, freeze, state)


def _sell(connection, symbol, asset, observed, reason, config):
    position = asset["position"]
    quantity = D(position["quantity"])
    reference = observed["price"]
    price = fill_price(reference, "sell", config)
    costs = fee(quantity * price, config)
    slippage = quantity * (reference - price)
    pnl = quantity * (price - D(position["entry_price"])) - costs - D(position["entry_fee"])
    asset["cash"] = str(D(asset["cash"]) + quantity * price - costs)
    asset["fees"] = str(D(asset["fees"]) + costs)
    asset["slippage"] = str(D(asset["slippage"]) + slippage)
    asset["realized_pnl"] = str(D(asset["realized_pnl"]) + pnl)
    asset["closed_trades"] += 1
    asset["position"] = None
    _event(connection, observed["observed_at"], symbol, "vente_simulee", reason=reason,
           quantity=quantity, price=price, reference_price=reference, fee=costs,
           slippage_eur=slippage, quote_at=observed["quote_at"], slot_index=position["slot_index"],
           entry_at=position["entry_at"], pnl_eur=pnl)


def _process(connection, symbol, asset, observed, freeze):
    config, start, end = freeze["config"], _dt(freeze["started_at"]), _dt(freeze["ends_at"])
    observed_at, reference = observed["observed_at"], observed["price"]
    asset["last_price"], asset["last_quote_at"] = str(reference), observed["quote_at"].isoformat()
    equity = _mark(asset, reference, config)
    sold = False
    if asset["position"]:
        p = asset["position"]
        due = _dt(p["entry_at"]) + timedelta(seconds=config["holding_seconds"])
        reason = ("arret_drawdown" if asset["halted"] else
                  "stop_observe" if reference <= D(p["stop"]) else
                  "limite_exposition" if D(p["quantity"]) * reference > equity * D(config["max_position_equity_fraction"]) else
                  "duree_maximale" if observed_at >= due and observed["quote_at"] >= due else None)
        if reason:
            _sell(connection, symbol, asset, observed, reason, config)
            _mark(asset, reference, config)
            sold = True
    slot = int((observed_at - start).total_seconds()) // config["cycle_seconds"]
    if slot < 0:
        raise ValueError("Observation antérieure au départ commun")
    slot_start = start + timedelta(seconds=slot * config["cycle_seconds"])
    if slot > asset["last_seen_slot"]:
        skipped = slot - asset["last_seen_slot"] - 1
        if skipped:
            _event(connection, observed_at, symbol, "creneaux_manques", count=skipped,
                   first_slot=asset["last_seen_slot"] + 1, last_slot=slot - 1)
        asset["last_seen_slot"] = slot
    if sold or asset["position"] or asset["halted"] or asset["last_entry_slot"] == slot:
        return
    if observed_at - slot_start > timedelta(seconds=config["entry_window_seconds"]):
        if asset.get("last_expired_slot") != slot:
            _event(connection, observed_at, symbol, "entree_expiree", slot_index=slot, slot_start=slot_start)
            asset["last_expired_slot"] = slot
        return
    if observed_at + timedelta(seconds=config["holding_seconds"]) > end:
        if asset.get("last_end_blocked_slot") != slot:
            _event(connection, observed_at, symbol, "entree_refusee", reason="temps_restant_insuffisant", slot_index=slot)
            asset["last_end_blocked_slot"] = slot
        return
    entry = fill_price(reference, "buy", config)
    stop = floor_step(entry * (1 - D(config["stop_fraction"])), D(config["price_tick"]))
    if stop <= 0 or reference <= stop:
        raise ValueError("Stop non valide pour l'entrée")
    cash = D(asset["cash"])
    quantity, reason, estimated = size_position(cash, cash, entry, stop, config)
    if not quantity:
        _event(connection, observed_at, symbol, "entree_refusee", reason=reason, slot_index=slot)
        return
    costs = fee(quantity * entry, config)
    slippage = quantity * (entry - reference)
    asset["cash"] = str(cash - quantity * entry - costs)
    asset["fees"] = str(D(asset["fees"]) + costs)
    asset["slippage"] = str(D(asset["slippage"]) + slippage)
    asset["buys"] += 1
    asset["last_entry_slot"] = slot
    asset["position"] = {"quantity": str(quantity), "stop": str(stop), "entry_at": observed_at.isoformat(),
                         "entry_price": str(entry), "entry_fee": str(costs), "entry_reference_price": str(reference),
                         "estimated_loss": str(estimated), "slot_index": slot}
    _event(connection, observed_at, symbol, "achat_simule", reason="creneau_programme", slot_index=slot,
           slot_start=slot_start, quantity=quantity, price=entry, reference_price=reference, fee=costs,
           slippage_eur=slippage, quote_at=observed["quote_at"], equity_before=cash, estimated_loss_eur=estimated,
           stop=stop)
    _mark(asset, reference, config)
    if asset["halted"]:
        # Les frais de cette entrée peuvent eux-mêmes faire franchir le seuil.
        # Le prix frais est déjà disponible : ne pas reporter la liquidation.
        _sell(connection, symbol, asset, observed, "arret_drawdown_apres_frais", config)
        _mark(asset, reference, config)


def tick(directory, *, now=None, client=None):
    now = _dt(now or datetime.now(UTC))
    client = client or PublicClient()
    with closing(_connect(directory)) as connection:
        connection.execute("BEGIN IMMEDIATE")
        record = _record(connection)
        if not record:
            raise ValueError("Cycles non initialisés : exécuter init explicitement")
        freeze, state = record
        if state["status"] in TERMINAL:
            connection.commit()
            return _export(directory, connection, freeze, state)
        if freeze["source_hashes"] != _fingerprint():
            raise ValueError("Sources modifiées depuis le gel cycles ; aucun reset")
        _restore_freeze(directory, freeze)
        if now < _dt(state["last_tick_at"]):
            raise ValueError("Horloge revenue dans le passé")
        config, end = freeze["config"], _dt(freeze["ends_at"])
        state["last_tick_errors"] = 0
        gap = (now - _dt(state["last_tick_at"])).total_seconds()
        if gap > config["max_operational_gap_seconds"]:
            state["quality_incomplete"] = True
            state["gaps"].append({"at": now.isoformat(), "reason": "interruption_ordonnanceur", "seconds": gap})
        limit = end + timedelta(seconds=config["final_window_seconds"])
        if now > limit:
            if any(a["position"] for a in state["assets"].values()):
                state["quality_incomplete"] = True
                state["gaps"].append({"at": now.isoformat(), "reason": "fenetre_finale_manquee"})
            state["status"] = "completed_incomplete" if state["quality_incomplete"] else "completed"
        elif now >= end and all(a["position"] is None for a in state["assets"].values()):
            state["status"] = "completed_incomplete" if state["quality_incomplete"] else "completed"
        else:
            for symbol in SYMBOLS:
                asset = state["assets"][symbol]
                previous = json.loads(_json(asset))
                savepoint = False
                try:
                    observed = _fetch(connection, client, symbol, now)
                    if observed["observed_at"] < _dt(asset["last_success_at"]):
                        raise ValueError("Observation revenue dans le passé")
                    if asset["position"] and observed["quote_at"] < _dt(asset["position"]["entry_at"]):
                        raise ValueError("Prix de sortie potentiel antérieur à l'achat")
                    connection.execute("SAVEPOINT cycle_decisions")
                    savepoint = True
                    elapsed = (observed["observed_at"] - _dt(asset["last_success_at"])).total_seconds()
                    if elapsed > config["max_operational_gap_seconds"]:
                        state["quality_incomplete"] = True
                        state["gaps"].append({"at": now.isoformat(), "symbol": symbol,
                                              "reason": "absence_observations", "seconds": elapsed})
                    if observed["observed_at"] >= end:
                        if observed["observed_at"] > limit:
                            raise ValueError("Réception hors fenêtre de liquidation finale")
                        if asset["position"] and observed["quote_at"] < end:
                            raise ValueError("Prix de liquidation antérieur à l'échéance")
                        asset["last_price"], asset["last_quote_at"] = str(observed["price"]), observed["quote_at"].isoformat()
                        _mark(asset, observed["price"], config)
                        if asset["position"]:
                            _sell(connection, symbol, asset, observed, "fin_experience_prix_observe", config)
                            _mark(asset, observed["price"], config)
                    else:
                        _process(connection, symbol, asset, observed, freeze)
                    asset["last_success_at"] = observed["observed_at"].isoformat()
                    connection.execute("RELEASE cycle_decisions")
                    savepoint = False
                except Exception as exc:
                    if savepoint:
                        connection.execute("ROLLBACK TO cycle_decisions")
                        connection.execute("RELEASE cycle_decisions")
                    state["assets"][symbol] = previous
                    state["last_tick_errors"] += 1
                    state["quality_incomplete"] = True
                    state["gaps"].append({"at": now.isoformat(), "symbol": symbol, "reason": str(exc)})
                    _event(connection, now, symbol, "decision_bloquee", reason=str(exc))
            if now >= end:
                # Une cotation défaillante ne rend pas terminale une position encore liquidable.
                state["status"] = ("closing" if any(a["position"] for a in state["assets"].values()) else
                                   "completed_incomplete" if state["quality_incomplete"] else "completed")
        state["last_tick_at"] = now.isoformat()
        _save(connection, state)
        connection.commit()
        return _export(directory, connection, freeze, state)


def status(directory):
    with closing(_connect(directory)) as connection:
        record = _record(connection)
        if not record:
            return {"notice": NOTICE, "status": "not_initialized"}
        freeze, state = record
        return _export(directory, connection, freeze, state)


def main(argv=None):
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=NOTICE + " — cycles autonomes séparés")
    parser.add_argument("command", choices=("init", "tick", "status"))
    parser.add_argument("--directory", type=Path, default=ROOT / "artefacts" / "cycles")
    args = parser.parse_args(argv)
    try:
        result = {"init": initialize, "tick": tick, "status": status}[args.command](args.directory)
        print(_json(result))
        return 3 if args.command == "tick" and result.get("last_tick_errors", 0) else 0
    except (ValueError, KeyError, OSError, ArithmeticError, sqlite3.Error) as exc:
        print("SIMULATION BLOQUÉE : " + str(exc), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())

"""SIMULATION — AUCUN ARGENT RÉEL. Suivi autonome, sans dépendance ni IA."""
from __future__ import annotations

import argparse
from contextlib import closing
import hashlib
import json
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
import sqlite3
import sys
import urllib.parse
import urllib.request

from .domain import D, ZERO, NOTICE, floor_step, json_default
from .engine import fee, fill_price, size_position, validate_config

UTC = timezone.utc
DAY = timedelta(days=1)
SYMBOLS = ("BTCEUR", "ETHEUR", "SOLEUR")
ROOT = Path(__file__).resolve().parents[1]
CONFIG_PATH = ROOT / "configs" / "btc_eur_v1_1.json"
PROTOCOL_PATH = ROOT / "docs" / "SEMAINE_PROTOCOLE_v1.md"
TERMINAL = ("completed", "completed_incomplete")


def _json(value):
    return json.dumps(value, default=json_default, ensure_ascii=False, sort_keys=True, indent=2, allow_nan=False)


def _dt(value):
    result = datetime.fromisoformat(value.replace("Z", "+00:00")) if isinstance(value, str) else value
    if result.tzinfo is None or result.utcoffset() != timedelta(0):
        raise ValueError("Horodatage UTC explicite requis")
    return result.astimezone(UTC)


def _decimal(value, positive=True):
    result = D(str(value))
    if not result.is_finite() or (result <= 0 if positive else result < 0):
        raise ValueError("Prix/volume non fini ou hors bornes")
    return result


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        raise ValueError("Redirection externe refusée")


class PublicClient:
    """Trois endpoints publics GET uniquement, aucun secret ou ordre."""
    base = "https://data-api.binance.vision"
    allowed = {"time", "klines", "aggTrades"}

    def _get(self, endpoint, parameters=None):
        if endpoint not in self.allowed:
            raise ValueError("Endpoint non autorisé")
        url = self.base + "/api/v3/" + endpoint
        if parameters:
            url += "?" + urllib.parse.urlencode(parameters)
        request = urllib.request.Request(url, method="GET", headers={"User-Agent": "simlab-paper/1.0"})
        with urllib.request.build_opener(_NoRedirect).open(request, timeout=8) as response:
            body = response.read(2_000_001)
        if len(body) > 2_000_000:
            raise ValueError("Réponse publique trop volumineuse")
        return json.loads(body)

    def snapshot(self, symbol, now):
        if symbol not in SYMBOLS:
            raise ValueError("Actif non autorisé")
        server = self._get("time")
        server_received = datetime.now(UTC)
        klines = self._get("klines", {"symbol": symbol, "interval": "1d", "limit": 60})
        trades = self._get("aggTrades", {"symbol": symbol, "limit": 1})
        if not isinstance(trades, list) or len(trades) != 1:
            raise ValueError("Dernière transaction publique absente")
        return {"symbol": symbol, "server_time_ms": server["serverTime"],
                "server_received_at": server_received.isoformat(),
                "received_at": datetime.now(UTC).isoformat(), "klines": klines, "trade": trades[0],
                "source": self.base, "notice": NOTICE}


def decode_snapshot(raw, symbol, now):
    """Valide le marché et retourne des observations, jamais un prix futur."""
    now = _dt(now)
    if raw.get("symbol") != symbol:
        raise ValueError("Actif de l'observation incohérent")
    received = _dt(raw["received_at"])
    server_received = _dt(raw["server_received_at"])
    server_time = datetime.fromtimestamp(int(raw["server_time_ms"]) / 1000, UTC)
    if abs((server_time - server_received).total_seconds()) > 30:
        raise ValueError("Décalage horloge serveur supérieur à 30 secondes")
    # Une collecte réelle peut terminer quelques secondes après l'heure du tick.
    if received < now - timedelta(seconds=120) or received > now + timedelta(seconds=90):
        raise ValueError("Date de réception périmée ou future")
    observation_time = max(now, received)
    quote_at = datetime.fromtimestamp(int(raw["trade"]["T"]) / 1000, UTC)
    if quote_at > observation_time + timedelta(seconds=5) or observation_time - quote_at > timedelta(seconds=120):
        raise ValueError("Dernier prix trop ancien ou futur")
    price = _decimal(raw["trade"]["p"])
    bars = []
    if not isinstance(raw["klines"], list):
        raise ValueError("Bougies absentes")
    for row in raw["klines"]:
        if not isinstance(row, list) or len(row) != 12:
            raise ValueError("Format OHLCV inattendu")
        start = datetime.fromtimestamp(int(row[0]) / 1000, UTC)
        if start.hour or start.minute or start.second or start.microsecond:
            raise ValueError("Bougie non quotidienne UTC")
        if int(row[6]) != int(row[0]) + 86400000 - 1:
            raise ValueError("Durée de bougie incohérente")
        if start >= observation_time.replace(hour=0, minute=0, second=0, microsecond=0):
            # Bougie en cours conservée brute, exclue de tous les signaux.
            continue
        op, hi, lo, cl = [_decimal(row[i]) for i in range(1, 5)]
        volume = _decimal(row[5], positive=False)
        if not lo <= op <= hi or not lo <= cl <= hi:
            raise ValueError("OHLC incohérent")
        if bars and start - bars[-1]["timestamp"] != DAY:
            raise ValueError("Trou, doublon ou désordre de bougies")
        bars.append({"timestamp": start, "open": op, "high": hi, "low": lo, "close": cl, "volume": volume})
    if len(bars) < 51:
        raise ValueError("Au moins 51 clôtures consécutives requises")
    expected = observation_time.replace(hour=0, minute=0, second=0, microsecond=0) - DAY
    if bars[-1]["timestamp"] != expected:
        raise ValueError("Dernière clôture quotidienne manquante ou périmée")
    return {"bars": bars, "price": price, "quote_at": quote_at, "observed_at": observation_time}


def _fingerprint():
    paths = [Path(__file__), Path(__file__).with_name("engine.py"), Path(__file__).with_name("domain.py"),
             CONFIG_PATH, PROTOCOL_PATH]
    return {str(p.relative_to(ROOT)).replace("\\", "/"): hashlib.sha256(p.read_bytes()).hexdigest() for p in paths}


def _connect(directory):
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(directory / "week.sqlite", timeout=30)
    connection.executescript("""
    CREATE TABLE IF NOT EXISTS experiment (id INTEGER PRIMARY KEY CHECK(id=1), freeze TEXT NOT NULL, state TEXT NOT NULL);
    CREATE TABLE IF NOT EXISTS observations (id INTEGER PRIMARY KEY, received_at TEXT NOT NULL, symbol TEXT NOT NULL, raw_json TEXT, error TEXT);
    CREATE TABLE IF NOT EXISTS events (id INTEGER PRIMARY KEY, observed_at TEXT NOT NULL, symbol TEXT, event_json TEXT NOT NULL);
    """)
    return connection


def _event(connection, now, symbol, kind, **fields):
    event = {"notice": NOTICE, "observed_at": _dt(now).isoformat(), "symbol": symbol, "kind": kind, **fields}
    connection.execute("INSERT INTO events(observed_at,symbol,event_json) VALUES(?,?,?)", (event["observed_at"], symbol, _json(event)))
    return event


def _fetch(connection, client, symbol, now):
    raw = None
    try:
        raw = client.snapshot(symbol, now)
        decoded = decode_snapshot(raw, symbol, now)
    except Exception as exc:
        connection.execute("INSERT INTO observations(received_at,symbol,raw_json,error) VALUES(?,?,?,?)",
                           (now.isoformat(), symbol, _json(raw) if raw is not None else None, str(exc)))
        raise
    connection.execute("INSERT INTO observations(received_at,symbol,raw_json,error) VALUES(?,?,?,NULL)",
                       (decoded["observed_at"].isoformat(), symbol, _json(raw)))
    return decoded


def _save(connection, state):
    connection.execute("UPDATE experiment SET state=? WHERE id=1", (_json(state),))


def _restore_freeze(directory, freeze):
    """Répare un export interrompu sans changer le gel enregistré dans SQLite."""
    directory = Path(directory)
    marker = directory / "freeze.json"
    if marker.exists() and json.loads(marker.read_text(encoding="utf-8")) != freeze:
        raise ValueError("Le manifeste existant diffère du gel SQLite")
    frozen = directory / "frozen_source"
    for name, expected in freeze["source_hashes"].items():
        content = (ROOT / name).read_bytes()
        if hashlib.sha256(content).hexdigest() != expected:
            raise ValueError("Source modifiée : impossible de restaurer le gel")
        target = frozen / name
        if target.exists() and hashlib.sha256(target.read_bytes()).hexdigest() != expected:
            raise ValueError("Copie de source figée altérée")
        target.parent.mkdir(parents=True, exist_ok=True)
        if not target.exists():
            target.write_bytes(content)
    if not marker.exists():
        temporary = directory / "freeze.json.tmp"
        temporary.write_text(_json(freeze) + "\n", encoding="utf-8")
        temporary.replace(marker)


def _export(directory, connection, freeze, state):
    directory = Path(directory)
    summary = {"notice": NOTICE, "experiment_id": freeze["experiment_id"], "status": state["status"],
               "started_at": freeze["started_at"], "ends_at": freeze["ends_at"],
               "last_tick_at": state.get("last_tick_at"), "quality_incomplete": state["quality_incomplete"],
               "gaps": state["gaps"], "last_tick_errors": state.get("last_tick_errors", 0), "assets": {}}
    for symbol, asset in state["assets"].items():
        qty = D(asset["position"]["quantity"]) if asset["position"] else ZERO
        value = D(asset["cash"]) + qty * D(asset["last_price"])
        summary["assets"][symbol] = {"initial_cash_eur": "100.00", "cash_eur": asset["cash"],
            "last_observed_equity_eur": str(value), "last_quote_at": asset["last_quote_at"],
            "net_pnl_marked_eur": str(value - D("100")), "position_quantity": str(qty),
            "unresolved_position": bool(qty), "total_fees_eur": asset["fees"],
            "closed_trades": asset["closed_trades"], "buys": asset["buys"],
            "max_drawdown_daily_fraction": asset["max_dd"], "halted": asset["halted"]}
    for filename, payload in (("status.json", summary), ("state.json", state)):
        temp = directory / (filename + ".tmp")
        temp.write_text(_json(payload) + "\n", encoding="utf-8")
        temp.replace(directory / filename)
    lines = ["# " + NOTICE, "", "Suivi prospectif autonome — aucun ordre réel.", "",
             f"Statut : **{state['status']}** ; début : {freeze['started_at']} ; échéance : {freeze['ends_at']}.", "",
             "| Actif | Dernière valeur observée | Liquidités | Positions non liquidées | Frais | Transactions clôturées |",
             "| --- | ---: | ---: | ---: | ---: | ---: |"]
    for symbol, asset in summary["assets"].items():
        lines.append(f"| {symbol} | {D(asset['last_observed_equity_eur']):.2f} € | {D(asset['cash_eur']):.2f} € | {asset['position_quantity']} | {D(asset['total_fees_eur']):.2f} € | {asset['closed_trades']} |")
    lines += ["", "Les valeurs sont celles des dernières observations validées, pas nécessairement celles de l'échéance.",
              "Un historique avec interruption, prix manquant ou position résiduelle est incomplet. Les stops sont vérifiés uniquement lors des passages.",
              "Les coûts sont hypothétiques ; sept jours ne démontrent pas la rentabilité d'une stratégie.", "",
              f"Qualité incomplète : {state['quality_incomplete']} ; anomalies/périodes manquées : {len(state['gaps'])}."]
    (directory / "report.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    with (directory / "events.jsonl").open("w", encoding="utf-8") as handle:
        for (event,) in connection.execute("SELECT event_json FROM events ORDER BY id"):
            handle.write(json.dumps(json.loads(event), ensure_ascii=False, sort_keys=True) + "\n")
    return summary


def initialize(directory, *, now=None, client=None):
    now = _dt(now or datetime.now(UTC))
    client = client or PublicClient()
    with closing(_connect(directory)) as connection:
        connection.execute("BEGIN IMMEDIATE")
        existing = connection.execute("SELECT freeze,state FROM experiment WHERE id=1").fetchone()
        if existing:
            freeze, state = map(json.loads, existing)
            if freeze["source_hashes"] != _fingerprint():
                raise ValueError("Sources modifiées depuis le gel ; nouvelle expérience requise")
            connection.commit()
            _restore_freeze(directory, freeze)
            return _export(directory, connection, freeze, state)
        base = json.loads(CONFIG_PATH.read_text(encoding="utf-8-sig"))
        validate_config(base)
        config = {k: v for k, v in base.items() if k not in ("instrument", "start", "end", "strategy_version")}
        config.update(mode="paper_observed", strategy_version="sma20_50_stop5_hold20_prospectif_v1",
                      signal_window_seconds=1800, quote_max_age_seconds=120,
                      max_operational_gap_seconds=3600, final_window_seconds=1800, duration_days=7)
        source_hashes = _fingerprint()
        state = {"status": "running", "last_tick_at": now.isoformat(), "quality_incomplete": False, "gaps": [], "assets": {}}
        try:
            for symbol in SYMBOLS:
                observed = _fetch(connection, client, symbol, now)
                state["assets"][symbol] = {"cash": "100.00", "position": None, "fees": "0", "buys": 0,
                    "closed_trades": 0, "peak": "100.00", "max_dd": "0", "halted": False,
                    "last_signal_bar": observed["bars"][-1]["timestamp"].isoformat(),
                    "last_price": str(observed["price"]), "last_quote_at": observed["quote_at"].isoformat(),
                    "last_success_at": observed["observed_at"].isoformat()}
                _event(connection, now, symbol, "initialisation_sans_signal_historique")
        except Exception:
            # Conserver les constats de bootstrap, mais aucun capital partiellement lancé.
            connection.commit()
            raise
        started = max(_dt(asset["last_success_at"]) for asset in state["assets"].values())
        # Si la préparation traverse minuit, ignorer également la clôture
        # survenue avant le départ effectif mais après la première collecte.
        cutoff = started.replace(hour=0, minute=0, second=0, microsecond=0) - DAY
        for asset in state["assets"].values():
            asset["last_signal_bar"] = max(_dt(asset["last_signal_bar"]), cutoff).isoformat()
        if source_hashes != _fingerprint():
            connection.commit()
            raise ValueError("Sources modifiées pendant l'initialisation ; aucun départ")
        freeze = {"notice": NOTICE, "started_at": started.isoformat(), "ends_at": (started + 7 * DAY).isoformat(),
                  "symbols": list(SYMBOLS), "config": config, "source_hashes": source_hashes}
        freeze["experiment_id"] = "week_" + hashlib.sha256(_json(freeze).encode()).hexdigest()
        state["last_tick_at"] = started.isoformat()
        connection.execute("INSERT INTO experiment(id,freeze,state) VALUES(1,?,?)", (_json(freeze), _json(state)))
        connection.commit()
        _restore_freeze(directory, freeze)
        return _export(directory, connection, freeze, state)


def _cross(bars, config):
    closes = [bar["close"] for bar in bars]
    fast, slow = config["fast_period"], config["slow_period"]
    if bars[-1]["volume"] == 0:
        return None
    a, b = sum(closes[-fast:]) / fast, sum(closes[-slow:]) / slow
    old_a, old_b = sum(closes[-fast - 1:-1]) / fast, sum(closes[-slow - 1:-1]) / slow
    return "buy" if a > b and old_a <= old_b else "sell" if a < b and old_a >= old_b else None


def _sell(connection, symbol, asset, observed, reason, config):
    position = asset["position"]
    quantity = D(position["quantity"])
    price = fill_price(observed["price"], "sell", config)
    costs = fee(quantity * price, config)
    asset["cash"] = str(D(asset["cash"]) + quantity * price - costs)
    asset["fees"] = str(D(asset["fees"]) + costs)
    asset["closed_trades"] += 1
    asset["position"] = None
    _event(connection, observed["observed_at"], symbol, "vente_simulee", reason=reason,
           quantity=quantity, price=price, fee=costs, quote_at=observed["quote_at"],
           entry_at=position["entry_at"], pnl_eur=quantity * (price - D(position["entry_price"])) - costs - D(position["entry_fee"]))


def _process(connection, symbol, asset, observed, config):
    bars = observed["bars"]
    last = bars[-1]
    observed_at = observed["observed_at"]
    day_close = last["timestamp"] + DAY
    sold = False
    new_close = last["timestamp"] > _dt(asset["last_signal_bar"])
    if new_close and observed["quote_at"] < day_close:
        # Aucune décision quotidienne ne consomme un prix de marché antérieur
        # à son signal. Conserver last_signal_bar pour réessayer au prochain tick.
        _event(connection, observed_at, symbol, "prix_pre_signal_attente", signal_close_at=day_close,
               quote_at=observed["quote_at"])
        return
    # Marquer le portefeuille tenu à la clôture avant toute vente au prix
    # observé plus tard. Une vente à 00:07 ne réécrit pas la clôture de 00:00.
    if new_close:
        equity = D(asset["cash"]) + (D(asset["position"]["quantity"]) * last["close"] if asset["position"] else ZERO)
        asset["peak"] = str(max(D(asset["peak"]), equity))
        drawdown = (D(asset["peak"]) - equity) / D(asset["peak"])
        asset["max_dd"] = str(max(D(asset["max_dd"]), drawdown))
        if drawdown >= D(config["halt_drawdown_fraction"]):
            asset["halted"] = True
    asset["last_price"], asset["last_quote_at"] = str(observed["price"]), observed["quote_at"].isoformat()
    if asset["position"] and observed["price"] <= D(asset["position"]["stop"]):
        _sell(connection, symbol, asset, observed, "stop_observe", config)
        sold = True
    if not new_close:
        return
    asset["last_signal_bar"] = last["timestamp"].isoformat()
    side = _cross(bars, config)
    if asset["position"]:
        position = asset["position"]
        qty = D(position["quantity"])
        stop_fill = fill_price(D(position["stop"]), "sell", config)
        risk = max(ZERO, qty * (last["close"] - stop_fill)) + fee(qty * stop_fill, config)
        held = (day_close.date() - _dt(position["entry_at"]).date()).days
        reason = ("arret_drawdown" if asset["halted"] else
                  "limite_exposition" if qty * last["close"] > equity * D(config["max_position_equity_fraction"]) else
                  "limite_risque_stop" if risk > equity * D(config["max_estimated_loss_at_stop_equity_fraction"]) else
                  "duree_maximale" if held >= config["max_holding_bars"] else
                  "croisement_baissier" if side == "sell" else None)
        if reason:
            _sell(connection, symbol, asset, observed, reason, config)
            sold = True
    if side == "buy" and not sold and not asset["position"] and not asset["halted"]:
        if observed_at - day_close > timedelta(seconds=config["signal_window_seconds"]) or observed["quote_at"] < day_close:
            _event(connection, observed_at, symbol, "entree_expiree", signal_close_at=day_close)
            return
        stop = floor_step(last["close"] * (1 - D(config["stop_fraction"])), D(config["price_tick"]))
        if stop <= 0 or observed["price"] <= stop:
            _event(connection, observed_at, symbol, "entree_refusee", reason="prix_sous_stop")
            return
        price = fill_price(observed["price"], "buy", config)
        cash = D(asset["cash"])
        qty, reason, estimated = size_position(cash, cash, price, stop, config)
        if not qty:
            _event(connection, observed_at, symbol, "entree_refusee", reason=reason)
            return
        costs = fee(qty * price, config)
        asset["cash"] = str(cash - qty * price - costs)
        asset["fees"] = str(D(asset["fees"]) + costs)
        asset["buys"] += 1
        asset["position"] = {"quantity": str(qty), "stop": str(stop), "entry_at": observed_at.isoformat(),
                             "entry_price": str(price), "entry_fee": str(costs), "estimated_loss": str(estimated)}
        _event(connection, observed_at, symbol, "achat_simule", quantity=qty, price=price, fee=costs,
               signal_close_at=day_close, quote_at=observed["quote_at"], equity_before=cash, estimated_loss_eur=estimated)


def tick(directory, *, now=None, client=None):
    now = _dt(now or datetime.now(UTC))
    client = client or PublicClient()
    with closing(_connect(directory)) as connection:
        connection.execute("BEGIN IMMEDIATE")
        record = connection.execute("SELECT freeze,state FROM experiment WHERE id=1").fetchone()
        if not record:
            raise ValueError("Expérience non initialisée : exécuter init explicitement")
        freeze, state = map(json.loads, record)
        if state["status"] in TERMINAL:
            connection.commit()
            return _export(directory, connection, freeze, state)
        if freeze["source_hashes"] != _fingerprint():
            raise ValueError("Sources modifiées depuis le gel ; expérience bloquée, aucun reset")
        if now < _dt(state["last_tick_at"]):
            raise ValueError("Horloge revenue dans le passé")
        config, end = freeze["config"], _dt(freeze["ends_at"])
        state["last_tick_errors"] = 0
        gap = (now - _dt(state["last_tick_at"])).total_seconds()
        if gap > config["max_operational_gap_seconds"]:
            state["quality_incomplete"] = True
            state["gaps"].append({"at": now.isoformat(), "reason": "interruption_ordonnanceur", "seconds": gap})
        if now > end + timedelta(seconds=config["final_window_seconds"]):
            state["quality_incomplete"] = True
            state["gaps"].append({"at": now.isoformat(), "reason": "fenetre_finale_manquee"})
            state["status"] = "completed_incomplete"
        elif now >= end and all(asset["position"] is None for asset in state["assets"].values()):
            state["status"] = "completed_incomplete" if state["quality_incomplete"] else "completed"
        else:
            for symbol in SYMBOLS:
                asset = state["assets"][symbol]
                previous_asset = json.loads(_json(asset))
                savepoint = False
                try:
                    observed = _fetch(connection, client, symbol, now)
                    connection.execute("SAVEPOINT asset_decisions")
                    savepoint = True
                    elapsed = (observed["observed_at"] - _dt(asset["last_success_at"])).total_seconds()
                    if elapsed > config["max_operational_gap_seconds"]:
                        state["quality_incomplete"] = True
                        state["gaps"].append({"at": now.isoformat(), "symbol": symbol, "reason": "absence_observations", "seconds": elapsed})
                    if observed["observed_at"] >= end:
                        if observed["observed_at"] > end + timedelta(seconds=config["final_window_seconds"]):
                            raise ValueError("Réception hors fenêtre de liquidation finale")
                        if observed["quote_at"] < end and asset["position"]:
                            raise ValueError("Prix de liquidation antérieur à l'échéance")
                        asset["last_price"], asset["last_quote_at"] = str(observed["price"]), observed["quote_at"].isoformat()
                        if asset["position"]:
                            _sell(connection, symbol, asset, observed, "fin_semaine_prix_observe", config)
                    else:
                        _process(connection, symbol, asset, observed, config)
                    asset["last_success_at"] = observed["observed_at"].isoformat()
                    connection.execute("RELEASE asset_decisions")
                    savepoint = False
                except Exception as exc:
                    if savepoint:
                        connection.execute("ROLLBACK TO asset_decisions")
                        connection.execute("RELEASE asset_decisions")
                    state["assets"][symbol] = previous_asset
                    state["last_tick_errors"] += 1
                    state["quality_incomplete"] = True
                    state["gaps"].append({"at": now.isoformat(), "symbol": symbol, "reason": str(exc)})
                    _event(connection, now, symbol, "decision_bloquee", reason=str(exc))
            if now >= end:
                state["status"] = "completed_incomplete" if state["quality_incomplete"] or any(a["position"] for a in state["assets"].values()) else "completed"
        state["last_tick_at"] = now.isoformat()
        _save(connection, state)
        connection.commit()
        return _export(directory, connection, freeze, state)


def status(directory):
    with closing(_connect(directory)) as connection:
        record = connection.execute("SELECT freeze,state FROM experiment WHERE id=1").fetchone()
        if not record:
            return {"notice": NOTICE, "status": "not_initialized"}
        freeze, state = map(json.loads, record)
        return _export(directory, connection, freeze, state)


def main(argv=None):
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=NOTICE + " — suivi autonome prospectif de sept jours")
    parser.add_argument("command", choices=("init", "tick", "status"))
    parser.add_argument("--directory", type=Path, default=ROOT / "artefacts" / "week")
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

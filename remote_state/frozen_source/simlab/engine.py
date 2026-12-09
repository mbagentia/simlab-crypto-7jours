"""Moteur déterministe hors réseau, uniquement en capital fictif."""
from datetime import date, timedelta
from decimal import Decimal
from .domain import D, ZERO, NOTICE, ceil_step, floor_step


def validate_config(c):
    required = {
        "simulation_only": True, "initial_cash": "100.00", "base_currency": "EUR",
        "additional_deposits": False, "mode": "historical_backtest",
        "bar_frequency": "1d", "long_only": True, "leverage": False,
        "derivatives": False, "max_open_positions": 1,
        "paid_services_allowed": False, "calendar": "24/7", "market": "crypto_spot",
    }
    for key, value in required.items():
        if c.get(key) != value or type(c.get(key)) is not type(value):
            raise ValueError(f"Configuration interdite : {key} doit valoir {value!r}")
    if not c.get("instrument") or not c.get("strategy_version"):
        raise ValueError("Instrument et version de stratégie requis")
    for key in ("fee_rate", "fixed_fee", "slippage_fraction", "min_quantity", "min_notional"):
        number = D(c[key])
        if not number.is_finite() or number < 0:
            raise ValueError(f"Paramètre invalide : {key}")
    for key in ("quantity_step", "price_tick", "max_position_equity_fraction",
                "max_estimated_loss_at_stop_equity_fraction", "halt_drawdown_fraction", "stop_fraction"):
        number = D(c[key])
        if not number.is_finite() or number <= 0:
            raise ValueError(f"Paramètre invalide : {key}")
    for key, maximum in (("max_position_equity_fraction", "0.25"),
                         ("max_estimated_loss_at_stop_equity_fraction", "0.01"),
                         ("halt_drawdown_fraction", "0.10")):
        if D(c[key]) > D(maximum):
            raise ValueError(f"Limite hors périmètre : {key}")
    if not 0 <= D(c["slippage_fraction"]) < 1 or not 0 < D(c["stop_fraction"]) < 1:
        raise ValueError("Slippage ou stop hors bornes")
    if not (type(c["fast_period"]) is int and type(c["slow_period"]) is int
            and 1 <= c["fast_period"] < c["slow_period"]):
        raise ValueError("Périodes de moyennes invalides")
    if type(c["max_holding_bars"]) is not int or c["max_holding_bars"] < 1:
        raise ValueError("Durée de détention invalide")
    if c.get("availability_policy") not in ("assume_bar_close", "strict"):
        raise ValueError("Politique de disponibilité inconnue")
    if date.fromisoformat(c["start"]) > date.fromisoformat(c["end"]):
        raise ValueError("Bornes inversées")


def fee(notional, c):
    return ceil_step(notional * D(c["fee_rate"]) + D(c["fixed_fee"]), D("0.01"))


def fill_price(reference, side, c):
    slip = D(c["slippage_fraction"])
    tick = D(c["price_tick"])
    price = (ceil_step(reference * (1 + slip), tick) if side == "buy"
             else floor_step(reference * (1 - slip), tick))
    if price <= 0:
        raise ValueError("Prix d'exécution non positif après arrondi au tick")
    return price


def size_position(equity, cash, entry, stop, c):
    """Taille avec coûts arrondis exacts ; aucune donnée intrabougie."""
    step = D(c["quantity_step"])
    stop_sell = fill_price(stop, "sell", c)
    if entry <= stop or stop_sell >= entry:
        return ZERO, "ouverture_sous_stop", ZERO
    budget = equity * D(c["max_estimated_loss_at_stop_equity_fraction"])
    cap = min(equity * D(c["max_position_equity_fraction"]) / entry, cash / entry)
    hi = max(0, int(cap / step))
    lo = 0

    def loss(q):
        return q * (entry - stop_sell) + fee(q * entry, c) + fee(q * stop_sell, c)

    while lo < hi:
        mid = (lo + hi + 1) // 2
        q = step * mid
        if q * entry + fee(q * entry, c) <= cash and loss(q) <= budget:
            lo = mid
        else:
            hi = mid - 1
    qty = lo * step
    if qty <= 0:
        return ZERO, "budget_risque_ou_frais", ZERO
    if qty < D(c["min_quantity"]) or qty * entry < D(c["min_notional"]):
        return ZERO, "minimum_quantite_ou_notionnel", loss(qty)
    return qty, "accepte", loss(qty)


def signal(bars, index, c):
    """Croisement sur clôtures antérieures ou égales à index uniquement."""
    slow, fast = c["slow_period"], c["fast_period"]
    if index < slow:
        return None, "preparation_insuffisante"
    window = bars[index - slow:index + 1]
    decision = bars[index].timestamp + timedelta(days=1)
    for bar in window:
        available = bar.available_at
        if available is None:
            if c["availability_policy"] == "strict":
                return None, "disponibilite_inconnue"
            available = bar.timestamp + timedelta(days=1)
        if available > decision:
            return None, "donnee_non_disponible"
    if bars[index].volume == 0:
        return None, "volume_signal_nul"
    closes = [bar.close for bar in window]
    now_fast = sum(closes[-fast:]) / fast
    now_slow = sum(closes[-slow:]) / slow
    prev_fast = sum(closes[-fast - 1:-1]) / fast
    prev_slow = sum(closes[-slow - 1:-1]) / slow
    if now_fast > now_slow and prev_fast <= prev_slow:
        return "buy", "croisement_haussier"
    if now_fast < now_slow and prev_fast >= prev_slow:
        return "sell", "croisement_baissier"
    return None, "sans_croisement"


def passive_benchmark(bars, c):
    """Achat passif 25 % initial ; pas de stop/arrêt actif par définition."""
    cash, qty = D(c["initial_cash"]), ZERO
    entry = fill_price(bars[0].open, "buy", c)
    qty = floor_step(cash * D(c["max_position_equity_fraction"]) / entry, D(c["quantity_step"]))
    if qty < D(c["min_quantity"]) or qty * entry < D(c["min_notional"]):
        qty = ZERO
    if qty and qty * entry + fee(qty * entry, c) > cash:
        qty = ZERO
    costs = fee(qty * entry, c) if qty else ZERO
    cash -= qty * entry + costs
    peak, max_dd = D(c["initial_cash"]), ZERO
    for i, bar in enumerate(bars):
        if i == len(bars) - 1 and qty:
            sale = qty * fill_price(bar.close, "sell", c)
            exit_fee = fee(sale, c)
            cash += sale - exit_fee
            costs += exit_fee
            qty = ZERO
        equity = cash + qty * bar.close
        peak = max(peak, equity)
        max_dd = max(max_dd, (peak - equity) / peak)
    return {"cash_reference_eur": D(c["initial_cash"]), "passive_final_equity_eur": cash,
            "passive_net_pnl_eur": cash - D(c["initial_cash"]),
            "passive_total_fees_eur": costs, "passive_max_drawdown_fraction": max_dd,
            "description": "Achat passif plafonné à 25 % initial, sans stop ni rééquilibrage ; coûts identiques"}


def run_backtest(bars, c):
    validate_config(c)
    # Le modèle clôture -> ouverture contiguë ne représente aucune latence.
    # Refus global : pas seulement le signal, mais aussi le marquage du risque,
    # le drawdown et le benchmark dépendent de ces clôtures.
    for bar in bars:
        closing = bar.timestamp + timedelta(days=1)
        if bar.available_at is None:
            if c["availability_policy"] == "strict":
                raise ValueError("Disponibilité inconnue : expérience bloquée en mode strict")
        elif bar.available_at != closing:
            raise ValueError("Disponibilité différente de la clôture : latence non représentée ; expérience bloquée")
    start, end = date.fromisoformat(c["start"]), date.fromisoformat(c["end"])
    indexes = [i for i, b in enumerate(bars) if start <= b.timestamp.date() <= end]
    if not indexes or bars[indexes[0]].timestamp.date() != start or bars[indexes[-1]].timestamp.date() != end:
        raise ValueError("Couverture d'évaluation incomplète")
    if indexes[0] < c["slow_period"] + 1:
        raise ValueError("Préparation insuffisante avant évaluation")
    cash = D(c["initial_cash"])
    initial = cash
    peak, max_dd = cash, ZERO
    position = None
    pending = None
    halted = False
    tickets, trades, curve = [], [], []
    total_fees = total_slippage = ZERO
    buys = invested_days = 0
    rejected = {}
    decision_counts = {}

    def ticket(at, side, reason, status="pending", **fields):
        item = {"notice": NOTICE, "ticket_id": f"SIM-{len(tickets) + 1:06d}",
                "timestamp": at, "side": side, "reason": reason, "status": status, **fields}
        tickets.append(item)
        return item

    def sell(reference, bar, index, reason, event=None, at_close=False):
        nonlocal position, cash, total_fees, total_slippage
        p = position
        price = fill_price(reference, "sell", c)
        exit_fee = fee(p["quantity"] * price, c)
        cash += p["quantity"] * price - exit_fee
        total_fees += exit_fee
        total_slippage += p["quantity"] * (reference - price)
        when = bar.timestamp + timedelta(days=1) if at_close else bar.timestamp
        item = event or ticket(when, "sell", reason)
        # OHLC ne permet pas de dater exactement un stop intrajournalier.
        item.update(status="executed", execution_bar=bar.timestamp,
                    execution_time=(None if reason == "stop_intrajournalier" else when),
                    quantity=p["quantity"], price=price, fee=exit_fee)
        trades.append({"notice": NOTICE, "entry_bar": p["entry_bar"], "exit_bar": bar.timestamp,
                       "quantity": p["quantity"], "entry_price": p["entry_price"], "exit_price": price,
                       "entry_fee": p["entry_fee"], "exit_fee": exit_fee,
                       "pnl_eur": p["quantity"] * (price - p["entry_price"]) - p["entry_fee"] - exit_fee,
                       "holding_bars": index - p["entry_index"] + int(at_close or reason == "stop_intrajournalier"),
                       "exit_reason": reason,
                       "estimated_entry_loss_eur": p["estimated_loss"]})
        position = None

    for index in indexes:
        bar = bars[index]
        terminal = index == indexes[-1]
        sold_today = False
        was_exposed = position is not None
        if pending and pending["expires_at"] != bar.timestamp:
            pending["status"] = "expired"
            pending = None
        # Stops en gap avant sorties programmées ; aucun low n'est encore consulté.
        if position and bar.open <= position["stop"]:
            sell(bar.open, bar, index, "stop_gap")
            sold_today = True
            if pending:
                pending["status"] = "cancelled_stop_priority"
                pending = None
        if pending and pending["side"] == "sell":
            if position:
                sell(bar.open, bar, index, pending["reason"], pending)
                sold_today = True
            else:
                pending["status"] = "cancelled_no_position"
            pending = None
        # Une vente à l'ouverture ne consomme aucune durée de cette nouvelle barre.
        was_exposed = position is not None
        if pending and pending["side"] == "buy":
            event = pending
            pending = None
            reason = None
            if halted or sold_today or position:
                reason = "entree_interdite"
            elif bar.open <= event["stop"]:
                reason = "ouverture_sous_stop"
            else:
                price = fill_price(bar.open, "buy", c)
                qty, sizing_reason, estimated_loss = size_position(cash, cash, price, event["stop"], c)
                if qty == 0:
                    reason = sizing_reason
                else:
                    entry_fee = fee(qty * price, c)
                    before = cash
                    cash -= qty * price + entry_fee
                    total_fees += entry_fee
                    total_slippage += qty * (price - bar.open)
                    position = {"quantity": qty, "entry_price": price, "entry_fee": entry_fee,
                                "stop": event["stop"], "entry_bar": bar.timestamp,
                                "entry_index": index, "estimated_loss": estimated_loss}
                    event.update(status="executed", execution_bar=bar.timestamp,
                                 execution_time=bar.timestamp, quantity=qty, price=price,
                                 fee=entry_fee, equity_before=before, estimated_loss_eur=estimated_loss)
                    buys += 1
                    was_exposed = True
            if reason:
                event.update(status="rejected", rejection=reason)
                rejected[reason] = rejected.get(reason, 0) + 1
        # Stop seulement sur la position encore présente après l'ouverture.
        if position and bar.low <= position["stop"]:
            sell(position["stop"], bar, index, "stop_intrajournalier")
            sold_today = True
        if terminal and position:
            sell(bar.close, bar, index, "fin_experience", at_close=True)
            sold_today = True
        equity = cash + (position["quantity"] * bar.close if position else ZERO)
        peak = max(peak, equity)
        dd = (peak - equity) / peak
        max_dd = max(max_dd, dd)
        if dd >= D(c["halt_drawdown_fraction"]):
            halted = True
        exposure = position["quantity"] * bar.close / equity if position and equity > 0 else ZERO
        current_risk = (max(ZERO, position["quantity"] * (bar.close - fill_price(position["stop"], "sell", c)))
                        + fee(position["quantity"] * fill_price(position["stop"], "sell", c), c)) if position else ZERO
        invested_days += int(was_exposed)
        curve.append({"timestamp": bar.timestamp, "cash_eur": cash,
                      "quantity": position["quantity"] if position else ZERO, "close": bar.close,
                      "equity_eur": equity, "peak_eur": peak, "drawdown_fraction": dd,
                      "exposure_fraction": exposure, "estimated_loss_to_stop_eur": current_risk, "halted": halted})
        if cash < 0:
            # Aucun crédit implicite, même si les coûts de sortie dépassent le cash.
            raise ValueError("Liquidités négatives : scénario de coûts inexécutable sans crédit")
        if terminal:
            continue
        when = bar.timestamp + timedelta(days=1)
        side, reason = signal(bars, index, c)
        decision_counts[reason] = decision_counts.get(reason, 0) + 1
        if position:
            exit_reason = None
            if halted:
                exit_reason = "arret_drawdown"
            elif exposure > D(c["max_position_equity_fraction"]):
                exit_reason = "limite_exposition"
            elif current_risk > equity * D(c["max_estimated_loss_at_stop_equity_fraction"]):
                exit_reason = "limite_risque_stop"
            elif index - position["entry_index"] + 1 >= c["max_holding_bars"]:
                exit_reason = "duree_maximale"
            elif side == "sell":
                exit_reason = reason
            if exit_reason:
                pending = ticket(when, "sell", exit_reason, expires_at=when)
        elif side == "buy" and not sold_today and not halted:
            stop = floor_step(bar.close * (1 - D(c["stop_fraction"])), D(c["price_tick"]))
            if stop <= 0:
                ticket(when, "buy", reason, status="rejected", rejection="stop_non_positif")
                rejected["stop_non_positif"] = rejected.get("stop_non_positif", 0) + 1
            else:
                pending = ticket(when, "buy", reason, reference_close=bar.close, stop=stop, expires_at=when)
    benchmark = passive_benchmark([bars[i] for i in indexes], c)
    net = cash - initial
    favorable = net > 0 and net > benchmark["passive_net_pnl_eur"] and len(trades) >= 10
    conclusion = ("favorable_dans_ce_scenario_exploratoire" if favorable else
                  "defavorable_dans_ce_scenario" if net < 0 else "non_concluant")
    summary = {"notice": NOTICE, "start": c["start"], "end": c["end"],
               "initial_cash_eur": initial, "final_equity_eur": cash, "net_pnl_eur": net,
               "return_fraction": net / initial, "total_fees_eur": total_fees,
               "slippage_cost_eur": total_slippage, "max_drawdown_fraction": max_dd,
               "buy_count": buys, "closed_trades": len(trades),
               "win_rate": D(sum(t["pnl_eur"] > 0 for t in trades)) / len(trades) if trades else None,
               "mean_holding_bars": D(sum(t["holding_bars"] for t in trades)) / len(trades) if trades else None,
               "invested_bars": invested_days, "evaluation_bars": len(indexes),
               "max_observed_exposure_fraction": max(row["exposure_fraction"] for row in curve),
               "halted": halted, "rejections": rejected, "decisions": decision_counts,
               "conclusion": conclusion}
    return {"summary": summary, "benchmark": benchmark, "equity": curve, "tickets": tickets, "trades": trades}

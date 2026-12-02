"""Comparison and conversational references for the supported stores."""

import re
import unicodedata
from decimal import Decimal, InvalidOperation
from uuid import uuid4

from memory.db import load_workflow, save_workflow
from tools.apps import search_url
from tools.autonomy import budget_exceeded, stopped
from tools.browser_control import read_shop_search

SHOPS = {"amazon": "Amazon", "mercadolibre": "Mercado Libre"}


def normalize(text):
    return "".join(c for c in unicodedata.normalize("NFD", text.casefold())
                   if unicodedata.category(c) != "Mn")


def comparison_request(text):
    plain = normalize(text)
    if not re.search(r"\b(?:compara\w*|comparacion|mas barat[oa])\b", plain):
        return None
    if not re.search(r"\bddr\s*5\b", plain):
        return None
    capacity = re.search(r"\b(\d{1,3})\s*gb\b", plain)
    modules = re.search(r"\b(\d+)\s*[x×]\s*(\d+)\s*gb\b", plain)
    total = int(modules[1]) * int(modules[2]) if modules else int(capacity[1]) if capacity else 0
    if not total:
        return None
    shops = [site for site, pattern in (("amazon", r"\bamazon\b"), ("mercadolibre", r"\bmercado\s*libre\b"))
             if re.search(pattern, plain)] or list(SHOPS)
    return {"request": text, "capacity": total, "shops": shops,
            "open_cheapest": bool(re.search(r"\b(?:abre|abreme|abrir)\b.*\bmas barat[oa]\b", plain)),
            "id": uuid4().hex, "results": {}, "pending": shops.copy(), "shown": [], "opened": False}


def followup(text):
    plain = normalize(text).strip(" ¿?¡!.,")
    if plain in {"continua", "continuar", "sigue", "reanuda", "continua la tarea"}:
        return ("resume", None)
    match = re.fullmatch(
        r"(abre|abreme|cual era|cual fue|cual es|dime)\s+(?:el|la)\s+"
        r"(primer[oa]?|segund[oa]|tercer[oa]?|[123])(?:\s+resultado)?", plain,
    )
    if match:
        index = next((i for i, key in enumerate(("prim", "seg", "ter"), 1) if match[2].startswith(key)), None)
        return ("open" if match[1].startswith("abr") else "recall", int(match[2]) if match[2].isdigit() else index)
    return None


def money(raw, site):
    if not raw:
        return None
    raw = raw.upper().replace("\u00a0", " ")
    amount_pattern = r"(\d(?:[\d.,\s]*\d)?)"
    symbol_pattern = r"(?:COP|USD|EUR|MXN|US\s*\$|\$|€)"
    match = re.search(symbol_pattern + r"\s*\$?\s*" + amount_pattern, raw)
    if not match:
        match = re.search(amount_pattern + r"\s*" + symbol_pattern, raw)
    if not match:
        return None
    currency = next((code for code in ("COP", "USD", "EUR", "MXN") if code in raw), None)
    if currency is None:
        if "US$" in raw or "US $" in raw:
            currency = "USD"
        elif "€" in raw:
            currency = "EUR"
        elif site == "mercadolibre" and "$" in raw:
            currency = "COP"  # storefront mercadolibre.com.co
    if currency is None:
        return None
    amount = re.sub(r"\s", "", match[1])
    split = re.search(r"[.,](\d{1,2})$", amount)
    if split:
        amount = re.sub(r"[.,]", "", amount[:split.start()]) + "." + split[1]
    else:
        amount = re.sub(r"[.,]", "", amount)
    try:
        value = Decimal(amount)
    except InvalidOperation:
        return None
    return (currency, value) if value >= 0 else None


def eligible_products(items, site, capacity):
    products = []
    for item in items:
        title = normalize(item["title"])
        config = re.search(r"\b(\d+)\s*[x×]\s*(\d+)\s*gb\b", title)
        price = money(item.get("price"), site)
        if not (re.search(r"\bddr\s*5\b", title) and config and int(config[1]) >= 2
                and int(config[1]) * int(config[2]) == capacity and price and price[1] > 0):
            continue
        currency, amount = price
        shipping_text = normalize(item.get("shipping_text") or "")
        free = re.search(r"\b(?:envio gratis|envio gratuito|entrega gratis|free shipping|free delivery)\b", shipping_text)
        shipping = None
        shipping_cost = re.search(
            r"\b(?:envio|entrega|shipping|delivery)\s*(?:por|de|fee|cost|:)?\s*"
            r"((?:COP|USD|EUR|MXN|US\s*\$|\$|€)\s*[\d.,]+)",
            shipping_text, re.I,
        )
        if shipping_cost:
            shipping = money(shipping_cost[1], site)
        if free and not re.search(
            r"\b(?:desde|a partir|on orders|prime|compras?|pedidos?|primera|miembros|suscripcion|solo)\b",
            shipping_text,
        ):
            shipping = (currency, Decimal(0))
        products.append({
            "title": item["title"], "url": item["url"], "site": site,
            "capacity": capacity, "kit": f"{config[1]} × {config[2]} GB", "currency": currency,
            "price": str(amount), "shipping": str(shipping[1]) if shipping and shipping[0] == currency else None,
        })
    return products


def ranked(state):
    groups = {}
    for site in state["shops"]:
        for item in state["results"].get(site, []):
            groups.setdefault(item["currency"], []).append(item)
    candidates = []
    for currency in sorted(groups):
        group = groups[currency]
        total = all(item["shipping"] is not None for item in group)
        ordered = sorted(group, key=lambda item: Decimal(item["price"]) +
                         (Decimal(item["shipping"]) if total else Decimal(0)))
        candidates.append([{**item, "by_total": total} for item in ordered[:3]])
    selected = [group[i] for i in range(3) for group in candidates if i < len(group)][:3]
    return sorted(selected, key=lambda item: item["currency"])


def describe(item):
    shipping = item["shipping"]
    currency = item["currency"]
    def formatted(amount):
        value = Decimal(amount)
        return f"{value:,.{0 if value == value.to_integral_value() else 2}f}".translate(str.maketrans(",.", ".,"))

    delivery = f"envío {currency} {formatted(shipping)}" if shipping is not None else "envío sin confirmar"
    total = f" · total {currency} {formatted(Decimal(item['price']) + Decimal(shipping))}" if item["by_total"] else ""
    return (f"{item['title']} · {SHOPS[item['site']]} · {item['kit']} · "
            f"{currency} {formatted(item['price'])} · {delivery}{total}\n   {item['url']}")


def run_comparison(session_id, state, *, resume, open_product, progress):
    save_workflow(session_id, "comparison", state)
    for site in state["pending"].copy():
        if stopped() or budget_exceeded():
            break
        progress("navigating")
        _, url = search_url(site, f"RAM DDR5 kit {state['capacity']} GB")
        try:
            result = read_shop_search(url, site, f"shopping:{state['id']}:{site}", resume=resume)
        except (ValueError, RuntimeError, OSError):
            state.setdefault("errors", {})[site] = "no pude leer la pestaña"
            save_workflow(session_id, "comparison", state)
            continue
        state["browser"] = result.get("browser")
        state["browser_fallback"] = result.get("browser_fallback")
        if result.get("search_blocked"):
            state.setdefault("errors", {})[site] = "pide iniciar sesión o verificar la cuenta"
        elif result.get("search_observed") is False:
            state.setdefault("errors", {})[site] = "no pude comprobar los resultados de la búsqueda"
        else:
            state["results"][site] = eligible_products(result.get("search_results", []), site, state["capacity"])
            state["pending"].remove(site)
            state.get("errors", {}).pop(site, None)
        save_workflow(session_id, "comparison", state)

    state["shown"] = shown = ranked(state)
    lines = []
    for index, item in enumerate(shown, 1):
        if index == 1 or shown[index - 2]["currency"] != item["currency"]:
            basis = "precio con envío" if item["by_total"] else "precio del producto"
            lines.append(f"{item['currency']} · orden por {basis}")
        lines.append(f"{index}. {describe(item)}")
    if not shown:
        lines.append("No encontré kits con la capacidad, configuración y precio comprobados.")
    pending = state["pending"]
    for site, products in state["results"].items():
        if not products:
            lines.append(f"En {SHOPS[site]} no encontré kits con la configuración y el precio comprobados.")
    if pending:
        reasons = [f"{SHOPS[site]} ({state.get('errors', {}).get(site, 'búsqueda pendiente')})" for site in pending]
        lines.append("Comparación parcial. Falta " + ", ".join(reasons) + ". Di «continúa» para retomar.")
    elif state["open_cheapest"] and shown and not state["opened"]:
        if len({item["currency"] for item in shown}) > 1:
            lines.append("Hay varias monedas. Indica qué resultado quieres abrir.")
        elif not stopped() and not budget_exceeded():
            progress("navigating")
            try:
                state["opened"] = open_product(shown[0]["url"])
            except RuntimeError:
                pass
            if state["opened"]:
                lines.append("Abrí el primer resultado verificado en una pestaña nueva.")
            else:
                lines.append("Falta confirmar la apertura del primer resultado. Di «continúa» para reintentar.")
    state["open_pending"] = bool(state["open_cheapest"] and not pending and shown and not state["opened"]
                                 and len({item["currency"] for item in shown}) == 1)
    save_workflow(session_id, "comparison", state)
    finished = shown and (not state["open_cheapest"] or state["opened"])
    status = "stopped" if stopped() else "blocked" if pending else "verified" if finished else "unverified"
    return "\n\n".join(lines), status

"""Compare recipe quantities with eligible pantry lots for one batch of a recipe."""
import re
from collections import defaultdict
from datetime import date, timedelta
from fractions import Fraction


ALIASES = {
    "panner": "paneer", "cottage cheese": "paneer", "palak": "spinach",
    "aloo": "potato", "potatoes": "potato", "tomatoes": "tomato",
    "onions": "onion", "carrots": "carrot", "eggs": "egg", "mushrooms": "mushroom",
    "chickpeas": "chickpea", "chana": "chickpea", "rajma": "kidney beans",
    "capsicums": "capsicum", "bell pepper": "capsicum", "brinjal": "eggplant",
    "aubergine": "eggplant", "curd": "yogurt", "dahi": "yogurt",
    "coriander": "cilantro", "dhania": "cilantro", "jeera": "cumin",
    "haldi": "turmeric", "green chillies": "green chilli", "bhindi": "okra",
}

# Recipe volumes use a 240 ml cup, a 15 ml tablespoon and a 5 ml teaspoon.
UNITS = {}
for dimension, factor, names in [
    ("mass", 1, "g gram grams"), ("mass", 1000, "kg kilogram kilograms"),
    ("volume", 1, "ml millilitre millilitres milliliter milliliters"),
    ("volume", 1000, "l litre litres liter liters"), ("volume", 240, "cup cups"),
    ("volume", 15, "tbsp tablespoon tablespoons"), ("volume", 5, "tsp teaspoon teaspoons"),
    ("count", 1, "item items piece pieces medium large"),
    ("bunch", 1, "bunch bunches"), ("clove", 1, "clove cloves"),
    ("pinch", 1, "pinch pinches"),
]:
    for name in names.split():
        UNITS[name] = dimension, factor


def key(name):
    cleaned = " ".join(name.lower().split())
    return ALIASES.get(cleaned, cleaned)


def eligible(item, today):
    try:
        expiry = item.get("expiry_date")
        return Fraction(str(item["quantity"])) > 0 and (
            not expiry or date.fromisoformat(str(expiry)) >= today)
    except (ValueError, ZeroDivisionError):
        return False


def measure(amount, unit):
    # Keep small shortages visible, even below one tenth of a recipe unit.
    value = str(amount.numerator) if amount.denominator == 1 else str(amount)
    return f"{value} {unit}"


def match_recipe(recipe, pantry, today=None):
    today = today or date.today()
    stock = defaultdict(list)
    for lot in pantry:
        if eligible(lot, today):
            stock[key(lot["name"])].append(lot)
    checks, covered, uses_soon = [], Fraction(0), 0
    for ingredient in recipe["ingredients"]:
        required = ingredient["quantity"].lower().replace("a pinch", "1 pinch")
        parsed = re.fullmatch(r"(\d+(?:[./]\d+)?)\s*([a-z]*)(?: (cooked|sprouted|juice))?", required)
        lots = stock[key(ingredient["name"])]
        check = dict(ingredient, available="0", shortfall=None, status="check")
        if parsed:
            amount, unit, form = parsed.groups()
            amount, unit = Fraction(amount), unit or "item"
            dimension, factor = UNITS.get(unit, (unit, 1))
            available, unknown, soon = Fraction(0), [], False
            if form:
                base = ingredient["name"]
                prepared = f"{base} juice" if form == "juice" else f"{form} {base}"
                unknown = list(lots)
                lots = stock[key(prepared)]
            for lot in lots:
                lot_unit = lot["unit"].strip().lower()
                lot_dimension, multiplier = UNITS.get(lot_unit, (lot_unit, 1))
                if lot_dimension != dimension:
                    unknown.append(lot)
                    continue
                available += Fraction(str(lot["quantity"])) * multiplier / factor
                expiry = lot.get("expiry_date")
                soon |= bool(expiry and date.fromisoformat(str(expiry)) <= today + timedelta(days=3))
            display_unit = f"{unit} {form}" if form else unit
            check["available"] = measure(available, display_unit)
            covered += min(available / amount, 1)
            uses_soon += int(soon)
            if available >= amount:
                check["status"] = "enough"
            elif unknown:
                check["available"] += " + " + ", ".join(
                    f"{lot['quantity']:g} {lot['unit']} {lot['name']}" for lot in unknown)
            else:
                check.update(status="short", shortfall=measure(amount - available, display_unit))
        checks.append(check)
    coverage = float(covered / max(len(checks), 1))
    have = [c for c in checks if c["status"] == "enough"]
    missing = [dict(c, quantity=c["shortfall"]) for c in checks if c["status"] == "short"]
    pending = [c for c in checks if c["status"] == "check"]
    ready = bool(checks) and len(have) == len(checks)
    return dict(recipe, checks=checks, have=have, missing=missing, pending=pending,
                coverage=coverage, matchPercent=100 if ready else min(99, round(coverage * 100)),
                usesSoon=uses_soon, ready=ready)


def rank_key(recipe):
    return (recipe["ready"], .58 * recipe["coverage"] + .32 * recipe.get("similarity", 0)
            + .05 * min(2, recipe["usesSoon"]))


def shortage_summary(recipe):
    parts = [f"{c['name']} ({c['quantity']} more)" for c in recipe["missing"]]
    parts.extend(f"{c['name']} (check amount: need {c['quantity']}, have {c['available']})"
                 for c in recipe["pending"])
    return ", ".join(parts) or "all ingredients covered"

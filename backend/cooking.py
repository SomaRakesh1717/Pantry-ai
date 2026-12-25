"""Plan pantry deductions and validate the exact quantities confirmed by the cook."""
import hashlib
import json
import re
from datetime import date
from fractions import Fraction
from uuid import UUID

if __package__:
    from .chat_context import scaled_quantity
    from .pantry_match import UNITS, eligible, key, match_recipe
else:
    from chat_context import scaled_quantity
    from pantry_match import UNITS, eligible, key, match_recipe


class PantryChanged(ValueError):
    pass


def display_amount(value):
    # Prefer exact short decimals such as 62.5 g and 0.125 kg in editable fields.
    if 1_000_000 % value.denominator == 0:
        return f"{float(value):.6f}".rstrip("0").rstrip(".")
    return str(value)


def cook_plan(recipe, pantry, servings, today=None):
    if type(servings) is not int or not 1 <= servings <= 100:
        raise ValueError("Choose 1 to 100 whole servings.")
    ratio = Fraction(servings, recipe["servings"])
    ingredients = [dict(i, quantity=scaled_quantity(i["quantity"], ratio)) for i in recipe["ingredients"]]
    today = today or date.today()
    checked = match_recipe(dict(recipe, ingredients=ingredients), pantry, today)["checks"]
    lots = sorted((p for p in pantry if eligible(p, today)),
                  key=lambda p: (p.get("expiry_date") or "9999-12-31", p["id"]))
    rows = []
    for item in checked:
        row = dict(item, lots=[])
        rows.append(row)
        quantity = item["quantity"].lower().replace("a pinch", "1 pinch")
        parts = re.fullmatch(r"(\d+(?:[./]\d+)?)\s*([a-z]*)(?: (cooked|sprouted|juice))?", quantity)
        if not parts:
            continue
        amount, unit, form = parts.groups()
        row["quantity"] = re.sub(r"^\d+(?:[./]\d+)?", display_amount(Fraction(amount)), item["quantity"])
        unit = unit or "item"
        dimension, factor = UNITS.get(unit, (unit, 1))
        remaining = Fraction(amount) * factor
        name = item["name"]
        if form:
            name = f"{name} juice" if form == "juice" else f"{form} {name}"
        for lot in lots:
            u = lot["unit"].strip().lower()
            lot_dimension, multiplier = UNITS.get(u, (u, 1))
            if key(name) != key(lot["name"]) or dimension != lot_dimension:
                continue
            stock = Fraction(str(lot["quantity"]))
            take = min(stock, remaining / multiplier)
            remaining -= take * multiplier
            row["lots"].append({"id": lot["id"], "unit": lot["unit"], "location": lot["location"],
                                "expiry": lot["expiry_date"], "stock": display_amount(stock), "take": display_amount(take)})
    plan = {"recipeId": recipe["id"], "servings": servings, "ingredients": rows}
    plan["version"] = hashlib.sha256(json.dumps(plan, sort_keys=True).encode()).hexdigest()
    return plan


def receipt_key(body):
    try:
        return str(UUID(body["requestId"]))
    except (ValueError, KeyError, TypeError, AttributeError):
        raise ValueError("Open the cooking preview again.") from None


def remaining_stock(plan, body):
    if body.get("version") != plan["version"]:
        raise PantryChanged("Your pantry changed. Review the updated amounts before confirming.")
    amounts = body.get("amounts")
    lots = {str(lot["id"]): lot for item in plan["ingredients"] for lot in item["lots"]}
    if not isinstance(amounts, dict) or set(amounts) - lots.keys():
        raise ValueError("Choose ingredients from the current preview.")
    updates = {}
    for ident, value in amounts.items():
        if not isinstance(value, str) or not re.fullmatch(r"\d{1,30}(?:[./]\d{1,30})?", value):
            raise ValueError("Enter a nonnegative number or fraction for each deduction.")
        try:
            take = Fraction(value)
        except ZeroDivisionError:
            raise ValueError("A fraction cannot have a zero denominator.") from None
        stock = Fraction(lots[ident]["stock"])
        if take > stock:
            raise ValueError("A deduction exceeds the amount in your pantry.")
        if take:
            updates[int(ident)] = float(stock - take)
    if not updates:
        raise ValueError("Choose at least one pantry amount to deduct.")
    return updates

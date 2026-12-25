"""Build a three-day dinner plan against a temporary copy of the pantry."""
import re
from datetime import date, timedelta
from fractions import Fraction

if __package__:
    from .chat_context import scaled_quantity, WORDS
    from .cooking import cook_plan, display_amount
    from .pantry_match import UNITS, key, match_recipe, rank_key
else:
    from chat_context import scaled_quantity, WORDS
    from cooking import cook_plan, display_amount
    from pantry_match import UNITS, key, match_recipe, rank_key


SHOPPING_HEADING = "Shopping total for all three dinners"


def plan_totals(content):
    """Read the exact shopping snapshot displayed in a stored planner reply."""
    if not content.startswith("Three-day meal plan"):
        return []
    _, separator, totals = content.partition("\n" + SHOPPING_HEADING + "\n")
    if not separator:
        return []
    rows = []
    for line in totals.splitlines():
        match = re.fullmatch(r"- ([^:\n]{1,120}): (\d+(?:[./]\d+)? [a-zA-Z ]{1,30})", line)
        if not match:
            return []
        rows.append(match.groups())
    return rows


def shopping_additions(totals, open_items):
    amounts = {}
    def measurement(name, quantity):
        parsed = re.fullmatch(r"(\d+(?:[./]\d+)?|\.\d+)\s*([a-z]*)(?: (cooked|sprouted|juice))?", quantity.lower().strip())
        if not parsed:
            return None
        number, unit, form = parsed.groups()
        unit = unit or "item"
        dimension, factor = UNITS.get(unit, (unit, 1))
        try:
            return (key(name.strip()), dimension, form), Fraction(number), factor
        except ZeroDivisionError:
            return None
    for name, quantity in open_items:
        measured = measurement(name, quantity)
        if measured:
            group, number, factor = measured
            amounts[group] = amounts.get(group, 0) + number * factor
    additions = []
    for name, quantity in totals:
        group, number, factor = measurement(name, quantity)
        covered = min(number * factor, amounts.get(group, 0))
        amounts[group] = amounts.get(group, 0) - covered
        remaining = number - covered / Fraction(factor)
        if remaining:
            additions.append((name, f"{display_amount(remaining)} {quantity.split(' ', 1)[1]}"))
    return additions


def meal_plan_reply(question, memory, catalog, pantry, today=None):
    q = question.lower()
    three_days = re.search(r"\b(?:three|3)[ -]+days?\b", q)
    default_plan = q.strip(" .!?") in {"meal plan", "meal planner", "plan my meals"}
    if not default_plan and not (three_days and re.search(r"\b(?:meals?|dinners?|plan|planner|menu)\b", q)):
        return None
    count = re.search(r"\b(-?\d+(?:[./]\d+)?|" + "|".join(WORDS) + r")\s+(?:people|persons?|servings?|portions?)\b", q)
    if not count:
        count = re.search(r"\bfor (-?\d+(?:[./]\d+)?)\s*[.!?]?$", q)
    token = count[1] if count else "2"
    servings = WORDS.index(token) if token in WORDS else int(token) if token.isdigit() and len(token) <= 3 else 0
    if not 1 <= servings <= 100:
        return "Choose 1 to 100 whole servings per dinner.", memory, [], "local"
    diets = [tag for tag in ("vegetarian", "vegan", "gluten-free") if tag in q.replace("gluten free", "gluten-free")]
    recipes = [r for r in catalog.values() if r["category"] not in {"Dessert", "Snack", "Side Dish"}
               and all(tag in r["diet"] for tag in diets)]
    if len(recipes) < 3:
        return "There are fewer than three distinct dinner recipes matching those diet tags.", memory, [], "local"

    stock = {lot["id"]: dict(lot) for lot in pantry}
    start = today or date.today()
    planned, shopping = [], {}
    lines = [f"Three-day meal plan · one dinner per day · {servings} servings each"]
    for offset in range(3):
        day = start + timedelta(days=offset)
        matches = []
        for recipe in recipes:
            ratio = Fraction(servings, recipe["servings"])
            ingredients = [dict(i, quantity=scaled_quantity(i["quantity"], ratio)) for i in recipe["ingredients"]]
            matches.append(match_recipe(dict(recipe, ingredients=ingredients), stock.values(), day))
        best = max(matches, key=lambda r: (*rank_key(r), -len(r["pending"]), -len(r["missing"]), -r["prepMinutes"], -r["id"]))
        recipe = catalog[best["id"]]
        recipes.remove(recipe)
        plan = cook_plan(recipe, stock.values(), servings, day)
        for row in plan["ingredients"]:
            for use in row["lots"]:
                lot = stock[use["id"]]
                lot["quantity"] = Fraction(str(lot["quantity"])) - Fraction(use["take"])
        planned.append(recipe)
        lines.append(f"Day {offset + 1} ({day.isoformat()}) · {recipe['name']} · listed time {recipe['prepMinutes']} min")
        if best["ready"]:
            lines.append("Covered by your remaining pantry.")
        if best["missing"]:
            lines.append("To buy: " + ", ".join(f"{i['quantity']} {i['name']}" for i in best["missing"]))
        for item in best["missing"]:
            amount, unit = item["quantity"].split(" ", 1)
            base, _, form = unit.partition(" ")
            dimension, factor = UNITS.get(base, (base, 1))
            key = (item["name"], dimension, form)
            total, first_unit, first_factor = shopping.get(key, (0, unit, factor))
            shopping[key] = total + Fraction(amount) * factor, first_unit, first_factor
        for item in best["pending"]:
            lines.append(f"Check {item['name']}: recipe needs {item['quantity']}; recorded stock: {item['available']}.")
    if shopping:
        lines.append(SHOPPING_HEADING)
        for (name, _, _), (total, unit, factor) in sorted(shopping.items()):
            lines.append(f"- {name}: {display_amount(total / factor)} {unit}")
    return "\n".join(lines), {"ids": [r["id"] for r in planned], "planServings": servings}, [], "local"

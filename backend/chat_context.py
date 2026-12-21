"""Resolve recipe references against the last list displayed in chat."""
import re
from fractions import Fraction


WORDS = "zero one two three four five six seven eight nine ten eleven twelve".split()
NUMBER = r"(?:-?\d+(?:\.\d+)?|" + "|".join(WORDS) + ")"
ORDINALS = "first second third fourth fifth sixth seventh eighth ninth tenth".split()
POSITION = re.compile(r"\b(" + "|".join(ORDINALS) +
                      r")\b|\b(\d+)(?:st|nd|rd|th)\b|(?:\b(?:option|recipe|number)\s*#?\s*|#)(\d+)\b")
SERVINGS = re.compile(r"\b(?:for|serves?|servings?\s+(?:to|of)|portions?\s+(?:to|of)|scale\s+to)\s+("
                      + NUMBER + r")\b|\b(" + NUMBER + r")\s+(?:servings?|portions?|people|persons?)\b")


def new_list(recipes):
    return {"ids": [r["id"] for r in recipes], "selected": None}


def scaled_quantity(quantity, ratio):
    if ratio == 1:
        return quantity
    value = "1 pinch" if quantity == "a pinch" else quantity
    match = re.fullmatch(r"(\d+(?:/\d+|\.\d+)?)(.*)", value)
    if not match:
        return quantity
    amount = Fraction(match[1]) * ratio
    suffix = match[2].split()
    for single, plural in [("cup", "cups"), ("bunch", "bunches"), ("pinch", "pinches"),
                           ("clove", "cloves"), ("litre", "litres")]:
        if suffix and suffix[0] in (single, plural):
            suffix[0] = single if amount <= 1 else plural
            break
    return " ".join([str(amount), *suffix])


def follow_up(question, memory, catalog):
    """Return (answer, updated memory), or None for a new retrieval."""
    q = question.lower().strip().rstrip("?.!")
    choices = [catalog[i] for i in memory.get("ids", []) if i in catalog]
    position = POSITION.search(q)
    if memory.get("awaitChoice") and q.isdigit():
        position = POSITION.search("#" + q)
    count = SERVINGS.search(q)
    number = next((n for n in count.groups() if n), None) if count else None
    if memory.get("awaitCount") and re.fullmatch(NUMBER, q):
        number = q
    change = re.search(r"\b(?:change|adjust|scale|switch) (?:it |that )?to (" + NUMBER + r")\b", q)
    if change and number is None:
        number = change[1]
    steps = re.search(r"\b(steps?|instructions?|method|how (?:do i|to) (?:make|cook|prepare))\b", q)
    resize = re.search(r"\b(servings?|portions?|double|halve|half)\b", q)
    if resize and number is None:
        target = re.search(r"\bto (" + NUMBER + r")\b", q)
        if target:
            number = target[1]
    if re.search(r"\b(suggest|recommend|ideas|find|what can i (?:cook|make))\b", q) and not position:
        return None
    if not (steps or resize or position or number or memory.get("awaitChoice")):
        return None

    selected = None
    if position:
        word, ordinal, index = position.groups()
        n = ORDINALS.index(word) + 1 if word else int((ordinal or index)[:8])
        if not 1 <= n <= len(choices):
            return ("Choose one of these recipes: " + menu(choices) if choices else
                    "Ask me for recipe suggestions first, then choose one by number.", memory)
        selected = choices[n - 1]
    else:
        # Prefer the longest matching title (e.g. Hakka Noodles before Noodles).
        for recipe in sorted(catalog.values(), key=lambda r: -len(r["name"])):
            names = re.split(r"\s*[()]\s*", recipe["name"].lower())
            if any(re.search(r"\b" + re.escape(name) + r"\b", q) for name in names if name):
                selected = recipe
                break
        if selected is None:
            selected = catalog.get(memory.get("selected"))
        if selected is None and len(choices) == 1:
            selected = choices[0]

    servings = None
    if number is not None:
        if number in WORDS:
            servings = WORDS.index(number)
        elif number.isdigit() and len(number) <= 3:
            servings = int(number)
        if not servings or servings > 100:
            return "Choose a whole number of servings from 1 to 100.", memory
    if selected is None:
        if not choices:
            return ("Which recipe would you like to cook? Ask for suggestions or give me its name.",
                    {**memory, "awaitChoice": True, "requestedServings": servings})
        return ("Which recipe should I use? " + menu(choices),
                {**memory, "awaitChoice": True, "requestedServings": servings})
    same = selected["id"] == memory.get("selected")
    base = selected["servings"]
    current = memory.get("servings", base) if same else base
    servings = servings or memory.get("requestedServings")
    if servings is None and resize:
        if "double" in q:
            servings = current * 2
        elif "halve" in q or "half" in q:
            servings = Fraction(current, 2)
        else:
            return (f"How many servings of {selected['name']} would you like? Currently it serves {current}.",
                    {**memory, "selected": selected["id"], "servings": current, "awaitCount": True})
    servings = servings or current
    if int(servings) != servings or not 1 <= servings <= 100:
        return "Choose a whole number of servings from 1 to 100.", {**memory, "selected": selected["id"], "awaitCount": True}
    servings = int(servings)
    ratio = Fraction(servings, base)
    ingredients = [f"- {i['name']}: {scaled_quantity(i['quantity'], ratio)}" for i in selected["ingredients"]]
    instructions = []
    for n, step in enumerate(selected["steps"], 1):
        step = re.sub(r"\b\d+(?:/\d+|\.\d+)?\s+(?:cups?|tbsp|tsp|ml|grams?|g|kg|litres?)\b",
                      lambda m: scaled_quantity(m[0], ratio), step)
        instructions.append(f"{n}. {step}")
    answer = (f"**{selected['name']} · {servings} serving{'s' if servings != 1 else ''}**\n\n"
              + "\n".join(ingredients) + "\n\n**Steps**\n" + "\n".join(instructions))
    return answer, {"ids": memory.get("ids", []), "selected": selected["id"], "servings": servings}


def menu(recipes):
    return " · ".join(f"{n}. {r['name']}" for n, r in enumerate(recipes, 1))

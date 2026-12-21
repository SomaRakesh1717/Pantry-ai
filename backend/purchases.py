"""Validate the purchase details shared by the local and account-based apps."""
import re
from datetime import date
from fractions import Fraction


def purchase_details(name, requested_amount, body):
    amount = str(body.get("quantity", "")).strip()
    if not re.fullmatch(r"(?:\d{1,15}(?:\.\d{1,15}|/\d{1,15})?|\.\d{1,15})", amount):
        raise ValueError("Enter a positive purchased quantity, such as 150 or 1/2.")
    try:
        quantity = Fraction(amount)
    except ZeroDivisionError:
        raise ValueError("The quantity cannot have a zero denominator.") from None
    if not 0 < quantity <= 100000:
        raise ValueError("Purchased quantity must be greater than zero and at most 100000.")
    unit = body.get("unit")
    if not isinstance(unit, str) or not 1 <= len(unit.strip()) <= 30:
        raise ValueError("Enter the unit you purchased.")
    if len(amount + " " + unit.strip()) > 50:
        raise ValueError("Shorten the quantity or unit to fit the shopping list.")
    location = body.get("location")
    if location not in ("Pantry", "Fridge", "Freezer", "Counter"):
        raise ValueError("Choose a storage location.")
    if "expiryDate" not in body:
        raise ValueError("Enter an expiry date or choose 'I don't know'.")
    expiry = body["expiryDate"]
    if expiry is not None:
        try:
            expiry = date.fromisoformat(expiry)
        except (ValueError, TypeError):
            raise ValueError("Enter a valid expiry date or choose 'I don't know'.") from None
    # Recipe shortages can specify prepared stock, e.g. "1 cup cooked" chickpeas.
    form = re.fullmatch(r"\d+(?:[./]\d+)?\s+[a-z]+ (cooked|sprouted|juice)", requested_amount.lower())
    if form:
        name = f"{name} juice" if form[1] == "juice" else f"{form[1]} {name}"
    return dict(name=name, quantity=float(quantity), unit=unit.strip(), location=location, expiry_date=expiry)

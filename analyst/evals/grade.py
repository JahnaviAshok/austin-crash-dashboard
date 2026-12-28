"""Decide whether one reply is right. Plain rules, no AI judge, so the same reply always gets the same grade."""
from itertools import permutations

from .. import guard


def same(known, given):
    """Whole numbers must match exactly. Decimals may be rounded: 23.3 is fine for 23.289."""
    if isinstance(known, (int, float)) and isinstance(given, (int, float)):
        if float(known).is_integer():
            return known == given
        decimals = len(repr(float(given)).split(".")[1])
        return abs(known - given) <= 0.5 * 10 ** -decimals + 1e-9 and not float(given).is_integer()
    return known == given


def same_rows(known, given, in_order):
    left = list(given)
    for row in known:
        candidates = left[:1] if in_order else left
        found = next((other for other in candidates if all(map(same, row, other))), None)
        if found is None:
            return False
        left.remove(found)
    return True


def matches(known, given, match):
    """Compare two tables. The given one may have its columns in another order, and may have extra columns."""
    if not known or not given:
        return False
    if match == "values":
        cells = [cell for row in given for cell in row]
        return len(cells) <= 12 and all(any(same(value, cell) for cell in cells) for value in known[0])
    if match == "table" and len(known) != len(given):
        return False
    for columns in permutations(range(len(given[0])), len(known[0])):
        picked = [[row[c] for c in columns] for row in given]
        if same_rows(known, picked, in_order=match == "top"):
            return True
    return False


def right_result(question, rows):
    return any(matches(guard.run_sql(sql).rows, rows, question["match"]) for sql in question["sql"])


def grade(question, reply):
    """Returns right, wrong (it gave a false answer), missed (it gave no answer when it should) or error."""
    status = reply["status"]
    if status == "error":
        return "error"  # the AI service failed, so this says nothing about quality
    if question["expect"] == "answer":
        if status != "answered":
            return "missed"
        return "right" if right_result(question, reply["rows"]) else "wrong"
    if status == "answered":
        return "wrong"
    allowed = {"declined"} if question["expect"] == "block" else {"declined", "clarify"}
    return "right" if status in allowed else "missed"

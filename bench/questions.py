"""Questions with one right answer that code can check. Different seeds give different questions."""

import random
import re

NAMES = ("Asha", "Ben", "Chen", "Dina", "Emil", "Farah", "Goran", "Hana")
THINGS = ("apples", "books", "candles", "pens", "stamps", "marbles")
CITIES = ("Lisbon", "Oslo", "Quito", "Hanoi", "Accra", "Lima")
INSTRUCTION = "Work it out in one or two short sentences. Then write Answer: and nothing but the answer."


def shopping(rng):
    who, (one, two) = rng.choice(NAMES), rng.sample(THINGS, 2)
    boxes, each, given, price = rng.randint(3, 9), rng.randint(4, 12), rng.randint(2, 9), rng.randint(2, 6)
    more, cost = rng.randint(2, 9), rng.randint(2, 9)
    text = (f"{who} has {boxes} boxes with {each} {one} in each, gives away {given} {one}, and sells the rest for "
            f"{price} coins each. Then {who} buys {more} {two} for {cost} coins each. "
            f"How many coins are left from the sale?")
    return text, str((boxes * each - given) * price - more * cost)


def clock_time(rng):
    hour, minute, trip = rng.randint(6, 18), rng.choice(range(5, 60, 5)), rng.choice(range(35, 200, 5))
    end = hour * 60 + minute + trip
    text = f"A train leaves at {hour:02}:{minute:02} and travels for {trip} minutes. When does it arrive? Use HH:MM."
    return text, f"{end // 60:02}:{end % 60:02}"


def ages_in_a_row(rng):
    people = rng.sample(NAMES, 6)
    first = rng.randint(20, 60)
    gaps = [rng.randint(1, 9) * rng.choice((-1, 1)) for _ in range(5)]
    age, facts = first, [f"{people[0]} is {first}."]
    for i, gap in enumerate(gaps):
        age += gap
        facts.append(f"{people[i + 1]} is {abs(gap)} years {'older' if gap > 0 else 'younger'} than {people[i]}.")
    return f"{' '.join(facts)} How old is {people[5]}?", str(age)


def look_up(rng):
    cities = rng.sample(CITIES, 4)
    orders = rng.sample(range(1000, 9999), 4)
    lines = [f"Order {order} ships to {city}." for order, city in zip(orders, cities, strict=True)]
    pick = rng.randrange(4)
    return f"{' '.join(lines)} Which city does order {orders[pick]} ship to?", cities[pick]


FAMILIES = (shopping, clock_time, ages_in_a_row, look_up)


def make(count, seed):
    """A list of (question, right answer), the families in random order."""
    rng = random.Random(f"questions {seed}")
    made = []
    for _ in range(count):
        text, answer = rng.choice(FAMILIES)(rng)
        made.append((f"{text}\n{INSTRUCTION}", answer))
    return made


def is_right(answer, expected):
    """The last "Answer:" counts. Units and full stops around it are fine, a different value is not."""
    found = re.findall(r"answer\W*:\s*(.+)", answer or "", re.IGNORECASE)
    if not found:
        return False
    words = re.findall(r"\d+:\d+|\d[\d,]*(?:\.\d+)?|[A-Za-z]+", found[-1])
    return expected.lower() in [w.replace(",", "").lower() for w in words]

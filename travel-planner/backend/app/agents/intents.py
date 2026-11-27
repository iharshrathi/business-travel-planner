"""Rule-based understanding of chat messages (used when no LLM key is configured, or the LLM fails).

It recognises the changes a business traveller commonly asks for: budget, dates, travellers,
adding a city, replacing an attraction, booking, and questions. One message may hold several requests.
"""
import calendar
import re
from datetime import date

from ..domain import Intent

MONTHS = {name.lower(): i for i, name in enumerate(calendar.month_name) if name}
MONTHS.update({name.lower(): i for i, name in enumerate(calendar.month_abbr) if name})
NUMBER_WORDS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6}
PEOPLE = r"(?:travell?ers?|people|colleagues|passengers|persons|team members)"
VERBS = "reduce|cut|lower|decrease|increase|add|replace|change|set|make|move|shift|remove|drop|swap|book|push"
NOT_A_CITY = {"a", "an", "the", "one", "two", "more", "another", "extra", "some", "my", "our", "it", "this", "that"}


def split_clauses(message: str) -> list[str]:
    parts = re.split(rf";|\.\s+|\s+and\s+(?=(?:{VERBS})\b)|\s+then\s+(?=(?:{VERBS})\b)", message.strip())
    return [p.strip(" .") for p in parts if p and p.strip(" .")]


def _num(text: str) -> int:
    return NUMBER_WORDS.get(text.lower()) or int(text)


def find_dates(text: str) -> list[date]:
    """Dates written as 2026-12-10, 10 Dec 2026 or Dec 10, 2026 - in order of appearance."""
    patterns = [
        (r"\b(\d{4})-(\d{2})-(\d{2})\b", lambda m: (int(m[1]), int(m[2]), int(m[3]))),
        (r"\b(\d{1,2})(?:st|nd|rd|th)?\s+([A-Za-z]{3,9})\.?,?\s+(\d{4})\b",
         lambda m: (int(m[3]), MONTHS.get(m[2].lower(), 0), int(m[1]))),
        (r"\b([A-Za-z]{3,9})\.?\s+(\d{1,2})(?:st|nd|rd|th)?,?\s+(\d{4})\b",
         lambda m: (int(m[3]), MONTHS.get(m[1].lower(), 0), int(m[2]))),
    ]
    found = []
    for pattern, to_ymd in patterns:
        for m in re.finditer(pattern, text):
            y, mo, d = to_ymd(m)
            try:
                found.append((m.start(), date(y, mo, d)))
            except ValueError:
                continue
    return [d for _, d in sorted(found)]


def _clean_name(text: str) -> str:
    return text.strip(" '\"“”.,!?").removeprefix("the ").removeprefix("The ").strip()


def parse_clause(text: str) -> Intent:
    low = text.lower()

    if re.search(r"\b(?:book|reserve|purchase|buy|confirm the booking|pay for)\b", low):
        return Intent(type="request_booking")

    # --- travellers
    m = re.search(rf"\b(?:add|include|bring)\s+(\d+|one|two|three|four|five)\s+(?:more\s+|extra\s+|additional\s+)?{PEOPLE}", low)
    if m:
        return Intent(type="change_travellers", travellers_delta=_num(m[1]))
    m = re.search(rf"\b(\d+|one|two|three|four|five)\s+(?:more|extra|additional)\s+{PEOPLE}", low)
    if m:
        return Intent(type="change_travellers", travellers_delta=_num(m[1]))
    m = re.search(rf"\b(?:remove|drop|cancel)\s+(\d+|one|two|three)\s+{PEOPLE}", low)
    if m:
        return Intent(type="change_travellers", travellers_delta=-_num(m[1]))
    m = re.search(rf"\b(?:change|make|set|update|now|we are|we're|there (?:will be|are)|for)\b.*?(\d+)\s+{PEOPLE}", low)
    if m:
        return Intent(type="change_travellers", travellers=int(m[1]))

    # --- replace / remove / add an attraction
    m = re.search(r"\b(?:replace|swap)\s+(?P<old>.+?)\s+(?:with|for|by)\s+(?P<new>.+?)$", text, re.I)
    if m and not re.search(r"budget|travell|date", m["old"], re.I):
        return Intent(type="replace_place", old_place=_clean_name(m["old"]), new_place=_clean_name(m["new"]))
    m = re.search(r"\b(?:remove|drop|skip|cancel|delete)\s+(?P<old>.+?)(?:\s+(?:from|in)\s+(?:the\s+|my\s+)?(?:trip|plan|itinerary|schedule).*)?$", text, re.I)
    if m and not re.search(r"budget|travell|people|date|night|destination|\d", m["old"], re.I):
        return Intent(type="replace_place", old_place=_clean_name(m["old"]))
    m = re.search(r"\badd\s+(?P<new>.+?)\s+(?:to|on|in)\s+(?:the\s+)?(?:day\s*\d+|itinerary|plan|schedule)", text, re.I)
    if m:
        return Intent(type="replace_place", new_place=_clean_name(m["new"]))

    # --- dates
    if re.search(r"\b(?:dates?|move|shift|push|postpone|delay|reschedule|bring forward)\b", low):
        dates = find_dates(text)
        if len(dates) >= 2:
            return Intent(type="change_dates", start_date=dates[0], end_date=dates[1])
        if len(dates) == 1 and re.search(r"start|begin|leave|depart|from", low):
            return Intent(type="change_dates", start_date=dates[0])
        m = re.search(r"(\d+)\s+(day|week)s?\s+(earlier|sooner|before)", low) or re.search(r"(?:earlier|sooner|forward)\s+by\s+(\d+)\s+(day|week)", low)
        if m:
            return Intent(type="change_dates", shift_days=-int(m[1]) * (7 if "week" in m[0] else 1))
        m = re.search(r"by\s+(\d+)\s+(day|week)s?", low) or re.search(r"(\d+)\s+(day|week)s?\s+(?:later|after)", low)
        if m:
            return Intent(type="change_dates", shift_days=int(m[1]) * (7 if m[2] == "week" else 1))

    # --- budget
    if "budget" in low or re.search(r"cheaper|cut costs?|save money|spend less|lower the cost|reduce the cost", low):
        pct = re.search(r"(\d+(?:\.\d+)?)\s*(?:%|percent|per cent)", low)
        amount = re.search(r"\b(to|by|of|at|is)\s*(?:usd\s*)?[$£€]?\s*(\d[\d,]*(?:\.\d+)?)\s*(k)?\b(?!\s*(?:%|percent))", low)
        down = bool(re.search(r"reduce|cut|lower|decrease|trim|cheaper|less|save", low))
        up = bool(re.search(r"increase|raise|boost|more|extra", low))
        if pct:
            return Intent(type="change_budget", budget_mode="reduce_percent" if down or not up else "increase_percent", value=float(pct[1]))
        if amount:
            value = float(amount[2].replace(",", "")) * (1000 if amount[3] else 1)
            if amount[1] == "by":
                return Intent(type="change_budget", budget_mode="reduce_amount" if down or not up else "increase_amount", value=value)
            return Intent(type="change_budget", budget_mode="set", value=value)
        if down or "cheaper" in low:
            return Intent(type="change_budget", budget_mode="reduce_percent", value=10.0)  # default: 10 percent

    # --- add a destination
    m = re.search(r"\b(?:add|include|visit|extend (?:the trip )?to|also go to|also visit|stop in|go to)\s+"
                  r"(?:another destination[:,\s-]*|a stop in\s+|stopover in\s+)?(?P<city>[A-Za-z][A-Za-z .'-]{1,40}?)"
                  r"(?:\s+(?:to|for|in|as|on|after|before)\b.*)?$", text, re.I)
    if m:
        city = m["city"].strip()
        if city.split()[0].lower() not in NOT_A_CITY and not re.search(r"\d|night|day|meeting|traveller|budget", city, re.I):
            return Intent(type="add_destination", city=city)
    if re.search(r"another destination|add a (?:city|stop)", low):
        return Intent(type="unknown")  # they did not say which city

    if text.endswith("?") or re.match(r"(?:what|why|how|when|where|which|who|is|are|can|could|does|do|will|should)\b", low):
        return Intent(type="ask_question", question=text)
    return Intent(type="unknown")


def parse_message(message: str) -> list[Intent]:
    return [parse_clause(c) for c in split_clauses(message)] or [Intent(type="unknown")]

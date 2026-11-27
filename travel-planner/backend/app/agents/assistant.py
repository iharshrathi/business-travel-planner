"""Conversational Travel Assistant Agent.

It reads a chat message and decides what to do:
  * a change request -> update the EXISTING trip context and say which stage the workflow must restart from
    (so a budget change does not redo flight searches, and replacing an attraction only touches that day)
  * a question       -> answer it from the plan or the knowledge base (RAG), no replanning
  * a booking wish   -> flag it so the service creates an approval request (nothing is ever booked here)
"""
import re
from datetime import date, timedelta

from pydantic import ValidationError

from ..domain import AssistantOutput, Intent, IntentList, KnowledgeSnippet, TripRequirements, normalise_city
from ..harness.context import AgentContext
from ..llm import LLMError
from .intents import parse_message

STAGES = ["research", "compare", "budget", "itinerary"]  # the order the workflow runs in
HELP = ("I can change the budget, dates or number of travellers, add a city, replace an attraction, "
        "answer policy or destination questions, or prepare a booking request for your approval.")


# ---------------------------------------------------------------- understanding the message
def parse_intents(message: str, req: TripRequirements, history: list, ctx: AgentContext) -> list[Intent]:
    if ctx.run.llm.enabled:
        recent = "\n".join(f"{m['role']}: {m['content']}" for m in history[-6:])
        prompt = (
            f"Today is {date.today()}. Current trip: {req.model_dump_json(include={'origin', 'destinations', 'start_date', 'end_date', 'travellers', 'budget_total'})}.\n"
            f"Recent conversation:\n{recent}\nUser message: {message}\n"
            "Extract the changes the user wants as intents. Types: change_budget (budget_mode: set|reduce_percent|reduce_amount|"
            "increase_percent|increase_amount, value), add_destination (city), replace_place (old_place, new_place), "
            "change_dates (start_date, end_date as ISO, or shift_days), change_travellers (travellers or travellers_delta), "
            "ask_question (question), request_booking, unknown.")
        try:
            intents = ctx.run.llm.json(prompt, IntentList).intents
            ctx.span.llm_events.append("llm:intents")
            return intents
        except LLMError as exc:
            ctx.span.llm_events.append(f"fallback:{exc}")
    return parse_message(message)


# ---------------------------------------------------------------- applying changes
def _earliest(current: str | None, stage: str) -> str:
    return stage if current is None else min(current, stage, key=STAGES.index)


def apply_intents(req: TripRequirements, intents: list[Intent], today: date | None = None):
    """Returns (new_requirements, start_from, edits, changes, problems, booking, questions)."""
    today = today or date.today()
    data = req.model_dump(mode="python")
    start_from, booking = None, False
    edits: dict = {"remove_places": [], "add_places": []}
    changes, problems, questions = [], [], []

    for it in intents:
        if it.type == "change_budget" and it.value is not None:
            old, v = data["budget_total"], it.value
            new = {"set": v, "reduce_percent": old * (1 - v / 100), "reduce_amount": old - v,
                   "increase_percent": old * (1 + v / 100), "increase_amount": old + v}[it.budget_mode or "set"]
            if new <= 0:
                problems.append("The budget must stay above zero.")
                continue
            data["budget_total"] = round(new, 2)
            changes.append(f"budget changed from ${old:,.0f} to ${new:,.0f}")
            start_from = _earliest(start_from, "budget")

        elif it.type == "add_destination" and it.city:
            city = normalise_city(it.city)
            if city in data["destinations"]:
                problems.append(f"{city} is already on the trip.")
            elif len(data["destinations"]) >= 4:
                problems.append("A trip can have at most 4 destinations.")
            else:
                data["destinations"].append(city)
                changes.append(f"added {city} to the trip")
                while (data["end_date"] - data["start_date"]).days < len(data["destinations"]):
                    data["end_date"] += timedelta(days=1)
                    changes.append("extended the trip by one night so every city gets at least one night")
                start_from = _earliest(start_from, "research")

        elif it.type == "change_dates":
            old_start, old_end = data["start_date"], data["end_date"]
            if it.start_date and it.end_date:
                new_start, new_end = it.start_date, it.end_date
            elif it.start_date:
                new_start, new_end = it.start_date, it.start_date + (old_end - old_start)
            elif it.shift_days:
                new_start, new_end = old_start + timedelta(days=it.shift_days), old_end + timedelta(days=it.shift_days)
            else:
                problems.append("Please give the new dates, for example 'change the dates to 2026-12-10 - 2026-12-14'.")
                continue
            if new_start < today:
                problems.append("The new start date is in the past.")
                continue
            if new_end - new_start == old_end - old_start:  # same length: keep meetings on the same relative days
                for m in data["meetings"]:
                    m["day"] += new_start - old_start
            data["start_date"], data["end_date"] = new_start, new_end
            changes.append(f"dates changed to {new_start} - {new_end}")
            start_from = _earliest(start_from, "research")

        elif it.type == "change_travellers":
            new = it.travellers if it.travellers is not None else data["travellers"] + (it.travellers_delta or 0)
            if not 1 <= new <= 20:
                problems.append("The number of travellers must be between 1 and 20.")
                continue
            changes.append(f"travellers changed from {data['travellers']} to {new}")
            data["travellers"] = new
            start_from = _earliest(start_from, "compare")

        elif it.type == "replace_place" and (it.old_place or it.new_place):
            if it.old_place:
                data["avoid_places"].append(it.old_place)
                data["must_visit"] = [p for p in data["must_visit"] if p.lower() != it.old_place.lower()]
                edits["remove_places"].append(it.old_place)
            if it.new_place:
                data["must_visit"].append(it.new_place)
                data["avoid_places"] = [p for p in data["avoid_places"] if p.lower() != it.new_place.lower()]
                edits["add_places"].append(it.new_place)
            changes.append(f"replaced {it.old_place} with {it.new_place}" if it.old_place and it.new_place
                           else f"removed {it.old_place}" if it.old_place else f"added {it.new_place}")
            start_from = _earliest(start_from, "itinerary")

        elif it.type == "request_booking":
            booking = True
        elif it.type == "ask_question" and it.question:
            questions.append(it.question)
        else:
            problems.append(HELP)

    try:
        new_req = TripRequirements(**data)
    except ValidationError as exc:
        message = exc.errors()[0]["msg"].removeprefix("Value error, ")
        return req, None, {}, [], [f"I could not apply that: {message}."], booking, questions
    return new_req, start_from, edits, changes, problems, booking, questions


# ---------------------------------------------------------------- answering questions
def answer_question(question: str, req: TripRequirements, state: dict, ctx: AgentContext) -> str:
    low = question.lower()
    validation, budget, options = state.get("validation"), state.get("budget"), state.get("options")
    sample = bool(validation and any(i["code"] == "SAMPLE_DATA" for i in validation["issues"]))
    note = " These are sample prices, not live availability." if sample else ""

    if validation and re.search(r"how much|cost|total|expens|price|spend|over budget", low):
        e = validation["expenses"]
        return (f"The estimated total is ${e['total']:,.2f} against a budget of ${req.budget_total:,.2f}: flights ${e['flights']:,.2f}, "
                f"hotels ${e['lodging']:,.2f}, meals and local transport ${e['meals'] + e['local_transport']:,.2f}, "
                f"transfers ${e['transfers']:,.2f}, activities ${e['activities']:,.2f}.{note}")
    if budget and options and re.search(r"\bwhy\b|explain|recommend|chose|picked", low):
        out = next(f for f in options["outbound"] if f["id"] == budget["selection"]["outbound_id"])
        hotels = [h for c, hid in budget["selection"]["hotels"].items() for h in options["hotels"][c] if h["id"] == hid]
        return (f"{budget['explanation']} Outbound flight: {out['why']} Hotel: "
                + "; ".join(f"{h['name']} ({h['why']})" for h in hotels) + note)

    destination = next((d for d in req.destinations if d.lower() in low), None)
    hits = [KnowledgeSnippet(**k) for k in ctx.call("retrieve_knowledge", {
        "query": question, "top_k": 2, "destination": destination}).data]
    if not hits and destination:  # nothing specific to that city: try the general documents
        hits = [KnowledgeSnippet(**k) for k in ctx.call("retrieve_knowledge", {"query": question, "top_k": 2}).data]
    hits = [h for h in hits if h.score >= 0.6 * hits[0].score] if hits else hits  # drop weak extras
    if not hits:
        return "I don't have verified information on that. " + HELP
    facts = " ".join(h.text for h in hits)
    cite = "; ".join(f"{h.doc} / {h.section}" for h in hits)
    answer = ctx.write_text(f"Answer the traveller's question using only these facts. Question: {question}\nFacts: {facts}",
                            hits[0].text.split(": ", 1)[-1])
    return f"{answer}\n(From the curated knowledge base, not live data. Source: {cite})"


# ---------------------------------------------------------------- the agent
def run(state: dict, ctx: AgentContext) -> AssistantOutput:
    req = TripRequirements(**state["requirements"])
    message = state["message"]
    intents = parse_intents(message, req, state.get("history", []), ctx)
    new_req, start_from, edits, changes, problems, booking, questions = apply_intents(req, intents)

    lines = []
    if changes:
        lines.append("Updated your trip: " + "; ".join(changes) + ".")
    lines += [answer_question(q, new_req, state, ctx) for q in questions]
    if booking:
        lines.append("I have prepared a booking request for your approval. Nothing is booked or paid until you approve it "
                     "in the Approvals tab.")
    lines += list(dict.fromkeys(problems))
    if not lines:
        lines.append(HELP)
    return AssistantOutput(requirements=new_req.model_dump(mode="json"), start_from=start_from, edits=edits,
                           changes=changes, reply=" ".join(lines), booking_requested=booking,
                           intents=[i.type for i in intents])

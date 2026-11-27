"""Itinerary Planning Agent: builds the day-by-day schedule.

Rules it follows (all plain code, easy to read and test):
  * fixed meetings and flights are never moved - activities are planned around them
  * a place is only scheduled inside its opening hours, never on a day it is closed
  * travel time between places (maps tool) is added before each activity
  * the number of activities per day follows the traveller's pace
  * paid activities stop when the activity budget (from the Budget agent) is used up
  * rainy days prefer indoor places; interests and "must visit" wishes score higher
  * when replanning, places from the previous plan get a bonus so the plan stays stable
"""
from datetime import date

from ..domain import (BudgetPlan, ComparisonOutput, ItineraryBlock, ItineraryDay, ItineraryPlan, Place,
                      ResearchOutput, TripRequirements, WeatherDay, fmt_hhmm, parse_hhmm)
from ..harness.context import AgentContext
from ..harness.errors import InvalidInput
from ..planning_utils import stays, trip_days
from ..tools.catalogue import haversine_km

PACE_COUNT = {"relaxed": 2, "balanced": 3, "packed": 4}
DAY_START, DAY_END = 9 * 60, 19 * 60
LUNCH = (12 * 60 + 30, 13 * 60 + 30)
ARRIVAL_BUFFER = 120  # minutes after landing before we plan anything
DEPARTURE_BUFFER = 180  # minutes to be at the airport before departure
MIN_SLOT = 120  # a day needs this many free minutes per planned activity
KM_PENALTY = 0.4  # score points lost per km of travel, so nearby places are preferred


def _find(items: list, item_id: str, what: str):
    for item in items:
        if item.id == item_id:
            return item
    raise InvalidInput(f"selected {what} '{item_id}' is not in the options list")


def match_place(name: str, places: list[Place]) -> Place | None:
    """Find a place by a loose name match ('tower of london' -> 'Tower of London')."""
    wanted = name.lower().strip().removeprefix("the ").strip()
    for p in places:
        if p.name.lower() == wanted:
            return p
    for p in places:
        pname = p.name.lower()
        if wanted and (wanted in pname or pname in wanted):
            return p
    return None


class Planner:
    def __init__(self, req: TripRequirements, research: ResearchOutput, options: ComparisonOutput,
                 budget: BudgetPlan, ctx: AgentContext, activity_cap: float):
        self.req, self.ctx, self.cap = req, ctx, activity_cap
        self.options = options
        self.stay_list = stays(req)
        self.days = trip_days(req)
        self.places = {b.city: b.places for b in research.destinations}
        self.weather: dict[tuple, WeatherDay] = {(b.city, w.date): w for b in research.destinations for w in b.weather}
        self.out = _find(options.outbound, budget.selection.outbound_id, "outbound flight")
        self.inn = _find(options.inbound, budget.selection.inbound_id, "return flight")
        self.hotels = {c: _find(options.hotels[c], hid, "hotel") for c, hid in budget.selection.hotels.items()}
        self.used: set[str] = set()
        self.spent = 0.0
        self.notes: list[str] = []
        self._travel_cache: dict = {}

    # ------------------------------------------------------------ whole plan
    def plan(self, previous: ItineraryPlan | None, edits: dict) -> ItineraryPlan:
        all_places = [p for plist in self.places.values() for p in plist]
        avoid = {p.id for n in self.req.avoid_places if (p := match_place(n, all_places))}
        must = {p.id for n in self.req.must_visit if (p := match_place(n, all_places))}
        for name in self.req.must_visit:
            if not match_place(name, all_places):
                self.notes.append(f"Edit: I could not find '{name}' in the place list, so I chose other options.")
        self.avoid, self.must = avoid, must

        prev_days = {d.date: d for d in previous.days} if previous else {}
        removed = {p.id for n in edits.get("remove_places", []) if (p := match_place(n, all_places))}
        affected = {d.date for d in (previous.days if previous else []) for b in d.blocks
                    if b.kind == "activity" and b.place_id in removed}
        # A single replaced attraction only changes its own day; every other day is kept as it was.
        locked = (set(prev_days) & {d for d in self.days}) - affected if affected else set()

        prefer_by_index = [[b.place_id for b in d.blocks if b.kind == "activity"] for d in previous.days] if previous else []
        for day in self.days:
            if day in locked:
                for b in prev_days[day].blocks:
                    if b.kind == "activity" and b.place_id:
                        self.used.add(b.place_id)
                        self.spent += b.cost

        for name in self.req.must_visit:
            place = match_place(name, all_places)
            if place and place.id in self.used:
                self.notes.append(f"Edit: {place.name} is already in your plan.")
        result = []
        for index, day in enumerate(self.days):
            if day in locked:
                result.append(prev_days[day])
                continue
            preferred = set(prefer_by_index[index]) if index < len(prefer_by_index) else set()
            result.append(self.build_day(index, day, preferred - avoid))

        if any(p.source == "mock" for p in all_places):
            self.notes.append("Places and opening hours are SAMPLE data. Confirm them before relying on this plan.")
        return ItineraryPlan(days=result, activities_cost=round(self.spent, 2), notes=self.notes)

    # ------------------------------------------------------------ one day
    def build_day(self, index: int, day: date, preferred: set[str]) -> ItineraryDay:
        req = self.req
        city = next((s.city for s in self.stay_list if s.check_in <= day < s.check_out), self.stay_list[-1].city)
        stay = next(s for s in self.stay_list if s.city == city)
        hotel = self.hotels[city]
        blocks: list[ItineraryBlock] = []
        notes: list[str] = []
        start, end = DAY_START, DAY_END

        if index == 0:  # outbound flight
            blocks.append(self._flight_block(self.out, day))
            arrives = date.fromisoformat(self.out.arrive[:10])
            start = max(start, parse_hhmm(self.out.arrive[11:16]) + ARRIVAL_BUFFER) if arrives == day else end
        if index == len(self.days) - 1:  # return flight
            blocks.append(self._flight_block(self.inn, day))
            end = min(end, parse_hhmm(self.inn.depart[11:16]) - DEPARTURE_BUFFER)
        if day == stay.check_in and index > 0:  # moving on from the previous city
            prev_city = self.req.destinations[self.req.destinations.index(city) - 1]
            leg = next((t for t in self.options.transfers if t.from_city == prev_city and t.to_city == city), None)
            if leg:
                blocks.append(ItineraryBlock(
                    kind="transfer", start=fmt_hhmm(DAY_START), end=fmt_hhmm(DAY_START + leg.duration_min),
                    title=f"Travel {prev_city} to {city}", source=leg.source,
                    detail=f"About {leg.distance_km:.0f} km. Cost is included in the transport total (estimate)."))
                start = max(start, DAY_START + leg.duration_min + 30)

        busy = []
        for m in req.meetings:
            if m.day == day and (m.city is None or m.city == city):
                blocks.append(ItineraryBlock(kind="meeting", start=m.start, end=m.end, title=m.title, detail=city))
                busy.append((parse_hhmm(m.start), parse_hhmm(m.end)))
        if start <= LUNCH[0] and LUNCH[1] <= end and not any(s < LUNCH[1] and e > LUNCH[0] for s, e in busy):
            blocks.append(ItineraryBlock(kind="meal", start=fmt_hhmm(LUNCH[0]), end=fmt_hhmm(LUNCH[1]),
                                         title="Lunch", detail="Covered by the daily meal allowance."))
            busy.append(LUNCH)

        free = max(0, end - start - sum(max(0, min(e, end) - max(s, start)) for s, e in busy))
        quota = min(PACE_COUNT[req.preferences.pace], free // MIN_SLOT)
        chosen = self._schedule_activities(city, day, index, hotel, start, end, busy, quota, preferred, blocks)
        if chosen < quota:
            notes.append(f"Only {chosen} suitable place(s) were available for this day.")

        if day == stay.check_in:
            notes.append(f"Check in: {hotel.name}{self._stars(hotel)}, ${hotel.price_per_night:,.0f} per night "
                         f"({'sample data' if hotel.source == 'mock' else hotel.source}).")
        if day == stay.check_out or index == len(self.days) - 1:
            notes.append(f"Check out of {hotel.name}.")
        blocks.sort(key=lambda b: (b.start, b.end))
        weather = self.weather.get((city, day))
        text = f"{weather.summary}, {weather.temp_min_c:.0f} to {weather.temp_max_c:.0f} C, rain {weather.rain_probability}%" if weather else ""
        return ItineraryDay(day_number=index + 1, date=day, city=city, weather=text, blocks=blocks, notes=notes)

    @staticmethod
    def _stars(hotel) -> str:
        return f" ({hotel.stars}-star)" if hotel.stars else ""

    def _flight_block(self, flight, day: date) -> ItineraryBlock:
        lands_same_day = flight.arrive[:10] == flight.depart[:10]
        return ItineraryBlock(
            kind="flight", start=flight.depart[11:16], end=flight.arrive[11:16] if lands_same_day else "23:59",
            title=f"Flight {flight.origin} to {flight.destination} ({flight.airline})",
            detail=("Lands the next day. " if not lands_same_day else "") + f"{flight.stops} stop(s), cabin {flight.cabin}.",
            source=flight.source)

    # ------------------------------------------------------------ activities
    def _schedule_activities(self, city, day, index, hotel, start, end, busy, quota, preferred, blocks) -> int:
        req = self.req
        rainy = (w := self.weather.get((city, day))) is not None and w.rain_probability >= 60
        interests = {i.lower() for i in req.preferences.interests}
        pool = [p for p in self.places.get(city, []) if p.id not in self.used and p.id not in self.avoid
                and day.weekday() not in p.closed_days]

        def score(p: Place, here: tuple) -> float:
            value = p.rating + 3 * len(interests & {t.lower() for t in p.tags})
            value += 100 if p.id in self.must else 0
            value += 10 if p.id in preferred else 0
            value += (1.5 if p.indoor else -2) if rainy else 0
            return value - p.cost_pp * 0.01 - KM_PENALTY * haversine_km(here[0], here[1], p.lat, p.lon)

        here, cursor, count = (hotel.lat, hotel.lon), start, 0
        while count < quota and pool:
            best = max(pool, key=lambda p: score(p, here))
            pool.remove(best)
            travel = self._travel(here, (best.lat, best.lon))
            begin = self._clear_of(max(cursor + travel, parse_hhmm(best.open)), best.duration_min, busy)
            finish = begin + best.duration_min
            cost = best.cost_pp * req.travellers
            if finish > min(parse_hhmm(best.close), end) or cost > self.cap - self.spent + 1e-9:
                continue  # does not fit today: try the next-best place
            blocks.append(ItineraryBlock(
                kind="activity", start=fmt_hhmm(begin), end=fmt_hhmm(finish), title=best.name, place_id=best.id,
                cost=cost, travel_minutes=travel, source=best.source,
                detail=f"{best.category}. Open {best.open}-{best.close}. "
                       + (f"${best.cost_pp:,.0f} per person." if best.cost_pp else "Free entry.")))
            self.used.add(best.id)
            self.spent += cost
            cursor, here, count = finish, (best.lat, best.lon), count + 1
        return count

    @staticmethod
    def _clear_of(begin: int, duration: int, busy: list) -> int:
        """Push a start time past any meeting or lunch it would overlap."""
        moved = True
        while moved:
            moved = False
            for s, e in busy:
                if begin < e and begin + duration > s:
                    begin, moved = e + 10, True
        return begin

    def _travel(self, a: tuple, b: tuple) -> int:
        key = (round(a[0], 4), round(a[1], 4), round(b[0], 4), round(b[1], 4))
        if key not in self._travel_cache:
            data = self.ctx.call("travel_time", {"from_lat": a[0], "from_lon": a[1], "to_lat": b[0], "to_lon": b[1]}).data
            self._travel_cache[key] = int(data["minutes"])
        return self._travel_cache[key]


def run(state: dict, ctx: AgentContext) -> ItineraryPlan:
    req = TripRequirements(**state["requirements"])
    research = ResearchOutput(**state["research"])
    options = ComparisonOutput(**state["options"])
    budget = BudgetPlan(**state["budget"])
    previous = ItineraryPlan(**state["itinerary"]) if state.get("itinerary") else None
    cap = max(0.0, budget.activity_cap - float(state.get("cap_reduction", 0.0)))
    return Planner(req, research, options, budget, ctx, cap).plan(previous, state.get("edits") or {})

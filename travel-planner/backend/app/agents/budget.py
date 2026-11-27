"""Budget Optimisation Agent: picks the best-value combination that fits the budget.

Plain arithmetic, no LLM needed for the numbers. If the budget cannot be met it says by how much
and suggests concrete ways to close the gap.
"""
from itertools import product

from ..domain import (Alternative, BudgetPlan, BudgetSelection, ComparisonOutput, CostBreakdown, FlightOption,
                      HotelOption, TripRequirements)
from ..harness.context import AgentContext
from ..planning_utils import stays, total_nights
from ..policy import POLICY


def committed_costs(req: TripRequirements, out: FlightOption, inn: FlightOption, hotels: list[HotelOption],
                    transfers_total: float) -> CostBreakdown:
    """Everything except activities: flights, transfers, hotels and daily allowances."""
    days = total_nights(req) + 1
    return CostBreakdown(
        flights=out.total_price + inn.total_price,
        transfers=transfers_total,
        lodging=sum(h.total_price for h in hotels),
        meals=POLICY["meal_allowance_per_day"] * days * req.travellers,
        local_transport=POLICY["local_transport_per_day"] * days * req.travellers,
    )


def run(state: dict, ctx: AgentContext) -> BudgetPlan:
    req = TripRequirements(**state["requirements"])
    options = ComparisonOutput(**state["options"])
    cities = [s.city for s in stays(req)]
    transfers_total = sum(t.total_price for t in options.transfers)

    # Try every combination of outbound flight x return flight x one hotel per city.
    combos = []
    for out, inn, *chosen in product(options.outbound, options.inbound, *[options.hotels[c] for c in cities]):
        costs = committed_costs(req, out, inn, chosen, transfers_total)
        compliant = out.policy_ok and inn.policy_ok and all(h.policy_ok for h in chosen)
        value = out.score + inn.score + sum(h.score for h in chosen) / len(chosen)
        combos.append((out, inn, chosen, costs, compliant, value))

    reserve = POLICY["activity_reserve_share"] * req.budget_total
    in_budget = [c for c in combos if c[4] and c[3].total <= req.budget_total - reserve]
    if in_budget:
        pick = max(in_budget, key=lambda c: (c[5], -c[3].total))  # best value among affordable, compliant
    else:
        compliant = [c for c in combos if c[4]] or combos
        pick = min(compliant, key=lambda c: c[3].total)  # cheapest compliant
    out, inn, chosen, costs, _, _ = pick

    gap = round(req.budget_total - costs.total, 2)
    status = "within_budget" if gap >= 0 else "over_budget"
    alternatives = _alternatives(req, costs, chosen, gap) if status == "over_budget" else []

    explanation = ctx.write_text(
        "Explain in 2 sentences, for a finance approver, why this trip plan was chosen. Facts: "
        f"flights ${costs.flights:,.0f}, hotels ${costs.lodging:,.0f}, allowances ${costs.meals + costs.local_transport:,.0f}, "
        f"transfers ${costs.transfers:,.0f}, budget ${req.budget_total:,.0f}, status {status}.",
        f"Committed cost is ${costs.total:,.2f} against a budget of ${req.budget_total:,.2f}: "
        + (f"${gap:,.2f} left for activities." if gap >= 0 else f"${-gap:,.2f} over budget; see the alternatives below."))

    return BudgetPlan(
        selection=BudgetSelection(outbound_id=out.id, inbound_id=inn.id,
                                  hotels={h.city: h.id for h in chosen}),
        committed=costs, activity_cap=max(0.0, gap), budget_total=req.budget_total,
        status=status, gap=abs(gap), alternatives=alternatives, explanation=explanation)


def _alternatives(req: TripRequirements, costs: CostBreakdown, hotels: list[HotelOption], gap: float) -> list[Alternative]:
    """Concrete ways to close a budget gap. Savings are approximate (prices would be re-checked)."""
    shortfall, found = -gap, []
    nights = total_nights(req)
    if nights - 1 >= len(req.destinations):
        nightly = sum(h.price_per_night for h in hotels) / len(hotels) * req.travellers
        daily = (POLICY["meal_allowance_per_day"] + POLICY["local_transport_per_day"]) * req.travellers
        saving = round(nightly + daily, 2)
        found.append(Alternative(title="Shorten the trip by one night",
                                 description="Remove one hotel night and one day of allowances (flight prices may change).",
                                 saving=saving, new_total=round(costs.total - saving, 2)))
    if req.travellers > 1:
        saving = round(costs.total / req.travellers, 2)
        found.append(Alternative(title="Send one fewer traveller",
                                 description="Have one person join remotely. Saves their flights, room and allowances.",
                                 saving=saving, new_total=round(costs.total - saving, 2)))
    if len(req.destinations) > 1:
        last = req.destinations[-1]
        hotel = next((h for h in hotels if h.city == last), None)
        if hotel:
            saving = round(hotel.total_price, 2)
            found.append(Alternative(title=f"Drop {last} from the trip",
                                     description=f"Removes the {last} hotel stay (flights and allowances would be re-priced).",
                                     saving=saving, new_total=round(costs.total - saving, 2)))
    found.sort(key=lambda a: -a.saving)
    found.append(Alternative(title="Request a higher budget",
                             description=f"Ask the budget owner to approve ${shortfall:,.2f} more.",
                             saving=0.0, new_total=round(costs.total, 2)))
    return found

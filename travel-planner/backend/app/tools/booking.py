"""The only 'external action' in the system. It NEVER books or pays.

It needs an approved request, and even then it only records a hand-off for the
company travel desk. Connecting a real booking provider would be a deliberate,
separate piece of work.
"""
from pydantic import BaseModel

from ..harness.tools import ToolResult, ToolSpec


class BookingIn(BaseModel):
    trip_id: int
    summary: dict


def booking_offline(args: BookingIn) -> ToolResult:
    return ToolResult(
        data={
            "status": "handed_off_to_travel_desk",
            "booking_reference": None,
            "payment_taken": False,
            "message": "Approval recorded. No booking or payment was made by this system; "
                       "the travel desk completes the booking.",
        },
        source="mock", provider="No booking provider connected")


def booking_spec() -> ToolSpec:
    return ToolSpec("execute_booking", "Hand an approved trip to the travel desk", BookingIn,
                    booking_offline, requires_approval=True)

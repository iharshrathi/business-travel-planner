"""Conversation memory and persistent trip memory."""
from app.database import make_session_factory
from app.domain import Intent, IntentList
from app.llm import LLMError
from app.models import ItineraryVersion, Message, Trip
from app.workflow import service


class FakeLLM:
    """Stands in for the real LLM: records prompts and returns canned answers."""
    enabled = True
    mode = "fake"

    def __init__(self, intents=None, fail=False):
        self.prompts, self.intents, self.fail = [], intents, fail

    def text(self, prompt, system="", max_tokens=0):
        self.prompts.append(prompt)
        if self.fail:
            raise LLMError("boom")
        return "LLM-WRITTEN TEXT"

    def json(self, prompt, model_cls, system=""):
        self.prompts.append(prompt)
        if self.fail:
            raise LLMError("boom")
        return IntentList(intents=self.intents or [Intent(type="unknown")])


def test_both_sides_of_the_conversation_are_saved_in_order(db, services, planned):
    service.chat(db, services, planned, "reduce the budget by 10%")
    service.chat(db, services, planned, "how much will it cost?")
    rows = db.query(Message).order_by(Message.id).all()
    assert [m.role for m in rows] == ["user", "assistant", "user", "assistant"]
    assert rows[0].content == "reduce the budget by 10%" and "budget changed" in rows[1].content
    assert rows[1].meta["agents_rerun"] == ["budget", "itinerary", "validation"]


def test_follow_up_changes_build_on_the_current_trip_not_the_original(db, services, planned):
    service.chat(db, services, planned, "reduce the budget by 10%")
    service.chat(db, services, planned, "reduce the budget by 10%")  # same words again -> applies to the NEW budget
    assert planned.requirements["budget_total"] == 7290  # 9000 -> 8100 -> 7290
    service.chat(db, services, planned, "make it cheaper")
    assert planned.requirements["budget_total"] == 6561


def test_assistant_remembers_earlier_decisions_when_answering(db, services, planned):
    service.chat(db, services, planned, "make it 3 travellers")
    reply = service.chat(db, services, planned, "How much does it cost in total?").reply
    plan = service.latest_version(db, planned.id).data
    assert f"${plan['validation']['expenses']['total']:,.2f}" in reply  # answers about the CURRENT plan
    assert planned.requirements["travellers"] == 3


def test_trip_memory_survives_a_new_session(engine, services, planned, db):
    service.chat(db, services, planned, "reduce the budget by 10%")
    service.chat(db, services, planned, "replace the Tower of London with Science Museum")
    other = make_session_factory(engine)()  # a brand-new connection, as after a server restart
    trip = other.get(Trip, planned.id)
    assert trip.requirements["budget_total"] == 8100 and "Tower of London" in trip.requirements["avoid_places"]
    assert trip.current_version == 3 and other.query(ItineraryVersion).count() == 3
    assert [m.role for m in other.query(Message).order_by(Message.id)] == ["user", "assistant"] * 2
    latest = service.latest_version(other, trip.id).data
    assert latest["budget"]["budget_total"] == 8100  # the plan itself was saved, not just the request
    # ...and planning can simply continue from that memory
    result = service.chat(other, services, trip, "make it 3 travellers")
    assert result.version == 4 and trip.requirements["avoid_places"] == ["Tower of London"]
    other.close()


def test_history_given_to_the_assistant_is_limited_to_recent_messages(db, services, planned):
    for i in range(6):
        db.add(Message(trip_id=planned.id, role="user", content=f"note {i}"))
    db.commit()
    history = service.recent_history(db, planned.id, limit=4)
    assert [m["content"] for m in history] == ["note 2", "note 3", "note 4", "note 5"]


def test_llm_receives_conversation_history_and_trip_context(db, services, planned):
    llm = FakeLLM(intents=[Intent(type="change_budget", budget_mode="reduce_percent", value=20)])
    services.llm = llm
    service.chat(db, services, planned, "we need to save money")
    service.chat(db, services, planned, "go a bit further")
    last_intent_prompt = [p for p in llm.prompts if "Recent conversation" in p][-1]
    assert "we need to save money" in last_intent_prompt  # the earlier turn is visible to the model
    assert "go a bit further" in last_intent_prompt and "London" in last_intent_prompt
    assert planned.requirements["budget_total"] == 9000 * 0.8 * 0.8  # LLM-parsed intent was applied


def test_llm_failure_falls_back_to_rules(db, services, planned):
    services.llm = FakeLLM(fail=True)
    result = service.chat(db, services, planned, "reduce the budget by 10%")
    assert planned.requirements["budget_total"] == 8100 and result.replanned
    from app.models import AgentRun
    events = db.query(AgentRun).filter(AgentRun.agent == "assistant").one().output_summary["llm"]
    assert any(e.startswith("fallback:") for e in events)


def test_llm_text_is_used_when_available_and_labelled_in_the_trace(db, services, trip_factory):
    services.llm = FakeLLM()
    trip = trip_factory()
    service.plan_trip(db, services, trip)
    plan = service.latest_version(db, trip.id).data
    assert plan["research"]["destinations"][0]["summary"] == "LLM-WRITTEN TEXT" and plan["llm_mode"] == "llm"
    # numbers never come from the LLM: totals are still computed by code
    assert plan["validation"]["expenses"]["total"] > 0


def test_without_llm_everything_still_works_and_says_so(db, services, planned):
    plan = service.latest_version(db, planned.id).data
    assert plan["llm_mode"] == "rule-based" and plan["research"]["destinations"][0]["summary"]

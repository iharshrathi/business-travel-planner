import { describe, expect, it, vi, beforeEach } from "vitest";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { SourceBadge, DataBanner } from "../components/Badges";
import Costs from "../components/Costs";
import ChatPanel from "../components/ChatPanel";
import TripForm, { EMPTY, validateForm, toPayload } from "../components/TripForm";
import AuthPage from "../pages/AuthPage";
import { AuthProvider } from "../auth";
import { readableError, api } from "../api";
import { hasSampleData } from "../utils";

beforeEach(() => { vi.restoreAllMocks(); localStorage.clear(); });

describe("source labelling", () => {
  it("never shows sample data as live", () => {
    render(<><SourceBadge source="mock" /><SourceBadge source="live" /><SourceBadge source="knowledge_base" /></>);
    expect(screen.getByText("SAMPLE DATA")).toBeInTheDocument();
    expect(screen.getByText("LIVE")).toBeInTheDocument();
    expect(screen.getByText(/KNOWLEDGE BASE/)).toBeInTheDocument();
  });
  it("shows a warning banner for sample plans", () => {
    render(<DataBanner sample />);
    expect(screen.getByRole("alert")).toHaveTextContent(/not live availability/i);
  });
  it("detects sample data from validation issues", () => {
    expect(hasSampleData({ validation: { issues: [{ code: "SAMPLE_DATA" }] } })).toBe(true);
    expect(hasSampleData({ validation: { issues: [] } })).toBe(false);
  });
});

describe("costs", () => {
  const plan = {
    options: { outbound: [{ source: "mock" }] },
    budget: { explanation: "Cheapest compliant mix.", status: "over_budget", gap: 500,
      alternatives: [{ title: "Fewer nights", description: "Shorten", saving: 300, new_total: 3200 }] },
    validation: { needs_manager_signoff: true, expenses: { flights: 1000, lodging: 1500, meals: 300, local_transport: 100, transfers: 0, activities: 100, total: 3000 } },
  };
  it("shows totals, over-budget gap, alternatives and sign-off", () => {
    render(<Costs plan={plan} requirements={{ budget_total: 2500, travellers: 2 }} />);
    expect(screen.getByText("Over budget by")).toBeInTheDocument();
    expect(screen.getByText("Fewer nights")).toBeInTheDocument();
    expect(screen.getByText(/manager sign-off/i)).toBeInTheDocument();
  });
});

describe("trip form validation", () => {
  const good = { ...EMPTY, title: "Visit", origin: "Mumbai", destinationsText: "London, Paris", start_date: "2027-03-01", end_date: "2027-03-05" };
  it("accepts a valid form", () => expect(validateForm(good)).toEqual([]));
  it("rejects bad input", () => {
    expect(validateForm({ ...good, title: "" })).toContain("Give the trip a title.");
    expect(validateForm({ ...good, end_date: "2027-02-01" }).join()).toMatch(/return date/);
    expect(validateForm({ ...good, destinationsText: "London, london" }).join()).toMatch(/different/);
    expect(validateForm({ ...good, destinationsText: "Mumbai" }).join()).toMatch(/differ/);
    expect(validateForm({ ...good, budget_total: 0 }).join()).toMatch(/Budget/);
    expect(validateForm({ ...good, travellers: 0 }).join()).toMatch(/Travellers/);
    expect(validateForm({ ...good, end_date: "2027-03-02" }).join()).toMatch(/one night per destination/);
    expect(validateForm({ ...good, meetings: [{ title: "x", day: "2027-04-01", start: "10:00", end: "11:00", city: "" }] }).join()).toMatch(/inside the trip/);
  });
  it("builds the API payload", () => {
    const p = toPayload(good);
    expect(p.destinations).toEqual(["London", "Paris"]);
    expect(p.travellers).toBe(1);
  });
  it("does not submit when invalid, and submits when valid", async () => {
    const onSubmit = vi.fn();
    const { unmount } = render(<TripForm submitLabel="Go" onSubmit={onSubmit} />);
    await userEvent.click(screen.getByText("Go"));
    expect(onSubmit).not.toHaveBeenCalled();
    expect(screen.getByRole("alert")).toBeInTheDocument();
    unmount();
    render(<TripForm initial={good} submitLabel="Go" onSubmit={onSubmit} />);
    await userEvent.click(screen.getByText("Go"));
    expect(onSubmit).toHaveBeenCalledTimes(1);
  });
});

describe("chat panel", () => {
  it("sends a message and shows which agents re-ran", async () => {
    vi.spyOn(api, "messages").mockResolvedValue([]);
    vi.spyOn(api, "chat").mockResolvedValue({ reply: "Budget lowered.", replanned: true, agents_rerun: ["budget", "itinerary", "validation"], approval_id: null, trip: { id: 1 } });
    const onTripUpdate = vi.fn();
    render(<ChatPanel tripId={1} onTripUpdate={onTripUpdate} />);
    await userEvent.type(screen.getByLabelText("Message"), "cut the budget by 10%");
    await userEvent.click(screen.getByText("Send"));
    await waitFor(() => expect(screen.getByText(/Budget lowered/)).toBeInTheDocument());
    expect(screen.getByText(/Re-ran: Budget Optimisation → Itinerary Planning → Validation/)).toBeInTheDocument();
    expect(onTripUpdate).toHaveBeenCalled();
  });
  it("shows server errors", async () => {
    vi.spyOn(api, "messages").mockResolvedValue([]);
    vi.spyOn(api, "chat").mockRejectedValue(new Error("Server busy"));
    render(<ChatPanel tripId={1} onTripUpdate={() => {}} />);
    await userEvent.click(screen.getByText("Add Paris"));
    await waitFor(() => expect(screen.getByText("Server busy")).toBeInTheDocument());
  });
  it("is disabled when viewing an old version", async () => {
    vi.spyOn(api, "messages").mockResolvedValue([]);
    render(<ChatPanel tripId={1} onTripUpdate={() => {}} readOnly />);
    expect(screen.getByLabelText("Message")).toBeDisabled();
    await waitFor(() => expect(api.messages).toHaveBeenCalled());
  });
});

describe("auth page and api errors", () => {
  const renderAuth = () => render(<MemoryRouter><AuthProvider><AuthPage /></AuthProvider></MemoryRouter>);
  it("blocks a short password on register without calling the server", async () => {
    const reg = vi.spyOn(api, "register");
    renderAuth();
    await userEvent.click(screen.getByText("Create an account"));
    await userEvent.type(screen.getByLabelText("Full name"), "Asha");
    await userEvent.type(screen.getByLabelText("Work email"), "asha@corp.com");
    await userEvent.type(screen.getByLabelText("Password"), "short");
    await userEvent.click(screen.getByRole("button", { name: "Register" }));
    expect(screen.getByRole("alert")).toHaveTextContent(/at least 8/);
    expect(reg).not.toHaveBeenCalled();
  });
  it("shows a login failure", async () => {
    vi.spyOn(api, "login").mockRejectedValue(new Error("Incorrect email or password"));
    renderAuth();
    await userEvent.type(screen.getByLabelText("Work email"), "a@b.co");
    await userEvent.type(screen.getByLabelText("Password"), "whatever123");
    await userEvent.click(screen.getByRole("button", { name: "Sign in" }));
    await waitFor(() => expect(screen.getByRole("alert")).toHaveTextContent(/Incorrect/));
  });
  it("turns FastAPI validation lists into readable text", () => {
    expect(readableError([{ loc: ["body", "budget_total"], msg: "Input should be greater than 0" }])).toBe("budget_total: Input should be greater than 0");
    expect(readableError("Nope")).toBe("Nope");
  });
});

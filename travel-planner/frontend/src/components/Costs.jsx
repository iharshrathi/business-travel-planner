import { money, money2 } from "../utils";

const LINES = [
  ["flights", "Flights", "#1f4fd8"],
  ["lodging", "Hotels", "#0f9f8f"],
  ["meals", "Meals (daily allowance)", "#e0a100"],
  ["local_transport", "Local transport (daily allowance)", "#c86b1b"],
  ["transfers", "Transfers between cities", "#7c4dcc"],
  ["activities", "Activities", "#d1457b"],
];

export default function Costs({ plan, requirements }) {
  const v = plan?.validation;
  const budget = plan?.budget;
  if (!v || !budget) return <p className="muted">No cost estimate yet.</p>;
  const e = v.expenses;
  const over = e.total - requirements.budget_total;
  const perPerson = e.total / requirements.travellers;
  return (
    <div>
      <div className="card">
        <div className="grid cols-3">
          <div className="stat"><div className="muted">Estimated total</div><div className="big">{money(e.total)}</div></div>
          <div className="stat"><div className="muted">Budget</div><div className="big">{money(requirements.budget_total)}</div></div>
          <div className="stat">
            <div className="muted">{over > 0 ? "Over budget by" : "Left in budget"}</div>
            <div className="big" style={{ color: over > 0 ? "var(--bad)" : "var(--ok)" }}>{money(Math.abs(over))}</div>
          </div>
        </div>
        <div className="bar" style={{ margin: "1rem 0 .5rem" }} aria-hidden="true">
          {LINES.map(([key, , color]) => (
            <span key={key} style={{ width: `${(e[key] / Math.max(e.total, requirements.budget_total)) * 100}%`, background: color }} />
          ))}
        </div>
        <p className="muted">{money(perPerson)} per traveller · {requirements.travellers} traveller(s)</p>
        {v.needs_manager_signoff && <div className="issue info">This trip needs manager sign-off before booking.</div>}
      </div>

      <div className="card">
        <h3>Expense breakdown</h3>
        <table>
          <tbody>
            {LINES.map(([key, label, color]) => (
              <tr key={key}>
                <td><span style={{ background: color }} className="badge">&nbsp;</span> {label}</td>
                <td className="num">{money2(e[key])}</td>
              </tr>
            ))}
            <tr><th>Total</th><th className="num">{money2(e.total)}</th></tr>
          </tbody>
        </table>
        <p className="muted">Flights and hotels use {plan.options.outbound[0].source === "mock" ? "sample" : "live"} prices. Allowances follow company policy.</p>
      </div>

      <div className="card">
        <h3>Why this plan</h3>
        <p>{budget.explanation}</p>
      </div>

      {budget.status === "over_budget" && (
        <div className="card">
          <h3>Ways to close the {money(budget.gap)} gap</h3>
          <table>
            <thead><tr><th>Option</th><th className="num">Saves</th><th className="num">New total</th></tr></thead>
            <tbody>
              {budget.alternatives.map((a) => (
                <tr key={a.title}>
                  <td><strong>{a.title}</strong><div className="muted">{a.description}</div></td>
                  <td className="num">{a.saving ? money(a.saving) : "—"}</td>
                  <td className="num">{money(a.new_total)}</td>
                </tr>
              ))}
            </tbody>
          </table>
          <p className="muted">Savings are approximate; prices would be checked again. Tell the assistant which one you want, e.g. "make it 1 traveller".</p>
        </div>
      )}
    </div>
  );
}

import { SourceBadge } from "./Badges";
import { hoursMinutes, money } from "../utils";

function Labels({ labels }) {
  return labels.map((l) => <span key={l} className="badge info" style={{ marginRight: 4 }}>{l}</span>);
}

function FlightTable({ title, flights, selectedId }) {
  return (
    <div className="card">
      <h3>{title}</h3>
      <table>
        <thead><tr><th>Option</th><th>Times</th><th className="num">Per person</th><th>Policy</th></tr></thead>
        <tbody>
          {flights.map((f) => (
            <tr key={f.id} className={f.id === selectedId ? "selected" : ""}>
              <td>
                <strong>{f.airline}</strong> {f.id === selectedId && <span className="badge ok">selected</span>}
                <div><Labels labels={f.labels} /> <SourceBadge source={f.source} /></div>
                <div className="muted">{f.why}</div>
              </td>
              <td>{f.depart.slice(11)} → {f.arrive.slice(11)}<div className="muted">{hoursMinutes(f.duration_min)}, {f.stops === 0 ? "direct" : `${f.stops} stop`}</div></td>
              <td className="num">{money(f.price_per_person)}</td>
              <td>{f.policy_ok ? <span className="badge ok">OK</span> : <span className="badge warning">breaks policy</span>}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export default function Options({ plan }) {
  const { options, budget } = plan;
  return (
    <div>
      <p className="muted">{options.summary}</p>
      <FlightTable title="Outbound flights" flights={options.outbound} selectedId={budget.selection.outbound_id} />
      <FlightTable title="Return flights" flights={options.inbound} selectedId={budget.selection.inbound_id} />
      {Object.entries(options.hotels).map(([city, hotels]) => (
        <div className="card" key={city}>
          <h3>Hotels in {city}</h3>
          <table>
            <thead><tr><th>Hotel</th><th>Details</th><th className="num">Per night</th><th>Policy</th></tr></thead>
            <tbody>
              {hotels.map((h) => (
                <tr key={h.id} className={h.id === budget.selection.hotels[city] ? "selected" : ""}>
                  <td>
                    <strong>{h.name}</strong> {h.id === budget.selection.hotels[city] && <span className="badge ok">selected</span>}
                    <div><Labels labels={h.labels} /> <SourceBadge source={h.source} /></div>
                    <div className="muted">{h.why}</div>
                  </td>
                  <td>{h.stars ? `${h.stars}★` : "stars n/a"}{h.rating ? ` · guest score ${h.rating}` : ""}<div className="muted">{h.rooms} room(s) × {h.nights} night(s)</div></td>
                  <td className="num">{money(h.price_per_night)}</td>
                  <td>{h.policy_ok ? <span className="badge ok">OK</span> : <span className="badge warning">over rate cap</span>}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ))}
      {options.transfers.length > 0 && (
        <div className="card">
          <h3>Transfers between cities</h3>
          {options.transfers.map((t) => (
            <p key={t.to_city}>{t.from_city} → {t.to_city}: {Math.round(t.distance_km)} km, about {hoursMinutes(t.duration_min)}, {money(t.total_price)} <SourceBadge source={t.source} />
              <span className="muted"> {t.note}</span></p>
          ))}
        </div>
      )}
    </div>
  );
}

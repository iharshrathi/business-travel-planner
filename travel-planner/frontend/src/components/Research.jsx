import { SourceBadge } from "./Badges";
import { prettyDate } from "../utils";

function Snippet({ k }) {
  return (
    <div className="snippet">
      <SourceBadge source={k.source} /> <span className="muted">{k.doc} / {k.section}</span>
      <div>{k.text}</div>
    </div>
  );
}

export default function Research({ research }) {
  return (
    <div>
      {research.destinations.map((d) => (
        <div className="card" key={d.city}>
          <h2>{d.city}{d.country ? `, ${d.country}` : ""}</h2>
          <p>{d.summary}</p>
          <h3>Weather <SourceBadge source={d.weather_source} /></h3>
          <p className="muted">{d.weather_note}</p>
          <table>
            <thead><tr><th>Date</th><th>Conditions</th><th className="num">Low / High</th><th className="num">Rain</th></tr></thead>
            <tbody>
              {d.weather.map((w) => (
                <tr key={w.date}><td>{prettyDate(w.date)}</td><td>{w.summary}</td>
                  <td className="num">{w.temp_min_c.toFixed(0)}° / {w.temp_max_c.toFixed(0)}°C</td><td className="num">{w.rain_probability}%</td></tr>
              ))}
            </tbody>
          </table>
          <h3 style={{ marginTop: "1rem" }}>Places <SourceBadge source={d.places_source} /></h3>
          <table>
            <thead><tr><th>Place</th><th>Type</th><th>Hours</th><th className="num">Cost</th></tr></thead>
            <tbody>
              {d.places.map((p) => (
                <tr key={p.id}><td>{p.name}</td><td>{p.category}</td><td>{p.open}–{p.close}</td><td className="num">{p.cost_pp ? `$${p.cost_pp}` : "free"}</td></tr>
              ))}
            </tbody>
          </table>
          <h3 style={{ marginTop: "1rem" }}>Local guidance</h3>
          {d.knowledge.map((k, i) => <Snippet key={i} k={k} />)}
        </div>
      ))}
      <div className="card">
        <h2>Company policy excerpts</h2>
        {research.policy.map((k, i) => <Snippet key={i} k={k} />)}
      </div>
    </div>
  );
}

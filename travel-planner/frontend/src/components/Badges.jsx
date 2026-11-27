// Small labels used everywhere. SourceBadge is the important one: it tells the user whether
// a number came from a live provider, sample data, our own calculation, or the knowledge base.
const SOURCE_TEXT = {
  live: "LIVE",
  mock: "SAMPLE DATA",
  computed: "ESTIMATE",
  knowledge_base: "KNOWLEDGE BASE · NOT LIVE",
};

export function SourceBadge({ source }) {
  if (!source) return null;
  const title =
    source === "mock" ? "Sample data from a development adapter. Not real availability or prices."
    : source === "live" ? "Returned by a live provider API."
    : source === "computed" ? "Calculated by this system from coordinates or rules."
    : "Retrieved from curated documents. Not live data.";
  return <span className={`badge ${source}`} title={title}>{SOURCE_TEXT[source] || source}</span>;
}

export function StatusBadge({ status }) {
  const label = { needs_attention: "needs attention" }[status] || status;
  return <span className={`badge ${status}`}>{label}</span>;
}

export function DataBanner({ sample }) {
  if (sample) {
    return (
      <div className="banner sample" role="alert">
        <strong>Sample data.</strong> Flight and hotel prices, opening hours and weather below come from a development
        adapter. They are <strong>not live availability</strong>. Do not book from these figures.
      </div>
    );
  }
  return <div className="banner live">Flight and hotel data in this plan came from live providers. Prices can still change before booking.</div>;
}

export const money = (n) =>
  Number(n || 0).toLocaleString("en-US", { style: "currency", currency: "USD", maximumFractionDigits: 0 });
export const money2 = (n) =>
  Number(n || 0).toLocaleString("en-US", { style: "currency", currency: "USD", minimumFractionDigits: 2 });

export const prettyDate = (iso) =>
  new Date(iso + "T00:00:00").toLocaleDateString("en-GB", { weekday: "short", day: "numeric", month: "short", year: "numeric" });

export const percent = (value) => (value === null || value === undefined ? "n/a" : `${Math.round(value * 100)}%`);

export const hoursMinutes = (minutes) => `${Math.floor(minutes / 60)}h ${String(minutes % 60).padStart(2, "0")}m`;

export const AGENT_NAMES = {
  assistant: "Conversational Assistant",
  research: "Travel Research",
  comparison: "Flight & Hotel Comparison",
  budget: "Budget Optimisation",
  itinerary: "Itinerary Planning",
  validation: "Validation",
};

export const hasSampleData = (plan) => !!plan?.validation?.issues?.some((i) => i.code === "SAMPLE_DATA");

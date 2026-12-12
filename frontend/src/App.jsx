import React, { useEffect, useState } from "react";
import AddressAutocomplete from "./AddressAutocomplete.jsx";
import MapView from "./MapView.jsx";

const API_BASE = import.meta.env.VITE_API_URL || "http://localhost:8000/api";

const LOAD_PRESETS = [
  { label: "15k lb", weight: 15000 },
  { label: "28k lb", weight: 28000 },
  { label: "35k lb", weight: 35000 },
  { label: "44k lb", weight: 44000 },
];

const BADGE_CLASS = {
  Low: "badge-low",
  Moderate: "badge-moderate",
  High: "badge-high",
  Severe: "badge-severe",
  "No Travel": "badge-notravel",
};

function defaultDepartureInput() {
  const dt = new Date();
  dt.setMinutes(0, 0, 0);
  dt.setHours(dt.getHours() + 1);
  const tzOffsetMs = dt.getTimezoneOffset() * 60000;
  return new Date(dt - tzOffsetMs).toISOString().slice(0, 16);
}

function formatHoursMinutes(minutes) {
  const hrs = Math.floor(minutes / 60);
  const mins = Math.round(minutes % 60);
  return `${hrs}h ${mins}m`;
}

function getDispatchAdvisory(summary) {
  if (!summary) return null;
  if (summary.no_travel_miles > 0) {
    return {
      tone: "advisory-hold",
      label: "Hold / Re-plan",
      detail: `${summary.no_travel_miles} mi hit No Travel thresholds along this option.`,
    };
  }
  if (summary.severe_miles > 0 || summary.high_miles > 0) {
    return {
      tone: "advisory-caution",
      label: "Drive With Caution",
      detail: `${summary.severe_miles} Severe mi and ${summary.high_miles} High mi flagged.`,
    };
  }
  return {
    tone: "advisory-go",
    label: "Clear Conditions",
    detail: "No Severe, High, or No Travel segments along sampled checkpoints.",
  };
}

export default function App() {
  const [origin, setOrigin] = useState("Denver, CO");
  const [destination, setDestination] = useState("Cheyenne, WY");
  const [departureTime, setDepartureTime] = useState(defaultDepartureInput);
  const [loadWeight, setLoadWeight] = useState(42000);
  const [stepMiles, setStepMiles] = useState(25);

  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [data, setData] = useState(null);
  const [selectedRouteId, setSelectedRouteId] = useState(null);
  const [showComparison, setShowComparison] = useState(true);

  const [forecastHour, setForecastHour] = useState(0);
  const [playing, setPlaying] = useState(false);
  const [showHeatmap, setShowHeatmap] = useState(true);

  useEffect(() => {
    if (!playing) return;
    const id = setInterval(() => {
      setForecastHour((h) => {
        if (h >= 48) {
          setPlaying(false);
          return 0;
        }
        return h + 1;
      });
    }, 350);
    return () => clearInterval(id);
  }, [playing]);

  const runAnalysis = async (e) => {
    e.preventDefault();
    setLoading(true);
    setError("");
    setPlaying(false);

    try {
      const res = await fetch(`${API_BASE}/analyze/`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          origin,
          destination,
          departure_time: new Date(departureTime).toISOString(),
          load_weight: Number(loadWeight),
          step_miles: Number(stepMiles),
        }),
      });

      const rawText = await res.text();
      let payload;
      try {
        payload = JSON.parse(rawText);
      } catch {
        throw new Error(
          `Expected JSON from server, got HTTP ${res.status}. Check that Django is running.`
        );
      }
      if (!res.ok) throw new Error(payload.error || "Could not analyze routes.");

      setData(payload);
      setForecastHour(0);
      const best = payload.routes.find((r) => r.recommended) || payload.routes[0];
      setSelectedRouteId(best?.id || null);
    } catch (err) {
      setError(err.message);
    } finally {
      setLoading(false);
    }
  };

  const selectedRoute =
    data?.routes?.find((r) => r.id === selectedRouteId) ||
    data?.routes?.[0] ||
    null;

  const advisory = getDispatchAdvisory(selectedRoute?.summary);

  const downloadCsvSummary = () => {
    if (!selectedRoute || !data) return;
    const rows = [
      [
        "Route",
        "Mile Marker",
        "ETA",
        "Risk",
        "Wind (mph)",
        "Rain (in/hr)",
        "Snow (in/hr)",
        "Rule Override",
      ],
      ...selectedRoute.checkpoints.map((cp) => [
        selectedRoute.name,
        cp.mile_marker,
        cp.eta,
        cp.risk,
        cp.wind_mph,
        cp.rain_in_hr,
        cp.snow_in_hr,
        cp.load_override || "",
      ]),
    ];

    const csv = rows
      .map((r) => r.map((cell) => `"${String(cell).replace(/"/g, '""')}"`).join(","))
      .join("\n");
    const blob = new Blob([csv], { type: "text/csv;charset=utf-8;" });
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = `${selectedRoute.id}-weather-checkpoints.csv`;
    link.click();
    URL.revokeObjectURL(url);
  };

  const hourLabel = data?.departure_time
    ? new Date(
        new Date(data.departure_time).getTime() + forecastHour * 3600 * 1000
      ).toLocaleString([], {
        weekday: "short",
        month: "short",
        day: "numeric",
        hour: "2-digit",
        minute: "2-digit",
      })
    : null;

  return (
    <div className="layout">
      <aside className="panel">
        <div className="panel-header">
          <h1>Freight Weather Router</h1>
          <p>Route risk &amp; load check for truck dispatch</p>
        </div>

        <form onSubmit={runAnalysis} className="trip-form">
          <AddressAutocomplete
            label="Origin"
            value={origin}
            onChange={setOrigin}
            placeholder="City or address..."
            apiBase={API_BASE}
          />

          <AddressAutocomplete
            label="Destination"
            value={destination}
            onChange={setDestination}
            placeholder="City or address..."
            apiBase={API_BASE}
          />

          <div className="two-col">
            <label>
              Departure
              <input
                type="datetime-local"
                value={departureTime}
                onChange={(e) => setDepartureTime(e.target.value)}
                required
              />
            </label>

            <label>
              Load Weight (lb)
              <input
                type="number"
                min="0"
                max="120000"
                step="500"
                value={loadWeight}
                onChange={(e) => setLoadWeight(e.target.value)}
                required
              />
            </label>
          </div>

          <div className="presets">
            {LOAD_PRESETS.map((preset) => (
              <button
                type="button"
                key={preset.weight}
                className={
                  Number(loadWeight) === preset.weight
                    ? "preset active"
                    : "preset"
                }
                onClick={() => setLoadWeight(preset.weight)}
              >
                {preset.label}
              </button>
            ))}
          </div>

          <label>
            Checkpoint Spacing
            <div className="spacing-group">
              {[10, 25, 50].map((miles) => (
                <button
                  type="button"
                  key={miles}
                  className={stepMiles === miles ? "spacing-btn active" : "spacing-btn"}
                  onClick={() => setStepMiles(miles)}
                >
                  {miles} mi
                </button>
              ))}
            </div>
          </label>

          <button type="submit" className="primary-btn" disabled={loading}>
            {loading ? "Checking Routes & Weather..." : "Compare Routes"}
          </button>
        </form>

        {error && <div className="alert-err">{error}</div>}

        {advisory && (
          <div className={`advisory ${advisory.tone}`}>
            <strong>{advisory.label}</strong>
            <span>{advisory.detail}</span>
          </div>
        )}

        {data?.routes && (
          <section className="section">
            <div className="section-top">
              <h2>Routes ({data.routes.length})</h2>
              <div className="section-actions">
                <button
                  type="button"
                  className="ghost-link"
                  onClick={downloadCsvSummary}
                >
                  Export CSV
                </button>
                <button
                  type="button"
                  className="ghost-link"
                  onClick={() => setShowComparison((v) => !v)}
                >
                  {showComparison ? "Hide Table" : "Table"}
                </button>
              </div>
            </div>

            {showComparison && (
              <div className="table-box">
                <table className="compare-tbl">
                  <thead>
                    <tr>
                      <th>Route</th>
                      <th>Time</th>
                      <th>Severe</th>
                      <th>High</th>
                      <th>Avg</th>
                    </tr>
                  </thead>
                  <tbody>
                    {data.routes.map((r) => (
                      <tr
                        key={r.id}
                        className={r.id === selectedRouteId ? "picked" : ""}
                        onClick={() => setSelectedRouteId(r.id)}
                      >
                        <td>
                          {r.name}
                          {r.recommended ? " (Top)" : ""}
                        </td>
                        <td>{formatHoursMinutes(r.summary.duration_minutes)}</td>
                        <td>{r.summary.severe_miles}m</td>
                        <td>{r.summary.high_miles}m</td>
                        <td>{r.summary.average_risk_score}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}

            {data.routes.map((route) => {
              const s = route.summary;
              const picked = route.id === selectedRouteId;
              const diffMins = route.delta_vs_recommended?.duration_minutes || 0;
              return (
                <div
                  key={route.id}
                  onClick={() => setSelectedRouteId(route.id)}
                  className={`route-item ${picked ? "picked" : ""}`}
                >
                  <div className="route-head">
                    <div>
                      <strong>{route.name}</strong>
                      {route.recommended && (
                        <span className="top-pill">Recommended</span>
                      )}
                      {!route.recommended && diffMins !== 0 && (
                        <span className="diff-pill">
                          {diffMins > 0 ? `+${diffMins}m` : `${diffMins}m`}
                        </span>
                      )}
                    </div>
                    <span className={`badge ${BADGE_CLASS[s.max_risk]}`}>
                      {s.max_risk}
                    </span>
                  </div>

                  {route.recommendation_reason && (
                    <p className="why-text">{route.recommendation_reason}</p>
                  )}

                  <div className="route-meta">
                    <span>{s.total_miles} mi</span>
                    <span>•</span>
                    <span>{formatHoursMinutes(s.duration_minutes)}</span>
                    <span>•</span>
                    <span>Avg {s.average_risk_score}</span>
                  </div>

                  <div className="mile-pills">
                    {s.no_travel_miles > 0 && (
                      <span>No Travel: {s.no_travel_miles} mi</span>
                    )}
                    <span>Severe: {s.severe_miles} mi</span>
                    <span>High: {s.high_miles} mi</span>
                  </div>
                </div>
              );
            })}
          </section>
        )}

        {selectedRoute?.checkpoints?.length > 0 && (
          <section className="section">
            <h2>
              {selectedRoute.name} Checkpoints ({selectedRoute.checkpoints.length})
            </h2>
            <div className="cp-scroll">
              {selectedRoute.checkpoints.map((cp) => {
                const etaClock = new Date(cp.eta).toLocaleTimeString([], {
                  hour: "2-digit",
                  minute: "2-digit",
                });
                return (
                  <div key={cp.mile_marker} className="cp-item">
                    <div>
                      <strong>Mi {cp.mile_marker}</strong>
                      <span className="cp-sub">{etaClock}</span>
                      <span className="cp-sub">{cp.wind_mph} mph</span>
                    </div>
                    <span className={`badge ${BADGE_CLASS[cp.risk]}`}>
                      {cp.risk}
                    </span>
                  </div>
                );
              })}
            </div>
          </section>
        )}
      </aside>

      <main className="map-area">
        <MapView
          data={data}
          selectedRouteId={selectedRouteId}
          onSelectRoute={setSelectedRouteId}
          forecastHour={forecastHour}
          showHeatmap={showHeatmap}
        />

        {data && (
          <div className="forecast-dock">
            <div className="forecast-top">
              <div className="forecast-left">
                <label className="check-row">
                  <input
                    type="checkbox"
                    checked={showHeatmap}
                    onChange={(e) => setShowHeatmap(e.target.checked)}
                  />
                  <span>Corridor Heatmap</span>
                </label>
                <button
                  type="button"
                  className="mini-btn"
                  onClick={() => setPlaying((p) => !p)}
                >
                  {playing ? "Pause" : "Play"}
                </button>
              </div>
              <span className="hour-stamp">
                +{forecastHour}h ({hourLabel})
              </span>
            </div>

            <input
              type="range"
              min="0"
              max="48"
              value={forecastHour}
              onChange={(e) => {
                setPlaying(false);
                setForecastHour(Number(e.target.value));
              }}
              className="range-input"
            />

            <div className="scale-key">
              <span><i style={{ background: "#22c55e" }} />Low</span>
              <span><i style={{ background: "#eab308" }} />Moderate</span>
              <span><i style={{ background: "#f97316" }} />High</span>
              <span><i style={{ background: "#ef4444" }} />Severe</span>
              <span><i style={{ background: "#991b1b" }} />No Travel</span>
            </div>
          </div>
        )}
      </main>
    </div>
  );
}

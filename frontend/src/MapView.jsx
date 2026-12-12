import React, { useEffect, useRef } from "react";
import L from "leaflet";

const RISK_HEX = {
  Low: "#22c55e",
  Moderate: "#eab308",
  High: "#f97316",
  Severe: "#ef4444",
  "No Travel": "#991b1b",
};

const HEAT_STOPS = [
  { rgb: "34, 197, 94", alpha: 0.14 },
  { rgb: "234, 179, 8", alpha: 0.24 },
  { rgb: "249, 115, 22", alpha: 0.34 },
  { rgb: "239, 68, 68", alpha: 0.44 },
  { rgb: "153, 27, 27", alpha: 0.54 },
];

export default function MapView({
  data,
  selectedRouteId,
  onSelectRoute,
  forecastHour,
  showHeatmap,
}) {
  const mapElRef = useRef(null);
  const mapRef = useRef(null);
  const routesGroupRef = useRef(null);
  const heatCanvasRef = useRef(null);
  const stateRef = useRef({ data, forecastHour, showHeatmap });

  stateRef.current = { data, forecastHour, showHeatmap };

  const drawHeatCanvas = () => {
    const map = mapRef.current;
    const canvas = heatCanvasRef.current;
    if (!map || !canvas) return;

    const size = map.getSize();
    if (canvas.width !== size.x || canvas.height !== size.y) {
      canvas.width = size.x;
      canvas.height = size.y;
    }

    const ctx = canvas.getContext("2d");
    ctx.clearRect(0, 0, canvas.width, canvas.height);

    const { data: curData, forecastHour: hour, showHeatmap: visible } =
      stateRef.current;
    if (!visible || !curData?.heatmap_corridor?.length) return;

    ctx.save();
    ctx.globalCompositeOperation = "lighter";

    curData.heatmap_corridor.forEach((pt) => {
      const pos = map.latLngToContainerPoint([pt.lat, pt.lon]);
      const score = Math.max(1, Math.min(5, pt.scores[hour] || 1));
      const stop = HEAT_STOPS[score - 1] || HEAT_STOPS[0];
      const radius = 38 + score * 8;

      const grad = ctx.createRadialGradient(pos.x, pos.y, 2, pos.x, pos.y, radius);
      grad.addColorStop(0, `rgba(${stop.rgb}, ${stop.alpha})`);
      grad.addColorStop(0.6, `rgba(${stop.rgb}, ${stop.alpha * 0.45})`);
      grad.addColorStop(1, `rgba(${stop.rgb}, 0)`);

      ctx.fillStyle = grad;
      ctx.beginPath();
      ctx.arc(pos.x, pos.y, radius, 0, Math.PI * 2);
      ctx.fill();
    });

    ctx.restore();
  };

  useEffect(() => {
    if (mapRef.current) return;

    const map = L.map(mapElRef.current, {
      center: [39.8283, -98.5795],
      zoom: 4,
      preferCanvas: true,
    });

    L.tileLayer("https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png", {
      attribution: "&copy; OpenStreetMap contributors",
      maxZoom: 19,
      className: "map-tiles-dimmed",
    }).addTo(map);

    routesGroupRef.current = L.layerGroup().addTo(map);

    const canvas = document.createElement("canvas");
    canvas.className = "heat-overlay";
    map.getPanes().overlayPane.appendChild(canvas);
    heatCanvasRef.current = canvas;

    const onViewportChange = () => {
      const topLeft = map.containerPointToLayerPoint([0, 0]);
      L.DomUtil.setPosition(canvas, topLeft);
      drawHeatCanvas();
    };

    map.on("moveend zoomend resize", onViewportChange);
    mapRef.current = map;

    return () => {
      map.off("moveend zoomend resize", onViewportChange);
    };
  }, []);

  useEffect(() => {
    const map = mapRef.current;
    const group = routesGroupRef.current;
    if (!map || !group) return;

    group.clearLayers();
    if (!data?.routes?.length) return;

    const bounds = L.latLngBounds([]);
    const ordered = [...data.routes].sort((a, b) =>
      a.id === selectedRouteId ? 1 : b.id === selectedRouteId ? -1 : 0
    );

    ordered.forEach((route) => {
      const active = route.id === selectedRouteId;
      const strokeColor = active
        ? RISK_HEX[route.summary.max_risk] || "#38bdf8"
        : "#64748b";

      const line = L.polyline(route.geometry, {
        color: strokeColor,
        weight: active ? 6 : 4,
        opacity: active ? 0.95 : 0.45,
        dashArray: active ? null : "6, 8",
      });

      line.on("click", () => onSelectRoute(route.id));
      line.addTo(group);
      route.geometry.forEach((pt) => bounds.extend(pt));

      if (active) {
        route.checkpoints.forEach((cp) => {
          const pin = L.circleMarker([cp.lat, cp.lon], {
            radius: 7,
            fillColor: RISK_HEX[cp.risk] || "#22c55e",
            color: "#0f172a",
            weight: 2,
            fillOpacity: 1,
          });

          const etaLabel = new Date(cp.eta).toLocaleString([], {
            month: "short",
            day: "numeric",
            hour: "2-digit",
            minute: "2-digit",
          });

          pin.bindPopup(`
            <div style="font-family: system-ui; min-width: 190px; color: #0f172a;">
              <strong>Mile ${cp.mile_marker}</strong> —
              <span style="color:${RISK_HEX[cp.risk]}; font-weight:700;">${cp.risk}</span><br/>
              <small>ETA: ${etaLabel}</small><br/>
              <hr style="margin:4px 0; border-color:#e2e8f0;"/>
              Wind: <b>${cp.wind_mph} mph</b> (${cp.breakdown.wind})<br/>
              Rain: <b>${cp.rain_in_hr} in/hr</b> (${cp.breakdown.rain})<br/>
              Snow: <b>${cp.snow_in_hr} in/hr</b> (${cp.breakdown.snow})
              ${cp.load_override ? `<div style="margin-top:4px;color:#b91c1c;font-size:11px;">Rule: ${cp.load_override}</div>` : ""}
            </div>
          `);
          pin.addTo(group);
        });
      }
    });

    if (bounds.isValid()) {
      map.fitBounds(bounds, { padding: [40, 40] });
    }
    drawHeatCanvas();
  }, [data, selectedRouteId, onSelectRoute]);

  useEffect(() => {
    drawHeatCanvas();
  }, [data, forecastHour, showHeatmap]);

  return <div ref={mapElRef} className="map-viewport" />;
}

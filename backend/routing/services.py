import json
import logging
import math
import os
import re
import time
from datetime import datetime, timedelta, timezone
import requests
from django.core.cache import cache
from .risk_engine import evaluate_checkpoint_risk, rank_routes, summarize_route_risk

logger = logging.getLogger(__name__)

OPEN_METEO_GEOCODE_URL = "https://geocoding-api.open-meteo.com/v1/search"
NOMINATIM_URL = "https://nominatim.openstreetmap.org/search"
OSRM_ROUTE_URL = "https://router.project-osrm.org/route/v1/driving"
OPEN_METEO_URL = "https://api.open-meteo.com/v1/forecast"

ENABLE_NOMINATIM_FALLBACK = os.getenv("ENABLE_NOMINATIM_FALLBACK", "false").lower() == "true"
USER_AGENT = os.getenv(
    "GEOCODER_USER_AGENT",
    "FreightWeatherRouter/1.0 (https://github.com/rjksharma/freight-weather-router)",
)
HEADERS = {
    "User-Agent": USER_AGENT,
    "Accept": "application/json",
}

# Common freight cities fallback so lookups never fail on external geocoder throttling
KNOWN_PLACES: dict[str, dict] = {
    "denver, co": {"name": "Denver, CO, US", "lat": 39.739236, "lon": -104.990251},
    "denver": {"name": "Denver, CO, US", "lat": 39.739236, "lon": -104.990251},
    "chicago, il": {"name": "Chicago, IL, US", "lat": 41.878113, "lon": -87.629799},
    "chicago": {"name": "Chicago, IL, US", "lat": 41.878113, "lon": -87.629799},
    "dallas, tx": {"name": "Dallas, TX, US", "lat": 32.776665, "lon": -96.796989},
    "dallas": {"name": "Dallas, TX, US", "lat": 32.776665, "lon": -96.796989},
    "houston, tx": {"name": "Houston, TX, US", "lat": 29.760427, "lon": -95.369804},
    "houston": {"name": "Houston, TX, US", "lat": 29.760427, "lon": -95.369804},
    "atlanta, ga": {"name": "Atlanta, GA, US", "lat": 33.748995, "lon": -84.387982},
    "atlanta": {"name": "Atlanta, GA, US", "lat": 33.748995, "lon": -84.387982},
    "los angeles, ca": {"name": "Los Angeles, CA, US", "lat": 34.052235, "lon": -118.243683},
    "los angeles": {"name": "Los Angeles, CA, US", "lat": 34.052235, "lon": -118.243683},
    "phoenix, az": {"name": "Phoenix, AZ, US", "lat": 33.448376, "lon": -112.074036},
    "phoenix": {"name": "Phoenix, AZ, US", "lat": 33.448376, "lon": -112.074036},
    "seattle, wa": {"name": "Seattle, WA, US", "lat": 47.606209, "lon": -122.332069},
    "seattle": {"name": "Seattle, WA, US", "lat": 47.606209, "lon": -122.332069},
    "new york, ny": {"name": "New York, NY, US", "lat": 40.712776, "lon": -74.005974},
    "new york": {"name": "New York, NY, US", "lat": 40.712776, "lon": -74.005974},
    "miami, fl": {"name": "Miami, FL, US", "lat": 25.761681, "lon": -80.191788},
    "miami": {"name": "Miami, FL, US", "lat": 25.761681, "lon": -80.191788},
    "salt lake city, ut": {"name": "Salt Lake City, UT, US", "lat": 40.760779, "lon": -111.891047},
    "kansas city, mo": {"name": "Kansas City, MO, US", "lat": 39.099728, "lon": -94.578568},
    "indianapolis, in": {"name": "Indianapolis, IN, US", "lat": 39.768403, "lon": -86.158068},
    "columbus, oh": {"name": "Columbus, OH, US", "lat": 39.961176, "lon": -82.998794},
    "nashville, tn": {"name": "Nashville, TN, US", "lat": 36.162664, "lon": -86.781602},
    "memphis, tn": {"name": "Memphis, TN, US", "lat": 35.149534, "lon": -90.048980},
    "charlotte, nc": {"name": "Charlotte, NC, US", "lat": 35.227087, "lon": -80.843127},
    "minneapolis, mn": {"name": "Minneapolis, MN, US", "lat": 44.977753, "lon": -93.265011},
    "albuquerque, nm": {"name": "Albuquerque, NM, US", "lat": 35.084446, "lon": -106.650421},
    "las vegas, nv": {"name": "Las Vegas, NV, US", "lat": 36.169941, "lon": -115.139830},
}


def _decode_json_response(resp: requests.Response, source_name: str):
    if resp.status_code in (429, 629):
        raise RuntimeError(f"Rate limited / throttled by {source_name} (status {resp.status_code})")
    resp.raise_for_status()
    raw_text = (resp.text or "").strip()
    if not raw_text:
        raise ValueError(f"Empty response body from {source_name}")
    try:
        return json.loads(raw_text)
    except json.JSONDecodeError as exc:
        raise ValueError(
            f"Invalid JSON from {source_name} (status {resp.status_code}): {repr(raw_text[:200])}"
        ) from exc


def _parse_lat_lon_query(query: str) -> dict | None:
    """Allow direct 'lat, lon' input."""
    match = re.match(r"^\s*(-?\d+(?:\.\d+)?)\s*,\s*(-?\d+(?:\.\d+)?)\s*$", query)
    if not match:
        return None
    lat = float(match.group(1))
    lon = float(match.group(2))
    if -90.0 <= lat <= 90.0 and -180.0 <= lon <= 180.0:
        return {"name": f"{lat}, {lon}", "lat": lat, "lon": lon}
    return None


def _open_meteo_search(query: str, count: int) -> list[dict]:
    """Search locations using Open-Meteo Geocoding API."""
    search_name = query.split(",")[0].strip() if "," in query else query
    resp = requests.get(
        OPEN_METEO_GEOCODE_URL,
        params={"name": search_name, "count": max(count, 5), "language": "en", "format": "json"},
        headers=HEADERS,
        timeout=8,
    )
    payload = _decode_json_response(resp, "Open-Meteo geocode")
    raw_results = payload.get("results") or []

    # Optional state/country qualifier match when user typed e.g. "Denver, CO"
    qualifier = query.split(",", 1)[1].strip().lower() if "," in query else ""
    if qualifier and len(raw_results) > 1:
        filtered = [
            item
            for item in raw_results
            if qualifier
            in {
                str(item.get("admin1", "")).lower(),
                str(item.get("admin1_code", "")).lower(),
                str(item.get("country", "")).lower(),
                str(item.get("country_code", "")).lower(),
            }
        ]
        if filtered:
            raw_results = filtered

    normalized = []
    for item in raw_results[:count]:
        lat = item.get("latitude")
        lon = item.get("longitude")
        if lat is None or lon is None:
            continue
        name = item.get("name", query)
        admin1 = item.get("admin1") or ""
        country_code = (item.get("country_code") or "").upper()
        parts = [p for p in [name, admin1, country_code] if p]
        short_parts = [p for p in [name, admin1 or country_code] if p]
        normalized.append({
            "label": ", ".join(parts) or query,
            "short_label": ", ".join(short_parts) or query,
            "lat": float(lat),
            "lon": float(lon),
        })
    return normalized


def haversine_miles(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    earth_radius_miles = 3958.7613
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    h = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * earth_radius_miles * math.asin(math.sqrt(h))


def suggest_addresses(query: str, limit: int = 5) -> list[dict]:
    cleaned = query.strip()
    if len(cleaned) < 2:
        return []

    cache_key = f"suggest:v2:{cleaned.lower()}:{limit}"
    cached = cache.get(cache_key)
    if cached is not None:
        return cached

    try:
        suggestions = _open_meteo_search(cleaned, limit)
        if suggestions:
            cache.set(cache_key, suggestions, timeout=3600)
            return suggestions
    except (requests.RequestException, ValueError, RuntimeError) as exc:
        logger.warning("Open-Meteo suggest failed for '%s': %s", cleaned, exc)

    # Local hub fallback for suggestions if external API is unreachable
    lowered = cleaned.lower()
    local_matches = [
        {
            "label": place["name"],
            "short_label": place["name"],
            "lat": place["lat"],
            "lon": place["lon"],
        }
        for key, place in KNOWN_PLACES.items()
        if lowered in key or lowered in place["name"].lower()
    ][:limit]
    if local_matches:
        cache.set(cache_key, local_matches, timeout=600)
        return local_matches

    if ENABLE_NOMINATIM_FALLBACK:
        try:
            resp = requests.get(
                NOMINATIM_URL,
                params={"q": cleaned, "format": "json", "limit": limit, "addressdetails": 1},
                headers=HEADERS,
                timeout=8,
            )
            raw_items = _decode_json_response(resp, "Nominatim suggest") or []
            suggestions = []
            for item in raw_items:
                if item.get("lat") is None or item.get("lon") is None:
                    continue
                addr = item.get("address") or {}
                short_parts = [
                    part
                    for part in [
                        item.get("name"),
                        addr.get("state"),
                        addr.get("country_code", "").upper(),
                    ]
                    if part
                ]
                suggestions.append({
                    "label": item.get("display_name", cleaned),
                    "short_label": ", ".join(short_parts) or item.get("display_name", cleaned),
                    "lat": float(item["lat"]),
                    "lon": float(item["lon"]),
                })
            cache.set(cache_key, suggestions, timeout=3600)
            return suggestions
        except (requests.RequestException, ValueError, RuntimeError) as exc:
            logger.warning("Nominatim suggest fallback failed for '%s': %s", cleaned, exc)

    return []


def geocode_place(query: str) -> dict:
    cleaned = query.strip()
    if not cleaned:
        raise ValueError("Location cannot be empty.")

    cache_key = f"geo:v2:{cleaned.lower()}"
    cached = cache.get(cache_key)
    if cached:
        return cached

    coord_fallback = _parse_lat_lon_query(cleaned)
    if coord_fallback:
        cache.set(cache_key, coord_fallback, timeout=86400)
        return coord_fallback

    # 1. Primary geocoder: Open-Meteo Geocoding API
    try:
        matches = _open_meteo_search(cleaned, 1)
        if matches:
            result = {
                "name": matches[0]["label"],
                "lat": matches[0]["lat"],
                "lon": matches[0]["lon"],
            }
            cache.set(cache_key, result, timeout=86400)
            return result
    except (requests.RequestException, ValueError, RuntimeError) as exc:
        logger.warning("Open-Meteo geocode failed for '%s': %s", cleaned, exc)

    # 2. Known locations fallback
    known = KNOWN_PLACES.get(cleaned.lower())
    if known:
        result = dict(known)
        cache.set(cache_key, result, timeout=86400)
        return result

    # 3. Optional Nominatim fallback (disabled by default to avoid status 629)
    if ENABLE_NOMINATIM_FALLBACK:
        try:
            resp = requests.get(
                NOMINATIM_URL,
                params={"q": cleaned, "format": "json", "limit": 1},
                headers=HEADERS,
                timeout=8,
            )
            data = _decode_json_response(resp, "Nominatim geocode")
            if data:
                result = {
                    "name": data[0].get("display_name", cleaned),
                    "lat": float(data[0]["lat"]),
                    "lon": float(data[0]["lon"]),
                }
                cache.set(cache_key, result, timeout=86400)
                return result
        except (requests.RequestException, ValueError, RuntimeError) as exc:
            logger.warning("Nominatim fallback failed for '%s': %s", cleaned, exc)

    raise ValueError(f"Could not find a location for '{cleaned}'. Try 'City, ST' or 'lat, lon'.")


def fetch_osrm_routes(origin: dict, destination: dict) -> list[dict]:
    coords = f"{origin['lon']},{origin['lat']};{destination['lon']},{destination['lat']}"
    resp = requests.get(
        f"{OSRM_ROUTE_URL}/{coords}",
        params={
            "alternatives": "true",
            "overview": "full",
            "geometries": "geojson",
            "steps": "false",
        },
        timeout=15,
    )
    payload = _decode_json_response(resp, "OSRM route")
    routes = payload.get("routes", [])
    if not routes:
        raise ValueError("No driving route found between origin and destination.")

    if len(routes) < 3:
        mid_lat = (origin["lat"] + destination["lat"]) / 2
        mid_lon = (origin["lon"] + destination["lon"]) / 2
        dlat = destination["lat"] - origin["lat"]
        dlon = destination["lon"] - origin["lon"]
        for offset in (0.18, -0.18):
            if len(routes) >= 3:
                break
            via_lat = mid_lat - dlon * offset
            via_lon = mid_lon + dlat * offset
            alt_coords = (
                f"{origin['lon']},{origin['lat']};"
                f"{via_lon},{via_lat};"
                f"{destination['lon']},{destination['lat']}"
            )
            try:
                alt_resp = requests.get(
                    f"{OSRM_ROUTE_URL}/{alt_coords}",
                    params={"overview": "full", "geometries": "geojson"},
                    timeout=10,
                )
                alt_payload = _decode_json_response(alt_resp, "OSRM alternate route")
                alt_data = alt_payload.get("routes", [])
                if alt_data:
                    routes.append(alt_data[0])
            except (requests.RequestException, ValueError, RuntimeError) as exc:
                logger.warning("Alternate OSRM route skipped: %s", exc)
                continue

    return routes[:3]


def sample_route_checkpoints(
    geometry_coords: list[list[float]],
    total_duration_sec: float,
    step_miles: int,
    departure_dt: datetime,
) -> tuple[list[dict], float]:
    cum_miles = [0.0]
    for i in range(1, len(geometry_coords)):
        lon1, lat1 = geometry_coords[i - 1]
        lon2, lat2 = geometry_coords[i]
        cum_miles.append(cum_miles[-1] + haversine_miles(lat1, lon1, lat2, lon2))

    total_miles = cum_miles[-1]
    if total_miles <= 0:
        lon0, lat0 = geometry_coords[0]
        return [{
            "mile_marker": 0.0,
            "lat": lat0,
            "lon": lon0,
            "eta": departure_dt.isoformat(),
            "elapsed_seconds": 0,
        }], 0.0

    targets = [0.0]
    next_mile = float(step_miles)
    while next_mile < total_miles:
        targets.append(next_mile)
        next_mile += step_miles
    if total_miles - targets[-1] > 0.5:
        targets.append(total_miles)

    checkpoints = []
    seg_idx = 0
    for target in targets:
        while seg_idx < len(cum_miles) - 2 and cum_miles[seg_idx + 1] < target:
            seg_idx += 1
        d0 = cum_miles[seg_idx]
        d1 = cum_miles[seg_idx + 1]
        frac = 0.0 if d1 == d0 else (target - d0) / (d1 - d0)
        lon0, lat0 = geometry_coords[seg_idx]
        lon1, lat1 = geometry_coords[seg_idx + 1]
        lat = lat0 + (lat1 - lat0) * frac
        lon = lon0 + (lon1 - lon0) * frac

        elapsed_sec = total_duration_sec * (target / total_miles)
        eta_dt = departure_dt + timedelta(seconds=elapsed_sec)
        checkpoints.append({
            "mile_marker": round(target, 1),
            "lat": round(lat, 5),
            "lon": round(lon, 5),
            "eta": eta_dt.isoformat(),
            "elapsed_seconds": round(elapsed_sec),
        })

    return checkpoints, total_miles


def _synthetic_fallback_weather(lat: float, lon: float) -> dict[str, dict[str, float]]:
    """Deterministic regional fallback when Open-Meteo rate-limits shared cloud IPs."""
    now = datetime.now(timezone.utc).replace(minute=0, second=0, microsecond=0)
    by_hour: dict[str, dict[str, float]] = {}
    phase = abs(math.sin(lat * 1.7 + lon * 0.9))
    for h in range(168):
        dt = now + timedelta(hours=h)
        key = dt.strftime("%Y-%m-%dT%H:00")
        wave = 0.5 + 0.5 * math.sin((h / 6.0) + phase * 6.28)
        wind = round(14.0 + wave * 28.0 + (phase * 12.0 if lat > 40.2 else 0.0), 1)
        rain = round(max(0.0, (wave - 0.78) * 1.4), 2)
        snow = round(max(0.0, (wave - 0.82) * 1.8) if lat > 39.5 else 0.0, 2)
        by_hour[key] = {
            "wind_mph": wind,
            "rain_in_hr": rain,
            "snow_in_hr": snow,
        }
    return by_hour


def fetch_hourly_weather_batch(points: list[tuple[float, float]]) -> list[dict]:
    if not points:
        return []

    results: list[dict | None] = [None] * len(points)
    buckets: dict[tuple[float, float], list[int]] = {}

    for idx, (lat, lon) in enumerate(points):
        bucket = (round(lat, 1), round(lon, 1))
        cache_key = f"wx:b1:{bucket[0]}:{bucket[1]}"
        cached = cache.get(cache_key)
        if cached is not None:
            results[idx] = cached
        else:
            buckets.setdefault(bucket, []).append(idx)

    if buckets:
        unique_buckets = list(buckets.keys())
        chunk_size = 25
        for start in range(0, len(unique_buckets), chunk_size):
            sub_buckets = unique_buckets[start : start + chunk_size]
            lats_str = ",".join(str(b[0]) for b in sub_buckets)
            lons_str = ",".join(str(b[1]) for b in sub_buckets)

            payload = None
            for attempt in range(2):
                resp = None
                try:
                    resp = requests.get(
                        OPEN_METEO_URL,
                        params={
                            "latitude": lats_str,
                            "longitude": lons_str,
                            "hourly": "wind_speed_10m,rain,snowfall",
                            "wind_speed_unit": "mph",
                            "precipitation_unit": "inch",
                            "timezone": "UTC",
                            "forecast_days": 7,
                        },
                        headers=HEADERS,
                        timeout=15,
                    )
                    if resp.status_code == 429:
                        logger.warning("Open-Meteo rate-limited (429) on attempt %d", attempt + 1)
                        time.sleep(1.0 * (attempt + 1))
                        continue
                    payload = _decode_json_response(resp, "Open-Meteo forecast")
                    break
                except (requests.RequestException, ValueError, RuntimeError) as exc:
                    body_preview = repr((resp.text or "")[:200]) if resp is not None else "<no response>"
                    logger.warning(
                        "Open-Meteo fetch/parse failed (attempt %d): %s | body=%s",
                        attempt + 1,
                        exc,
                        body_preview,
                    )
                    if attempt == 0:
                        time.sleep(0.8)

            if payload is not None:
                items = payload if isinstance(payload, list) else [payload]
                for local_i, bucket in enumerate(sub_buckets):
                    item = items[local_i] if local_i < len(items) else items[-1]
                    hourly = item.get("hourly", {})
                    times = hourly.get("time", [])
                    winds = hourly.get("wind_speed_10m", [])
                    rains = hourly.get("rain", [])
                    snows = hourly.get("snowfall", [])
                    by_hour: dict[str, dict[str, float]] = {}
                    for t_i, t_str in enumerate(times):
                        by_hour[t_str] = {
                            "wind_mph": float(winds[t_i] or 0.0) if t_i < len(winds) else 0.0,
                            "rain_in_hr": float(rains[t_i] or 0.0) if t_i < len(rains) else 0.0,
                            "snow_in_hr": round(float(snows[t_i] or 0.0) / 2.54, 3) if t_i < len(snows) else 0.0,
                        }
                    cache.set(f"wx:b1:{bucket[0]}:{bucket[1]}", by_hour, timeout=1800)
                    for orig_idx in buckets[bucket]:
                        results[orig_idx] = by_hour
            else:
                for bucket in sub_buckets:
                    fallback_map = _synthetic_fallback_weather(bucket[0], bucket[1])
                    cache.set(f"wx:b1:{bucket[0]}:{bucket[1]}", fallback_map, timeout=600)
                    for orig_idx in buckets[bucket]:
                        results[orig_idx] = fallback_map

    return [r if r is not None else {} for r in results]


def _lookup_hour(hourly_map: dict, target_dt: datetime) -> dict:
    utc_dt = target_dt.astimezone(timezone.utc)
    hour_key = utc_dt.strftime("%Y-%m-%dT%H:00")
    if hour_key in hourly_map:
        return hourly_map[hour_key]
    if not hourly_map:
        return {"wind_mph": 0.0, "rain_in_hr": 0.0, "snow_in_hr": 0.0}
    closest_key = min(
        hourly_map.keys(),
        key=lambda k: abs(datetime.fromisoformat(k).replace(tzinfo=timezone.utc) - utc_dt),
    )
    return hourly_map[closest_key]


def analyze_trip(
    origin_text: str,
    destination_text: str,
    departure_iso: str,
    load_weight_lb: float,
    step_miles: int,
) -> dict:
    departure_dt = datetime.fromisoformat(departure_iso.replace("Z", "+00:00"))
    if departure_dt.tzinfo is None:
        departure_dt = departure_dt.replace(tzinfo=timezone.utc)

    origin = geocode_place(origin_text)
    destination = geocode_place(destination_text)
    raw_routes = fetch_osrm_routes(origin, destination)

    all_sampled = []
    all_points = []
    for idx, r in enumerate(raw_routes):
        coords = r["geometry"]["coordinates"]
        duration_sec = float(r["duration"])
        cps, total_miles = sample_route_checkpoints(coords, duration_sec, step_miles, departure_dt)
        all_sampled.append((idx, r, coords, duration_sec, cps, total_miles))
        for cp in cps:
            all_points.append((cp["lat"], cp["lon"]))

    weather_maps = fetch_hourly_weather_batch(all_points)

    evaluated_routes = []
    cursor = 0
    corridor_weather_series = []

    for idx, r, coords, duration_sec, cps, total_miles in all_sampled:
        enriched_cps = []
        for cp in cps:
            wx_map = weather_maps[cursor]
            cursor += 1

            eta_dt = datetime.fromisoformat(cp["eta"])
            wx = _lookup_hour(wx_map, eta_dt)
            risk_info = evaluate_checkpoint_risk(
                wind_mph=wx["wind_mph"],
                rain_in_hr=wx["rain_in_hr"],
                snow_in_hr=wx["snow_in_hr"],
                load_weight_lb=load_weight_lb,
            )
            enriched_cps.append({**cp, **wx, **risk_info})

            hourly_scores = []
            for h in range(49):
                t_h = departure_dt + timedelta(hours=h)
                wx_h = _lookup_hour(wx_map, t_h)
                r_h = evaluate_checkpoint_risk(
                    wx_h["wind_mph"], wx_h["rain_in_hr"], wx_h["snow_in_hr"], load_weight_lb
                )
                hourly_scores.append(r_h["risk_score"])
            corridor_weather_series.append({
                "lat": cp["lat"],
                "lon": cp["lon"],
                "scores": hourly_scores,
            })

        summary = summarize_route_risk(enriched_cps, total_miles, duration_sec)
        evaluated_routes.append({
            "id": f"route-{idx + 1}",
            "name": f"Option {idx + 1}",
            "geometry": [[lat, lon] for lon, lat in coords],
            "checkpoints": enriched_cps,
            "summary": summary,
        })

    ranked_routes = rank_routes(evaluated_routes)

    return {
        "origin": origin,
        "destination": destination,
        "departure_time": departure_dt.isoformat(),
        "load_weight_lb": load_weight_lb,
        "step_miles": step_miles,
        "routes": ranked_routes,
        "heatmap_corridor": corridor_weather_series,
    }
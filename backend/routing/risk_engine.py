RISK_LEVELS = ["Low", "Moderate", "High", "Severe", "No Travel"]
RISK_SCORE = {level: idx + 1 for idx, level in enumerate(RISK_LEVELS)}


def classify_wind(wind_mph: float) -> str:
    if wind_mph >= 55:
        return "No Travel"
    if wind_mph >= 45:
        return "Severe"
    if wind_mph >= 35:
        return "High"
    if wind_mph >= 25:
        return "Moderate"
    return "Low"


def classify_rain(rain_in_hr: float) -> str:
    if rain_in_hr > 1.00:
        return "No Travel"
    if rain_in_hr >= 0.50:
        return "Severe"
    if rain_in_hr >= 0.25:
        return "High"
    if rain_in_hr >= 0.10:
        return "Moderate"
    return "Low"


def classify_snow(snow_in_hr: float) -> str:
    if snow_in_hr > 3.0:
        return "No Travel"
    if snow_in_hr >= 2.0:
        return "Severe"
    if snow_in_hr >= 1.0:
        return "High"
    if snow_in_hr >= 0.5:
        return "Moderate"
    return "Low"


def _max_risk(*levels: str) -> str:
    return max(levels, key=lambda lvl: RISK_SCORE[lvl])


def evaluate_checkpoint_risk(
    wind_mph: float,
    rain_in_hr: float,
    snow_in_hr: float,
    load_weight_lb: float,
) -> dict:
    wind_risk = classify_wind(wind_mph)
    rain_risk = classify_rain(rain_in_hr)
    snow_risk = classify_snow(snow_in_hr)
    overall = _max_risk(wind_risk, rain_risk, snow_risk)

    load_override_applied = None

    # Load overrides apply on top of base thresholds:
    # >= 55 mph -> No Travel for any load
    # 45-54 mph + > 30,000 lb -> No Travel
    # 35-44 mph + > 40,000 lb -> Severe
    if wind_mph >= 55:
        overall = _max_risk(overall, "No Travel")
        load_override_applied = "Wind >= 55 mph (No Travel for all loads)"
    elif 45 <= wind_mph <= 54 and load_weight_lb > 30000:
        overall = _max_risk(overall, "No Travel")
        load_override_applied = "Wind 45-54 mph with load > 30,000 lb -> No Travel"
    elif 35 <= wind_mph <= 44 and load_weight_lb > 40000:
        overall = _max_risk(overall, "Severe")
        load_override_applied = "Wind 35-44 mph with load > 40,000 lb -> Severe"

    return {
        "risk": overall,
        "risk_score": RISK_SCORE[overall],
        "breakdown": {
            "wind": wind_risk,
            "rain": rain_risk,
            "snow": snow_risk,
        },
        "load_override": load_override_applied,
    }


def summarize_route_risk(checkpoints: list[dict], total_miles: float, duration_seconds: float) -> dict:
    if not checkpoints:
        return {
            "no_travel_miles": 0.0,
            "severe_miles": 0.0,
            "high_miles": 0.0,
            "moderate_miles": 0.0,
            "low_miles": 0.0,
            "average_risk_score": 1.0,
            "max_risk": "Low",
            "duration_minutes": round(duration_seconds / 60.0, 1),
            "total_miles": round(total_miles, 1),
        }

    miles_by_risk = {lvl: 0.0 for lvl in RISK_LEVELS}
    for idx, cp in enumerate(checkpoints):
        if idx < len(checkpoints) - 1:
            seg_miles = max(0.0, checkpoints[idx + 1]["mile_marker"] - cp["mile_marker"])
        else:
            seg_miles = max(0.0, total_miles - cp["mile_marker"])
        miles_by_risk[cp["risk"]] += seg_miles

    avg_score = sum(cp["risk_score"] for cp in checkpoints) / len(checkpoints)
    max_risk = _max_risk(*(cp["risk"] for cp in checkpoints))

    return {
        "no_travel_miles": round(miles_by_risk["No Travel"], 1),
        "severe_miles": round(miles_by_risk["Severe"], 1),
        "high_miles": round(miles_by_risk["High"], 1),
        "moderate_miles": round(miles_by_risk["Moderate"], 1),
        "low_miles": round(miles_by_risk["Low"], 1),
        "average_risk_score": round(avg_score, 2),
        "max_risk": max_risk,
        "duration_minutes": round(duration_seconds / 60.0, 1),
        "total_miles": round(total_miles, 1),
    }


def build_recommendation_reason(route: dict, all_routes: list[dict]) -> str:
    s = route["summary"]
    others = [r for r in all_routes if r is not route]
    if not others:
        return (
            f"Picked as top option ({s['severe_miles']} Severe mi, "
            f"{s['high_miles']} High mi, avg risk {s['average_risk_score']})."
        )

    reasons = []
    if s["no_travel_miles"] < min(o["summary"]["no_travel_miles"] for o in others):
        reasons.append("avoids No Travel segments")
    if s["severe_miles"] < min(o["summary"]["severe_miles"] for o in others):
        reasons.append(f"fewer Severe miles ({s['severe_miles']} mi)")
    if s["high_miles"] < min(o["summary"]["high_miles"] for o in others):
        reasons.append(f"fewer High-risk miles ({s['high_miles']} mi)")
    if s["average_risk_score"] < min(o["summary"]["average_risk_score"] for o in others):
        reasons.append(f"lower avg risk ({s['average_risk_score']})")
    if s["duration_minutes"] <= min(o["summary"]["duration_minutes"] for o in others):
        reasons.append("shortest drive time")

    if not reasons:
        reasons.append(
            f"best balance of risk ({s['severe_miles']} Severe mi, {s['high_miles']} High mi) and drive time"
        )

    return "Top pick: " + ", ".join(reasons) + "."


def rank_routes(routes: list[dict]) -> list[dict]:
    # Order: avoid No Travel -> fewest Severe miles -> fewest High miles -> lowest avg risk -> shortest time
    ranked = sorted(
        routes,
        key=lambda r: (
            r["summary"]["no_travel_miles"],
            r["summary"]["severe_miles"],
            r["summary"]["high_miles"],
            r["summary"]["average_risk_score"],
            r["summary"]["duration_minutes"],
        ),
    )
    top_summary = ranked[0]["summary"] if ranked else None
    for idx, route in enumerate(ranked):
        route["recommended"] = idx == 0
        route["rank"] = idx + 1
        route["recommendation_reason"] = (
            build_recommendation_reason(route, ranked) if idx == 0 else None
        )
        if top_summary and idx > 0:
            route["delta_vs_recommended"] = {
                "duration_minutes": round(
                    route["summary"]["duration_minutes"] - top_summary["duration_minutes"], 1
                ),
                "severe_miles": round(
                    route["summary"]["severe_miles"] - top_summary["severe_miles"], 1
                ),
                "high_miles": round(
                    route["summary"]["high_miles"] - top_summary["high_miles"], 1
                ),
            }
        else:
            route["delta_vs_recommended"] = {
                "duration_minutes": 0.0,
                "severe_miles": 0.0,
                "high_miles": 0.0,
            }
    return ranked

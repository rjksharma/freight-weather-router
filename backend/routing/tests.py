from django.test import SimpleTestCase
from .risk_engine import evaluate_checkpoint_risk, rank_routes


class RiskEngineTests(SimpleTestCase):
    def test_wind_and_load_rules(self):
        # 35-44 mph: High at <=40k lb, Severe above 40k lb
        self.assertEqual(evaluate_checkpoint_risk(40, 0, 0, 38000)["risk"], "High")
        self.assertEqual(evaluate_checkpoint_risk(40, 0, 0, 42000)["risk"], "Severe")

        # 45-54 mph: Severe at <=30k lb, No Travel above 30k lb
        self.assertEqual(evaluate_checkpoint_risk(48, 0, 0, 28000)["risk"], "Severe")
        self.assertEqual(evaluate_checkpoint_risk(48, 0, 0, 32000)["risk"], "No Travel")

        # >= 55 mph: No Travel regardless of load
        self.assertEqual(evaluate_checkpoint_risk(55, 0, 0, 5000)["risk"], "No Travel")

    def test_rain_and_snow_thresholds(self):
        self.assertEqual(evaluate_checkpoint_risk(10, 0.30, 0, 20000)["risk"], "High")
        self.assertEqual(evaluate_checkpoint_risk(10, 1.05, 0, 20000)["risk"], "No Travel")
        self.assertEqual(evaluate_checkpoint_risk(10, 0, 1.5, 20000)["risk"], "High")
        self.assertEqual(evaluate_checkpoint_risk(10, 0, 3.2, 20000)["risk"], "No Travel")

    def test_route_ranking_priority_reason_and_delta(self):
        routes = [
            {
                "id": "r-fast-severe",
                "summary": {
                    "no_travel_miles": 0,
                    "severe_miles": 20,
                    "high_miles": 10,
                    "average_risk_score": 2.0,
                    "duration_minutes": 180,
                },
            },
            {
                "id": "r-safe-longer",
                "summary": {
                    "no_travel_miles": 0,
                    "severe_miles": 0,
                    "high_miles": 25,
                    "average_risk_score": 2.4,
                    "duration_minutes": 240,
                },
            },
        ]
        ranked = rank_routes(routes)
        self.assertEqual(ranked[0]["id"], "r-safe-longer")
        self.assertTrue(ranked[0]["recommended"])
        self.assertIn("Severe miles", ranked[0]["recommendation_reason"])
        self.assertEqual(ranked[1]["delta_vs_recommended"]["duration_minutes"], -60.0)

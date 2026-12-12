from rest_framework import status
from rest_framework.response import Response
from rest_framework.views import APIView
from .services import analyze_trip, suggest_addresses


class HealthCheckView(APIView):
    def get(self, request):
        return Response({"status": "ok"})


class SuggestAddressView(APIView):
    def get(self, request):
        query = (request.query_params.get("q") or "").strip()
        if len(query) < 2:
            return Response({"suggestions": []})
        try:
            suggestions = suggest_addresses(query, limit=5)
            return Response({"suggestions": suggestions})
        except Exception:
            return Response({"suggestions": []})


class AnalyzeRoutesView(APIView):
    def post(self, request):
        data = request.data
        origin = (data.get("origin") or "").strip()
        destination = (data.get("destination") or "").strip()
        departure_time = data.get("departure_time")
        load_weight = data.get("load_weight", 35000)
        step_miles = int(data.get("step_miles", 25))

        if not origin or not destination or not departure_time:
            return Response(
                {"error": "Origin, destination, and departure time are required."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        if step_miles not in (10, 25, 50):
            return Response(
                {"error": "Sampling interval must be 10, 25, or 50 miles."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        try:
            result = analyze_trip(
                origin_text=origin,
                destination_text=destination,
                departure_iso=departure_time,
                load_weight_lb=float(load_weight),
                step_miles=step_miles,
            )
            return Response(result)
        except ValueError as exc:
            return Response({"error": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        except Exception as exc:
            return Response(
                {"error": f"Routing or weather service error: {exc}"},
                status=status.HTTP_502_BAD_GATEWAY,
            )

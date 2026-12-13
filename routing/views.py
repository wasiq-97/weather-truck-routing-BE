from rest_framework.response import Response
from rest_framework.views import APIView

from .serializers import PlanRequestSerializer
from .services.errors import PlannerError
from .services.ors import autocomplete
from .services.planner import plan_trip


class HealthView(APIView):
    def get(self, request):
        return Response({"status": "ok"})


class SuggestView(APIView):
    """GET /api/geocode/?q=dall -> {"results": [{label, lat, lon}, ...]} for the location dropdown."""

    MIN_CHARS = 3

    def get(self, request):
        text = request.query_params.get("q", "").strip()[:200]
        if len(text) < self.MIN_CHARS:
            return Response({"results": []})
        try:
            return Response({"results": autocomplete(text)})
        except PlannerError as exc:
            return Response({"error": str(exc)}, status=exc.status)


class PlanView(APIView):
    """POST /api/plan/ -> routes, checkpoints, risk, recommendation and heatmap data."""

    def post(self, request):
        serializer = PlanRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            return Response(plan_trip(**serializer.validated_data))
        except PlannerError as exc:
            return Response({"error": str(exc)}, status=exc.status)

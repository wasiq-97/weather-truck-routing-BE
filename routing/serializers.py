from rest_framework import serializers

CHECKPOINT_INTERVALS = (10, 25, 50)


class LocationSerializer(serializers.Serializer):
    """A place the user picked from the autocomplete list."""

    label = serializers.CharField(max_length=300)
    lat = serializers.FloatField(min_value=-90, max_value=90)
    lon = serializers.FloatField(min_value=-180, max_value=180)


class PlanRequestSerializer(serializers.Serializer):
    origin = LocationSerializer()
    destination = LocationSerializer()
    departure = serializers.DateTimeField()
    load_weight_lb = serializers.IntegerField(min_value=0, max_value=120000)
    interval_miles = serializers.ChoiceField(choices=CHECKPOINT_INTERVALS, default=25)

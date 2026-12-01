"""OpenAPI shapes of the external catalog API (ticket 06).

Documentation only: the views build their payloads in ``api.py``;
``tests/test_api_docs.py`` checks that real payloads use exactly these keys.
"""

from __future__ import annotations

from rest_framework import serializers

from .models import CategoryItem, ExternalService


class ExternalServiceCapabilitiesSchema(serializers.Serializer):
    show_uncurated = serializers.BooleanField(help_text="Offer an 'All datasets' list of uncurated data.")
    full_load = serializers.BooleanField(help_text="Allow loading all features at once (OGC).")
    live_updates = serializers.BooleanField(help_text="Allow MQTT live updates (SensorThings).")
    server_filters = serializers.BooleanField(help_text="Allow attribute selection and server filters (OGC).")
    max_features = serializers.IntegerField(allow_null=True, help_text="Per-load feature cap; null = app default.")


class ExternalServiceSchema(serializers.Serializer):
    id = serializers.UUIDField(help_text="Service id.")
    slug = serializers.SlugField(help_text="Stable id; items reference services by slug.")
    service_type = serializers.ChoiceField(
        choices=ExternalService.ServiceType.choices, help_text="`ogc_api_features` or `sensorthings`."
    )
    title = serializers.CharField(help_text="Display title.")
    base_url = serializers.URLField(help_text="Fetch features/observations directly from here.")
    attribution = serializers.CharField(allow_blank=True, help_text="Attribution text to show with the data.")
    capabilities = ExternalServiceCapabilitiesSchema(help_text="What the map client may do with this service.")
    mqtt_url = serializers.CharField(
        required=False, allow_blank=True, help_text="SensorThings services only; may be empty."
    )


class ExternalCategorySummarySchema(serializers.Serializer):
    slug = serializers.SlugField(help_text="Stable id; use it in the category detail path.")
    title = serializers.CharField(help_text="Display title.")
    description = serializers.CharField(allow_blank=True, help_text="Short description; may be empty.")
    display_order = serializers.IntegerField(help_text="Sort position; lower first.")
    item_count = serializers.IntegerField(help_text="Items listed to the caller.")


class OgcSourceSchema(serializers.Serializer):
    dataset_id = serializers.CharField(allow_blank=True, help_text="Empty for a single landing page.")
    dataset_title = serializers.CharField(allow_blank=True)
    collection_id = serializers.CharField(help_text="Exactly one collection per item.")


class SensorThingsSourceSchema(serializers.Serializer):
    service_name = serializers.CharField(help_text="Datastream properties.serviceName")
    layer_name = serializers.CharField(help_text="Datastream properties.layerName")


class FilterConditionSchema(serializers.Serializer):
    property = serializers.CharField(help_text="Attribute name.")
    operator = serializers.ChoiceField(
        choices=["eq", "neq", "lt", "lte", "gt", "gte", "contains"], help_text="Comparison operator."
    )
    value = serializers.JSONField(help_text="String, number or boolean.")


class OgcDefaultsSchema(serializers.Serializer):
    properties = serializers.ListField(child=serializers.CharField(), help_text="Empty = all attributes.")
    filter = FilterConditionSchema(many=True, help_text="Initial filter conditions; empty = none.")


class ItemStyleSchema(serializers.Serializer):
    color = serializers.RegexField(r"^#[0-9a-fA-F]{6}$", help_text="Hex color of the item on the map.")


class ItemLoadingSchema(serializers.Serializer):
    min_zoom = serializers.FloatField(allow_null=True, help_text="Zoom level from which to load data; null = no limit.")


class ItemAvailabilitySchema(serializers.Serializer):
    state = serializers.ChoiceField(
        choices=CategoryItem.AvailabilityState.choices, help_text="UNKNOWN until the first health check."
    )
    feature_count = serializers.IntegerField(
        allow_null=True, help_text="Features (OGC) or datastreams (SensorThings); use instead of $count."
    )
    checked_at = serializers.DateTimeField(allow_null=True, help_text="Time of the last health check; null until checked.")


class ExternalCategoryItemSchema(serializers.Serializer):
    id = serializers.UUIDField(help_text="Item id.")
    title = serializers.CharField(help_text="From the service.")
    description = serializers.CharField(allow_blank=True, help_text="From the service; may be long or empty.")
    service = serializers.SlugField(help_text="Slug of a service in external-services.")
    service_type = serializers.ChoiceField(
        choices=ExternalService.ServiceType.choices, help_text="Type of the item's service."
    )
    ogc = OgcSourceSchema(required=False, help_text="OGC API items only.")
    defaults = OgcDefaultsSchema(required=False, help_text="OGC API items only: initial query.")
    sensorthings = SensorThingsSourceSchema(required=False, help_text="SensorThings items only.")
    style = ItemStyleSchema(help_text="Map styling.")
    loading = ItemLoadingSchema(help_text="Loading hints.")
    availability = ItemAvailabilitySchema(help_text="Result of the last health check.")


class ExternalCategoryDetailSchema(serializers.Serializer):
    slug = serializers.SlugField(help_text="Category slug.")
    title = serializers.CharField(help_text="Display title.")
    description = serializers.CharField(allow_blank=True, help_text="Short description; may be empty.")
    items = ExternalCategoryItemSchema(many=True, help_text="Listed items in display order.")


class NotFoundSchema(serializers.Serializer):
    detail = serializers.CharField(help_text="Reason, for example `Category not found.`")

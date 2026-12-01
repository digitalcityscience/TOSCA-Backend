import json
from collections import Counter
from zoneinfo import ZoneInfoNotFoundError

from django.contrib.contenttypes.models import ContentType
from django.contrib.gis.geos import GEOSGeometry, Polygon
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import transaction
from drf_spectacular.utils import extend_schema_field, extend_schema_serializer
from rest_framework import serializers
from rest_framework_gis.serializers import GeoFeatureModelSerializer

from tosca_api.apps.core.editorjs import validate_and_normalize
from tosca_api.apps.featurelinks.models import FeatureLink
from tosca_api.apps.geodata_providers.api.serializers import (
    LayerSummarySerializer,
    LayerUUIDListField,
)

from .models import (
    Event,
    EventLayer,
    EventSeries,
    EventTerm,
    EventType,
    LANGUAGE_CHOICES,
    PublicHealthEventProfile,
    TaxonomyDimension,
    TaxonomyTerm,
    VALID_WEEKDAYS,
)
from .services import (
    EVENT_TEMPLATE_FIELDS,
    KEEP_EXISTING_TERMS,
    build_occurrence_specs,
    get_event_taxonomy_assignments,
    get_base_template_event,
    orchestrate_series_create,
    orchestrate_series_update,
    persist_explicit_dates,
    resolve_series_navigation,
    resolve_taxonomy_assignments,
    serialize_occurrence_events,
    serialize_taxonomy_assignments,
    validate_publish_requirements,
)

EVENT_SERIES_FIELDS = {
    "campaign",
    "event_type",
    "name",
    "default_content",
    "series_mode",
    "recurrence_type",
    "start_date",
    "end_date",
    "occurrence_count",
    "interval",
    "start_time",
    "end_time",
    "timezone",
    "monthly_rule_type",
    "day_of_month",
    "week_of_month",
    "weekday_of_month",
    "by_weekday",
    "notes",
}

EXCEPTION_TRIGGER_FIELDS = {
    "title",
    "summary",
    "start_datetime",
    "end_datetime",
    "location_mode",
    "location",
    "venue_address",
    "district",
    "online_url",
    "online_platform",
    "access_notes",
    "provider_name",
    "provider_address",
    "provider_phone",
    "provider_email",
    "provider_social",
    "provider_url",
    "language",
    "language_note",
    "lead_name",
    "external_url",
    "status",
    "visibility",
}



# =============================================================================
# Schema descriptions shared by serializers and view parameters
# =============================================================================

POINT_SCHEMA = {
    "type": "object",
    "description": "GeoJSON Point. Coordinates are [longitude, latitude] in SRID 4326.",
    "properties": {
        "type": {"type": "string", "enum": ["Point"]},
        "coordinates": {
            "type": "array",
            "items": {"type": "number"},
            "minItems": 2,
            "maxItems": 3,
            "example": [13.41, 52.52],
        },
    },
    "required": ["type", "coordinates"],
}

POLYGON_SCHEMA = {
    "oneOf": [
        {
            "type": "object",
            "description": "GeoJSON Polygon, one array of rings of [longitude, latitude] positions.",
            "properties": {
                "type": {"type": "string", "enum": ["Polygon"]},
                "coordinates": {
                    "type": "array",
                    "items": {"type": "array", "items": {"type": "array", "items": {"type": "number"}}},
                },
            },
            "required": ["type", "coordinates"],
        },
        {
            "type": "object",
            "description": "GeoJSON MultiPolygon, an array of polygon coordinate arrays.",
            "properties": {
                "type": {"type": "string", "enum": ["MultiPolygon"]},
                "coordinates": {
                    "type": "array",
                    "items": {
                        "type": "array",
                        "items": {"type": "array", "items": {"type": "array", "items": {"type": "number"}}},
                    },
                },
            },
            "required": ["type", "coordinates"],
        },
    ],
    "description": (
        "GeoJSON Polygon or MultiPolygon in [longitude, latitude] order. "
        "SRID 4326 is assumed when the geometry carries none."
    ),
}

EDITORJS_SCHEMA = {
    "type": "object",
    "description": (
        "Editor.js document: an object with a `blocks` array. Block types and "
        "sanitizing follow the GeoStories API."
    ),
    "properties": {
        "time": {"type": "integer", "description": "Editor.js save timestamp in milliseconds."},
        "version": {"type": "string", "description": "Editor.js version string."},
        "blocks": {
            "type": "array",
            "items": {"type": "object", "additionalProperties": True},
            "description": "Ordered content blocks, each with a `type` and a `data` object.",
        },
    },
}


class GeoJSONPointField(serializers.JSONField):
    """JSONField that documents its value as a GeoJSON Point (behaviour unchanged)."""


extend_schema_field(POINT_SCHEMA)(GeoJSONPointField)


class GeoJSONPolygonField(serializers.JSONField):
    """JSONField that documents its value as a GeoJSON Polygon or MultiPolygon."""


extend_schema_field(POLYGON_SCHEMA)(GeoJSONPolygonField)


class EditorJSDocumentField(serializers.JSONField):
    """JSONField that documents its value as an Editor.js document."""


extend_schema_field(EDITORJS_SCHEMA)(EditorJSDocumentField)


# Query-parameter and filter-body descriptions. Used as ``help_text`` on
# BBoxSerializer and GeometryFilterSerializer and as OpenApiParameter
# descriptions on the list and map operations.
FILTER_HELP = {
    "campaign_id": "Only events of this campaign (UUID).",
    "event_type_id": "Only events of this event type (UUID).",
    "dimension_id": (
        "Only events with at least one term of this taxonomy dimension (UUID). "
        "Takes one value. Combined with the other filters by AND."
    ),
    "term_id": (
        "Only events assigned this taxonomy term (UUID). Takes one value. "
        "Combined with the other filters by AND."
    ),
    "profile_key": (
        "Only events whose event type has this profile key, for example `public_health`. "
        "An empty value (`profile_key=`) selects events without a profile, including events "
        "without an event type. Omit the parameter to apply no profile filter."
    ),
    "dimension_code": (
        "Like `dimension_id`, by the stable dimension code, for example `field_of_action`. "
        "Must not be empty when sent."
    ),
    "term_code": (
        "Like `term_id`, by the stable term code, for example `sport_bewegung`. "
        "Must not be empty when sent."
    ),
    "include_past": (
        "When false (default), only events with `start_datetime` now or later are returned. "
        "Set true to include events that already started."
    ),
    "start_after": "Only events with `start_datetime` at or after this ISO 8601 datetime.",
    "start_before": "Only events with `start_datetime` at or before this ISO 8601 datetime.",
    "status": (
        "Event status. Defaults to `published` for every caller. Only organization members "
        "and platform-exempt callers can list `draft` or `cancelled`; for everyone else the "
        "value is forced to `published`."
    ),
    "visibility": (
        "Filter on the event's own deprecated `visibility` field (`public` or `private`). "
        "No default. Callers without organization scope are forced to `public`."
    ),
    "bbox": (
        "Bounding box `min_lon,min_lat,max_lon,max_lat` (longitude -180 to 180, latitude "
        "-90 to 90, minimum below maximum). Limits `spatial_events` to features inside the "
        "box. Online, by_arrangement and home_visit events are never removed by it. "
        "Accepted by the map endpoint only."
    ),
    "geometry": POLYGON_SCHEMA["description"]
    + " Online, by_arrangement and home_visit events match every polygon.",
}

# =============================================================================
# Nested Serializers
# =============================================================================


PROFILE_KEY_PUBLIC_HEALTH = "public_health"


@extend_schema_serializer(component_name="PublicHealthProfile")
class PublicHealthProfileSerializer(serializers.ModelSerializer):
    """Typed profile block for events whose event type has profile_key `public_health`.

    It is the only profile block the API reads and writes.
    """

    class Meta:
        model = PublicHealthEventProfile
        fields = [
            "target_age_note",
            "registration",
            "short_notice_possible",
            "cost_amount_eur",
            "reduced_amount_eur",
            "subsidy_program",
            "transit_note",
            "insurance_eligible",
            "referral_required",
        ]
        extra_kwargs = {
            "target_age_note": {"help_text": "Free-text age note for the target group, up to 120 characters."},
            "registration": {
                "help_text": "Registration need: `required`, `not_required`, `by_arrangement`, or an empty string when unset."
            },
            "short_notice_possible": {"help_text": "True when joining at short notice is possible."},
            "cost_amount_eur": {
                "help_text": "Regular price in euros as a decimal string, or null for none. Must not be negative."
            },
            "reduced_amount_eur": {
                "help_text": (
                    "Reduced price in euros as a decimal string, or null. Must not be negative and "
                    "must not exceed `cost_amount_eur` when both are set."
                )
            },
            "subsidy_program": {"help_text": "Name of a subsidy program, up to 255 characters."},
            "transit_note": {"help_text": "How to get there by public transport, up to 255 characters."},
            "insurance_eligible": {"help_text": "True when health insurance may cover the cost."},
            "referral_required": {"help_text": "True when a medical referral is required."},
        }

    def validate(self, attrs):
        cost = attrs.get("cost_amount_eur")
        reduced = attrs.get("reduced_amount_eur")
        if cost is not None and cost < 0:
            raise serializers.ValidationError(
                {"cost_amount_eur": "cost_amount_eur must be non-negative."}
            )
        if reduced is not None and reduced < 0:
            raise serializers.ValidationError(
                {"reduced_amount_eur": "reduced_amount_eur must be non-negative."}
            )
        if cost is not None and reduced is not None and reduced > cost:
            raise serializers.ValidationError(
                {"reduced_amount_eur": "reduced_amount_eur cannot exceed cost_amount_eur."}
            )
        return attrs


def _profile_key_for_event_type(event_type) -> str:
    if event_type is None:
        return ""
    return event_type.profile_key or ""


class EventFeatureLinkSerializer(serializers.ModelSerializer):
    """Outgoing FeatureLink with target type hydrated for navigation."""

    target_type = serializers.SerializerMethodField(
        help_text="Kind of the linked resource: `geostory`, `event` or `geofeedback`."
    )

    class Meta:
        model = FeatureLink
        fields = ["id", "target_content_type", "target_object_id", "target_type", "link_type"]
        read_only_fields = fields
        extra_kwargs = {
            "id": {"help_text": "Feature link UUID."},
            "target_content_type": {"help_text": "Numeric content type id of the linked resource."},
            "target_object_id": {
                "help_text": "UUID of the linked resource. Resolve it with the endpoint for `target_type`."
            },
            "link_type": {"help_text": "Relation to the target: `direct`, `read_more` or `action`."},
        }

    @extend_schema_field({"type": "string", "enum": ["geostory", "event", "geofeedback"]})
    def get_target_type(self, obj) -> str:
        return obj.target_content_type.model


class EventLayerSerializer(serializers.ModelSerializer):
    """
    Serializer for EventLayer through model.

    Embeds the canonical Layer summary plus per-event display_order.
    """

    layer = LayerSummarySerializer(read_only=True, help_text="Summary of the catalog layer.")

    class Meta:
        model = EventLayer
        fields = ["layer", "display_order"]
        read_only_fields = fields
        extra_kwargs = {
            "display_order": {"help_text": "Zero-based position of the layer; layers are listed in this order."}
        }


class EventTypeRegistrySerializer(serializers.ModelSerializer):
    """Public event-type registry payload for frontend filter/bootstrap state."""

    profile_key = serializers.SerializerMethodField(
        help_text="Profile key of the type, for example `public_health`. Empty string for core types."
    )

    class Meta:
        model = EventType
        fields = ["id", "code", "label", "profile_mode", "profile_key"]
        read_only_fields = fields
        extra_kwargs = {
            "id": {"help_text": "Event type UUID. Matches `event_type` in event payloads."},
            "code": {"help_text": "Unique stable code."},
            "label": {"help_text": "Display text."},
            "profile_mode": {
                "help_text": "`core` for types without a profile, `extension` for types with a typed profile."
            },
        }

    def get_profile_key(self, obj) -> str:
        return obj.profile_key or ""


class EventTaxonomyTermRegistrySerializer(serializers.ModelSerializer):
    """Public taxonomy term payload for frontend filters."""

    parent_id = serializers.UUIDField(
        read_only=True,
        allow_null=True,
        help_text="UUID of the parent term for nested terms, otherwise null.",
    )

    class Meta:
        model = TaxonomyTerm
        fields = ["id", "code", "label", "parent_id", "is_active"]
        read_only_fields = fields
        extra_kwargs = {
            "id": {"help_text": "Term UUID."},
            "code": {"help_text": "Stable term code, identical across installations."},
            "label": {"help_text": "Display text."},
            "is_active": {"help_text": "Always true here; inactive terms are left out of the registry."},
        }


class EventTaxonomyDimensionRegistrySerializer(serializers.ModelSerializer):
    """Public taxonomy dimension payload with active terms."""

    terms = EventTaxonomyTermRegistrySerializer(
        many=True,
        read_only=True,
        help_text="Active terms of the dimension, ordered by parent, sort order, then label.",
    )

    class Meta:
        model = TaxonomyDimension
        fields = ["id", "code", "label", "selection_mode", "terms"]
        read_only_fields = fields
        extra_kwargs = {
            "id": {"help_text": "Dimension UUID."},
            "code": {"help_text": "Stable dimension code, identical across installations."},
            "label": {"help_text": "Display text."},
            "selection_mode": {
                "help_text": "`single` allows one term per event in this dimension, `multiple` allows several."
            },
        }


class EventTaxonomyRegistrySerializer(serializers.Serializer):
    """Body of the taxonomy registry response."""

    profile_key = serializers.CharField(
        help_text="The requested `profile_key`, trimmed. Empty string when omitted.",
        allow_blank=True,
    )
    dimensions = EventTaxonomyDimensionRegistrySerializer(
        many=True,
        help_text=(
            "Active dimensions: the global ones (empty profile key) plus those of the requested "
            "profile, ordered by sort order then label."
        ),
    )


class CompactTermSerializer(serializers.Serializer):
    code = serializers.CharField(help_text="Stable term code.")
    label = serializers.CharField(help_text="Display text.")


class CompactTaxonomyAssignmentSerializer(serializers.Serializer):
    """Taxonomy chip used in list, map and within items."""

    dimension_code = serializers.CharField(help_text="Stable dimension code.")
    dimension_label = serializers.CharField(help_text="Dimension display text.")
    terms = CompactTermSerializer(many=True, help_text="Assigned terms of this dimension.")


class SeriesOccurrenceRefSerializer(serializers.Serializer):
    id = serializers.UUIDField(help_text="Event UUID of the neighbouring occurrence.")
    start_datetime = serializers.DateTimeField(help_text="Start of the neighbouring occurrence.")


class EventSeriesNavigationSerializer(serializers.Serializer):
    """Series block of an event detail: position in the series and neighbours."""

    id = serializers.UUIDField(help_text="Series UUID. The full schedule is at GET /api/v1/event-series/{id}/.")
    name = serializers.CharField(help_text="Series name; may be empty.")
    occurrence_index = serializers.IntegerField(
        allow_null=True, help_text="Position of this event in the series."
    )
    total_occurrences = serializers.IntegerField(help_text="Number of events in the series.")
    is_exception = serializers.BooleanField(
        help_text="True when the event was edited away from the series template."
    )
    original_start_datetime = serializers.DateTimeField(
        allow_null=True, help_text="Start before the event was moved, or null."
    )
    previous_occurrence = SeriesOccurrenceRefSerializer(
        allow_null=True, help_text="Previous occurrence, or null at the start of the series."
    )
    next_occurrence = SeriesOccurrenceRefSerializer(
        allow_null=True, help_text="Next occurrence, or null at the end of the series."
    )


def _compact_taxonomy_assignments(obj) -> list[dict]:
    """Return list/map taxonomy chips without UUID/edit-only metadata."""
    taxonomy_terms = [
        event_term.term for event_term in obj.event_terms.all() if event_term.term is not None
    ]
    assignments = serialize_taxonomy_assignments(taxonomy_terms)
    return [
        {
            "dimension_code": assignment["dimension_code"],
            "dimension_label": assignment["dimension_label"],
            "terms": [
                {
                    "code": term["code"],
                    "label": term["label"],
                }
                for term in assignment["terms"]
            ],
        }
        for assignment in assignments
    ]


class TaxonomyAssignmentSerializer(serializers.Serializer):
    """Single grouped taxonomy assignment entry (write shape)."""

    dimension_id = serializers.UUIDField(
        help_text=(
            "Taxonomy dimension UUID. Must be active, appear once per payload, and have an empty "
            "profile key or the event type's own profile key."
        )
    )
    term_ids = serializers.ListField(
        child=serializers.UUIDField(),
        allow_empty=False,
        help_text=(
            "UUIDs of active terms of that dimension. A dimension with selection mode `single` "
            "allows one term."
        ),
    )


class TaxonomyAssignmentReadTermSerializer(serializers.Serializer):
    """Hydrated taxonomy term payload for read responses."""

    id = serializers.UUIDField(help_text="Term UUID.")
    code = serializers.CharField(help_text="Stable term code.")
    label = serializers.CharField(help_text="Display text.")
    parent_id = serializers.UUIDField(allow_null=True, help_text="Parent term UUID, or null.")
    is_active = serializers.BooleanField(help_text="Whether the term is active.")


class TaxonomyAssignmentReadSerializer(serializers.Serializer):
    """Grouped taxonomy assignment payload for read responses."""

    dimension_id = serializers.UUIDField(help_text="Dimension UUID.")
    dimension_code = serializers.CharField(help_text="Stable dimension code.")
    dimension_label = serializers.CharField(help_text="Dimension display text.")
    selection_mode = serializers.CharField(help_text="`single` or `multiple`.")
    profile_key = serializers.CharField(
        allow_blank=True,
        help_text="Empty string for dimensions open to every event, else the profile the dimension belongs to.",
    )
    term_ids = serializers.ListField(child=serializers.UUIDField(), help_text="UUIDs of the assigned terms.")
    terms = TaxonomyAssignmentReadTermSerializer(many=True, help_text="The assigned terms.")


# =============================================================================
# Event Serializers
# =============================================================================

_EVENT_HELP = {
    "id": "Event UUID.",
    "title": "Event title, up to 255 characters.",
    "summary": "Short teaser shown on cards, up to 100 characters. Required when status is `published`.",
    "campaign": (
        "UUID of the campaign the event belongs to. On write it must belong to the caller's organization."
    ),
    "event_type": (
        "UUID of the event type (see GET /api/v1/event-types/), or null. Its profile key decides "
        "which profile block and which taxonomy dimensions apply."
    ),
    "start_datetime": "Start, ISO 8601. Required for every event, including by_arrangement and home_visit.",
    "end_datetime": "End, ISO 8601. Must not be before `start_datetime`.",
    "location_mode": (
        "How the event is delivered. `physical` and `hybrid` require `location`; `online` and "
        "`hybrid` require `online_url` or `online_platform`; `online`, `by_arrangement` and "
        "`home_visit` must have `location` null."
    ),
    "location": "GeoJSON Point [longitude, latitude] in SRID 4326, or null for modes without a location.",
    "venue_address": "Street address of the venue, up to 512 characters.",
    "district": "District or neighborhood, free text up to 120 characters.",
    "online_url": "Link to join online. Not the page with more information, which is `external_url`.",
    "online_platform": "Name of the online platform, up to 255 characters.",
    "access_notes": "Free text on access: the registration flow for by_arrangement, the served area for home_visit.",
    "provider_name": "Name of the offering organization, up to 255 characters.",
    "provider_address": "Address of the offering organization, up to 512 characters.",
    "provider_phone": "Provider phone, up to 50 characters. One provider contact is required to publish.",
    "provider_email": "Provider email. One provider contact is required to publish.",
    "provider_social": "Provider social media handle or link, up to 512 characters. One provider contact is required to publish.",
    "provider_url": "Provider website. One provider contact is required to publish.",
    "language": "Languages of the event: any of `de`, `en`, `tr`, `ar`, `ru`, `fr`, `es`, `uk`, `fa`, `pl`, `other`.",
    "language_note": "Free text up to 255 characters. Allowed only when `language` contains `other`.",
    "lead_name": "Instructor or speaker, up to 120 characters.",
    "external_url": "Page with more detail or registration. Not the live-meeting link, which is `online_url`.",
    "series": "UUID of the event series the event belongs to, or null for a standalone event.",
    "occurrence_index": "Position of the event within its series, or null.",
    "is_exception": (
        "True when the event was edited away from its series template. Set automatically when a "
        "series-bound event is edited so that it differs from the template."
    ),
    "original_start_datetime": "Start before the event was moved away from its series schedule, or null.",
    "status": (
        "`draft` (default), `published` or `cancelled`. Publishing requires a summary and one "
        "provider contact."
    ),
    "visibility": (
        "Deprecated and read-only: the API ignores it on write and a new event gets `public`. "
        "Use `effective_visibility`."
    ),
    "effective_visibility": "The owning campaign's visibility (`public` or `private`), for display.",
    "organizer": "Numeric id of the user who created the event. Set from the token on create.",
    "content_override": (
        "The event's own Editor.js document, or null to inherit the series `default_content`. "
        "An empty document suppresses inherited content."
    ),
    "created_at": "Creation time.",
    "updated_at": "Last update time.",
}


def _event_help(names) -> dict:
    """extra_kwargs help_text for model-derived fields (declared fields carry their own)."""
    return {name: {"help_text": _EVENT_HELP[name]} for name in names if name in _EVENT_HELP}


class EventListSerializer(serializers.ModelSerializer):
    """
    Slim serializer for calendar view (list).
    Used when no spatial filtering is applied.
    """

    series_id = serializers.UUIDField(
        source="series.id",
        read_only=True,
        allow_null=True,
        help_text="Series UUID, or null for a standalone event.",
    )
    series_name = serializers.CharField(
        source="series.name",
        read_only=True,
        default="",
        help_text="Series name; empty string for a standalone event.",
    )
    total_occurrences = serializers.SerializerMethodField(
        help_text="Number of events in the series, or null for a standalone event."
    )
    profile_key = serializers.SerializerMethodField(
        help_text="Profile key of the event type, or an empty string when the event has no profile."
    )
    taxonomy_assignments = serializers.SerializerMethodField(
        help_text="Compact taxonomy chips: dimension and term codes and labels, without ids."
    )
    effective_visibility = serializers.CharField(read_only=True, help_text=_EVENT_HELP["effective_visibility"])

    class Meta:
        model = Event
        fields = [
            "id",
            "title",
            "summary",
            "campaign",
            "event_type",
            "start_datetime",
            "end_datetime",
            "location_mode",
            "status",
            "visibility",
            "effective_visibility",
            "series_id",
            "series_name",
            "occurrence_index",
            "total_occurrences",
            "is_exception",
            "profile_key",
            "taxonomy_assignments",
            "created_at",
        ]
        read_only_fields = fields
        extra_kwargs = _event_help(fields)

    def get_profile_key(self, obj) -> str:
        return _profile_key_for_event_type(obj.event_type)

    @extend_schema_field(CompactTaxonomyAssignmentSerializer(many=True))
    def get_taxonomy_assignments(self, obj) -> list[dict]:
        return _compact_taxonomy_assignments(obj)

    def get_total_occurrences(self, obj) -> int | None:
        if obj.series_id is None:
            return None
        annotated = getattr(obj, "series_total_occurrences", None)
        if annotated is not None:
            return annotated
        return obj.series.events.count() if obj.series_id else None


class EventDetailSerializer(serializers.ModelSerializer):
    """
    Full serializer for event detail view.
    Includes effective feature-owned content and layers.
    """

    content = serializers.SerializerMethodField(
        help_text=(
            "The effective Editor.js document: `content_override` if set, else the series "
            "`default_content`, else an empty document."
        )
    )
    content_source = serializers.CharField(
        read_only=True,
        help_text="Where `content` comes from: `event`, `series` or `empty`.",
    )
    layers = serializers.SerializerMethodField(
        help_text="Catalog layers shown with the event, ordered by `display_order`."
    )
    taxonomy_assignments = serializers.SerializerMethodField(
        help_text="Taxonomy assignments grouped by dimension, in dimension sort order."
    )
    series = serializers.SerializerMethodField(
        help_text="Series position and neighbouring occurrences, or null for a standalone event."
    )
    feature_links = serializers.SerializerMethodField(
        help_text="Outgoing links to other resources: ids and target types only."
    )
    profile_key = serializers.SerializerMethodField(
        help_text="Profile key of the event type, or an empty string when the event has no profile."
    )
    profile = serializers.SerializerMethodField(
        help_text=(
            "Typed profile block. Present only when `profile_key` is `public_health` and the "
            "event has a profile, otherwise null."
        )
    )
    effective_visibility = serializers.CharField(read_only=True, help_text=_EVENT_HELP["effective_visibility"])

    class Meta:
        model = Event
        fields = [
            "id",
            "title",
            "summary",
            "campaign",
            "event_type",
            "start_datetime",
            "end_datetime",
            "location_mode",
            "location",
            "venue_address",
            "district",
            "online_url",
            "online_platform",
            "access_notes",
            "provider_name",
            "provider_address",
            "provider_phone",
            "provider_email",
            "provider_social",
            "provider_url",
            "language",
            "language_note",
            "lead_name",
            "external_url",
            "series",
            "status",
            "visibility",
            "effective_visibility",
            "organizer",
            "content",
            "content_override",
            "content_source",
            "profile_key",
            "profile",
            "taxonomy_assignments",
            "layers",
            "feature_links",
            "created_at",
            "updated_at",
        ]
        read_only_fields = fields
        extra_kwargs = _event_help(fields)

    def get_profile_key(self, obj) -> str:
        return _profile_key_for_event_type(obj.event_type)

    @extend_schema_field(PublicHealthProfileSerializer(allow_null=True))
    def get_profile(self, obj):
        profile_key = _profile_key_for_event_type(obj.event_type)
        if profile_key == PROFILE_KEY_PUBLIC_HEALTH:
            try:
                profile = obj.public_health_profile
            except PublicHealthEventProfile.DoesNotExist:
                return None
            return PublicHealthProfileSerializer(profile).data
        return None

    @extend_schema_field(EventSeriesNavigationSerializer(allow_null=True))
    def get_series(self, obj):
        return resolve_series_navigation(obj)

    @extend_schema_field(EventFeatureLinkSerializer(many=True))
    def get_feature_links(self, obj) -> list:
        event_ct = ContentType.objects.get_for_model(Event)
        links = FeatureLink.objects.filter(
            source_content_type=event_ct,
            source_object_id=obj.id,
        ).select_related("target_content_type")
        return EventFeatureLinkSerializer(links, many=True).data

    @extend_schema_field(EventLayerSerializer(many=True))
    def get_layers(self, obj) -> list:
        """Return layers ordered by display_order with full Layer summary."""
        through_qs = EventLayer.objects.filter(event=obj).select_related("layer__workspace")
        return EventLayerSerializer(through_qs, many=True).data

    @extend_schema_field(EDITORJS_SCHEMA)
    def get_content(self, obj) -> dict:
        """Return the effective event or inherited series content."""
        return obj.effective_content

    @extend_schema_field(TaxonomyAssignmentReadSerializer(many=True))
    def get_taxonomy_assignments(self, obj):
        assignments = get_event_taxonomy_assignments(obj)
        return TaxonomyAssignmentReadSerializer(assignments, many=True).data


class EventGeoSerializer(GeoFeatureModelSerializer):
    """
    GeoJSON serializer for map view.
    Returns events as GeoJSON FeatureCollection.
    """

    series_id = serializers.UUIDField(
        source="series.id",
        read_only=True,
        allow_null=True,
        help_text="Series UUID, or null for a standalone event.",
    )
    series_name = serializers.CharField(
        source="series.name",
        read_only=True,
        default="",
        help_text="Series name; empty string for a standalone event.",
    )
    total_occurrences = serializers.SerializerMethodField(
        help_text="Number of events in the series, or null for a standalone event."
    )
    profile_key = serializers.SerializerMethodField(
        help_text="Profile key of the event type, or an empty string when the event has no profile."
    )
    taxonomy_assignments = serializers.SerializerMethodField(
        help_text="Compact taxonomy chips: dimension and term codes and labels, without ids."
    )
    effective_visibility = serializers.CharField(read_only=True, help_text=_EVENT_HELP["effective_visibility"])

    class Meta:
        model = Event
        geo_field = "location"
        fields = [
            "id",
            "title",
            "summary",
            "campaign",
            "event_type",
            "start_datetime",
            "end_datetime",
            "location_mode",
            "status",
            "visibility",
            "effective_visibility",
            "series_id",
            "series_name",
            "occurrence_index",
            "total_occurrences",
            "is_exception",
            "profile_key",
            "taxonomy_assignments",
        ]
        read_only_fields = fields
        extra_kwargs = _event_help(fields)

    def get_profile_key(self, obj) -> str:
        return _profile_key_for_event_type(obj.event_type)

    @extend_schema_field(CompactTaxonomyAssignmentSerializer(many=True))
    def get_taxonomy_assignments(self, obj) -> list[dict]:
        return _compact_taxonomy_assignments(obj)

    def get_total_occurrences(self, obj) -> int | None:
        if obj.series_id is None:
            return None
        annotated = getattr(obj, "series_total_occurrences", None)
        if annotated is not None:
            return annotated
        return obj.series.events.count() if obj.series_id else None


class EventMapOnlineSerializer(serializers.ModelSerializer):
    """Serializer for online events returned in the dedicated map endpoint."""

    series_id = serializers.UUIDField(
        source="series.id",
        read_only=True,
        allow_null=True,
        help_text="Series UUID, or null for a standalone event.",
    )
    series_name = serializers.CharField(
        source="series.name",
        read_only=True,
        default="",
        help_text="Series name; empty string for a standalone event.",
    )
    total_occurrences = serializers.SerializerMethodField(
        help_text="Number of events in the series, or null for a standalone event."
    )
    profile_key = serializers.SerializerMethodField(
        help_text="Profile key of the event type, or an empty string when the event has no profile."
    )
    taxonomy_assignments = serializers.SerializerMethodField(
        help_text="Compact taxonomy chips: dimension and term codes and labels, without ids."
    )
    effective_visibility = serializers.CharField(read_only=True, help_text=_EVENT_HELP["effective_visibility"])

    class Meta:
        model = Event
        fields = [
            "id",
            "title",
            "summary",
            "campaign",
            "event_type",
            "start_datetime",
            "end_datetime",
            "location_mode",
            "online_url",
            "online_platform",
            "status",
            "visibility",
            "effective_visibility",
            "series_id",
            "series_name",
            "occurrence_index",
            "total_occurrences",
            "is_exception",
            "profile_key",
            "taxonomy_assignments",
        ]
        read_only_fields = fields
        extra_kwargs = _event_help(fields)

    def get_profile_key(self, obj) -> str:
        return _profile_key_for_event_type(obj.event_type)

    @extend_schema_field(CompactTaxonomyAssignmentSerializer(many=True))
    def get_taxonomy_assignments(self, obj) -> list[dict]:
        return _compact_taxonomy_assignments(obj)

    def get_total_occurrences(self, obj) -> int | None:
        if obj.series_id is None:
            return None
        annotated = getattr(obj, "series_total_occurrences", None)
        if annotated is not None:
            return annotated
        return obj.series.events.count() if obj.series_id else None


class TaxonomyAssignmentResolutionMixin:
    """Shared taxonomy assignment validation and replacement helpers."""

    def _resolve_taxonomy_assignments(
        self,
        taxonomy_assignments,
        *,
        event_profile_key: str | None = None,
    ):
        try:
            return resolve_taxonomy_assignments(
                taxonomy_assignments,
                event_profile_key=event_profile_key,
            )
        except DjangoValidationError as exc:
            raise serializers.ValidationError(exc.message_dict) from exc

    def _replace_event_terms(self, event, taxonomy_terms):
        with transaction.atomic():
            EventTerm.objects.filter(event=event).delete()
            for term in taxonomy_terms:
                EventTerm.objects.create(event=event, term=term)


class EventFeatureCollectionSerializer(serializers.Serializer):
    """GeoJSON FeatureCollection of events (schema description only)."""

    type = serializers.ChoiceField(choices=["FeatureCollection"], help_text="Always `FeatureCollection`.")
    features = EventGeoSerializer(
        many=True,
        help_text=(
            "One feature per event, ordered by `start_datetime`. Events without a location "
            "(online, by_arrangement, home_visit) have `geometry: null`."
        ),
    )


class EventMapResponseSerializer(serializers.Serializer):
    """Body of the map response (schema description only)."""

    spatial_events = EventFeatureCollectionSerializer(
        help_text=(
            "FeatureCollection of events with location mode `physical` or `hybrid` that have a "
            "location. With `bbox`, only features inside the box."
        )
    )
    online_events = EventMapOnlineSerializer(
        many=True,
        help_text=(
            "Events with location mode `online`, `by_arrangement` or `home_visit`. The `bbox` "
            "never removes any of them."
        ),
    )


class ProfilePayloadField(serializers.DictField):
    """DictField that documents its value as the typed profile block (behaviour unchanged)."""


extend_schema_field(PublicHealthProfileSerializer)(ProfilePayloadField)


class EventWriteSerializer(TaxonomyAssignmentResolutionMixin, serializers.ModelSerializer):
    """Create or update an event.

    Business rules that span fields: location mode requirements, the publish-time requirements
    (summary and one provider contact, only when status is `published`), `language_note` only
    with language `other`, taxonomy assignment rules, and `profile` only for event types with
    profile key `public_health`.
    """

    taxonomy_assignments = TaxonomyAssignmentSerializer(
        many=True,
        required=False,
        write_only=True,
        help_text=(
            "Taxonomy assignments as `{dimension_id, term_ids[]}`. Omitted on PATCH leaves the "
            "assignments unchanged; an empty list clears them."
        ),
    )
    layers = LayerUUIDListField(
        required=False,
        write_only=True,
        help_text=(
            "Layer UUIDs, in display order (list order becomes `display_order`). Each layer must "
            "be public and published. Replaces the current layers."
        ),
    )
    profile = ProfilePayloadField(
        required=False,
        write_only=True,
        help_text=(
            "Typed profile block. Accepted only when the event type's profile key is "
            "`public_health`."
        ),
    )
    # Deprecated (epic-11 §3.2): visibility is no longer writable via the
    # API -- Campaign.visibility is the sole authority. Declared explicitly
    # (rather than left to the ModelSerializer default, which would make it
    # writable) and ignored on write; see effective_visibility for the
    # value clients should actually use.
    visibility = serializers.CharField(read_only=True, help_text=_EVENT_HELP["visibility"])
    effective_visibility = serializers.CharField(read_only=True, help_text=_EVENT_HELP["effective_visibility"])

    def validate_content_override(self, value):
        if value is None:
            return None
        try:
            return validate_and_normalize(value)
        except DjangoValidationError as exc:
            raise serializers.ValidationError(exc.messages) from exc

    class Meta:
        model = Event
        fields = [
            "id",
            "title",
            "summary",
            "campaign",
            "event_type",
            "start_datetime",
            "end_datetime",
            "location_mode",
            "location",
            "venue_address",
            "district",
            "online_url",
            "online_platform",
            "access_notes",
            "provider_name",
            "provider_address",
            "provider_phone",
            "provider_email",
            "provider_social",
            "provider_url",
            "language",
            "language_note",
            "lead_name",
            "external_url",
            "series",
            "occurrence_index",
            "is_exception",
            "original_start_datetime",
            "status",
            "visibility",
            "effective_visibility",
            "organizer",
            "content_override",
            "taxonomy_assignments",
            "layers",
            "profile",
        ]
        read_only_fields = ["id", "organizer"]
        extra_kwargs = _event_help(fields)

    def validate(self, attrs):
        """Invoke model clean() to ensure DB constraints surface as API 400s."""
        campaign = attrs.get("campaign")
        if campaign is None and self.instance is not None:
            campaign = self.instance.campaign
        request = self.context.get("request")
        if request is not None:
            from tosca_api.apps.organizations.permissions import (
                validate_campaign_organization,
            )

            if not validate_campaign_organization(request, campaign):
                raise serializers.ValidationError(
                    {"campaign": "Campaign does not belong to your organization."}
                )

        taxonomy_assignments = attrs.pop("taxonomy_assignments", serializers.empty)
        event_type = attrs.get("event_type")
        if event_type is None and self.instance is not None:
            event_type = self.instance.event_type
        event_profile_key = (event_type.profile_key or "") if event_type else ""

        if taxonomy_assignments is not serializers.empty:
            attrs["_taxonomy_terms"] = self._resolve_taxonomy_assignments(
                taxonomy_assignments,
                event_profile_key=event_profile_key,
            )

        raw_profile = attrs.pop("profile", serializers.empty)
        if raw_profile is not serializers.empty:
            if event_profile_key != PROFILE_KEY_PUBLIC_HEALTH:
                raise serializers.ValidationError(
                    {
                        "profile": (
                            "A `profile` payload is only accepted for events whose "
                            "event_type.profile_key='public_health'."
                        )
                    }
                )
            profile_serializer = PublicHealthProfileSerializer(data=raw_profile)
            if not profile_serializer.is_valid():
                raise serializers.ValidationError({"profile": profile_serializer.errors})
            attrs["_profile_data"] = dict(profile_serializer.validated_data)

        instance = Event()
        if self.instance is not None:
            for field in self.Meta.fields:
                # effective_visibility is a read-only derived property (no
                # setter) -- excluded alongside the other non-model fields
                # already skipped here.
                if field in {
                    "id",
                    "taxonomy_assignments",
                    "layers",
                    "profile",
                    "effective_visibility",
                }:
                    continue
                setattr(instance, field, getattr(self.instance, field))
            instance.pk = self.instance.pk

        for attr, value in attrs.items():
            if attr.startswith("_") or attr in {"layers", "profile"}:
                continue
            setattr(instance, attr, value)

        # Event.clean() enforces start_datetime <= end_datetime
        instance.clean()

        publish_errors = validate_publish_requirements(
            {
                "status": instance.status,
                "summary": instance.summary,
                "provider_phone": instance.provider_phone,
                "provider_email": instance.provider_email,
                "provider_social": instance.provider_social,
                "provider_url": instance.provider_url,
            }
        )
        if publish_errors:
            raise serializers.ValidationError(publish_errors)
        return attrs

    @transaction.atomic
    def create(self, validated_data):
        taxonomy_terms = validated_data.pop("_taxonomy_terms", serializers.empty)
        layers = validated_data.pop("layers", None)
        profile_data = validated_data.pop("_profile_data", None)
        event = super().create(validated_data)
        if taxonomy_terms is not serializers.empty:
            self._replace_event_terms(event, taxonomy_terms)
        if layers is not None:
            self._sync_layers(event, layers)
        if profile_data is not None:
            self._upsert_public_health_profile(event, profile_data)
        return event

    @transaction.atomic
    def update(self, instance, validated_data):
        taxonomy_terms = validated_data.pop("_taxonomy_terms", serializers.empty)
        layers = validated_data.pop("layers", None)
        profile_data = validated_data.pop("_profile_data", None)
        should_mark_exception = self._should_mark_exception(
            instance=instance,
            validated_data=validated_data,
            taxonomy_terms=taxonomy_terms,
        )
        if should_mark_exception:
            validated_data["is_exception"] = True
            if (
                "start_datetime" in validated_data or "end_datetime" in validated_data
            ) and instance.original_start_datetime is None:
                validated_data["original_start_datetime"] = instance.start_datetime

        event = super().update(instance, validated_data)
        if taxonomy_terms is not serializers.empty:
            self._replace_event_terms(event, taxonomy_terms)
        if layers is not None:
            self._sync_layers(event, layers)
        if profile_data is not None:
            self._upsert_public_health_profile(event, profile_data)
        return event

    @staticmethod
    def _upsert_public_health_profile(event: Event, profile_data: dict) -> None:
        PublicHealthEventProfile.objects.update_or_create(
            event=event,
            defaults=profile_data,
        )

    @staticmethod
    def _sync_layers(event: Event, layers: list) -> None:
        """Replace the event's EventLayer rows with the supplied list."""
        EventLayer.objects.filter(event=event).delete()
        for index, layer in enumerate(layers):
            EventLayer.objects.create(event=event, layer=layer, display_order=index)

    def _should_mark_exception(self, instance, validated_data, taxonomy_terms) -> bool:
        if not instance.series_id:
            return False

        for field in EXCEPTION_TRIGGER_FIELDS:
            if field in validated_data and validated_data[field] != getattr(instance, field):
                return True

        if "content_override" in validated_data:
            incoming_content = validated_data["content_override"]
            if incoming_content is not None:
                incoming_content = validate_and_normalize(incoming_content)
            if incoming_content != instance.content_override:
                return True

        if taxonomy_terms is not serializers.empty:
            current_term_ids = set(
                EventTerm.objects.filter(event=instance).values_list("term_id", flat=True)
            )
            incoming_term_ids = {term.id for term in taxonomy_terms}
            if current_term_ids != incoming_term_ids:
                return True

        return False


class EventSeriesOccurrenceSerializer(serializers.Serializer):
    """Occurrence payload used by preview and write responses."""

    id = serializers.UUIDField(required=False, help_text="Event UUID. Absent in previews.")
    occurrence_index = serializers.IntegerField(help_text="Position of the occurrence in the series.")
    occurrence_date = serializers.DateField(required=False, help_text="Date of the occurrence.")
    is_exception = serializers.BooleanField(
        required=False, help_text="True when the occurrence was edited away from the series template."
    )
    start_datetime = serializers.DateTimeField(help_text="Start of the occurrence.")
    end_datetime = serializers.DateTimeField(help_text="End of the occurrence.")
    original_start_datetime = serializers.DateTimeField(
        help_text="Start according to the series schedule, before any move."
    )
    title = serializers.CharField(required=False, help_text="Occurrence title.")


class EventSeriesPreviewResponseSerializer(serializers.Serializer):
    """Body of the series preview response (schema description only)."""

    occurrences = EventSeriesOccurrenceSerializer(
        many=True,
        help_text="Occurrences the payload would create, in schedule order. They have no `id`.",
    )


class EventSeriesResponseSerializer(serializers.ModelSerializer):
    """Response serializer for event-series create and update operations."""

    occurrences = serializers.SerializerMethodField(
        help_text="Occurrences of the series in schedule order."
    )
    taxonomy_assignments = serializers.SerializerMethodField(
        help_text="Taxonomy assignments of the series' base occurrence, grouped by dimension."
    )

    class Meta:
        model = EventSeries
        fields = [
            "id",
            "campaign",
            "event_type",
            "name",
            "default_content",
            "series_mode",
            "recurrence_type",
            "start_date",
            "end_date",
            "occurrence_count",
            "interval",
            "start_time",
            "end_time",
            "timezone",
            "taxonomy_assignments",
            "occurrences",
        ]
        read_only_fields = fields
        extra_kwargs = {
            "id": {"help_text": "Series UUID."},
            "campaign": {"help_text": "UUID of the campaign of the series."},
            "event_type": {"help_text": "UUID of the event type of the series, or null."},
            "name": {"help_text": "Series name, up to 255 characters."},
            "default_content": {
                "help_text": "Editor.js document inherited by occurrences without a `content_override`."
            },
            "series_mode": {
                "help_text": "`manual_batch` (explicit dates) or `recurring` (generated from a recurrence rule)."
            },
            "recurrence_type": {"help_text": "`daily`, `weekly` or `monthly`; empty for manual_batch."},
            "start_date": {"help_text": "First date of the series."},
            "end_date": {"help_text": "Last date of a recurring series, or null."},
            "occurrence_count": {"help_text": "Number of occurrences for a counted recurring series, or null."},
            "interval": {"help_text": "Step of the recurrence, for example 2 for every second week."},
            "start_time": {"help_text": "Local start time of each occurrence."},
            "end_time": {"help_text": "Local end time of each occurrence."},
            "timezone": {"help_text": "IANA time zone name the times are interpreted in."},
        }

    @extend_schema_field(EventSeriesOccurrenceSerializer(many=True))
    def get_occurrences(self, obj):
        occurrences = getattr(obj, "_response_occurrences", [])
        return EventSeriesOccurrenceSerializer(occurrences, many=True).data

    @extend_schema_field(TaxonomyAssignmentReadSerializer(many=True))
    def get_taxonomy_assignments(self, obj):
        base_event = get_base_template_event(obj)
        if base_event is None:
            return []
        assignments = get_event_taxonomy_assignments(base_event)
        return TaxonomyAssignmentReadSerializer(assignments, many=True).data


class EventSeriesWriteSerializer(TaxonomyAssignmentResolutionMixin, serializers.Serializer):
    """Validate preview, create and update payloads for event series generation.

    A series is a recurrence definition plus an event template. `campaign`, `event_type`,
    `series_mode`, `start_date`, `start_time`, `end_time`, `timezone`, `title` and
    `location_mode` are required when the series is created (on update the stored values are
    used). The campaign and event type cannot change once occurrences exist. A definition that
    yields no occurrences is rejected. Template fields are validated like the same fields of an
    event, including the location mode and publish rules.
    """

    taxonomy_assignments = TaxonomyAssignmentSerializer(
        many=True,
        required=False,
        write_only=True,
        help_text="Taxonomy assignments applied to every occurrence, as on an event.",
    )

    campaign = serializers.PrimaryKeyRelatedField(
        queryset=EventSeries._meta.get_field("campaign").remote_field.model.objects.all(),
        required=False,
        help_text="Campaign UUID. Must belong to the caller's organization. Cannot change after occurrences exist.",
    )
    event_type = serializers.PrimaryKeyRelatedField(
        queryset=EventType.objects.all(),
        required=False,
        help_text="Event type UUID. Cannot change after occurrences exist.",
    )
    name = serializers.CharField(
        required=False, allow_blank=True, allow_null=False, help_text="Series name."
    )
    default_content = EditorJSDocumentField(
        required=False,
        help_text="Editor.js document inherited by occurrences without a `content_override`.",
    )
    series_mode = serializers.ChoiceField(
        choices=EventSeries.SeriesMode.choices,
        required=False,
        help_text=(
            "`manual_batch` takes the dates from `explicit_dates`; `recurring` generates them "
            "from the recurrence fields."
        ),
    )
    recurrence_type = serializers.ChoiceField(
        choices=EventSeries.RecurrenceType.choices,
        required=False,
        allow_blank=True,
        help_text="Recurrence unit for a recurring series: `daily`, `weekly` or `monthly`.",
    )
    start_date = serializers.DateField(required=False, help_text="First date of the series.")
    end_date = serializers.DateField(
        required=False, allow_null=True, help_text="Last date of a recurring series. Alternative to `occurrence_count`."
    )
    occurrence_count = serializers.IntegerField(
        required=False,
        allow_null=True,
        min_value=1,
        help_text="Number of occurrences of a recurring series. Alternative to `end_date`.",
    )
    interval = serializers.IntegerField(
        required=False, min_value=1, help_text="Step of the recurrence, for example 2 for every second week."
    )
    start_time = serializers.TimeField(required=False, help_text="Local start time of each occurrence.")
    end_time = serializers.TimeField(required=False, help_text="Local end time of each occurrence.")
    timezone = serializers.CharField(
        required=False,
        allow_blank=False,
        help_text="IANA time zone name, for example `Europe/Berlin`. An unknown name is a 400.",
    )
    monthly_rule_type = serializers.ChoiceField(
        choices=EventSeries.MonthlyRuleType.choices,
        required=False,
        allow_blank=True,
        help_text="Monthly rule: `day_of_month` or `nth_weekday`.",
    )
    day_of_month = serializers.IntegerField(
        required=False,
        allow_null=True,
        min_value=1,
        max_value=31,
        help_text="Day of the month (1-31) for `day_of_month` rules.",
    )
    week_of_month = serializers.IntegerField(
        required=False,
        allow_null=True,
        min_value=1,
        max_value=5,
        help_text="Week of the month (1-5) for `nth_weekday` rules.",
    )
    weekday_of_month = serializers.CharField(
        required=False, allow_blank=True, help_text="Lowercase weekday name for `nth_weekday` rules."
    )
    by_weekday = serializers.ListField(
        child=serializers.ChoiceField(choices=sorted(VALID_WEEKDAYS)),
        required=False,
        allow_empty=True,
        help_text="Lowercase weekday names a weekly series repeats on.",
    )
    notes = serializers.CharField(required=False, allow_blank=True, help_text="Internal notes on the series.")
    explicit_dates = serializers.ListField(
        child=serializers.DateField(),
        required=False,
        allow_empty=True,
        write_only=True,
        help_text=(
            "Occurrence dates. Required, non-empty and unique for `manual_batch`; not allowed "
            "for other modes."
        ),
    )

    title = serializers.CharField(
        required=False, max_length=255, help_text="Template: " + _EVENT_HELP["title"]
    )
    summary = serializers.CharField(
        required=False, allow_blank=True, max_length=100, help_text="Template: " + _EVENT_HELP["summary"]
    )
    location_mode = serializers.ChoiceField(
        choices=Event.LocationMode.choices,
        required=False,
        help_text="Template: " + _EVENT_HELP["location_mode"],
    )
    location = GeoJSONPointField(
        required=False,
        allow_null=True,
        help_text="Template: " + _EVENT_HELP["location"] + " Other geometry types are a 400.",
    )
    venue_address = serializers.CharField(
        required=False, allow_blank=True, max_length=512, help_text="Template: " + _EVENT_HELP["venue_address"]
    )
    district = serializers.CharField(
        required=False, allow_blank=True, max_length=120, help_text="Template: " + _EVENT_HELP["district"]
    )
    online_url = serializers.URLField(
        required=False, allow_blank=True, help_text="Template: " + _EVENT_HELP["online_url"]
    )
    online_platform = serializers.CharField(
        required=False, allow_blank=True, help_text="Template: " + _EVENT_HELP["online_platform"]
    )
    access_notes = serializers.CharField(
        required=False, allow_blank=True, help_text="Template: " + _EVENT_HELP["access_notes"]
    )
    provider_name = serializers.CharField(
        required=False, allow_blank=True, help_text="Template: " + _EVENT_HELP["provider_name"]
    )
    provider_address = serializers.CharField(
        required=False, allow_blank=True, max_length=512, help_text="Template: " + _EVENT_HELP["provider_address"]
    )
    provider_phone = serializers.CharField(
        required=False, allow_blank=True, max_length=50, help_text="Template: " + _EVENT_HELP["provider_phone"]
    )
    provider_email = serializers.EmailField(
        required=False, allow_blank=True, help_text="Template: " + _EVENT_HELP["provider_email"]
    )
    provider_social = serializers.CharField(
        required=False, allow_blank=True, max_length=512, help_text="Template: " + _EVENT_HELP["provider_social"]
    )
    provider_url = serializers.URLField(
        required=False, allow_blank=True, help_text="Template: " + _EVENT_HELP["provider_url"]
    )
    language = serializers.ListField(
        child=serializers.ChoiceField(choices=[code for code, _ in LANGUAGE_CHOICES]),
        required=False,
        allow_empty=True,
        help_text="Template: " + _EVENT_HELP["language"],
    )
    language_note = serializers.CharField(
        required=False, allow_blank=True, max_length=255, help_text="Template: " + _EVENT_HELP["language_note"]
    )
    lead_name = serializers.CharField(
        required=False, allow_blank=True, max_length=120, help_text="Template: " + _EVENT_HELP["lead_name"]
    )
    external_url = serializers.URLField(
        required=False, allow_blank=True, help_text="Template: " + _EVENT_HELP["external_url"]
    )
    status = serializers.ChoiceField(
        choices=Event.Status.choices,
        required=False,
        help_text="Template: " + _EVENT_HELP["status"],
    )
    visibility = serializers.ChoiceField(
        choices=Event.Visibility.choices,
        required=False,
        help_text="Template: deprecated event `visibility` (`public` or `private`); the campaign's visibility is what counts.",
    )
    content_override = EditorJSDocumentField(
        required=False,
        allow_null=True,
        help_text="Template: " + _EVENT_HELP["content_override"],
    )

    def validate_default_content(self, value):
        try:
            return validate_and_normalize(value)
        except DjangoValidationError as exc:
            raise serializers.ValidationError(exc.messages) from exc

    def validate_content_override(self, value):
        if value is None:
            return None
        try:
            return validate_and_normalize(value)
        except DjangoValidationError as exc:
            raise serializers.ValidationError(exc.messages) from exc

    def validate_location(self, value):
        """Validate and normalize series template location input as a GeoJSON point."""
        if value is None:
            return None

        try:
            geometry = GEOSGeometry(json.dumps(value))
        except Exception as exc:
            raise serializers.ValidationError(f"Invalid GeoJSON point: {exc}") from exc

        if geometry.geom_type != "Point":
            raise serializers.ValidationError("Location must be a GeoJSON Point.")

        if geometry.srid is None:
            geometry.srid = 4326
        elif geometry.srid != 4326:
            geometry.transform(4326)

        return geometry

    def validate(self, attrs):
        taxonomy_assignments = attrs.pop("taxonomy_assignments", serializers.empty)
        if taxonomy_assignments is not serializers.empty:
            event_type = attrs.get("event_type") or (
                self.instance.event_type if self.instance else None
            )
            event_profile_key = (event_type.profile_key or "") if event_type else ""
            attrs["_taxonomy_terms"] = self._resolve_taxonomy_assignments(
                taxonomy_assignments,
                event_profile_key=event_profile_key,
            )

        series_attrs = self._merged_series_attrs(attrs)

        request = self.context.get("request")
        if request is not None:
            from tosca_api.apps.organizations.permissions import (
                validate_campaign_organization,
            )

            if not validate_campaign_organization(request, series_attrs.get("campaign")):
                raise serializers.ValidationError(
                    {"campaign": "Campaign does not belong to your organization."}
                )

        explicit_dates = self._resolved_explicit_dates(attrs)
        series_candidate = EventSeries(
            **series_attrs,
            created_by=self.context["request"].user,
        )
        series_candidate.clean()

        if self.instance and (
            "campaign" in series_attrs
            and series_attrs["campaign"] != self.instance.campaign
            and self.instance.events.exists()
        ):
            raise serializers.ValidationError(
                {"campaign": "Series campaign cannot be changed after occurrences exist."}
            )

        if self.instance and (
            "event_type" in series_attrs
            and series_attrs["event_type"] != self.instance.event_type
            and self.instance.events.exists()
        ):
            raise serializers.ValidationError(
                {"event_type": "Series event type cannot be changed after occurrences exist."}
            )

        try:
            occurrences = build_occurrence_specs(
                series_candidate,
                explicit_dates=explicit_dates,
            )
        except ZoneInfoNotFoundError as exc:
            raise serializers.ValidationError({"timezone": f"Unknown timezone: {exc}"}) from exc
        if not occurrences:
            raise serializers.ValidationError(
                {"explicit_dates": "This series definition produces no occurrences."}
            )

        event_template = self._merged_event_template(attrs)
        exemplar_event = self._template_event_instance(
            series=series_candidate,
            occurrence=occurrences[0],
            event_template=event_template,
        )
        exemplar_event.clean()

        attrs["_series_attrs"] = series_attrs
        attrs["_explicit_dates"] = explicit_dates
        attrs["_event_template"] = event_template
        attrs["_occurrences"] = occurrences
        attrs["_template_event"] = self._base_template_event()
        return attrs

    def create(self, validated_data):
        taxonomy_terms = validated_data.pop("_taxonomy_terms", [])
        series_attrs = validated_data.pop("_series_attrs")
        explicit_dates = validated_data.pop("_explicit_dates")
        event_template = validated_data.pop("_event_template")
        validated_data.pop("_occurrences")
        validated_data.pop("_template_event", None)

        with transaction.atomic():
            series = EventSeries.objects.create(
                **series_attrs,
                created_by=self.context["request"].user,
            )
            persist_explicit_dates(series, explicit_dates)
            created_events = orchestrate_series_create(
                series=series,
                event_template=event_template,
                organizer=self.context["request"].user,
                taxonomy_terms=taxonomy_terms,
            )

        series._response_occurrences = serialize_occurrence_events(created_events)
        return series

    def update(self, instance, validated_data):
        taxonomy_terms = validated_data.pop("_taxonomy_terms", KEEP_EXISTING_TERMS)
        series_attrs = validated_data.pop("_series_attrs")
        explicit_dates = validated_data.pop("_explicit_dates")
        event_template = validated_data.pop("_event_template")
        validated_data.pop("_occurrences")
        validated_data.pop("_template_event", None)

        for field, value in series_attrs.items():
            setattr(instance, field, value)

        with transaction.atomic():
            instance.save()
            persist_explicit_dates(instance, explicit_dates)
            sync_result = orchestrate_series_update(
                series=instance,
                event_template=event_template,
                organizer=self.context["request"].user,
                taxonomy_terms=taxonomy_terms,
            )

        instance._response_occurrences = serialize_occurrence_events(sync_result.events)
        instance._sync_result = sync_result
        return instance

    def _merged_series_attrs(self, attrs):
        source = {}
        if self.instance:
            for field in EVENT_SERIES_FIELDS:
                source[field] = getattr(self.instance, field)

        for field in EVENT_SERIES_FIELDS:
            if field in attrs:
                source[field] = attrs[field]

        required_fields = {
            "campaign",
            "event_type",
            "start_date",
            "start_time",
            "end_time",
            "timezone",
            "series_mode",
        }
        missing = [field for field in required_fields if source.get(field) in (None, "")]
        if missing:
            raise serializers.ValidationError(
                {field: "This field is required." for field in missing}
            )
        return source

    def _resolved_explicit_dates(self, attrs):
        explicit_dates = attrs.get("explicit_dates", serializers.empty)
        series_mode = attrs.get(
            "series_mode",
            self.instance.series_mode if self.instance else None,
        )
        if series_mode == EventSeries.SeriesMode.MANUAL_BATCH:
            if explicit_dates is serializers.empty:
                if self.instance:
                    explicit_dates = list(
                        self.instance.dates.order_by(
                            "display_order", "occurrence_date"
                        ).values_list(
                            "occurrence_date",
                            flat=True,
                        )
                    )
                else:
                    explicit_dates = []
            if not explicit_dates:
                raise serializers.ValidationError(
                    {"explicit_dates": "Manual batch series require at least one explicit date."}
                )
            duplicates = [str(item) for item, count in Counter(explicit_dates).items() if count > 1]
            if duplicates:
                raise serializers.ValidationError(
                    {
                        "explicit_dates": f"Duplicate explicit dates are not allowed: {', '.join(duplicates)}"
                    }
                )
            return explicit_dates

        if explicit_dates is not serializers.empty:
            raise serializers.ValidationError(
                {"explicit_dates": "Explicit dates are only valid for manual batch series."}
            )

        return []

    def _merged_event_template(self, attrs):
        source = {}
        base_event = self._base_template_event()
        if base_event is not None:
            for field in EVENT_TEMPLATE_FIELDS:
                source[field] = getattr(base_event, field)

        for field in EVENT_TEMPLATE_FIELDS:
            if field in attrs:
                source[field] = attrs[field]

        required_fields = {"title", "location_mode"}
        missing = [field for field in required_fields if source.get(field) in (None, "")]
        if missing:
            raise serializers.ValidationError(
                {field: "This field is required." for field in missing}
            )
        return source

    def _template_event_instance(self, *, series, occurrence, event_template):
        return Event(
            campaign=series.campaign,
            event_type=series.event_type,
            organizer=self.context["request"].user,
            series=series if self.instance else None,
            occurrence_index=occurrence.occurrence_index,
            original_start_datetime=occurrence.original_start_datetime,
            start_datetime=occurrence.start_datetime,
            end_datetime=occurrence.end_datetime,
            **event_template,
        )

    def _base_template_event(self):
        if self.instance is None:
            return None
        return get_base_template_event(self.instance)

    def _persist_explicit_dates(self, series, explicit_dates):
        persist_explicit_dates(series, explicit_dates)


# =============================================================================
# Spatial Filter Serializers
# =============================================================================


class BBoxSerializer(serializers.Serializer):
    """Validates shared event filters plus bbox query parameter."""

    campaign_id = serializers.UUIDField(required=False, help_text=FILTER_HELP["campaign_id"])
    event_type_id = serializers.UUIDField(required=False, help_text=FILTER_HELP["event_type_id"])
    dimension_id = serializers.UUIDField(required=False, help_text=FILTER_HELP["dimension_id"])
    term_id = serializers.UUIDField(required=False, help_text=FILTER_HELP["term_id"])
    profile_key = serializers.CharField(
        required=False, allow_blank=True, help_text=FILTER_HELP["profile_key"]
    )
    dimension_code = serializers.CharField(
        required=False, allow_blank=False, help_text=FILTER_HELP["dimension_code"]
    )
    term_code = serializers.CharField(
        required=False, allow_blank=False, help_text=FILTER_HELP["term_code"]
    )
    include_past = serializers.BooleanField(default=False, help_text=FILTER_HELP["include_past"])
    start_after = serializers.DateTimeField(required=False, help_text=FILTER_HELP["start_after"])
    start_before = serializers.DateTimeField(required=False, help_text=FILTER_HELP["start_before"])
    status = serializers.ChoiceField(
        choices=Event.Status.choices,
        default=Event.Status.PUBLISHED,
        help_text=FILTER_HELP["status"],
    )
    visibility = serializers.ChoiceField(
        choices=Event.Visibility.choices,
        required=False,
        help_text=FILTER_HELP["visibility"],
    )
    bbox = serializers.CharField(required=False, allow_blank=True, help_text=FILTER_HELP["bbox"])

    def validate_bbox(self, value):
        """Parse bbox string into Polygon geometry."""
        if not value:
            return None

        try:
            parts = [float(x) for x in value.split(",")]
            if len(parts) != 4:
                raise ValueError("Must have 4 values")

            min_lon, min_lat, max_lon, max_lat = parts

            # Validate ranges
            if not (-180 <= min_lon <= 180 and -180 <= max_lon <= 180):
                raise ValueError("Longitude must be between -180 and 180")
            if not (-90 <= min_lat <= 90 and -90 <= max_lat <= 90):
                raise ValueError("Latitude must be between -90 and 90")
            if min_lon >= max_lon or min_lat >= max_lat:
                raise ValueError("Min must be less than max")

            # Create polygon from bbox
            return Polygon.from_bbox((min_lon, min_lat, max_lon, max_lat))

        except (ValueError, TypeError) as e:
            raise serializers.ValidationError(
                f"Invalid bbox format. Expected: min_lon,min_lat,max_lon,max_lat. Error: {e}"
            )


class GeometryFilterSerializer(serializers.Serializer):
    """
    Validates geometry filter for POST /events/within/ endpoint.
    Accepts GeoJSON geometry.
    """

    geometry = GeoJSONPolygonField(required=True, help_text=FILTER_HELP["geometry"])
    campaign_id = serializers.UUIDField(required=False, help_text=FILTER_HELP["campaign_id"])
    event_type_id = serializers.UUIDField(required=False, help_text=FILTER_HELP["event_type_id"])
    dimension_id = serializers.UUIDField(required=False, help_text=FILTER_HELP["dimension_id"])
    term_id = serializers.UUIDField(required=False, help_text=FILTER_HELP["term_id"])
    profile_key = serializers.CharField(
        required=False, allow_blank=True, help_text=FILTER_HELP["profile_key"]
    )
    dimension_code = serializers.CharField(
        required=False, allow_blank=False, help_text=FILTER_HELP["dimension_code"]
    )
    term_code = serializers.CharField(
        required=False, allow_blank=False, help_text=FILTER_HELP["term_code"]
    )
    include_past = serializers.BooleanField(default=False, help_text=FILTER_HELP["include_past"])
    start_after = serializers.DateTimeField(required=False, help_text=FILTER_HELP["start_after"])
    start_before = serializers.DateTimeField(required=False, help_text=FILTER_HELP["start_before"])
    status = serializers.ChoiceField(
        choices=Event.Status.choices,
        default=Event.Status.PUBLISHED,
        help_text=FILTER_HELP["status"],
    )
    visibility = serializers.ChoiceField(
        choices=Event.Visibility.choices,
        required=False,
        help_text=FILTER_HELP["visibility"],
    )

    def validate_geometry(self, value):
        """Parse GeoJSON into GEOS geometry."""
        try:
            geojson_str = json.dumps(value)
            geom = GEOSGeometry(geojson_str)

            # Only allow Polygon or MultiPolygon
            if geom.geom_type not in ("Polygon", "MultiPolygon"):
                raise serializers.ValidationError(
                    f"Geometry must be Polygon or MultiPolygon, got {geom.geom_type}"
                )

            # Ensure SRID is set
            if geom.srid is None:
                geom.srid = 4326

            return geom

        except Exception as e:
            raise serializers.ValidationError(f"Invalid GeoJSON geometry: {e}")

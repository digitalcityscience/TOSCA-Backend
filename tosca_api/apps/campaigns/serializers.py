from rest_framework import serializers

from .models import Campaign


class CampaignListSerializer(serializers.ModelSerializer):
    """
    Slim serializer for Campaign list views.
    """

    class Meta:
        model = Campaign
        fields = [
            "id",
            "title",
            "summary",
            "status",
            "visibility",
            "created_by",
            "created_at",
            "updated_at",
        ]
        read_only_fields = fields
        extra_kwargs = {
            "id": {"help_text": "Campaign id."},
            "title": {"help_text": "Campaign name."},
            "summary": {"help_text": "Optional longer description."},
            "status": {"help_text": "Lifecycle state: `draft`, `active` or `archived`."},
            "visibility": {
                "help_text": (
                    "`public` or `private`. A private campaign keeps all its stories, events and other content private."
                )
            },
            "created_by": {"help_text": "Id of the user who created the campaign."},
            "created_at": {"help_text": "Creation time."},
            "updated_at": {"help_text": "Last update time."},
        }


class CampaignDetailSerializer(serializers.ModelSerializer):
    """
    Detailed serializer for Campaign retrieval.
    """

    class Meta:
        model = Campaign
        fields = [
            "id",
            "title",
            "summary",
            "status",
            "visibility",
            "created_by",
            "created_at",
            "updated_at",
        ]
        read_only_fields = fields
        extra_kwargs = {
            "id": {"help_text": "Campaign id."},
            "title": {"help_text": "Campaign name."},
            "summary": {"help_text": "Optional longer description."},
            "status": {"help_text": "Lifecycle state: `draft`, `active` or `archived`."},
            "visibility": {
                "help_text": (
                    "`public` or `private`. A private campaign keeps all its stories, events and other content private."
                )
            },
            "created_by": {"help_text": "Id of the user who created the campaign."},
            "created_at": {"help_text": "Creation time."},
            "updated_at": {"help_text": "Last update time."},
        }


class CampaignWriteSerializer(serializers.ModelSerializer):
    """
    Write serializer for creating and updating Campaigns.
    """

    class Meta:
        model = Campaign
        fields = [
            "id",
            "title",
            "summary",
            "status",
            "visibility",
            "created_by",
            "created_at",
            "updated_at",
        ]
        read_only_fields = ["id", "created_by", "created_at", "updated_at"]
        extra_kwargs = {
            "id": {"help_text": "Campaign id."},
            "title": {"help_text": "Campaign name."},
            "summary": {"help_text": "Optional longer description."},
            "status": {"help_text": "Lifecycle state: `draft`, `active` or `archived`."},
            "visibility": {
                "help_text": (
                    "`public` or `private`. A private campaign keeps all its stories, events and other content private."
                )
            },
            "created_by": {"help_text": "Id of the user who created the campaign."},
            "created_at": {"help_text": "Creation time."},
            "updated_at": {"help_text": "Last update time."},
        }

    def validate(self, attrs):
        """Invoke model clean() for DB-level validation."""
        instance = Campaign(**attrs)
        if self.instance:
            # Update scenario: apply new attrs to a copy of existing instance
            for attr, value in attrs.items():
                setattr(instance, attr, value)
        
        instance.clean()
        return attrs

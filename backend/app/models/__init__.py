"""Importa todos los modelos para que queden registrados en Base.metadata."""
from app.models.catalogs import (
    Borough,
    ContactRelationship,
    ContactType,
    GuestCategory,
    Host,
    HostAlias,
    Program,
    VideoType,
    program_host_links,
)
from app.models.contact import Contact
from app.models.guest import Guest, guest_category_links
from app.models.ingestion import (
    IngestionRun,
    IngestionRunError,
    StagingContactCandidate,
    StagingGuestCandidate,
    StagingVideoSuggestion,
)
from app.models.participation import Participation
from app.models.user import User
from app.models.video import Video, VideoHost

__all__ = [
    "User",
    "Borough",
    "Contact",
    "ContactRelationship",
    "ContactType",
    "Guest",
    "GuestCategory",
    "Host",
    "HostAlias",
    "IngestionRun",
    "IngestionRunError",
    "Participation",
    "Program",
    "StagingContactCandidate",
    "StagingGuestCandidate",
    "StagingVideoSuggestion",
    "Video",
    "VideoHost",
    "VideoType",
    "guest_category_links",
    "program_host_links",
]

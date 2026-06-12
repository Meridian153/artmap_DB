import uuid

from sqlalchemy import ForeignKey, Integer
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column

from src.shared_kernel.domain.base_entity import Base


class ArtistFeaturedArtwork(Base):
    """화가 대표작품 연관 테이블 — 화가당 여러 대표작, display_order로 순서 지정"""

    __tablename__ = "artist_featured_artworks"

    artist_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("artists.id"), primary_key=True
    )
    artwork_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("artworks.id"), primary_key=True
    )
    display_order: Mapped[int] = mapped_column(Integer, default=0)

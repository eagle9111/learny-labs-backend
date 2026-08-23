import uuid
from typing import TYPE_CHECKING
from sqlalchemy import String, ForeignKey, Enum as SQLEnum
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import relationship, Mapped, mapped_column
from app.db.connection import Base
from app.common.enums import Provider

if TYPE_CHECKING:
    from app.models.user import User

class UserConnector(Base):
    __tablename__ = "user_connectors"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, index=True)
    user_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    provider: Mapped[Provider] = mapped_column(SQLEnum(Provider), nullable=False)
    provider_id: Mapped[str] = mapped_column(String, index=True, nullable=False)
    password_hash: Mapped[str | None] = mapped_column(String, nullable=True)

    user: Mapped["User"] = relationship("User", back_populates="connectors", passive_deletes=True)


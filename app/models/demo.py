"""Links de test-drive (D112): o operador manda um link para uma agência de turismo conversar
com o assistente, sem login de painel. As duas tabelas têm `tenant_id` e RLS forçado:
`demo_link` tem leitura global (o visitante chega só com o token, como em `tenant_route`) e
escrita do operador ou do tenant do link; `demo_visitor` é isolada por tenant. O que a
conversa gera fica na agência, sob RLS, e sai quando o link termina."""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import CheckConstraint, ForeignKey, Integer, String, UniqueConstraint, text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, CreatedAt, UuidPk

DEMO_MODES = ("cliente", "apresentacao")


class DemoLink(Base):
    """Link com token. Guarda o SHA-256 do token, nunca o token."""

    __tablename__ = "demo_link"
    __table_args__ = (
        CheckConstraint("revoked_at IS NULL OR revoked_at >= created_at", name="revocation_order"),
        CheckConstraint("max_messages > 0", name="max_messages_positive"),
        CheckConstraint(
            "messages_used >= 0 AND messages_used <= max_messages", name="messages_within_quota"
        ),
        CheckConstraint("mode IN ('cliente', 'apresentacao')", name="mode"),
    )

    id: Mapped[UuidPk]
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    label: Mapped[str] = mapped_column(String(120))
    """Para quem o link foi enviado (ex.: "test-drive da Agência X"). Sem telefone nem e-mail."""
    created_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("app_user.id", ondelete="SET NULL")
    )
    created_at: Mapped[CreatedAt]
    revoked_at: Mapped[datetime | None]
    last_used_at: Mapped[datetime | None]
    visits: Mapped[int] = mapped_column(Integer, server_default=text("0"))
    tenant_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("tenant.id", ondelete="CASCADE"), index=True
    )
    """Agência do test-drive. Vazio só nos links antigos do kit de imobiliária (já vencidos)."""
    expires_at: Mapped[datetime]
    max_messages: Mapped[int] = mapped_column(Integer, server_default=text("200"))
    messages_used: Mapped[int] = mapped_column(Integer, server_default=text("0"))
    """Cota do link inteiro (todos os visitantes), somada por um `UPDATE` atômico."""
    mode: Mapped[str] = mapped_column(String(20), server_default=text("'cliente'"))
    purged_at: Mapped[datetime | None]
    """Quando as conversas do link foram apagadas (vencido ou revogado)."""


class DemoVisitor(Base):
    """Telefone fictício de cada visitante de um link: separa as conversas e diz o que apagar
    quando o link termina. Só o telefone fictício, nada do visitante."""

    __tablename__ = "demo_visitor"
    __table_args__ = (UniqueConstraint("tenant_id", "phone_e164"),)

    id: Mapped[UuidPk]
    link_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("demo_link.id", ondelete="CASCADE"), index=True
    )
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("tenant.id", ondelete="CASCADE")
    )
    phone_e164: Mapped[str] = mapped_column(String(20))
    created_at: Mapped[CreatedAt]

"""Добавляет настройки границ обхода и пауз между запросами к сайту."""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa



revision: str = '5c8a1f2d4e70'
down_revision: Union[str, Sequence[str], None] = '7b2e4c9d1a63'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Ограничения чужого сайта: в какой части пути работать и как часто стучаться."""
    op.add_column(
        'sources',
        sa.Column('path_scope', sa.String(length=300), nullable=False, server_default=''),
    )
    op.add_column(
        'sources',
        sa.Column('rate_limit_seconds', sa.Numeric(precision=6, scale=2), nullable=True),
    )


def downgrade() -> None:
    """Убирает ограничения: обход вернётся к «весь сайт без паузы»."""
    op.drop_column('sources', 'rate_limit_seconds')
    op.drop_column('sources', 'path_scope')

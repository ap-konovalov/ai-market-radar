"""Добавляет в карточку товара сведения о найденных данных."""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql



revision: str = '7b2e4c9d1a63'
down_revision: Union[str, Sequence[str], None] = '3f1c9d7a5b20'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

json_type = sa.JSON().with_variant(postgresql.JSONB(), "postgresql")


def upgrade() -> None:
    """Добавляет отчёт извлечения: способ, уверенность, пустые поля, источники, замечания."""
    op.add_column(
        'product_listings',
        sa.Column(
            'extraction_fields_json',
            json_type,
            nullable=False,
            server_default=sa.text("'{}'"),
        ),
    )


def downgrade() -> None:
    """Убирает колонку: данные отчёта восстанавливаются повторным сканом."""
    op.drop_column('product_listings', 'extraction_fields_json')

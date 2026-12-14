"""Добавляет к результатам анализа подтверждения и причины отказа."""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql



revision: str = 'e1b8f3c5a2d4'
down_revision: Union[str, Sequence[str], None] = 'd5a7c1e9b3f2'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

json_type = sa.JSON().with_variant(postgresql.JSONB(), "postgresql")


def upgrade() -> None:
    """Добавляет к результатам анализа подтверждения и причины отказа."""
    op.add_column(
        'analysis_runs',
        sa.Column('evidence_json', json_type, nullable=False, server_default=sa.text("'{}'")),
    )
    op.add_column(
        'analysis_runs',
        sa.Column('rejected_json', json_type, nullable=False, server_default=sa.text("'[]'")),
    )


def downgrade() -> None:
    """Удаляет сведения о подтверждениях и причинах отказа."""
    op.drop_column('analysis_runs', 'rejected_json')
    op.drop_column('analysis_runs', 'evidence_json')

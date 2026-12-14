"""Добавляет сведения о версиях инструкций, настройках модели и ходе анализа."""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql



revision: str = 'f2c9a1d7b6e3'
down_revision: Union[str, Sequence[str], None] = 'e1b8f3c5a2d4'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

json_type = sa.JSON().with_variant(postgresql.JSONB(), "postgresql")


def upgrade() -> None:
    """Прогон хранит версии промптов, модель, токены и замеры узлов (LLMOps этапа 12)."""
    op.add_column('analysis_runs', sa.Column('prompt_versions_json', json_type, nullable=False, server_default=sa.text("'{}'")))
    op.add_column('analysis_runs', sa.Column('model_settings_json', json_type, nullable=False, server_default=sa.text("'{}'")))
    op.add_column('analysis_runs', sa.Column('usage_json', json_type, nullable=False, server_default=sa.text("'{}'")))
    op.add_column('analysis_runs', sa.Column('node_metrics_json', json_type, nullable=False, server_default=sa.text("'[]'")))
    op.add_column('analysis_runs', sa.Column('variant', sa.String(length=30), nullable=False, server_default='full'))


def downgrade() -> None:
    """Откат: наблюдаемость этапа 12 убирается."""
    op.drop_column('analysis_runs', 'variant')
    op.drop_column('analysis_runs', 'node_metrics_json')
    op.drop_column('analysis_runs', 'usage_json')
    op.drop_column('analysis_runs', 'model_settings_json')
    op.drop_column('analysis_runs', 'prompt_versions_json')

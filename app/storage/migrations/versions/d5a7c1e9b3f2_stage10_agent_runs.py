"""Добавляет таблицы результатов анализа и рекомендаций."""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql



revision: str = 'd5a7c1e9b3f2'
down_revision: Union[str, Sequence[str], None] = 'c8f2b6d4e1a7'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

json_type = sa.JSON().with_variant(postgresql.JSONB(), "postgresql")


def _enum(name: str, *values: str) -> sa.Enum:
    """VARCHAR + CHECK: значения совпадают с app/storage/models/enums.py."""
    return sa.Enum(*values, name=name, native_enum=False, length=50, create_constraint=True)


def upgrade() -> None:
    """Прогон исследования и рекомендации: план, качество данных, вердикт и решение человека."""
    op.create_table(
        'analysis_runs',
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('project_id', sa.Uuid(), nullable=False),
        sa.Column('question', sa.String(length=500), nullable=False),
        sa.Column('status', _enum('runstatus', 'running', 'completed', 'insufficient_data',
                                  'failed'), nullable=False),
        sa.Column('plan_json', json_type, nullable=False),
        sa.Column('data_quality_json', json_type, nullable=True),
        sa.Column('signals_json', json_type, nullable=False),
        sa.Column('iterations', sa.Integer(), nullable=False),
        sa.Column('llm_calls', sa.Integer(), nullable=False),
        sa.Column('tool_calls', sa.Integer(), nullable=False),
        sa.Column('duration_ms', sa.Integer(), nullable=False),
        sa.Column('errors_json', json_type, nullable=False),
        sa.Column('trace_url', sa.String(length=1000), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'),
                  nullable=False),
        sa.Column('finished_at', sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(['project_id'], ['projects.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_analysis_runs_project_id', 'analysis_runs', ['project_id'])

    op.create_table(
        'recommendations',
        sa.Column('id', sa.String(length=50), nullable=False),
        sa.Column('project_id', sa.Uuid(), nullable=False),
        sa.Column('run_id', sa.Uuid(), nullable=False),
        sa.Column('title', sa.String(length=120), nullable=False),
        sa.Column('hypothesis', sa.Text(), nullable=False),
        sa.Column('business_area', _enum('businessarea', 'pricing', 'assortment',
                                          'product_content', 'marketing',
                                          'customer_experience'), nullable=False),
        sa.Column('why_now', sa.Text(), nullable=False),
        sa.Column('supporting_signals_json', json_type, nullable=False),
        sa.Column('evidence_ids_json', json_type, nullable=False),
        sa.Column('expected_metric', sa.String(length=200), nullable=False),
        sa.Column('expected_direction', sa.String(length=20), nullable=False),
        sa.Column('effort_estimate', sa.String(length=20), nullable=False),
        sa.Column('risk', sa.Text(), nullable=False),
        sa.Column('confidence_level', sa.String(length=20), nullable=False),
        sa.Column('limitations', sa.Text(), nullable=False),
        sa.Column('review_status', _enum('reviewstatus', 'pending', 'approved', 'rejected'),
                  nullable=False),
        sa.Column('review_reasons_json', json_type, nullable=False),
        sa.Column('status', _enum('recommendationstatus', 'draft', 'reviewed', 'approved',
                                  'rejected'), nullable=False),
        sa.Column('generated_by', sa.String(length=20), nullable=False),
        sa.Column('decision_note', sa.Text(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'),
                  nullable=False),
        sa.Column('decided_at', sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(['project_id'], ['projects.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['run_id'], ['analysis_runs.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_recommendations_project_id', 'recommendations', ['project_id'])
    op.create_index('ix_recommendations_run_id', 'recommendations', ['run_id'])
    op.create_index('ix_recommendations_project_status', 'recommendations',
                    ['project_id', 'status'])


def downgrade() -> None:
    """Откат: убирает рекомендации и прогоны."""
    op.drop_index('ix_recommendations_project_status', table_name='recommendations')
    op.drop_index('ix_recommendations_run_id', table_name='recommendations')
    op.drop_index('ix_recommendations_project_id', table_name='recommendations')
    op.drop_table('recommendations')

    op.drop_index('ix_analysis_runs_project_id', table_name='analysis_runs')
    op.drop_table('analysis_runs')

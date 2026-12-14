"""Добавляет таблицы отзывов и тем, найденных в них."""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql



revision: str = 'c8f2b6d4e1a7'
down_revision: Union[str, Sequence[str], None] = 'a1d4e7c2b9f0'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

json_type = sa.JSON().with_variant(postgresql.JSONB(), "postgresql")


def _enum(name: str, *values: str) -> sa.Enum:
    """VARCHAR + CHECK: значения совпадают с app/storage/models/enums.py."""
    return sa.Enum(*values, name=name, native_enum=False, length=50, create_constraint=True)


def upgrade() -> None:
    """Отзывы и аспекты: без источника и даты отзыв не хранится."""
    op.create_table(
        'reviews',
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('project_id', sa.Uuid(), nullable=False),
        sa.Column('source_id', sa.Uuid(), nullable=False),
        sa.Column('product_listing_id', sa.Uuid(), nullable=True),
        sa.Column('external_review_id', sa.String(length=120), nullable=False),
        sa.Column('rating', sa.Integer(), nullable=True),
        sa.Column('text_masked', sa.Text(), nullable=False),
        sa.Column('review_date', sa.Date(), nullable=False),
        sa.Column('captured_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('source_url', sa.String(length=1000), nullable=False),
        sa.Column('access_mode', _enum('accessmode', 'public', 'official_api',
                                       'licensed_provider', 'manual_fixture'),
                  nullable=False),
        sa.Column('retention_policy', sa.String(length=200), nullable=False),
        sa.Column('retention_until', sa.Date(), nullable=True),
        sa.Column('pii_removed_json', json_type, nullable=False),
        sa.Column('untrusted_flags_json', json_type, nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'),
                  nullable=False),
        sa.ForeignKeyConstraint(['project_id'], ['projects.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['source_id'], ['sources.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['product_listing_id'], ['product_listings.id'],
                                ondelete='SET NULL'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('source_id', 'external_review_id',
                            name='uq_reviews_source_external'),
    )
    op.create_index('ix_reviews_project_id', 'reviews', ['project_id'])
    op.create_index('ix_reviews_source_id', 'reviews', ['source_id'])
    op.create_index('ix_reviews_product_listing_id', 'reviews', ['product_listing_id'])
    op.create_index('ix_reviews_project_captured', 'reviews', ['project_id', 'captured_at'])

    op.create_table(
        'review_insights',
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('project_id', sa.Uuid(), nullable=False),
        sa.Column('review_id', sa.Uuid(), nullable=False),
        sa.Column('aspect', _enum('reviewaspect', 'leather_quality', 'embossing_quality',
                                  'production_time', 'matches_layout', 'packaging',
                                  'communication', 'delivery', 'price'), nullable=False),
        sa.Column('sentiment', _enum('reviewsentiment', 'positive', 'negative', 'neutral'),
                  nullable=False),
        sa.Column('insight_type', _enum('insighttype', 'problem', 'strength', 'mention'),
                  nullable=False),
        sa.Column('confidence', sa.Numeric(precision=4, scale=3), nullable=False),
        sa.Column('evidence_quote', sa.String(length=500), nullable=False),
        sa.Column('extraction_source', _enum('extractionsource', 'rule', 'llm'),
                  nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'),
                  nullable=False),
        sa.ForeignKeyConstraint(['project_id'], ['projects.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['review_id'], ['reviews.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_review_insights_project_id', 'review_insights', ['project_id'])
    op.create_index('ix_review_insights_review_id', 'review_insights', ['review_id'])
    op.create_index('ix_review_insights_project_aspect', 'review_insights',
                    ['project_id', 'aspect'])


def downgrade() -> None:
    """Откат: убирает аспекты и отзывы."""
    op.drop_index('ix_review_insights_project_aspect', table_name='review_insights')
    op.drop_index('ix_review_insights_review_id', table_name='review_insights')
    op.drop_index('ix_review_insights_project_id', table_name='review_insights')
    op.drop_table('review_insights')

    op.drop_index('ix_reviews_project_captured', table_name='reviews')
    op.drop_index('ix_reviews_product_listing_id', table_name='reviews')
    op.drop_index('ix_reviews_source_id', table_name='reviews')
    op.drop_index('ix_reviews_project_id', table_name='reviews')
    op.drop_table('reviews')

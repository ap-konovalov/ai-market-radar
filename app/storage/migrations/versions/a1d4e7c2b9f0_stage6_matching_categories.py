"""Добавляет категории товаров, совпадения и решения пользователя."""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql



revision: str = 'a1d4e7c2b9f0'
down_revision: Union[str, Sequence[str], None] = '5c8a1f2d4e70'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

json_type = sa.JSON().with_variant(postgresql.JSONB(), "postgresql")


def _enum(name: str, *values: str) -> sa.Enum:
    """VARCHAR + CHECK: значения совпадают с app/storage/models/enums.py."""
    return sa.Enum(*values, name=name, native_enum=False, length=50, create_constraint=True)


def upgrade() -> None:
    """Таксономия демо-категории, журнал пар и нормализованный бренд у товара."""
    op.create_table(
        'categories',
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('project_id', sa.Uuid(), nullable=False),
        sa.Column('slug', sa.String(length=60), nullable=False),
        sa.Column('name', sa.String(length=200), nullable=False),
        sa.Column('parent_id', sa.Uuid(), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'),
                  nullable=False),
        sa.ForeignKeyConstraint(['project_id'], ['projects.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['parent_id'], ['categories.id'], ondelete='SET NULL'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('project_id', 'slug', name='uq_categories_project_slug'),
    )
    op.create_index('ix_categories_project_id', 'categories', ['project_id'])

    op.create_table(
        'category_mappings',
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('project_id', sa.Uuid(), nullable=False),
        sa.Column('source_id', sa.Uuid(), nullable=False),
        sa.Column('category_raw', sa.String(length=300), nullable=False),
        sa.Column('category_id', sa.Uuid(), nullable=True),
        sa.Column('method', sa.String(length=50), nullable=False),
        sa.Column('status', sa.String(length=50), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'),
                  nullable=False),
        sa.ForeignKeyConstraint(['project_id'], ['projects.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['source_id'], ['sources.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['category_id'], ['categories.id'], ondelete='SET NULL'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('source_id', 'category_raw',
                            name='uq_category_mappings_source_raw'),
    )
    op.create_index('ix_category_mappings_project_id', 'category_mappings', ['project_id'])
    op.create_index('ix_category_mappings_source_id', 'category_mappings', ['source_id'])

    op.create_table(
        'product_matches',
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('project_id', sa.Uuid(), nullable=False),
        sa.Column('listing_a_id', sa.Uuid(), nullable=False),
        sa.Column('listing_b_id', sa.Uuid(), nullable=False),
        sa.Column('product_id', sa.Uuid(), nullable=True),
        sa.Column('match_type', _enum('matchtype', 'exact_gtin', 'exact_mpn_brand',
                                      'brand_model', 'attribute_similarity', 'manual'),
                  nullable=False),
        sa.Column('relation', _enum('matchrelation', 'exact', 'comparable', 'similar',
                                    'different'), nullable=False),
        sa.Column('match_score', sa.Numeric(precision=4, scale=3), nullable=False),
        sa.Column('status', _enum('matchstatus', 'suggested', 'confirmed', 'rejected'),
                  nullable=False),
        sa.Column('explanation', sa.Text(), nullable=False),
        sa.Column('fingerprint', sa.String(length=64), nullable=False),
        sa.Column('reviewed_by', sa.String(length=120), nullable=True),
        sa.Column('reviewed_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'),
                  nullable=False),
        sa.ForeignKeyConstraint(['project_id'], ['projects.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['listing_a_id'], ['product_listings.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['listing_b_id'], ['product_listings.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['product_id'], ['products.id'], ondelete='SET NULL'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('listing_a_id', 'listing_b_id', name='uq_product_matches_pair'),
    )
    op.create_index('ix_product_matches_project_id', 'product_matches', ['project_id'])
    op.create_index('ix_product_matches_listing_a_id', 'product_matches', ['listing_a_id'])
    op.create_index('ix_product_matches_listing_b_id', 'product_matches', ['listing_b_id'])
    op.create_index('ix_product_matches_project_status', 'product_matches',
                    ['project_id', 'status'])

    op.add_column('products', sa.Column('normalized_brand', sa.String(length=120), nullable=True))
    op.add_column('products', sa.Column('category_id', sa.Uuid(), nullable=True))
    op.create_foreign_key(
        'fk_products_category_id', 'products', 'categories',
        ['category_id'], ['id'], ondelete='SET NULL',
    )


def downgrade() -> None:
    """Откат: убирает журнал пар, таксономию и нормализованный бренд."""
    op.drop_constraint('fk_products_category_id', 'products', type_='foreignkey')
    op.drop_column('products', 'category_id')
    op.drop_column('products', 'normalized_brand')

    op.drop_index('ix_product_matches_project_status', table_name='product_matches')
    op.drop_index('ix_product_matches_listing_b_id', table_name='product_matches')
    op.drop_index('ix_product_matches_listing_a_id', table_name='product_matches')
    op.drop_index('ix_product_matches_project_id', table_name='product_matches')
    op.drop_table('product_matches')

    op.drop_index('ix_category_mappings_source_id', table_name='category_mappings')
    op.drop_index('ix_category_mappings_project_id', table_name='category_mappings')
    op.drop_table('category_mappings')

    op.drop_index('ix_categories_project_id', table_name='categories')
    op.drop_table('categories')

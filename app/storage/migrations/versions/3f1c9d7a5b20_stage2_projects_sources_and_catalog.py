"""Создаёт таблицы проектов, сайтов, задач сбора и товаров."""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql



revision: str = '3f1c9d7a5b20'
down_revision: Union[str, Sequence[str], None] = '9afcc4f06f3c'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

json_type = sa.JSON().with_variant(postgresql.JSONB(), "postgresql")


def _enum(name: str, *values: str) -> sa.Enum:
    """VARCHAR + CHECK: значения совпадают с app/storage/models/enums.py."""
    return sa.Enum(*values, name=name, native_enum=False, length=50, create_constraint=True)


def upgrade() -> None:
    """Создаёт таблицы проектов, сайтов, задач сбора и товаров."""
    op.create_table(
        'projects',
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('name', sa.String(length=200), nullable=False),
        sa.Column('plan', sa.String(length=50), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'),
                  nullable=False),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_table(
        'business_profiles',
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('project_id', sa.Uuid(), nullable=False),
        sa.Column('business_name', sa.String(length=200), nullable=False),
        sa.Column('store_url', sa.String(length=500), nullable=True),
        sa.Column('country', sa.String(length=2), nullable=False),
        sa.Column('language', sa.String(length=5), nullable=False),
        sa.Column('currency', sa.String(length=3), nullable=False),
        sa.Column('business_description', sa.Text(), nullable=True),
        sa.Column('target_audience', sa.Text(), nullable=True),
        sa.Column('categories_of_interest', json_type, nullable=False),
        sa.Column('business_goals', json_type, nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'),
                  nullable=False),
        sa.ForeignKeyConstraint(['project_id'], ['projects.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('project_id'),
    )
    op.create_table(
        'sources',
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('project_id', sa.Uuid(), nullable=False),
        sa.Column('source_type', _enum('sourcetype',
                                       'own_store', 'competitor_website', 'youtube_channel',
                                       'telegram_channel', 'marketplace_account',
                                       'licensed_data_provider'), nullable=False),
        sa.Column('base_url', sa.String(length=500), nullable=True),
        sa.Column('external_id', sa.String(length=200), nullable=True),
        sa.Column('display_name', sa.String(length=200), nullable=False),
        sa.Column('country', sa.String(length=2), nullable=False),
        sa.Column('language', sa.String(length=5), nullable=False),
        sa.Column('access_mode', _enum('accessmode',
                                       'public', 'official_api', 'licensed_provider',
                                       'manual_fixture'), nullable=False),
        sa.Column('status', _enum('sourcestatus',
                                  'draft', 'active', 'paused', 'archived'), nullable=False),
        sa.Column('robots_status', _enum('robotsstatus',
                                         'unknown', 'allowed', 'partially_allowed',
                                         'disallowed'), nullable=False),
        sa.Column('terms_review_status', _enum('termsreviewstatus',
                                               'not_reviewed', 'reviewed_allowed',
                                               'reviewed_restricted'), nullable=False),
        sa.Column('last_successful_sync_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'),
                  nullable=False),
        sa.ForeignKeyConstraint(['project_id'], ['projects.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('project_id', 'source_type', 'base_url',
                            name='uq_sources_project_type_url'),
        sa.UniqueConstraint('project_id', 'source_type', 'external_id',
                            name='uq_sources_project_type_external'),
    )
    op.create_index('ix_sources_project_id', 'sources', ['project_id'])
    op.create_table(
        'crawl_jobs',
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('source_id', sa.Uuid(), nullable=False),
        sa.Column('job_type', _enum('crawljobtype',
                                    'discovery', 'full_crawl', 'incremental_crawl',
                                    'single_page_refresh'), nullable=False),
        sa.Column('status', _enum('crawljobstatus',
                                  'pending', 'running', 'completed', 'failed', 'cancelled'),
                  nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'),
                  nullable=False),
        sa.Column('started_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('finished_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('pages_discovered', sa.Integer(), nullable=False),
        sa.Column('pages_fetched', sa.Integer(), nullable=False),
        sa.Column('pages_failed', sa.Integer(), nullable=False),
        sa.Column('products_extracted', sa.Integer(), nullable=False),
        sa.Column('error_summary', sa.Text(), nullable=True),
        sa.ForeignKeyConstraint(['source_id'], ['sources.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_crawl_jobs_source_id', 'crawl_jobs', ['source_id'])
    op.create_index('ix_crawl_jobs_source_status', 'crawl_jobs', ['source_id', 'status'])
    op.create_table(
        'raw_pages',
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('source_id', sa.Uuid(), nullable=False),
        sa.Column('url', sa.String(length=1000), nullable=False),
        sa.Column('canonical_url', sa.String(length=1000), nullable=True),
        sa.Column('content_type', sa.String(length=100), nullable=True),
        sa.Column('http_status', sa.Integer(), nullable=True),
        sa.Column('etag', sa.String(length=200), nullable=True),
        sa.Column('last_modified', sa.String(length=100), nullable=True),
        sa.Column('content_hash', sa.String(length=64), nullable=True),
        sa.Column('raw_content_location', sa.String(length=500), nullable=True),
        sa.Column('fetched_at', sa.DateTime(timezone=True), server_default=sa.text('now()'),
                  nullable=False),
        sa.Column('extractor_version', sa.String(length=50), nullable=True),
        sa.ForeignKeyConstraint(['source_id'], ['sources.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('source_id', 'url', name='uq_raw_pages_source_url'),
    )
    op.create_index('ix_raw_pages_source_id', 'raw_pages', ['source_id'])
    op.create_index('ix_raw_pages_content_hash', 'raw_pages', ['content_hash'])
    op.create_table(
        'products',
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('project_id', sa.Uuid(), nullable=False),
        sa.Column('brand', sa.String(length=120), nullable=True),
        sa.Column('manufacturer_model', sa.String(length=120), nullable=True),
        sa.Column('gtin', sa.String(length=14), nullable=True),
        sa.Column('mpn', sa.String(length=120), nullable=True),
        sa.Column('normalized_name', sa.String(length=300), nullable=False),
        sa.Column('product_group_key', sa.String(length=200), nullable=True),
        sa.Column('variant_attributes_json', json_type, nullable=False),
        sa.Column('attributes_json', json_type, nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'),
                  nullable=False),
        sa.ForeignKeyConstraint(['project_id'], ['projects.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_products_project_id', 'products', ['project_id'])
    op.create_index('ix_products_project_brand_mpn', 'products',
                    ['project_id', 'brand', 'mpn'])
    op.create_table(
        'product_listings',
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('source_id', sa.Uuid(), nullable=False),
        sa.Column('product_id', sa.Uuid(), nullable=True),
        sa.Column('source_product_id', sa.String(length=200), nullable=True),
        sa.Column('title_raw', sa.String(length=500), nullable=False),
        sa.Column('description_raw', sa.Text(), nullable=True),
        sa.Column('brand_raw', sa.String(length=120), nullable=True),
        sa.Column('model_raw', sa.String(length=120), nullable=True),
        sa.Column('sku', sa.String(length=120), nullable=True),
        sa.Column('gtin', sa.String(length=14), nullable=True),
        sa.Column('mpn', sa.String(length=120), nullable=True),
        sa.Column('category_raw', sa.String(length=300), nullable=True),
        sa.Column('attributes_raw_json', json_type, nullable=False),
        sa.Column('product_url', sa.String(length=1000), nullable=False),
        sa.Column('images_json', json_type, nullable=False),
        sa.Column('extraction_method', _enum('extractionmethod',
                                             'json_ld', 'microdata', 'html', 'manual'),
                  nullable=False),
        sa.Column('extraction_confidence', sa.Numeric(precision=4, scale=3), nullable=True),
        sa.Column('last_seen_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'),
                  nullable=False),
        sa.ForeignKeyConstraint(['source_id'], ['sources.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['product_id'], ['products.id'], ondelete='SET NULL'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('source_id', 'source_product_id',
                            name='uq_product_listings_source_external'),
    )
    op.create_index('ix_product_listings_source_id', 'product_listings', ['source_id'])
    op.create_index('ix_product_listings_product_id', 'product_listings', ['product_id'])
    op.create_table(
        'offer_snapshots',
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('product_listing_id', sa.Uuid(), nullable=False),
        sa.Column('price_amount', sa.Numeric(precision=12, scale=2), nullable=True),
        sa.Column('currency', sa.String(length=3), nullable=False),
        sa.Column('original_price_amount', sa.Numeric(precision=12, scale=2), nullable=True),
        sa.Column('price_type', _enum('pricetype',
                                      'regular', 'sale', 'from', 'unknown'), nullable=False),
        sa.Column('production_time_days', sa.Integer(), nullable=True),
        sa.Column('availability_status', _enum('availabilitystatus',
                                               'in_stock', 'out_of_stock', 'preorder',
                                               'made_to_order', 'unknown'), nullable=False),
        sa.Column('shipping_cost', sa.Numeric(precision=12, scale=2), nullable=True),
        sa.Column('delivery_estimate', sa.String(length=200), nullable=True),
        sa.Column('captured_at', sa.DateTime(timezone=True), server_default=sa.text('now()'),
                  nullable=False),
        sa.Column('source_url', sa.String(length=1000), nullable=True),
        sa.Column('raw_price_text', sa.String(length=200), nullable=True),
        sa.ForeignKeyConstraint(['product_listing_id'], ['product_listings.id'],
                                ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_offer_snapshots_product_listing_id', 'offer_snapshots',
                    ['product_listing_id'])
    op.create_index('ix_offer_snapshots_listing_captured', 'offer_snapshots',
                    ['product_listing_id', 'captured_at'])


def downgrade() -> None:
    """Удаляет таблицы, добавленные этим изменением."""
    op.drop_index('ix_offer_snapshots_listing_captured', table_name='offer_snapshots')
    op.drop_index('ix_offer_snapshots_product_listing_id', table_name='offer_snapshots')
    op.drop_table('offer_snapshots')
    op.drop_index('ix_product_listings_product_id', table_name='product_listings')
    op.drop_index('ix_product_listings_source_id', table_name='product_listings')
    op.drop_table('product_listings')
    op.drop_index('ix_products_project_brand_mpn', table_name='products')
    op.drop_index('ix_products_project_id', table_name='products')
    op.drop_table('products')
    op.drop_index('ix_raw_pages_content_hash', table_name='raw_pages')
    op.drop_index('ix_raw_pages_source_id', table_name='raw_pages')
    op.drop_table('raw_pages')
    op.drop_index('ix_crawl_jobs_source_status', table_name='crawl_jobs')
    op.drop_index('ix_crawl_jobs_source_id', table_name='crawl_jobs')
    op.drop_table('crawl_jobs')
    op.drop_index('ix_sources_project_id', table_name='sources')
    op.drop_table('sources')
    op.drop_table('business_profiles')
    op.drop_table('projects')

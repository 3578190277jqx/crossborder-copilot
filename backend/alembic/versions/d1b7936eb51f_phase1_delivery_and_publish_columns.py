"""phase1 delivery and publish columns

Adds the columns introduced during Phase 1 for reply delivery, report dispatch and
marketplace publishing. These were originally applied with small ad-hoc scripts, which meant a
fresh `alembic upgrade head` produced a database that was missing 22 columns and crashed on
first ORM query.

Hand-written instead of raw autogenerate output for one reason: every NOT NULL column carries a
`server_default`, so this migration also succeeds on a database that already holds rows.
Autogenerate emits `nullable=False` with no default, which SQLite refuses to add to a populated
table.

Revision ID: d1b7936eb51f
Revises: cdc6b3d570ab
Create Date: 2026-11-30 07:16:34.410515
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'd1b7936eb51f'
down_revision: Union[str, Sequence[str], None] = 'cdc6b3d570ab'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # --- customer_messages: reply delivery lifecycle + citation grounding ---
    op.add_column(
        'customer_messages',
        sa.Column('delivery_status', sa.String(length=32), nullable=False, server_default='draft'),
    )
    op.add_column(
        'customer_messages',
        sa.Column('delivery_channel', sa.String(length=40), nullable=False, server_default=''),
    )
    op.add_column(
        'customer_messages',
        sa.Column('delivery_note', sa.String(length=500), nullable=False, server_default=''),
    )
    op.add_column('customer_messages', sa.Column('delivered_at', sa.DateTime(timezone=True), nullable=True))
    op.add_column(
        'customer_messages',
        sa.Column('delivery_attempts', sa.Integer(), nullable=False, server_default='0'),
    )
    op.add_column('customer_messages', sa.Column('next_retry_at', sa.DateTime(timezone=True), nullable=True))
    op.add_column(
        'customer_messages',
        sa.Column('last_delivery_error', sa.String(length=500), nullable=False, server_default=''),
    )
    op.add_column(
        'customer_messages',
        sa.Column('citation_mode', sa.String(length=24), nullable=False, server_default=''),
    )
    op.add_column(
        'customer_messages',
        sa.Column('unverified_citations', sa.JSON(), nullable=False, server_default='[]'),
    )
    op.add_column(
        'customer_messages',
        sa.Column('grounding_json', sa.JSON(), nullable=False, server_default='{}'),
    )

    # --- daily_reports: consistency audit + webhook dispatch state ---
    op.add_column(
        'daily_reports',
        sa.Column('consistency_json', sa.JSON(), nullable=False, server_default='{}'),
    )
    op.add_column(
        'daily_reports',
        sa.Column('webhook_url', sa.String(length=500), nullable=False, server_default=''),
    )
    op.add_column(
        'daily_reports',
        sa.Column('dispatch_attempts', sa.Integer(), nullable=False, server_default='0'),
    )
    op.add_column('daily_reports', sa.Column('next_retry_at', sa.DateTime(timezone=True), nullable=True))
    op.add_column(
        'daily_reports',
        sa.Column('last_dispatch_error', sa.String(length=500), nullable=False, server_default=''),
    )

    # --- listing_exports: marketplace publish audit trail ---
    op.add_column(
        'listing_exports',
        sa.Column('channel', sa.String(length=40), nullable=False, server_default='csv_file'),
    )
    op.add_column(
        'listing_exports',
        sa.Column('external_id', sa.String(length=120), nullable=False, server_default=''),
    )
    op.add_column('listing_exports', sa.Column('http_status', sa.Integer(), nullable=True))
    op.add_column('listing_exports', sa.Column('error_message', sa.Text(), nullable=False, server_default=''))
    op.add_column(
        'listing_exports',
        sa.Column('attempts', sa.Integer(), nullable=False, server_default='0'),
    )
    op.add_column('listing_exports', sa.Column('request_json', sa.JSON(), nullable=False, server_default='{}'))
    op.add_column(
        'listing_exports',
        sa.Column('response_excerpt', sa.String(length=2000), nullable=False, server_default=''),
    )


def downgrade() -> None:
    op.drop_column('listing_exports', 'response_excerpt')
    op.drop_column('listing_exports', 'request_json')
    op.drop_column('listing_exports', 'attempts')
    op.drop_column('listing_exports', 'error_message')
    op.drop_column('listing_exports', 'http_status')
    op.drop_column('listing_exports', 'external_id')
    op.drop_column('listing_exports', 'channel')
    op.drop_column('daily_reports', 'last_dispatch_error')
    op.drop_column('daily_reports', 'next_retry_at')
    op.drop_column('daily_reports', 'dispatch_attempts')
    op.drop_column('daily_reports', 'webhook_url')
    op.drop_column('daily_reports', 'consistency_json')
    op.drop_column('customer_messages', 'grounding_json')
    op.drop_column('customer_messages', 'unverified_citations')
    op.drop_column('customer_messages', 'citation_mode')
    op.drop_column('customer_messages', 'last_delivery_error')
    op.drop_column('customer_messages', 'next_retry_at')
    op.drop_column('customer_messages', 'delivery_attempts')
    op.drop_column('customer_messages', 'delivered_at')
    op.drop_column('customer_messages', 'delivery_note')
    op.drop_column('customer_messages', 'delivery_channel')
    op.drop_column('customer_messages', 'delivery_status')

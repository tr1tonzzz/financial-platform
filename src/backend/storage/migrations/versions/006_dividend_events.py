"""Lưu quan sát danh mục/quyền và lịch sử duyệt riêng, không thay dữ liệu BCTC."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

revision = '006_dividend_events'
down_revision = '005_review_corrections'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table('dividend_collections', sa.Column('id', sa.Integer, primary_key=True),
                    sa.Column('ticker', sa.String(12), nullable=False),
                    sa.Column('input_sha256', sa.String(64), nullable=False, unique=True),
                    sa.Column('payload', JSONB, nullable=False),
                    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False))
    op.create_table('dividend_reviews', sa.Column('id', sa.Integer, primary_key=True),
                    sa.Column('collection_id', sa.Integer, sa.ForeignKey('dividend_collections.id'), nullable=False),
                    sa.Column('decision', sa.String(20), nullable=False),
                    sa.Column('reviewer', sa.String(120), nullable=False),
                    sa.Column('reason', sa.String(2000), nullable=False),
                    sa.Column('resolution', JSONB, nullable=False),
                    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
                    sa.CheckConstraint("decision IN ('approved','rejected')"))
    op.create_index('ix_dividend_collections_ticker', 'dividend_collections', ['ticker'])
    op.create_table('dividend_analyses', sa.Column('id', sa.Integer, primary_key=True),
                    sa.Column('snapshot_id', sa.String(64), nullable=False),
                    sa.Column('payload', JSONB, nullable=False),
                    sa.Column('note', sa.String(5000), nullable=False),
                    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False))


def downgrade():
    op.drop_table('dividend_analyses')
    op.drop_table('dividend_reviews')
    op.drop_index('ix_dividend_collections_ticker', table_name='dividend_collections')
    op.drop_table('dividend_collections')

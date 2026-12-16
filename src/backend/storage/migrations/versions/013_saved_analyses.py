"""Store user-saved financial analyses and comparisons with their note and frozen snapshot."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

revision = '013_saved_analyses'
down_revision = '012_industry_catalog'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table('saved_analyses',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('owner_username', sa.String(120), nullable=False),
        sa.Column('kind', sa.String(20), nullable=False),
        sa.Column('tickers', JSONB, nullable=False),
        sa.Column('selection', JSONB, nullable=False),
        sa.Column('snapshot_id', sa.String(64), nullable=False),
        # json (không phải jsonb) giữ nguyên thứ tự khóa, để bảng mở lại đúng thứ tự hàng như lúc lưu.
        sa.Column('payload', sa.JSON(), nullable=False),
        sa.Column('note', sa.String(5000), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("kind IN ('analysis','comparison')"))
    op.create_index('ix_saved_analyses_owner_username', 'saved_analyses', ['owner_username'])


def downgrade():
    op.drop_index('ix_saved_analyses_owner_username', table_name='saved_analyses')
    op.drop_table('saved_analyses')

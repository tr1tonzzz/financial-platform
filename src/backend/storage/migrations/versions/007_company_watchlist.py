"""Danh sách tự chọn và quan sát công bố SSC; giữ độc lập với số liệu/duyệt."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

revision = '007_company_watchlist'
down_revision = '006_dividend_events'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table('watched_companies', sa.Column('ticker', sa.String(12), primary_key=True),
                    sa.Column('company_name', sa.String(500), nullable=False),
                    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False))
    op.create_table('disclosure_observations', sa.Column('id', sa.Integer, primary_key=True),
                    sa.Column('ticker', sa.String(12), nullable=False),
                    sa.Column('payload', JSONB, nullable=False),
                    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False))
    op.create_index('ix_disclosure_observations_ticker', 'disclosure_observations', ['ticker'])


def downgrade():
    op.drop_index('ix_disclosure_observations_ticker', table_name='disclosure_observations')
    op.drop_table('disclosure_observations')
    op.drop_table('watched_companies')

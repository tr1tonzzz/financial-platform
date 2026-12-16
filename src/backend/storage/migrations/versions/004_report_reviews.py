"""Thêm lịch sử duyệt bộ dữ liệu; giữ nguồn và các quyết định duyệt chỉ tiêu đã có."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

revision = '004_report_reviews'
down_revision = '003_candidate_reviews'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table('report_reviews',
        sa.Column('id', sa.Integer, primary_key=True),
        sa.Column('extraction_run_id', sa.Integer, sa.ForeignKey('extraction_runs.id'), nullable=False),
        sa.Column('decision', sa.String(20), nullable=False),
        sa.Column('reviewer', sa.String(120), nullable=False),
        sa.Column('reason', sa.String(2000), nullable=False),
        sa.Column('candidate_revisions', JSONB, nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("decision = 'approved'"))
    op.create_index('ix_report_reviews_extraction_run_id', 'report_reviews', ['extraction_run_id'])


def downgrade():
    op.drop_table('report_reviews')

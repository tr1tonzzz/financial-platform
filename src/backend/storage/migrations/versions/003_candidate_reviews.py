"""Thêm lịch sử duyệt của người dùng, không đổi số máy trích hoặc các migration đã có."""
from alembic import op
import sqlalchemy as sa

revision = '003_candidate_reviews'
down_revision = '002_financial_statements'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table('candidate_reviews',
        sa.Column('id', sa.Integer, primary_key=True),
        sa.Column('candidate_id', sa.Integer, sa.ForeignKey('candidates.id'), nullable=False),
        sa.Column('decision', sa.String(20), nullable=False),
        sa.Column('reviewer', sa.String(120), nullable=False),
        sa.Column('reason', sa.String(2000), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("decision IN ('approved','rejected')"))
    op.create_index('ix_candidate_reviews_candidate_id', 'candidate_reviews', ['candidate_id'])


def downgrade():
    op.drop_table('candidate_reviews')

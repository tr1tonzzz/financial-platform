"""Lưu số sửa của người duyệt riêng, giữ nguyên số máy trích và bảng nguồn."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

revision = '005_review_corrections'
down_revision = '004_report_reviews'
branch_labels = None
depends_on = None


def upgrade():
    op.add_column('candidate_reviews', sa.Column('corrected_value', sa.Numeric(30, 0), nullable=True))
    op.add_column('candidate_reviews', sa.Column('change', JSONB, nullable=True))
    op.add_column('report_reviews', sa.Column('cell_corrections', JSONB, nullable=False, server_default='{}'))


def downgrade():
    op.drop_column('report_reviews', 'cell_corrections')
    op.drop_column('candidate_reviews', 'change')
    op.drop_column('candidate_reviews', 'corrected_value')

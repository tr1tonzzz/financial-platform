"""Bổ sung bảng/dòng nguồn; giữ nguyên tài liệu và ứng viên OCR đã lưu."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

revision = '002_financial_statements'
down_revision = '001_collection_pipeline'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table('financial_statements',
                    sa.Column('id', sa.Integer, primary_key=True),
                    sa.Column('extraction_run_id', sa.Integer, sa.ForeignKey('extraction_runs.id'), nullable=False),
                    sa.Column('statement_key', sa.String(30), nullable=False),
                    sa.Column('statement_type', sa.String(40), nullable=False),
                    sa.Column('headers', JSONB, nullable=False),
                    sa.Column('columns', JSONB, nullable=False),
                    sa.Column('context', JSONB, nullable=False),
                    sa.UniqueConstraint('extraction_run_id', 'statement_key'))
    op.create_table('statement_lines',
                    sa.Column('id', sa.Integer, primary_key=True),
                    sa.Column('statement_id', sa.Integer, sa.ForeignKey('financial_statements.id'), nullable=False),
                    sa.Column('position', sa.Integer, nullable=False),
                    sa.Column('row_code', sa.String(30), nullable=False),
                    sa.Column('label', sa.String(1000), nullable=False),
                    sa.Column('evidence', JSONB, nullable=False),
                    sa.UniqueConstraint('statement_id', 'position'),
                    sa.CheckConstraint('position >= 0'))


def downgrade():
    op.drop_table('statement_lines')
    op.drop_table('financial_statements')

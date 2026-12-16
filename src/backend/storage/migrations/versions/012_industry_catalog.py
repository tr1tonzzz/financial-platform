"""Store operator-managed industry groups independently of the source registry."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

revision = '012_industry_catalog'
down_revision = '011_audit_events'
branch_labels = None
depends_on = None


def upgrade():
    catalog = op.create_table('industry_catalog',
        sa.Column('id', sa.Integer(), primary_key=True, autoincrement=False),
        sa.Column('revision', sa.Integer(), nullable=False),
        sa.Column('groups', JSONB, nullable=True),
        sa.CheckConstraint('id = 1'))
    op.bulk_insert(catalog, [{'id': 1, 'revision': 0}])


def downgrade():
    op.drop_table('industry_catalog')

"""Retain deletion evidence independently from runs and their review foreign keys."""
from alembic import op
import sqlalchemy as sa

revision = '011_audit_events'
down_revision = '010_revoked_sessions'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table('audit_events',
                    sa.Column('id', sa.Integer(), primary_key=True),
                    sa.Column('event_type', sa.String(60), nullable=False),
                    sa.Column('entity_id', sa.Integer(), nullable=False),
                    sa.Column('actor', sa.String(120), nullable=False),
                    sa.Column('payload', sa.dialects.postgresql.JSONB(), nullable=False),
                    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False))
    op.create_index('ix_audit_events_entity_id', 'audit_events', ['entity_id'])


def downgrade():
    op.drop_table('audit_events')

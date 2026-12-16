"""Persist logout across API workers and restarts without storing browser tokens."""
from alembic import op
import sqlalchemy as sa

revision = '010_revoked_sessions'
down_revision = '009_user_accounts'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table('revoked_sessions',
                    sa.Column('session_id', sa.String(64), primary_key=True),
                    sa.Column('expires_at', sa.DateTime(timezone=True), nullable=False))
    op.create_index('ix_revoked_sessions_expires_at', 'revoked_sessions', ['expires_at'])


def downgrade():
    op.drop_table('revoked_sessions')

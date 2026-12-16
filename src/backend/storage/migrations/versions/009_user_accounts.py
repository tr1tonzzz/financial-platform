"""Persist self-registered investor accounts; operator provisioning stays environment-controlled."""
from alembic import op
import sqlalchemy as sa

revision = '009_user_accounts'
down_revision = '008_user_owned_workspace'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        'user_accounts',
        sa.Column('username', sa.String(120), primary_key=True),
        sa.Column('password_hash', sa.String(300), nullable=False),
        sa.Column('role', sa.String(20), nullable=False, server_default='investor'),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("role = 'investor'", name='ck_user_accounts_investor_only'),
    )


def downgrade():
    op.drop_table('user_accounts')

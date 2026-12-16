"""Tách danh sách theo dõi và phân tích đã lưu theo tài khoản investor."""
import json
import os

from alembic import op
import sqlalchemy as sa

revision = '008_user_owned_workspace'
down_revision = '007_company_watchlist'
branch_labels = None
depends_on = None


def _investor_usernames():
    raw = os.environ.get('FDP_AUTH_USERS')
    if raw:
        users = json.loads(raw)
        names = [row['username'].strip() for row in users if row.get('role') == 'investor'
                 and isinstance(row.get('username'), str) and row['username'].strip()]
    else:
        username = os.environ.get('FDP_INVESTOR_USERNAME', '').strip()
        names = [username] if username else []
    if not names:
        raise RuntimeError(
            'Set at least one FDP investor username before applying migration 008 so existing personal data '
            'can be assigned to an account.'
        )
    return names


def _legacy_owner(usernames):
    selected = os.environ.get('FDP_LEGACY_DATA_OWNER', usernames[0]).strip()
    if selected.casefold() not in {username.casefold() for username in usernames}:
        raise RuntimeError('FDP_LEGACY_DATA_OWNER must name a configured investor account.')
    return next(username.casefold() for username in usernames
                if username.casefold() == selected.casefold())


def upgrade():
    usernames = _investor_usernames()
    legacy_owner = _legacy_owner(usernames)

    op.add_column('watched_companies', sa.Column('owner_username', sa.String(120), nullable=True))
    op.execute(sa.text('UPDATE watched_companies SET owner_username = :owner').bindparams(owner=legacy_owner))
    op.alter_column('watched_companies', 'owner_username', nullable=False)
    op.drop_constraint('watched_companies_pkey', 'watched_companies', type_='primary')
    op.create_primary_key('pk_watched_companies', 'watched_companies', ['owner_username', 'ticker'])
    op.create_index('ix_watched_companies_owner_username', 'watched_companies', ['owner_username'])

    op.add_column('dividend_analyses', sa.Column('owner_username', sa.String(120), nullable=True))
    op.execute(sa.text('UPDATE dividend_analyses SET owner_username = :owner').bindparams(owner=legacy_owner))
    op.alter_column('dividend_analyses', 'owner_username', nullable=False)
    op.create_index('ix_dividend_analyses_owner_username', 'dividend_analyses', ['owner_username'])


def downgrade():
    raise RuntimeError(
        'Migration 008 separates investor-owned rows; merging them back would expose private data and lose ownership.'
    )

"""Read the current catalog and guard writes against stale edits."""
from backend.company_catalog import comparison_groups
from .models import AuditEvent, IndustryCatalog
from .reviews import ReviewConflict


def read_catalog(db, defaults):
    row = db.get(IndustryCatalog, 1)
    return {'revision': row.revision, 'groups': defaults if row.groups is None else row.groups}


def save_catalog(sessions, registry, expected_revision, groups, actor):
    normalized = [{**group, 'label': group['label'].strip(), 'note': group['note'].strip(),
                   'tickers': [ticker.strip().upper() for ticker in group['tickers']]} for group in groups]
    validated = comparison_groups({**registry, 'comparison_groups': normalized})
    with sessions.begin() as db:
        # The singleton row exists from migration, so first edits and later edits take the same lock.
        row = db.get(IndustryCatalog, 1, with_for_update=True)
        if row.revision != expected_revision:
            raise ReviewConflict('Danh mục ngành đã thay đổi. Tải lại trước khi lưu.')
        before = comparison_groups(registry) if row.groups is None else row.groups
        row.groups = validated
        row.revision += 1
        db.add(AuditEvent(event_type='industry_catalog_updated', entity_id=1, actor=actor,
                         payload={'revision': row.revision, 'before': before, 'after': validated}))
        return {'revision': row.revision, 'groups': validated}

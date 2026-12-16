"""Áp dụng schema đóng gói bằng engine/kết nối do bên gọi quản lý."""
from pathlib import Path
from alembic import command
from alembic.config import Config


# Dùng kết nối được truyền vào để áp các migration còn thiếu, không tạo lại cluster hoặc xóa dữ liệu cũ.
def upgrade_schema(engine):
    config = Config()
    config.set_main_option('script_location', str(Path(__file__).parent / 'migrations'))
    with engine.begin() as connection:
        # Alembic dùng kết nối/schema của bên gọi; không khởi tạo hoặc reset cụm PostgreSQL khi áp dụng các phiên bản schema đã đóng gói.
        config.attributes['connection'] = connection
        command.upgrade(config, 'head')

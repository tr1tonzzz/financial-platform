"""Chỉ khởi tạo tài nguyên database khi được gọi rõ ràng, không khởi tạo lúc import."""
import os
from pathlib import Path
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker


# Quản lý engine và session factory, chỉ tạo tài nguyên khi người gọi khởi tạo lớp này.
class Database:
    def __init__(self, url):
        if not url or not url.startswith('postgresql+psycopg://'):
            raise ValueError('Supply a PostgreSQL psycopg DATABASE_URL')
        self.engine = create_engine(url, pool_pre_ping=True)
        self.sessions = sessionmaker(self.engine, expire_on_commit=False)

    # Ưu tiên DATABASE_URL từ biến môi trường, nếu không có mới đọc file cấu hình kết nối.
    @classmethod
    def from_env_file(cls, path):
        from dotenv import dotenv_values
        url = os.environ.get('DATABASE_URL') or dotenv_values(Path(path)).get('DATABASE_URL')
        return cls(url)

    def __enter__(self):
        return self

    # Giải phóng pool kết nối khi ra khỏi khối with, kể cả khi bước xử lý phát sinh lỗi.
    def __exit__(self, *exc):
        self.engine.dispose()

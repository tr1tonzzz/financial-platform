"""Thông tin môi trường chạy để tái hiện OCR và kiểm tra cache; không import model."""
from importlib.metadata import version
import platform
import sys
import json
import subprocess


# Ghi phiên bản thư viện, Python và nền tảng để biết cache có được tạo trong cùng môi trường hay không.
def runtime_packages(distributions):
    return {**{name: version(name) for name in distributions},
            'python': platform.python_version(), 'platform': sys.platform,
            'machine': platform.machine()}


def query_runtime(python, distributions):
    """Hỏi đúng interpreter của model, không lấy phiên bản thư viện từ môi trường gọi."""
    from .process import module_command
    result = subprocess.run(module_command(python, 'backend.runtime', *distributions),
                            capture_output=True, text=True, check=True)
    return json.loads(result.stdout)


if __name__ == '__main__':
    print(json.dumps(runtime_packages(sys.argv[1:])))

"""Chạy package bằng trình thông dịch đã cấu hình, không dùng chung thư viện bên thứ ba của môi trường gọi."""
from pathlib import Path

_BOOTSTRAP = '''
import importlib.util, pathlib, runpy, sys
directory = pathlib.Path(sys.argv.pop(1))
module = sys.argv.pop(1)
# Chỉ gắn namespace backend.
# Nếu thêm directory.parent vào sys.path thì có thể nạp cả các package bên thứ ba nằm cạnh đó trong môi trường gọi.
spec = importlib.util.spec_from_file_location(
    'backend', directory / '__init__.py',
    submodule_search_locations=[str(directory)])
package = importlib.util.module_from_spec(spec)
sys.modules['backend'] = package
spec.loader.exec_module(package)
sys.argv[0] = module
runpy.run_module(module, run_name='__main__')
'''


# Tạo danh sách đối số chạy module bằng Python đích và đúng package hiện tại, không ghép lệnh shell.
def module_command(python, module, *arguments):
    return [str(python), '-c', _BOOTSTRAP, str(Path(__file__).parent), module, *map(str, arguments)]

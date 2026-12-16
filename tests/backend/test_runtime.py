import importlib
import json
from pathlib import Path
import subprocess
import sys

import pytest
from backend.settings import PipelineSettings, load_settings
from backend.runtime import runtime_packages


def test_runtime_identity_distinguishes_platform_and_python(monkeypatch):
    from backend import runtime
    monkeypatch.setattr(runtime, 'version', lambda name: 'same-wheel-version')
    monkeypatch.setattr(runtime.platform, 'python_version', lambda: '3.12.13')
    monkeypatch.setattr(runtime.platform, 'machine', lambda: 'arm64')
    monkeypatch.setattr(runtime.sys, 'platform', 'darwin')
    mac = runtime_packages(['paddleocr'])
    monkeypatch.setattr(runtime.sys, 'platform', 'win32')
    windows = runtime_packages(['paddleocr'])
    assert mac['paddleocr'] == windows['paddleocr']
    assert mac != windows
    monkeypatch.setattr(runtime.platform, 'python_version', lambda: '3.12.14')
    assert runtime_packages(['paddleocr']) != windows


def test_profile_resolves_paths_without_creating_workspace(tmp_path):
    profile = tmp_path/'runtime.json'
    values = {key: 'isolated/'+key for key in PipelineSettings.__dataclass_fields__}
    profile.write_text(json.dumps({'base_dir': '.', **values}), encoding='utf-8')
    settings = load_settings(profile)
    assert settings.workspace == tmp_path/'isolated/workspace'
    assert not settings.workspace.exists()
    valid = settings.workspace/'runtime/processing/report'
    assert settings.processing_directory(valid) == valid
    with pytest.raises(ValueError):
        settings.processing_directory(settings.workspace/'data/raw')
    with pytest.raises(ValueError):
        settings.processing_directory(settings.workspace/'runtime/processing')


def test_profile_preserves_virtualenv_interpreter_symlink(tmp_path):
    if sys.platform == 'win32':
        pytest.skip('POSIX virtualenv interpreter symlink')
    interpreter = tmp_path / 'venv/bin/python'
    interpreter.parent.mkdir(parents=True)
    interpreter.symlink_to(sys.executable)
    profile = tmp_path / 'runtime.json'
    values = {key: 'unused/' + key for key in PipelineSettings.__dataclass_fields__}
    values.update(detector_python='venv/bin/python', inference_python='venv/bin/python')
    profile.write_text(json.dumps({'base_dir': '.', **values}), encoding='utf-8')
    settings = load_settings(profile)
    assert settings.detector_python == settings.inference_python == interpreter
    assert settings.detector_python != interpreter.resolve()


def test_import_services_without_database_or_model_side_effects():
    code = '''
import os, sqlalchemy
os.environ.pop('DATABASE_URL', None)
def forbidden(*args, **kwargs):
    raise AssertionError('Engine created during import')
sqlalchemy.create_engine = forbidden
import backend.storage.database
import backend.storage.models
import backend.storage.repository
import backend.storage.service
import backend.ocr.detection
import backend.ocr.recognition
import sys
assert 'torch' not in sys.modules and 'paddleocr' not in sys.modules
assert 'PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK' not in os.environ
'''
    result = subprocess.run([sys.executable, '-c', code], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr

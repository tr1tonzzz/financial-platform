"""Kiểm cache nhận diện bằng ảnh tổng hợp; không nạp model hoặc sửa OCR thật."""
from contextlib import nullcontext
from copy import deepcopy
from dataclasses import replace
import hashlib
import json
from pathlib import Path
import sys
from types import ModuleType, SimpleNamespace

from PIL import Image
import pytest

from backend.ocr import recognition
from backend.settings import load_settings


@pytest.mark.parametrize('change', ['geometry', 'crop_bytes', 'runtime', 'page'])
def test_recognition_cache_preserves_current_detection_evidence(tmp_path, monkeypatch, change):
    workspace = tmp_path/'workspace'
    work = workspace/'runtime/processing/synthetic'
    (work/'detection').mkdir(parents=True)
    (work/'ocr').mkdir()
    config, weights, lock = [tmp_path/name for name in ['config.yml', 'weights.bin', 'model.json']]
    config.write_text('synthetic config', encoding='utf-8')
    weights.write_bytes(b'synthetic weights; never loaded')
    sha = lambda path: hashlib.sha256(path.read_bytes()).hexdigest()
    lock.write_text(json.dumps({'weights_sha256': sha(weights)}), encoding='utf-8')
    settings = replace(load_settings(Path(__file__).resolve().parents[2]/'config/pipeline.json'),
                       workspace=workspace, vietocr_config=config, vietocr_weights=weights, vietocr_lock=lock)
    def save(path, value):
        path.write_text(json.dumps(value), encoding='utf-8')
    save(work/'source.json', {'sha256': 'synthetic-pdf', 'pdf_pages': 1})
    save(work/'detection/run.json', {'pdf_pages': 1})
    image = work/'detection/page-001.png'
    Image.new('RGB', (200, 200), 'white').save(image)
    old_crop, crop = [work/'detection'/name for name in ['old.png', 'current.png']]
    Image.new('RGB', (80, 20), 'white').save(old_crop)
    Image.new('RGB', (80, 20), 'black' if change == 'crop_bytes' else 'white').save(crop)
    current = {'id': '0:0', 'bbox': [90, 120, 170, 140], 'polygon': [[90, 120], [170, 140]],
               'detection_confidence': .95, 'crop_path': str(crop.relative_to(workspace)),
               'crop_sha256': sha(crop), 'crop_rule': 'padded_rectangle', 'parent_region_id': 0}
    detected = {'document_sha256': 'synthetic-pdf', 'pdf_page_index': 0,
                'image': str(image.relative_to(workspace)), 'image_sha256': sha(image),
                'image_width': 200, 'image_height': 200, 'entries': [current]}
    save(work/'detection/page-001.json', detected)
    previous = {**current, 'bbox': [10, 20, 90, 40], 'polygon': [[10, 20], [90, 40]],
                'detection_confidence': .6, 'crop_path': str(old_crop.relative_to(workspace)),
                'crop_sha256': sha(old_crop), 'crop_rule': 'obsolete_rule',
                'text': 'cached text', 'confidence': .8, 'recognition_engine': 'VietOCR',
                'confidence_scope': 'vietocr_sequence_probability',
                'recognition_segments': [{'left': 0, 'right': 80, 'text': 'cached text', 'probability': .8}],
                'preprocessing_version': 3}
    packages = {'synthetic': 'current'}
    save(work/'ocr/page-001.json', {
        'document_sha256': 'synthetic-pdf', 'pdf_page_index': 1 if change == 'page' else 0,
        'recognizer_model_sha256': sha(weights), 'config_sha256': sha(config),
        'recognizer_code_sha256': sha(Path(recognition.__file__)),
        'runtime_packages': {'synthetic': 'older'} if change == 'runtime' else packages,
        'entries': [previous]})
    # Thay riêng ranh giới inference: chạy hàm điều phối thật, đọc/ghi ảnh,
    # kiểm hash và chọn cache thật nhưng không dùng mạng hoặc model OCR.
    fake_modules = {name: ModuleType(name) for name in [
        'torch', 'vietocr', 'vietocr.tool', 'vietocr.tool.config', 'vietocr.tool.predictor']}
    fake_modules['torch'].set_num_threads = lambda count: None
    fake_modules['torch'].inference_mode = nullcontext
    fake_modules['vietocr.tool.config'].Cfg = SimpleNamespace(load_config_from_file=lambda path: {})
    fake_modules['vietocr.tool.predictor'].Predictor = lambda config: object()
    for name, module in fake_modules.items():
        monkeypatch.setitem(sys.modules, name, module)
    monkeypatch.setattr(recognition, 'runtime_packages', lambda names: packages)
    monkeypatch.setattr(recognition, 'version', lambda name: 'synthetic')
    calls = []
    def predict(predictor, image):
        calls.append(image.size)
        return 'fresh text', .9, [{'left': 0, 'right': 80, 'text': 'fresh text', 'probability': .9}]
    monkeypatch.setattr(recognition, 'predict_line', predict)
    before = deepcopy(detected)
    recognition.recognize_report(work, settings)
    page = json.loads((work/'ocr/page-001.json').read_text())
    entry = page['entries'][0]
    assert {key: entry[key] for key in current} == current
    assert page['pdf_page_index'] == 0
    assert json.loads((work/'detection/page-001.json').read_text()) == before
    if change == 'geometry':
        assert calls == [] and entry['text'] == 'cached text'
        assert entry['confidence'] == previous['confidence']
        assert entry['recognition_segments'] == previous['recognition_segments']
    else:
        assert calls == [(80, 20)] and entry['text'] == 'fresh text'
    run = json.loads((work/'ocr/run.json').read_text())
    assert run['error'] is None and run['finished_at']
    assert run['pages'][0]['cached_entries'] == (1 if change == 'geometry' else 0)

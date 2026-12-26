import sys
from types import SimpleNamespace

import pytest

from redactor.config import Settings
from redactor.ocr import paddle


@pytest.mark.parametrize('lang,device,infer,bounded', [
    ('korean', 'cpu', 'onnxruntime', True),
    ('korean', 'gpu', 'onnxruntime', False),
    ('korean', 'cpu', 'paddle', False),
    ('en', 'cpu', 'onnxruntime', False),
])
def test_validated_korean_cpu_detector_is_bounded_without_changing_other_paths(
    monkeypatch, lang, device, infer, bounded,
):
    options = []

    class Engine:
        def __init__(self, **kwargs):
            options.append(kwargs)

    monkeypatch.setitem(sys.modules, 'paddleocr', SimpleNamespace(PaddleOCR=Engine))
    monkeypatch.setattr(paddle, '_ENGINES', {})
    monkeypatch.setattr(paddle, 'get_settings', lambda: Settings(
        ocr_paddle_device=device, ocr_paddle_engine=infer))
    first = paddle._get_engine(lang)
    assert paddle._get_engine(lang) is first
    assert len(options) == 1
    if bounded:
        assert options[0]['text_det_limit_side_len'] == 960
        assert options[0]['text_det_limit_type'] == 'max'
    else:
        assert 'text_det_limit_side_len' not in options[0]
        assert 'text_det_limit_type' not in options[0]
    assert options[0]['return_word_box'] is True
    assert options[0]['lang'] == lang


def test_legacy_paddle_constructor_remains_compatible(monkeypatch):
    class Legacy:
        def __init__(self, lang, use_angle_cls, use_gpu):
            self.lang, self.gpu = lang, use_gpu

    monkeypatch.setitem(sys.modules, 'paddleocr', SimpleNamespace(PaddleOCR=Legacy))
    monkeypatch.setattr(paddle, '_ENGINES', {})
    monkeypatch.setattr(paddle, 'get_settings', lambda: Settings())
    engine = paddle._get_engine('korean')
    assert engine.lang == 'korean' and engine.gpu is False

"""原生事件仅以LF分记录；保留JSON字符串内合法的Unicode分隔字符。"""
import json
from pathlib import Path

from .rebuild.inventory import file_fingerprint


def events(path, files=None):
    path = Path(path)
    if files is not None:
        for source in (Path(__file__), path):
            sha = file_fingerprint(source)['sha256']
            if str(source) in files and files[str(source)] != sha:
                raise ValueError('事件或读取器在本次验签中发生变化')
            files[str(source)] = sha
    with path.open('rb') as stream:
        for raw in stream:
            value = json.loads(raw.decode('utf-8'))
            if not isinstance(value, dict):
                raise ValueError('原生JSONL事件须为对象')
            yield value

"""封口时复用同周期完整判断；逐条核对全部来源，保留原Pi账簿。"""
from contextlib import ExitStack
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import zlib

from .evidence import Evidence
from .inventory import file_fingerprint, save
from .timeline import digest

NOTE = 'closure-reuse.json'


def same_source(parent, target):
    """只忽略快照路径和封口标志；任何记录、解释或正文变化均交回Pi。"""
    with ExitStack() as stack:
        old = Evidence(parent); stack.callback(old.close)
        new = Evidence(target); stack.callback(new.close)
        ignored = {'case_id', 'timeline', 'source_complete'}
        if ({k:v for k,v in old.manifest.items() if k not in ignored}
                != {k:v for k,v in new.manifest.items() if k not in ignored}):
            return None
        signatures = []
        checked = set()
        for record in old.manifest['records']:
            key = record['event_id']
            left, right = old._row(key), new._row(key)
            if dict(left) != dict(right) or old._header(left) != new._header(right):
                return None
            body = record['body_sha256']
            if body not in checked:
                for evidence in (old, new):
                    raw = zlib.decompress(evidence.db.execute('SELECT compressed FROM bodies WHERE sha256=?', (body,)).fetchone()[0])
                    if hashlib.sha256(raw).hexdigest() != body:
                        raise ValueError('封口复用的全量原文摘要不符')
                checked.add(body)
            signatures.append(digest(dict(left)))
        return digest(dict(records=signatures, manifest={k:v for k,v in new.manifest.items() if k not in ignored}))


def prepare(parent, target, candidate_sha256, *, provisional=False):
    """目标尚未执行时登记复用；没有相同来源则返回，正常进入Pi。"""
    parent, target = Path(parent).resolve(), Path(target).resolve()
    if any((target/name).exists() for name in ('run-state.json', 'production-state.json', 'submitted.json')):
        return None
    candidate = json.loads((parent/'submitted.json').read_text())
    if digest(candidate) != candidate_sha256:
        raise ValueError('封口复用父候选摘要不符')
    from .quality_rule import VERSION
    if candidate.get('version') != VERSION:
        return None
    implementation = json.loads((parent/'implementation-manifest.json').read_text())
    if implementation.get('files',{}).get('quality_agent_contract.cjs') != file_fingerprint(Path(__file__).with_name('quality_agent_contract.cjs'))['sha256']:
        return None
    if same_source(parent, target) is None:
        return None
    # 完整原生回执、原文交付、规则和分数仍走正式封装核验；仅放开来源封口标志。
    from .formal import build
    report = build(parent, provisional=True) if provisional else build(parent, closing_directory=target)
    files = {name:file_fingerprint(parent/name)['sha256'] for name in
             ('manifest.json', 'submitted.json', 'report.json', 'implementation-manifest.json',
              'finish-replay.json' if (parent/'finish-replay.json').exists() else 'run-state.json')}
    save(target/NOTE, dict(parent=str(parent), files=files, candidate_sha256=candidate_sha256,
                          report_sha256=report['sha256'], new_model_requests=0, provisional=provisional))
    save(target/('report.json' if provisional else 'formal-report.json'), report)
    return report


def build(target):
    target = Path(target)
    note = json.loads((target/NOTE).read_text()); parent = Path(note['parent'])
    if (target/'run-state.json').exists() or note['new_model_requests'] != 0:
        raise ValueError('封口复用不能隐藏新的模型执行')
    for name, signature in note['files'].items():
        if file_fingerprint(parent/name)['sha256'] != signature:
            raise ValueError('封口复用父记录已改变')
    from .formal import build as formal
    if same_source(parent, target) is None:raise ValueError('复用准备的全量来源已改变')
    report = formal(parent, provisional=True) if note['provisional'] else formal(parent, closing_directory=target)
    if report['sha256'] != note['report_sha256']:
        raise ValueError('封口复用报告与原回执不符')
    return report


def close_report(report, parent, target, ledger):
    """只重新计算完整来源资格；各任务、判据等级和原文均保持原样。"""
    signature = same_source(parent, target)
    manifest = json.loads((target/'manifest.json').read_text())
    if signature is None or not manifest.get('source_complete', True):
        raise ValueError('封口复用要求全部周期来源相同且已完整采集')
    from .task_quality_scores import aggregate
    result = deepcopy(report)
    result['coverage']['source_complete'] = True
    period = manifest['period']
    result['calculation'] = aggregate(result['items'], source_complete=True,
        is_month=period['start'][8:10]=='01' and period['end'][8:10]=='01')['calculation']
    result['source']['case_id'] = manifest['case_id']
    result['period'] = dict(period, scope_kind='production_period')
    result['closure_reuse'] = dict(kind='identical_complete_period_source', source_sha256=signature,
        parent_case_id=report['source']['case_id'], parent_candidate_sha256=report['source']['candidate_sha256'],
        parent_ledger_sha256=digest(ledger), inherited_model_requests=ledger['cumulative_requests'], new_model_requests=0)
    return result

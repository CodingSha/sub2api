"""一次历史引用合同缺陷恢复：保留100次旧用量，仅增加12次收尾额度。"""
from pathlib import Path
import json

from .inventory import file_fingerprint

KIND = 'saved_fact_quote_contract_20261130'
EXTRA = 12


def validate(proof):
    if isinstance(proof,dict) and proof.get('kind')=='candidate_resolution_exposure_contract_repair':
        from .candidate_resolution_repair import validate as validate_resolution
        return validate_resolution(proof)
    if not isinstance(proof,dict) or proof.get('kind')!=KIND or proof.get('previous_limit')!=100 or proof.get('used')!=100 or proof.get('additional_requests')!=EXTRA:
        raise ValueError('仅允许已登记引用合同缺陷的一次12次恢复额度')
    parent=Path(proof['parent_directory']);state=json.loads((parent/'run-state.json').read_text())
    manifest=json.loads((parent/'manifest.json').read_text())
    if state['state']!='budget_exhausted' or state['request_limit']!=100 or state.get('resume_requests',0)+state['requests']!=100:
        raise ValueError('合同恢复只接受真实100次预算耗尽的原检查点')
    if proof['case_id']!=manifest['case_id'] or not proof.get('reason','').strip():
        raise ValueError('合同恢复缺少原周期或具体原因')
    for name,key in [('run-state.json','parent_run_sha256'),('execution-budget.json','parent_budget_sha256'),
                     ('task-agent-staged.json','parent_staged_sha256')]:
        if file_fingerprint(parent/name)['sha256']!=proof[key]:raise ValueError('合同恢复的原检查点已改变')
    fixed=Path(__file__).with_name('efficiency.py')
    if file_fingerprint(fixed)['sha256']!=proof['fixed_file_sha256']:
        raise ValueError('引用合同修复代码与明确恢复记录不符')
    current=parent;seen=set()
    while current.resolve() not in seen:
        seen.add(current.resolve())
        budget=json.loads((current/'execution-budget.json').read_text())
        if budget.get('contract_repair'):raise ValueError('历史缺陷恢复只能使用一次')
        note=current/'resume-parent.json'
        if not note.exists():return 100+EXTRA
        current=Path(json.loads(note.read_text())['directory'])
    raise ValueError('合同恢复父检查点形成循环')

"""裁定会话暴露索引合同缺陷的一次性恢复证明。"""
import argparse
import json
from pathlib import Path

from .inventory import file_fingerprint, save
from .timeline import digest


VERSION = 'zhiyongli-resolution-exposure-contract-repair-20261212.3'
KIND = 'candidate_resolution_exposure_contract_repair'
CORRECTED = 10
REMAINING_LIMIT = 100
REPAIR_FILE = 'resolution-repair.json'


def _load(path):
    return json.loads(Path(path).read_text())


def make(parent, target, *, reason):
    parent = Path(parent).resolve()
    state = _load(parent/'run-state.json')
    budget = parent/'execution-budget.json'
    required = parent/'review-required.json'
    manifest = _load(parent/'manifest.json')
    if (state.get('phase') != 'candidate_adjudication' or state.get('state') != 'needs_review'
            or state.get('requests') != 17 or state.get('resume_requests') != 63
            or state.get('cumulative_requests') != 80 or state.get('request_limit') != 100
            or state.get('tool_errors') != CORRECTED):
        raise ValueError('裁定合同修复只接受当前已止损的真实父检查点')
    if _load(required).get('tool_errors') != CORRECTED:
        raise ValueError('裁定合同修复缺少10次原始程序错误证明')
    if not isinstance(reason, str) or not reason.strip():
        raise ValueError('裁定合同修复必须说明具体原因')
    fixed = Path(__file__).with_name('evidence.py')
    resolution = Path(__file__).with_name('candidate_resolution.py')
    proof = dict(
        version=VERSION,
        kind=KIND,
        phase='candidate_adjudication',
        case_id=manifest['case_id'],
        parent_directory=str(parent),
        target_directory=str(Path(target).resolve()),
        parent_run_sha256=file_fingerprint(parent/'run-state.json')['sha256'],
        parent_budget_sha256=file_fingerprint(budget)['sha256'],
        parent_review_required_sha256=file_fingerprint(required)['sha256'],
        fixed_file=str(fixed),
        fixed_file_sha256=file_fingerprint(fixed)['sha256'],
        fixed_files={
            'evidence.py': file_fingerprint(fixed)['sha256'],
            'candidate_resolution.py': file_fingerprint(resolution)['sha256'],
        },
        corrected_program_tool_errors=CORRECTED,
        previous_limit=REMAINING_LIMIT,
        used=state['cumulative_requests'],
        remaining_requests=REMAINING_LIMIT-state['cumulative_requests'],
        reason=reason,
        repair_scope='同一裁定会话读取回执在后续保存条件时计入显式暴露索引；仅修复程序归因，不改变模型意见、原文或评分规则。',
        production_import_allowed=False,
    )
    proof['sha256'] = digest(proof)
    return proof


def validate(proof):
    if not isinstance(proof, dict) or proof.get('version') != VERSION or proof.get('kind') != KIND:
        raise ValueError('裁定暴露合同修复证明版本或类型无效')
    if (proof.get('phase') != 'candidate_adjudication' or proof.get('corrected_program_tool_errors') != CORRECTED
            or proof.get('previous_limit') != REMAINING_LIMIT or proof.get('used') != 80
            or proof.get('remaining_requests') != 20 or proof.get('production_import_allowed') is not False
            or not proof.get('reason', '').strip()):
        raise ValueError('裁定暴露合同修复证明的预算或范围无效')
    parent = Path(proof['parent_directory']).resolve()
    if not parent.is_dir() or _load(parent/'manifest.json')['case_id'] != proof.get('case_id'):
        raise ValueError('裁定暴露合同修复父目录或冻结案例不符')
    state = _load(parent/'run-state.json')
    if (state.get('state') != 'needs_review' or state.get('phase') != proof['phase']
            or state.get('requests') != 17 or state.get('resume_requests') != 63
            or state.get('cumulative_requests') != proof['used'] or state.get('request_limit') != 100
            or state.get('tool_errors') != CORRECTED):
        raise ValueError('裁定暴露合同修复父状态已改变')
    required = _load(parent/'review-required.json')
    if required.get('tool_errors') != CORRECTED:
        raise ValueError('裁定暴露合同修复未保留原始10次程序错误')
    for name, key in [('run-state.json', 'parent_run_sha256'),
                      ('execution-budget.json', 'parent_budget_sha256'),
                      ('review-required.json', 'parent_review_required_sha256')]:
        if file_fingerprint(parent/name)['sha256'] != proof.get(key):
            raise ValueError('裁定暴露合同修复绑定的父检查点已改变')
    fixed = Path(__file__).with_name('evidence.py')
    if proof.get('fixed_file_sha256') != file_fingerprint(fixed)['sha256']:
        raise ValueError('裁定暴露合同修复代码摘要已改变')
    resolution = Path(__file__).with_name('candidate_resolution.py')
    if proof.get('fixed_files') != {
            'evidence.py': file_fingerprint(fixed)['sha256'],
            'candidate_resolution.py': file_fingerprint(resolution)['sha256']}:
        raise ValueError('裁定引用归属修复代码摘要已改变')
    unsigned = {key: value for key, value in proof.items() if key != 'sha256'}
    if proof.get('sha256') != digest(unsigned):
        raise ValueError('裁定暴露合同修复自身摘要不符')
    # recover() 将校验器返回值解释为本阶段保留的总上限；剩余20次由
    # used/remaining_requests 明确记录，并由预算解析器按累计用量计算。
    return proof['previous_limit']


def save_proof(target, proof):
    target = Path(target).resolve()
    if proof.get('target_directory') != str(target):
        raise ValueError('裁定暴露合同修复目标目录不符')
    target.mkdir(parents=True, exist_ok=True, mode=0o700)
    save(target/REPAIR_FILE, proof)
    return proof


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('directory', type=Path)
    args = parser.parse_args()
    directory = args.directory.resolve()
    proof_path = directory/REPAIR_FILE
    if not proof_path.exists():
        raise SystemExit('裁定暴露合同修复证明缺失')
    proof = _load(proof_path)
    print(json.dumps(dict(version=VERSION,
                          corrected_program_tool_errors=proof['corrected_program_tool_errors'],
                          proof_sha256=proof['sha256']), ensure_ascii=False))


if __name__ == '__main__':
    main()

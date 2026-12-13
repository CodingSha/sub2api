"""显式登记的评审规则封装：原生证据留私有目录，公开副本只携带定位和摘要。"""
from copy import deepcopy
import json
from pathlib import Path
import re
import subprocess
import sys

from .rebuild.inventory import file_fingerprint, save
from .rebuild.publication_view import publication_report
from .rebuild.quality_rule import VERSION as PARENT_RULE
from .rebuild.timeline import digest


REPORT_VERSION = 'zhiyongli-reviewed-process-report-v1'
PROOF_VERSION = 'zhiyongli-reviewed-publication-proof-v1'
EMPTY_FILES = ('candidate_run.py', 'candidate_agent.py', 'candidate_protocol.py',
               'candidate_decision.py', 'assessment_support.py', 'quality_agent.py',
               'quality_rule.py', 'task_quality_scores.py')
RULE_FIELDS = {'rule_id', 'candidate_version', 'decision_policy_version',
               'decision_policy_sha256', 'implementation_sha256',
               'source_empty_implementation_files', 'parent_rule_id'}


def load(path):
    return json.loads(Path(path).read_text())


def registration(rule_id, runtime):
    """由已冻结源码生成登记内容；调用方另行保存并配置，不自动激活周期。"""
    runtime = Path(runtime)
    source = runtime/'tools/zhiyongli/rebuild'
    files = {p.name:file_fingerprint(p)['sha256'] for p in source.iterdir()
             if p.suffix in {'.py', '.cjs', '.mjs'} and not p.name.startswith('test_')}
    # 从同一冻结合同读取版本，不能借工作树新版本重标旧评审。
    version = re.search(r"^VERSION = '([^']+)'", (source/'candidate_protocol.py').read_text(), re.M)[1]
    decision = re.search(r"^VERSION = '([^']+)'", (source/'candidate_decision.py').read_text(), re.M)[1]
    rule_file = source/'candidate_decision.py'
    if not rule_file.exists() or not re.fullmatch(r'reviewed:[a-z0-9][a-z0-9.-]{0,95}', rule_id):
        raise ValueError('新规则须使用明确的reviewed命名空间及冻结实现')
    command = ('import sys,json;sys.path.insert(0,sys.argv[1]);'
               'from tools.zhiyongli.rebuild.candidate_decision import policy;'
               'print(json.dumps(policy(),ensure_ascii=False))')
    policy = json.loads(subprocess.check_output([sys.executable, '-B', '-c', command, str(runtime)], text=True))
    return dict(rule_id=rule_id, candidate_version=version, decision_policy_version=decision,
                decision_policy_sha256=digest(policy),
                implementation_sha256=digest(files),
                source_empty_implementation_files={name:files[name] for name in EMPTY_FILES},
                parent_rule_id=PARENT_RULE)


def registered(registry, rule_id):
    data = Path(registry).read_bytes()
    if len(data)>1024*1024:
        raise ValueError('规则登记文件过大')
    value = json.loads(data)
    if (set(value)!={'schema_version', 'rules'} or type(value['schema_version']) is not int
            or value['schema_version']!=1 or not isinstance(value['rules'], list)):
        raise ValueError('评审规则登记合同不符')
    matches = [row for row in value['rules'] if row.get('rule_id')==rule_id]
    if len(matches)!=1 or set(matches[0])!=RULE_FIELDS:
        raise ValueError('评审规则未登记、重复或字段不符')
    return matches[0]


def formal_report(candidate, rule, proof_path, proof_sha, requests):
    """只改变发布身份；原判断和分数来自已验证的公开候选副本。"""
    result = deepcopy(candidate)
    result.update(version=REPORT_VERSION, status='validated',
                  semantic_validation='registered_native_review_v1',
                  model_settings=dict(reasoning_effort='high'),
                  execution_proof=dict(runtime='source_empty' if requests==0 else 'pi',
                                       runtime_version='1' if requests==0 else '1.6.1',
                                       requests=requests, ledger_sha256=proof_sha),
                  reviewed_execution=dict(version=PROOF_VERSION, proof_path=proof_path,
                                          proof_sha256=proof_sha, registration_sha256=digest(rule)))
    result['period'] = dict(result['period'], scope_kind='production_period')
    result['rule'] = dict(result['rule'], rule_id=rule['rule_id'], status='registered_reviewed',
                          parent_rule_id=rule['parent_rule_id'],
                          candidate_version=rule['candidate_version'],
                          implementation_sha256=rule['implementation_sha256'])
    result['rule']['sha256'] = digest({k:v for k,v in result['rule'].items() if k!='sha256'})
    result['sha256'] = digest({k:v for k,v in result.items() if k!='sha256'})
    return result


def build(run, *, registry, rule_id, state_root, proof_file, resolution_directory=None):
    """核验完整原生链后生成私有证明；技术失败和程序夹具不走评分出口。"""
    if Path(proof_file).is_symlink():
        raise ValueError('核验文件不能是符号链接')
    run, state_root, proof_file = [Path(p).resolve() for p in (run, state_root, proof_file)]
    if not proof_file.is_relative_to(state_root) or proof_file==state_root:
        raise ValueError('核验文件须位于私有状态根内')
    rule = registered(registry, rule_id)
    receipt = load(run/'acceptance.json')
    if receipt['state']=='source_empty':
        if resolution_directory is not None:
            raise ValueError('零来源不能附加模型裁定')
        case = run/'assessment'
        manifest, report, submitted, implementation = [load(case/name) for name in
            ('manifest.json', 'report.json', 'submitted.json', 'implementation-manifest.json')]
        if (manifest['records'] or not manifest.get('source_complete', True)
                or receipt['cumulative_requests']!=0
                or implementation!=dict(mode='source_empty', files=rule['source_empty_implementation_files'])
                or report['source']['candidate_sha256']!=digest(submitted)
                or report['source']['implementation_manifest_sha256']!=digest(implementation)):
            raise ValueError('程序零来源证明或冻结实现不符')
        proof = dict(kind='source_empty', source_empty=dict(manifest=manifest,
                     candidate_submission=submitted, implementation_manifest=implementation))
        requests = 0
    else:
        if resolution_directory is None:
            from .candidate_release_evidence import build as native_evidence
            capsule = native_evidence(run)
        else:
            from .candidate_resolved_evidence import build as resolved_evidence
            capsule = resolved_evidence(run, resolution_directory)
        report = capsule['candidate_report']
        if capsule['implementation_sha256']!=rule['implementation_sha256']:
            raise ValueError('原生执行不是登记的冻结实现')
        proof = (dict(kind='native_review', native_evidence=capsule) if resolution_directory is None
                 else dict(kind='native_resolution', resolved_evidence=capsule))
        requests = capsule['execution_chain'][-1]['cumulative_requests']
    if (report['version']!=rule['candidate_version']
            or report['rule']['decision_policy']['version']!=rule['decision_policy_version']
            or digest(report['rule']['decision_policy'])!=rule['decision_policy_sha256']
            or report['sha256']!=digest({k:v for k,v in report.items() if k!='sha256'})):
        raise ValueError('候选身份、判定合同或原报告摘要不符')
    # 排序只固定公开脱敏操作的顺序，原报告及原摘要均不改写。
    published = publication_report(json.loads(json.dumps(report, ensure_ascii=False, sort_keys=True)))
    proof.update(version=PROOF_VERSION, rule_id=rule_id, candidate_report=report,
                 published_candidate_report=published, cumulative_requests=requests)
    proof['sha256'] = digest(proof)
    relative = proof_file.relative_to(state_root).as_posix()
    # 文件先落盘，再形成可发送的正式副本；重启不依赖内存判断。
    if proof_file.exists():
        if load(proof_file)!=proof:
            raise ValueError('既有核验文件与原生结果不一致，不能覆盖')
    else:
        save(proof_file, proof)
    return formal_report(published, rule, relative, file_fingerprint(proof_file)['sha256'], requests)


def bundle(report, *, user_email):
    """复用显示字段投影；中间类型不落盘，返回真实登记版本。"""
    from .rebuild.backend_bundle import convert
    from .rebuild.formal import VERSION as LEGACY_REPORT_VERSION
    if report.get('version')!=REPORT_VERSION:
        raise ValueError('只投影已封装的新规则报告')
    projection = deepcopy(report)
    projection['version'] = LEGACY_REPORT_VERSION
    result = convert(projection, user_email=user_email)
    result['process_report'] = report
    result['policy_versions'].update(scale=REPORT_VERSION, rules=report['rule']['rule_id'],
        review='registered_native_review_v1', rating='pmje-exact-60-70-80-90')
    return dict(schema_version=1, source_name='zhiyongli-registered-native-review', reports=[result])

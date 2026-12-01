"""续跑已知终态的事实、周期或分页复查；累计预算、已保存内容和原回执均继承。"""
import hashlib
import json
from pathlib import Path
import shutil

from .execution import audit
from .inventory import save,file_fingerprint
from .period import VERSION,packet


def verify(directory,seen=None):
    path=directory/'resume-parent.json'
    if not path.exists():return
    seen=set() if seen is None else seen
    if directory.resolve() in seen:raise ValueError('续跑父阶段形成循环')
    seen.add(directory.resolve())
    parent=json.loads(path.read_text())
    for name,signature in parent['files'].items():
        source=Path(parent['directory'])/name
        if not source.is_file() or file_fingerprint(source)['sha256']!=signature:
            raise ValueError('续跑父阶段已改变，不能混用旧进度或原文回执')
    verify(Path(parent['directory']),seen)


def prepare(parent,directory,reason,*,research_request_limit=None,contract_repair=False):
    if not isinstance(reason,str) or not reason.strip():raise ValueError('续跑须登记具体原因')
    if type(contract_repair) is not bool:raise ValueError('接口恢复须显式声明')
    if (parent/'submitted.json').exists() or (parent/'review-required.json').exists() and not contract_repair:
        raise ValueError('已完成或业务待复核不能作为自动续跑入口')
    ledger=audit(parent)
    if ledger['unknown_requests'] or ledger['issues']:raise ValueError('请求结果未核清，禁止续跑')
    task_diagnostic_repair=False
    if contract_repair:
        required=json.loads((parent/'review-required.json').read_text()) if (parent/'review-required.json').exists() else {}
        repair_kind='blocked_fact_options_v1'
        old_options=(ledger['phase']=='period_judgment' and
            required.get('reason')=='所引用事实仍有事实、主体或范围争议，只能保留未决')
        task_source=parent/'implementation/tools/zhiyongli/rebuild/task_agent.py'
        malformed=[p for p in (parent/'reads').glob('*discard-*.json')
            if set(json.loads(p.read_text()))=={'reason','contexts'}]
        task_diagnostic_repair=(ledger['phase']=='task_analysis' and task_source.exists()
            and "save(directory/'reads'/('discard-'" in task_source.read_text() and bool(malformed))
        phase_files={
            'process_evidence':('stages','analysis.py','if failures>=2:save('),
            'period_judgment':('period-errors','period.py','if number>=2:save('),
        }
        early_stop=False
        orphan_ids=set()
        if ledger['phase'] in phase_files:
            folder,source,marker=phase_files[ledger['phase']]
            errors=[json.loads(path.read_text()) for path in (parent/folder).glob('*.json')]
            errors=[row for row in errors if 'error' in row]
            implementation=parent/'implementation/tools/zhiyongli/rebuild'/source
            early_stop=(len(errors)==2 and any(row['error']==required.get('reason') for row in errors)
                and implementation.exists() and marker in implementation.read_text())
            if ledger['phase']=='period_judgment' and (parent/'period-staged.json').exists():
                staged=json.loads((parent/'period-staged.json').read_text())
                used={key for item in staged['items'] for key in item['behavior_ids']}
                orphan_ids=set(staged['behaviors'])-used
                rejected={key for row in errors for key in row.get('request',{}).get('args',{}).get('item',{}).get('behavior_ids',[])}
                old_contract=parent/'implementation/tools/zhiyongli/rebuild/delivery_period_contract.cjs'
                if not (orphan_ids and orphan_ids<=rejected and old_contract.exists() and '本项行为已保存' in old_contract.read_text()):
                    orphan_ids=set()
        sampled=packet(parent)['coverage'].get('sampling') if old_options else json.loads((parent/'manifest.json').read_text()).get('sampling')
        if (ledger['native_state'] not in ({'needs_review','failed_after_known_responses'} if orphan_ids else {'needs_review'})
                or ledger['known_failures'] or research_request_limit is not None
                or not (task_diagnostic_repair or sampled and (old_options or early_stop or orphan_ids))):
            raise ValueError('接口恢复只接受已知的抽样选项或两次提交错误即停机问题，不重做已存判断或扩大请求预算')
        if early_stop:repair_kind='sampled_save_error_policy_v1'
        if orphan_ids:repair_kind='atomic_item_staging_v1'
        if task_diagnostic_repair:repair_kind='task_context_receipt_v1'
    if ledger['phase'] not in {'period_judgment','process_evidence','semantic_review','task_analysis'} or ledger['native_state'] not in {
        'provider_failure','budget_exhausted','context_budget_exhausted','failed_after_known_responses','needs_receipt_review',*({'needs_review'} if contract_repair else set())}:
        raise ValueError('父阶段不是允许续跑的事实、周期或复查终态')
    previous=json.loads((parent/'resume-parent.json').read_text()) if (parent/'resume-parent.json').exists() else {}
    revision=None
    if research_request_limit is not None:
        state=json.loads((parent/'run-state.json').read_text());prior_limit=state.get('request_limit')
        if (ledger['native_state']!='budget_exhausted' or ledger['known_failures'] or type(prior_limit) is not int
                or type(research_request_limit) is not int or not prior_limit<research_request_limit<=min(100,prior_limit*2)
                or previous.get('budget_revision_count',0)>=1):
            raise ValueError('研究预算修订只接受一次已知终态的显式合理增额，不能无限续跑')
        revision=dict(previous_limit=prior_limit,new_limit=research_request_limit,reason=reason,
            kind='explicit_research_budget_revision',automatic=False)
    elif previous.get('resume_count',0)>=1:raise ValueError('自动续跑已使用一次，不能反复修补')
    if ledger['phase']=='semantic_review':
        from .review import read_packet
        value=read_packet(parent)
        if (value.get('delivery')!='target_pages_v1' or ledger['native_state']!='context_budget_exhausted'
                or ledger['known_failures'] or research_request_limit is not None):
            raise ValueError('仅分页复查在未发送的上下文边界可按原额度续跑，不增加额度或重发失败请求')
        staged=json.loads((parent/'review-staged.json').read_text())
        keys={(row['target_type'],row['target_id']) for row in staged}
        known={(row['target_type'],row['target_id']) for row in value['review_targets']}
        if not staged or len(keys)!=len(staged) or not keys<known:
            raise ValueError('分页复查须有已保存且尚未覆盖全部目标的进度')
        content=['manifest.json','review-packet.json','review-packet-sha.json','review-staged.json']
    elif ledger['phase']=='period_judgment':
        value=packet(parent);staged=json.loads((parent/'period-staged.json').read_text())
        if staged['version']!=VERSION or value['version']!=VERSION:raise ValueError('周期合同变化，不能继承旧分项')
        content=['manifest.json','period-packet.json','period-packet-sha.json','period-staged.json']
    elif ledger['phase']=='task_analysis':
        if (ledger['native_state']!='context_budget_exhausted' and not task_diagnostic_repair) or ledger['known_failures'] or research_request_limit is not None:
            raise ValueError('任务分析只允许在发送前上下文边界沿用原预算续跑一次')
        content=['manifest.json','task-index.json','task-index.sqlite']
        for name in ('task-agent-staged.json','task-reading-progress.json'):
            if (parent/name).exists():content.append(name)
    else:
        from .analysis import validate,VERSION as FACT_VERSION
        from .evidence import Evidence
        if not (parent/'staged.json').exists():raise ValueError('尚无可继承的事实进度，不能自动续跑')
        staged=json.loads((parent/'staged.json').read_text())
        value=staged.get('value')
        if not value or value['version']!=FACT_VERSION:raise ValueError('事实合同变化，不能继承旧阶段')
        evidence=Evidence(parent)
        try:validate(value,evidence,partial=True)
        finally:evidence.close()
        content=['manifest.json','staged.json']
    verify(parent)
    if (parent/'execution-budget.json').exists():content.append('execution-budget.json')
    for name in ('reconsideration-parent.json','source-unit.json'):
        if (parent/name).exists():content.append(name)
    state=json.loads((parent/'run-state.json').read_text())
    used=state.get('cumulative_requests',state.get('resume_requests',0)+state['requests'])
    if not revision and state.get('request_limit') is not None and used>=state['request_limit']:raise ValueError('累计请求预算已耗尽，没有自动续跑额度')
    if revision:
        if not (parent/'execution-budget.json').exists():raise ValueError('研究预算须有原始冻结计划，不自动改生产默认')
        revision['previous_budget_sha256']=hashlib.sha256((parent/'execution-budget.json').read_bytes()).hexdigest()
        if state.get('execution_budget_sha256')!=revision['previous_budget_sha256']:
            raise ValueError('原研究预算与执行前冻结摘要不符，不能修订')
    required=content+['run-state.json','implementation-manifest.json','execution-ledger.json']
    if contract_repair and (parent/'review-required.json').exists():required.append('review-required.json')
    if (parent/'context-boundary.json').exists():required.append('context-boundary.json')
    if (parent/'resume-parent.json').exists():required.append('resume-parent.json')
    files={name:file_fingerprint(parent/name)['sha256'] for name in required}
    for pattern in ['reads/*.json','exposures/*.json','llm-request-*.json','llm-receipt-*.json',
                    'request-*.json','response-*.json','http-*.json','stages/*.json','submissions/*.json','behavior-stages/*.json','period-errors/*.json']:
        for path in parent.glob(pattern):files[str(path.relative_to(parent))]=file_fingerprint(path)['sha256']
    directory.mkdir(parents=True,exist_ok=False,mode=0o700)
    for name in content:
        shutil.copyfile(parent/name,directory/name);(directory/name).chmod(0o600)
    if contract_repair and orphan_ids:
        staged=json.loads((directory/'period-staged.json').read_text())
        removed={key:staged['behaviors'].pop(key) for key in sorted(orphan_ids)}
        save(directory/'staging-repair.json',dict(kind='atomic_item_staging_v1',discarded_uncommitted_behaviors=removed,
            saved_items_unchanged=True,parent_staged_sha256=files['period-staged.json']))
        save(directory/'period-staged.json',staged)
    if revision:
        budget=json.loads((directory/'execution-budget.json').read_text())
        budget.update(max_requests=revision['new_limit'],reason=reason,previous_budget_sha256=revision['previous_budget_sha256'])
        save(directory/'execution-budget.json',budget)
    for folder in ['reads','exposures','stages','submissions','behavior-stages','period-errors']:
        (directory/folder).mkdir(mode=0o700)
        for path in (parent/folder).glob('*.json'):
            target=directory/folder/('inherited-'+path.name);shutil.copyfile(path,target);target.chmod(0o600)
    if task_diagnostic_repair:
        archived=directory/'context-dispositions';archived.mkdir(exist_ok=True,mode=0o700)
        for path in (directory/'reads').glob('*discard-*.json'):
            if set(json.loads(path.read_text()))=={'reason','contexts'}:path.rename(archived/path.name)
        save(directory/'receipt-contract-repair.json',dict(kind='task_context_receipt_v1',
            reason='导航处置说明恢复到诊断目录；原父文件和全部请求不变，不改写原文或已存判断。'))
    note=dict(directory=str(parent.resolve()),files=files,reason=reason,
              cumulative_requests=used,resume_count=previous.get('resume_count',0)+(0 if revision else 1),
              budget_revision_count=previous.get('budget_revision_count',0)+(1 if revision else 0),
              limitation='继承已知终态及原始模型曝光证明；不重发父请求，累计预算不清零。')
    if revision:note['budget_revision']=revision
    if contract_repair:note['contract_repair']=repair_kind
    save(directory/'resume-parent.json',note)
    return note

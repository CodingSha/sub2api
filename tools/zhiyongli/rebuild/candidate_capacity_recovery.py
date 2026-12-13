"""仅恢复103取证阶段的累计归属容量故障；费用和原错误全部保留。"""
import argparse,ast,copy,json,subprocess,sys
from pathlib import Path
from unittest.mock import patch

from . import analysis,candidate_protocol as protocol,task_agent
from .evidence import Evidence
from .execution import audit
from .inventory import file_fingerprint,save
from .production_runner import producer_alive,recover
from .resume import verify as verify_parents
from .timeline import digest
from ..candidate_jsonl import events
from ..candidate_http_body import verify as verify_http
from ..candidate_provider_tools import verify as verify_provider

VERSION='zhiyongli-attribution-capacity-recovery-20261210.1'
FILE='capacity-recovery.json'
OLD_VERSION='zhiyongli-evidence-candidate-20261210.103'
NEW_VERSION='zhiyongli-evidence-candidate-20261210.104'
RUNTIME_CHANGES={'analysis.py','candidate_protocol.py','candidate_contract.cjs','probe_budget.cjs',
                 'pi_probe.mjs','production_runner.py','candidate_run.py'}


def _source_compatibility(parent,source):
    old=parent/'implementation/tools/zhiyongli/rebuild'
    before=protocol.load(parent/'implementation-manifest.json')['files']
    for name,sha in before.items():
        if file_fingerprint(old/name)['sha256']!=sha:raise ValueError('原冻结实现被修改')
        if name.endswith('.test.cjs'):continue
        if name not in RUNTIME_CHANGES and file_fingerprint(source/name)['sha256']!=sha:
            raise ValueError('评分、原文或取证合同变更，不能复用本次取证前缀：'+name)
    trees=[ast.parse((p/'analysis.py').read_text())for p in (old,source)]
    helpers=[n for n in trees[1].body if isinstance(n,ast.FunctionDef)and n.name=='source_bound_attributions']
    if len(helpers)!=1:raise ValueError('新归属边界实现缺失')
    trees[1].body.remove(helpers[0]);matches=[]
    expected=ast.parse("array(value['input_attributions'],len(inputs) if source_bound_attributions(evidence) else 100)").body[0].value
    for n in ast.walk(trees[1]):
        if isinstance(n,ast.Call)and ast.dump(n)==ast.dump(expected):matches.append(n)
    if len(matches)!=1:raise ValueError('恢复仅接受冻结合法输入集合容量修复')
    matches[0].args=matches[0].args[:1]
    if ast.dump(trees[0])!=ast.dump(trees[1]):raise ValueError('分析器还包含其他行为变更')
    trees=[ast.parse((p/'candidate_protocol.py').read_text())for p in (old,source)]
    for tree,version in zip(trees,(OLD_VERSION,NEW_VERSION)):
        nodes=[n for n in tree.body if isinstance(n,ast.Assign)and any(isinstance(t,ast.Name)and t.id=='VERSION'for t in n.targets)]
        if len(nodes)!=1 or ast.literal_eval(nodes[0].value)!=version:raise ValueError('容量修复版本不符')
        nodes[0].value=ast.Constant('容量修复仅更新协议身份')
    if ast.dump(trees[0])!=ast.dump(trees[1]):raise ValueError('来源处置或选材规则还包含其他变更')
    after={p.name:file_fingerprint(p)['sha256']for p in source.iterdir()if p.suffix in{'.py','.cjs','.mjs'}and not p.name.startswith('test_')}
    after.update({'../plan/'+p.name:file_fingerprint(p)['sha256']for p in(source.parent/'plan').glob('*.py')if not p.name.startswith('test_')})
    return before,after


def verify_failure(parent,source=None):
    """逐请求核验已结束的原生前缀，重验每次容量错误的全部原参数。"""
    parent=Path(parent).resolve();source=Path(source or Path(__file__).resolve().parent).resolve()
    state=protocol.load(parent/'run-state.json');manifest=protocol.load(parent/'manifest.json');marker=protocol.load(parent/protocol.MARKER)
    if (protocol.VERSION!=NEW_VERSION or marker!=dict(version=OLD_VERSION,manifest_sha256=digest(manifest),production_import_allowed=False)
            or state.get('state')!='needs_review' or state.get('phase')!='candidate_assessment'
            or state.get('pending_request')is not None or state.get('tool_errors')!=10
            or state.get('tool_error_limit')!=10 or state.get('request_limit')!=100
            or type(state.get('producer_pid'))is not int or state['producer_pid']<=0
            or producer_alive(state['producer_pid'],parent)):
        raise ValueError('只接纳103取证阶段已止损且预算未耗尽的本地容量故障')
    before,after=_source_compatibility(parent,source);verify_parents(parent)
    chain=[];current=parent;seen=set();files={}
    while True:
        if current in seen:raise ValueError('恢复链形成循环')
        seen.add(current);native=protocol.load(current/'run-state.json');ledger=audit(current,persist=False)
        if (native.get('phase')!='candidate_assessment'or native.get('model')!='deepseek-v4.1-flash-local'
                or native.get('runtime_version')!='1.6.1'or native.get('reasoning_effort')!='high'
                or native.get('request_limit')!=100 or native.get('pending_request')is not None
                or ledger['unknown_requests']or ledger['known_failures']or ledger['issues']
                or current!=parent and native['state']not in{'context_budget_exhausted','time_budget_exhausted','stage_checkpoint'}):
            raise ValueError('原前缀含未知、预算漂移或其他故障')
        if any((current/name).exists()for name in ('job.json','production-state.json','candidate-selection.json',
                'candidate-task-claims.json','submitted.json','report.json',FILE)):
            raise ValueError('容量修复只复用选材、断言及评分之前的取证前缀')
        snapshot=protocol.load(current/'implementation-manifest.json')['files']
        if snapshot!=before:raise ValueError('原取证前缀没有使用同一冻结实现')
        if protocol.load(current/protocol.MARKER)!=marker:raise ValueError('原取证前缀的来源或协议漂移')
        for name,sha in snapshot.items():
            if file_fingerprint(current/'implementation/tools/zhiyongli/rebuild'/name)['sha256']!=sha:raise ValueError('原执行源码被修改')
        saved=protocol.load(current/'task-agent-staged.json')if(current/'task-agent-staged.json').exists()else dict(items=[])
        if saved.get('items')or saved.get('claim_support'):raise ValueError('不能沿用原前缀评分或断言')
        if (protocol.load(current/'execution-budget.json')!=dict(case_id=manifest['case_id'],phase='candidate_assessment',max_requests=100)
                or native.get('execution_budget_sha256')!=file_fingerprint(current/'execution-budget.json')['sha256']
                or protocol.load(current/'execution-policy.json')!=dict(require_model_exposure=True)):
            raise ValueError('原执行预算或阅读资格合同漂移')
        chain.append((current,native,ledger,saved))
        link=current/'resume-parent.json'
        if not link.exists():break
        current=Path(protocol.load(link)['directory']).resolve()
    chain.reverse();used=raw_errors=credits=0;segments=[];corrected=[];delivered=set();attributes={}
    for directory,native,ledger,saved in chain:
        if native.get('resume_requests',0)!=used or native.get('inherited_tool_errors',0)!=raw_errors:
            raise ValueError('原用量或错误继承不连续')
        calls={};ends={};starts=set()
        for number in range(1,native['requests']+1):
            response=protocol.load(directory/f'response-{number}.json')
            if protocol.load(directory/f'assistant-{number}.json')!=response:raise ValueError('SDK与原始响应不一致')
            native_files=[*verify_provider(directory,number,response),*verify_http(directory,number)]
            for p in native_files:files[str(p)]=file_fingerprint(p)['sha256']
            for call in response.get('content',[]):
                if call.get('type')=='toolCall':
                    if call['id']in calls:raise ValueError('工具调用编号重复')
                    calls[call['id']]=(number,call)
            for name in [f'{prefix}-{number}.json'for prefix in ('request','response','assistant','http')]+[f'http-body-{number}.bin',f'provider-tool-deltas-{number}.ndjson']:
                files[str(directory/name)]=file_fingerprint(directory/name)['sha256']
        for event in events(directory/'events.ndjson',files):
            if event.get('type')=='tool_execution_start':starts.add(event['toolCallId'])
            if event.get('type')!='tool_execution_end':continue
            key=event['toolCallId']
            if key not in calls or key in ends or event['toolName']!=calls[key][1]['name']:raise ValueError('工具终态不属于原始调用或重复')
            ends[key]=event
        if starts-set(ends):raise ValueError('原前缀仍有未收口工具调用')
        errors=[(key,e)for key,e in ends.items()if e.get('isError')]
        if native.get('new_tool_errors')!=len(errors)or native['tool_errors']!=raw_errors+len(errors):raise ValueError('原错误次数不符')
        e=Evidence(directory)
        try:
            from ..candidate_release_evidence import model_deliveries
            receipt_state=e._receipt_state
            for key,event in ends.items():
                number,call=calls[key]
                if event['toolName']=='save_input_attributions'and not event.get('isError'):
                    for row in call['arguments']['items']:
                        prior=attributes.setdefault(row['event_id'],row)
                        if prior['kind']!=row['kind']:raise ValueError('原成功归属覆盖了已核种类')
                if not event.get('isError'):continue
                text=' '.join(v.get('text','')for v in event.get('result',{}).get('content',[])if v.get('type')=='text')
                if event['toolName']!='save_input_attributions'or text.strip()!='ValueError: 数组超出范围':continue
                exposed=delivered|model_deliveries([dict(directory=str(directory),context_id=digest(str(directory)),
                    phase='candidate_assessment',requests=number)],phase='candidate_assessment')[digest(str(directory))]
                def historical_receipts():
                    signature,paths,exposures,policy=receipt_state()
                    return (signature,digest(sorted(exposed))),[p for p in paths if protocol.load(p)['result_sha256']in exposed],exposures,policy
                # 仅复核该次归属参数，不借用后来保存的任务、事实或材料。
                previous=dict(analysis=dict(saved['analysis'],input_attributions=list(attributes.values()),tasks=[],judgments=[],limitations=[]),items=[])
                writes=[]
                with patch.object(e,'_receipt_state',side_effect=historical_receipts),patch.object(e,'_exposed',side_effect=lambda sha:sha in exposed),patch.object(task_agent,'save',side_effect=lambda path,value:writes.append(str(path))):
                    try:task_agent.save_attributions(directory,e,copy.deepcopy(previous),call['arguments']['items'])
                    except ValueError as ex:
                        if str(ex)!='数组超出范围':raise ValueError('原容量故障不能复现')from ex
                    else:raise ValueError('原调用并非累计归属容量故障')
                    if writes:raise ValueError('原失败发生了状态写入')
                    with patch.object(analysis,'source_bound_attributions',return_value=True):
                        result=task_agent.save_attributions(directory,e,copy.deepcopy(previous),call['arguments']['items'])
                    if result['analysis']['input_attributions'][:len(attributes)]!=list(attributes.values()):
                        raise ValueError('修复改变了已存归属')
                corrected.append(dict(context_id=digest(str(directory)),request_number=number,tool_call_id=key,
                    arguments_sha256=digest(call['arguments']),before=len(attributes),
                    after=len(result['analysis']['input_attributions']),delivered_results_sha256=digest(sorted(exposed))))
                credits+=1
            if list(attributes.values())!=saved.get('analysis',{}).get('input_attributions',[]):
                raise ValueError('已存归属与此前成功调用不符')
            delivered.update(model_deliveries([dict(directory=str(directory),context_id=digest(str(directory)),
                phase='candidate_assessment',requests=native['requests'])],phase='candidate_assessment')[digest(str(directory))])
        finally:e.close()
        used=ledger['cumulative_requests'];raw_errors=native['tool_errors']
        if used!=native.get('resume_requests',0)+native['requests']or used>100:raise ValueError('累计预算不符')
        segments.append(dict(directory=str(directory),context_id=digest(str(directory)),requests=native['requests'],
            cumulative_requests=used,tool_errors=raw_errors,corrected_program_tool_errors=credits))
        for name in ['manifest.json',protocol.MARKER,'run-state.json','implementation-manifest.json','execution-budget.json','execution-policy.json','task-agent-staged.json','source-dispositions.json','resume-parent.json']:
            p=directory/name
            if p.exists():files[str(p)]=file_fingerprint(p)['sha256']
        for folder in ('reads','exposures'):
            for p in (directory/folder).glob('*.json'):files[str(p)]=file_fingerprint(p)['sha256']
    if not 0<credits<=raw_errors or not 0<=raw_errors-credits<10 or not 0<used<100:
        raise ValueError('没有可验证的程序容量错误，或有效错误/请求预算仍已耗尽')
    import inspect
    for helper in (verify_http,verify_provider,model_deliveries):
        p=Path(inspect.getfile(helper));files[str(p)]=file_fingerprint(p)['sha256']
    return dict(version=VERSION,parent=str(parent),source_directory=str(source),case_id=manifest['case_id'],
        old_version=OLD_VERSION,new_version=NEW_VERSION,cumulative_requests=used,request_limit=100,
        tool_errors=raw_errors,corrected_program_tool_errors=credits,effective_tool_errors=raw_errors-credits,
        segments=segments,corrected_calls=corrected,old_implementation=before,new_implementation=after,files=files,
        failed_arguments_adopted=False,production_import_allowed=False)


def prepare(parent,target,source=None):
    parent=Path(parent).resolve();target=Path(target).resolve();proof=verify_failure(parent,source)
    if target.exists()or target==parent or target.is_relative_to(parent):raise ValueError('修复须使用同任务的新独立目录')
    reservations=parent.parent/'capacity-recoveries';reservations.mkdir(exist_ok=True,mode=0o700)
    reservation=reservations/(digest(str(parent))+'.json')
    with reservation.open('x')as stream:json.dump(dict(parent=str(parent),target=str(target),state='preparing'),stream)
    recover(parent,target,1)
    for name in ['manifest.json','task-agent-staged.json','execution-budget.json','execution-policy.json','source-dispositions.json']:
        original=parent/name
        if original.exists()and file_fingerprint(target/name)['sha256']!=proof['files'][str(original)]:
            raise ValueError('恢复复制改变了原检查点：'+name)
    (target/protocol.MARKER).rename(target/'candidate-policy.inherited.json');protocol.initialize(target)
    proof.update(root_recovery_directory=str(target));save(target/FILE,dict(proof,sha256=digest(proof)))
    save(reservation,dict(parent=str(parent),target=str(target),state='prepared',proof_sha256=digest(proof)))
    return proof


def verify_recovery(directory):
    directory=Path(directory).resolve();saved=protocol.load(directory/FILE);root=Path(saved['root_recovery_directory']).resolve()
    proof=verify_failure(Path(saved['parent']),Path(saved['source_directory']));proof['root_recovery_directory']=str(root)
    if saved!=dict(proof,sha256=digest(proof)):raise ValueError('容量修复证明与原始错误、源码或账簿不符')
    reservation=Path(proof['parent']).parent/'capacity-recoveries'/(digest(proof['parent'])+'.json')
    if protocol.load(reservation)!=dict(parent=proof['parent'],target=str(root),state='prepared',proof_sha256=digest(proof)):
        raise ValueError('容量修复没有唯一恢复登记')
    verify_parents(directory);current=directory;seen=set()
    while current!=root:
        if current in seen:raise ValueError('容量恢复链形成循环')
        seen.add(current);current=Path(protocol.load(current/'resume-parent.json')['directory']).resolve()
    parent_note=protocol.load(root/'resume-parent.json')
    if Path(parent_note['directory']).resolve()!=Path(proof['parent'])or parent_note['cumulative_requests']!=proof['cumulative_requests']:
        raise ValueError('修复根没有继承原失败的累计用量')
    names=['manifest.json','execution-budget.json','execution-policy.json']
    if not(root/'run-state.json').exists():names+=['task-agent-staged.json','source-dispositions.json']
    for name in names:
        original=Path(proof['parent'])/name
        if original.exists()and file_fingerprint(root/name)['sha256']!=proof['files'][str(original)]:
            raise ValueError('初次恢复改写了原检查点：'+name)
    return proof,reservation


def verify_frozen_recovery(directory):
    """后续候选按原冻结解释器复验历史修复，不用新版本追改旧判断。"""
    directory=Path(directory).resolve();saved=protocol.load(directory/FILE)
    source=Path(saved['source_directory']).resolve()
    checker=source/Path(__file__).name
    if file_fingerprint(checker)['sha256']!=saved['new_implementation'][checker.name]:
        raise ValueError('历史修复核验器已改变')
    checked=subprocess.run([sys.executable,'-B','-m','tools.zhiyongli.rebuild.candidate_capacity_recovery',str(directory)],
        cwd=source.parents[2],capture_output=True,text=True,timeout=60,check=True)
    meta=json.loads(checked.stdout);proof={key:value for key,value in saved.items()if key!='sha256'}
    if (meta.get('version')!=VERSION or meta.get('proof_sha256')!=digest(proof)or saved.get('sha256')!=digest(proof)
            or meta.get('corrected_program_tool_errors')!=proof['corrected_program_tool_errors']):
        raise ValueError('原冻结解释器未确认同一容量修复证明')
    reservation=Path(proof['parent']).parent/'capacity-recoveries'/(digest(proof['parent'])+'.json')
    return proof,reservation


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('directory',type=Path);args=parser.parse_args()
    proof,_=verify_recovery(args.directory)
    print(json.dumps(dict(version=VERSION,corrected_program_tool_errors=proof['corrected_program_tool_errors'],proof_sha256=digest(proof))))

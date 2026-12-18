"""本地候选HTTP 5xx检查点恢复；保留未知上游生成与累计成本，不采用失败输出。"""
import json
from pathlib import Path

from .candidate_jsonl import events
from .rebuild import candidate_protocol as protocol
from .rebuild.execution import audit
from .rebuild.inventory import file_fingerprint,save
from .rebuild.production_runner import recover,producer_alive
from .rebuild.resume import verify as verify_parents
from .rebuild.timeline import digest


VERSION='zhiyongli-no-local-submission-transport-recovery-20261210.1'
OUTPUT_VERSION='zhiyongli-no-local-submission-output-recovery-20261210.1'


def verify_failure(directory):
    """仅接受完整5xx错误正文、零provider事件且没有本地工具提交的最后一次请求。"""
    directory=Path(directory).resolve();load=protocol.load
    state=load(directory/'run-state.json');number=state['requests'];ledger=audit(directory,persist=False)
    if state.get('state')=='output_limit':return verify_output_failure(directory)
    marker=load(directory/protocol.MARKER);manifest=load(directory/'manifest.json')
    if (marker.get('production_import_allowed') is not False or marker.get('manifest_sha256')!=digest(manifest)
            or any((directory/name).exists()for name in('job.json','production-state.json','submitted.json'))
            or state.get('state')!='needs_receipt_review' or state.get('pending_request')!=number
            or state.get('runtime_version')!='1.6.1' or state.get('reasoning_effort')!='high'
            or state.get('phase')not in{'candidate_assessment','candidate_independent_review'}
            or state.get('request_limit')!=100 or not 0<ledger['cumulative_requests']<100
            or not 0<=state.get('tool_errors',0)<10
            or ledger['unknown_requests']!=1 or ledger['known_failures']or ledger['issues']
            or any(row['status']!='completed'for row in ledger['requests'][:-1])
            or ledger['requests'][-1]['status']!='unknown'):
        raise ValueError('只允许预算内本地候选最后一次未提交工具的HTTP失败；其他未知或已完成结果不恢复')
    pid=state.get('producer_pid')
    if type(pid)is not int or pid<=0:raise ValueError('原producer身份缺失')
    if producer_alive(pid,directory):raise ValueError('原producer仍存活，不能另起请求')
    verify_parents(directory)
    http=load(directory/f'http-{number}.json');status=http.get('status')
    response=load(directory/f'response-{number}.json')
    if (status not in{502,503,504} or response.get('role')!='assistant' or response.get('stopReason')!='error'
            or response.get('responseId')or response.get('content')!=[]
            or load(directory/f'assistant-{number}.json')!=response):
        raise ValueError('必须有明确5xx与空错误响应，部分生成、工具参数或认证错误不能追认安全')
    body_path=directory/f'http-body-{number}.bin';body_receipt=load(directory/f'http-body-{number}.json')
    if (body_receipt.get('version')!='zhiyongli-http-body-20261209.1'
            or body_receipt.get('request_number')!=number or body_receipt.get('file')!=body_path.name
            or body_receipt.get('status')!=status or body_receipt.get('closure')!='eof'
            or body_receipt.get('captured_before_sse_decode')is not True
            or body_receipt.get('http_decoded_body_bytes')is not True
            or body_receipt.get('sha256')!=file_fingerprint(body_path)['sha256']
            or body_receipt.get('bytes')!=body_path.stat().st_size or not 0<body_path.stat().st_size<=65536):
        raise ValueError('5xx正文接收边界或原字节摘要不完整')
    body=json.loads(body_path.read_text())
    if (not isinstance(body,dict)or set(body)!={'error'}or not isinstance(body['error'],dict)
            or body['error'].get('type')!='upstream_error'or not isinstance(body['error'].get('message'),str)):
        raise ValueError('只接收明确上游错误对象，不把其他正文当未提交证明')
    trace=directory/f'provider-tool-deltas-{number}.ndjson';trace_receipt=load(directory/f'provider-tool-deltas-{number}.json')
    if (trace.stat().st_size!=0 or trace_receipt.get('version')!='zhiyongli-provider-tool-deltas-20261209.1'
            or trace_receipt.get('request_number')!=number or trace_receipt.get('bytes')!=0
            or trace_receipt.get('records')!=0 or trace_receipt.get('provider_events_seen')!=0
            or trace_receipt.get('captured_before_sdk_tool_assembly')is not True
            or trace_receipt.get('assistant_stop_reason')!='error'
            or trace_receipt.get('sha256')!=file_fingerprint(trace)['sha256']):
        raise ValueError('失败请求含provider事件或工具片段，不能确认零本地提交')
    return checkpoint_proof(directory,state,ledger,manifest,status,VERSION,'unknown')


def checkpoint_proof(directory,state,ledger,manifest,status,version,outcome):
    """确认失败请求没有本地调用，所有先前工具已收口，并绑定原检查点及实现。"""
    load=protocol.load;number=state['requests']
    calls={}
    for n in range(1,number):
        for call in load(directory/f'response-{n}.json').get('content',[]):
            if call.get('type')=='toolCall':
                if call['id']in calls:raise ValueError('原调用编号重复')
                calls[call['id']]=call['name']
    starts=set();ends=set()
    for event in events(directory/'events.ndjson'):
        if event.get('type')not in{'tool_execution_start','tool_execution_end'}:continue
        key=event['toolCallId']
        if calls.get(key)!=event['toolName']:raise ValueError('存在不属于失败前已知响应的工具执行')
        if event['type']=='tool_execution_start':starts.add(key)
        else:
            if key in ends:raise ValueError('工具完成记录重复')
            ends.add(key)
    if starts-ends:raise ValueError('仍有未收口本地工具，不能恢复')
    snapshot=load(directory/'implementation-manifest.json')['files']
    if any(file_fingerprint(directory/'implementation/tools/zhiyongli/rebuild'/name)['sha256']!=sha for name,sha in snapshot.items()):
        raise ValueError('原冻结实现已变化')
    names=['run-state.json','manifest.json',protocol.MARKER,'events.ndjson','implementation-manifest.json',
        f'request-{number}.json',f'response-{number}.json',f'assistant-{number}.json',f'http-{number}.json',
        f'http-body-{number}.bin',f'http-body-{number}.json',f'provider-tool-deltas-{number}.ndjson',f'provider-tool-deltas-{number}.json']
    names+=[name for name in('candidate-review-staged.json','task-agent-staged.json','candidate-review-input.json','candidate-selection.json')if(directory/name).exists()]
    return dict(version=version,parent=str(directory),case_id=manifest['case_id'],failed_request=number,http_status=status,
        cumulative_requests=ledger['cumulative_requests'],tool_errors=state.get('tool_errors',0),
        local_tool_submission_absent=True,failed_output_adopted=False,upstream_generation_outcome=outcome,
        request_cost_conservatively_counted=True,production_import_allowed=False,
        files={name:file_fingerprint(directory/name)['sha256']for name in names})


def verify_output_failure(directory):
    """同作业最多一次：完整收到纯推理截断，零工具提交，原失败与成本均保留。"""
    from .candidate_http_body import verify as verify_body
    from .candidate_provider_tools import verify as verify_provider
    directory=Path(directory).resolve();load=protocol.load
    state=load(directory/'run-state.json');number=state['requests'];ledger=audit(directory,persist=False)
    marker=load(directory/protocol.MARKER);manifest=load(directory/'manifest.json')
    if (marker.get('production_import_allowed')is not False or marker.get('manifest_sha256')!=digest(manifest)
            or any((directory/name).exists()for name in ('job.json','production-state.json','submitted.json'))
            or state.get('state')!='output_limit' or state.get('pending_request')is not None
            or state.get('runtime')!='pi' or state.get('runtime_version')!='1.6.1'
            or state.get('model')!='deepseek-v4.1-flash-local' or state.get('reasoning_effort')!='high'
            or state.get('phase')not in{'candidate_assessment','candidate_independent_review'}
            or state.get('request_limit')!=100 or not 0<ledger['cumulative_requests']<100
            or not 0<=state.get('tool_errors',0)<10 or ledger['unknown_requests']or ledger['known_failures']!=1 or ledger['issues']
            or any(row['status']!='completed'for row in ledger['requests'][:-1]) or ledger['requests'][-1]['status']!='output_limit'):
        raise ValueError('只允许预算内最后一次已知纯推理输出截断，不处理未知副作用或其他故障')
    pid=state.get('producer_pid')
    if type(pid)is not int or pid<=0 or producer_alive(pid,directory):raise ValueError('原producer身份缺失或仍存活')
    verify_parents(directory)
    current=directory;seen=set()
    while True:
        if current in seen:raise ValueError('恢复链形成循环')
        seen.add(current);proof=current/'transport-recovery.json'
        if proof.exists()and load(proof).get('version')==OUTPUT_VERSION:
            raise ValueError('同作业纯推理截断续接已使用一次，不能反复重试')
        note=current/'resume-parent.json'
        if not note.exists():break
        current=Path(load(note)['directory']).resolve()
    response=load(directory/f'response-{number}.json')
    if (load(directory/f'http-{number}.json').get('status')!=200 or response.get('role')!='assistant'
            or response.get('stopReason')!='length' or not response.get('responseId')or not response.get('content')
            or any(part.get('type')!='thinking' for part in response['content'])
            or load(directory/f'assistant-{number}.json')!=response):
        raise ValueError('截断请求含非推理内容、工具参数或不完整响应，不能采用或自动重发')
    verify_body(directory,number);verify_provider(directory,number,response)
    return checkpoint_proof(directory,state,ledger,manifest,200,OUTPUT_VERSION,'known_truncated')


def prepare(parent,target,*,attempt):
    """由持有唯一模型槽的调用方使用；一个失败父段只保留一个恢复分支。"""
    parent=Path(parent).resolve();target=Path(target).resolve();proof=verify_failure(parent)
    if target.exists()or target==parent or target.is_relative_to(parent):raise ValueError('恢复须使用新的同任务独立目录')
    reservations=parent.parent/'transport-recoveries';reservations.mkdir(exist_ok=True,mode=0o700)
    reservation=reservations/(digest(str(parent))+'.json')
    with reservation.open('x')as file:
        json.dump(dict(parent=str(parent),target=str(target),state='preparing',used=proof['cumulative_requests']),file)
    recover(parent,target,attempt,preserve_implementation=True)
    save(target/'transport-recovery.json',dict(proof,sha256=digest(proof)))
    save(reservation,dict(parent=str(parent),target=str(target),state='prepared',used=proof['cumulative_requests'],proof_sha256=digest(proof)))
    return proof


def verify_recovery(directory):
    """发布核验重新读取原失败，不仅信任恢复时写下的声明。"""
    directory=Path(directory).resolve();load=protocol.load
    saved=load(directory/'transport-recovery.json')
    parent=Path(saved['parent']).resolve();proof=verify_failure(parent)
    if saved!=dict(proof,sha256=digest(proof)):
        raise ValueError('传输恢复证明与原失败不一致')
    note=load(directory/'resume-parent.json')
    reservation=parent.parent/'transport-recoveries'/(digest(str(parent))+'.json')
    expected=dict(parent=str(parent),target=str(directory),state='prepared',used=proof['cumulative_requests'],proof_sha256=digest(proof))
    abandoned=[str(proof['failed_request'])]if proof['version']==VERSION else []
    if (load(reservation)!=expected or Path(note['directory']).resolve()!=parent
            or note.get('recovery_policy')!='bounded_checkpoint_recovery_v1'
            or note.get('abandoned_uncommitted_requests')!=abandoned
            or note.get('cumulative_requests')!=proof['cumulative_requests']
            or note.get('files',{}).get('run-state.json')!=proof['files']['run-state.json']
            or note.get('files',{}).get('manifest.json')!=proof['files']['manifest.json']):
        raise ValueError('恢复分支、父检查点或累计预算没有绑定原失败')
    verify_parents(directory)
    return proof,reservation

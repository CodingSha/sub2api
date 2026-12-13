"""统一两个原生执行器的回执账簿；已知失败、输出截断与结果未知分别保留。"""
import argparse
import hashlib
import json
from pathlib import Path

from .inventory import save
from .timeline import digest


MODEL='deepseek-v4.1-flash-local'
VERSION='zhiyongli-native-execution-20261127.1'


def terminal(runtime,receipt):
    if not receipt:return 'unknown'
    if runtime=='pi':
        stop=receipt.get('stopReason')
        if stop in {'stop','toolUse'}:return 'completed'
        if stop=='length':return 'output_limit'
        if stop=='error' and receipt.get('rawStopReason')=='failed' and receipt.get('responseId'):
            return 'provider_failure'
        return 'unknown'
    reason=receipt.get('reason') or {}
    if reason.get('kind') in {'stop','tool-calls'}:return 'completed'
    if reason.get('kind')=='max-tokens':return 'output_limit'
    failure=reason.get('failure') or {}
    if reason.get('kind')=='error' and (failure.get('code') in {'AUTH','RATE_LIMIT','CONTEXT_WINDOW_EXCEEDED','INVALID_REQUEST','MALFORMED_RESPONSE'}
            or isinstance(failure.get('status'),int) and failure['status']>=400):return 'provider_failure'
    return 'unknown'


def read(path):return json.loads(path.read_text()) if path.exists() else None


def stage_boundary(directory,state):
    """明确的业务阶段变更与已知未发送边界，不冒充上下文额度耗尽。"""
    from .candidate_stages import current
    from .inventory import file_fingerprint
    proof=read(directory/'stage-boundary.json') or {}
    files=proof.get('files',{})
    review=state.get('phase')=='candidate_independent_review'
    if review:
        from .candidate_review import submission_focus
        after=submission_focus(directory)['stage']
    else:after=current(directory)
    required=({'candidate-review-input.json','candidate-review-staged.json'} if review
              else {'candidate-selection.json','task-agent-staged.json'})
    if (state.get('state')!='stage_checkpoint' or state.get('stop_cause')!='stage_checkpoint'
            or state.get('phase') not in {'candidate_assessment','candidate_independent_review'} or state.get('pending_request')
            or proof.get('version')!=('zhiyongli-review-checkpoint-20261209.1' if review else 'zhiyongli-stage-checkpoint-20261208.1') or proof.get('request_sent') is not False
            or proof.get('before')!=state.get('business_stage') or proof.get('before')==proof.get('after')
            or proof.get('after')!=after or type(proof.get('requests')) is not int or proof['requests']<1
            or proof['requests']!=state.get('requests') or proof.get('cumulative_requests')!=state['requests']+state.get('resume_requests',0)
            or not isinstance(files,dict) or not required<=set(files)
            or set(files)-required-{'candidate-task-claims.json'}
            or any(file_fingerprint(directory/name)['sha256']!=sha for name,sha in files.items())):
        raise ValueError('业务阶段检查点缺少真实阶段变更、冻结事实或未发送证明')
    ledger=audit(directory,persist=False)
    if ledger['unknown_requests'] or ledger['known_failures'] or ledger['issues']:
        raise ValueError('业务阶段边界仍有未核清请求，禁止恢复')
    return proof


def time_boundary(directory,state):
    """只认可上一请求完整结束后、下一发送前形成的候选时限检查点。"""
    proof=read(directory/'time-boundary.json')
    if (state.get('state')!='time_budget_exhausted' or state.get('stop_cause')!='time_budget_exhausted'
            or state.get('execution_deadline_policy')!='checkpoint_before_request' or state.get('pending_request')
            or state.get('business_submitted') or (directory/'submitted.json').exists()
            or not isinstance(proof,dict) or set(proof)!={'version','policy','request_sent','limit_ms','elapsed_ms','requests','cumulative_requests'}
            or proof.get('version')!='zhiyongli-request-boundary-20261207.1' or proof.get('policy')!='checkpoint_before_request'
            or proof.get('request_sent') is not False or type(proof.get('limit_ms')) is not int
            or not 1000<=proof['limit_ms']<=1800000 or proof['limit_ms']!=state.get('execution_timeout_ms')
            or type(proof.get('elapsed_ms')) is not int or proof['elapsed_ms']<proof['limit_ms']
            or type(proof.get('requests')) is not int or proof['requests']!=state.get('requests') or proof['requests']<1
            or proof.get('cumulative_requests')!=state['requests']+state.get('resume_requests',0)):
        raise ValueError('阶段时限检查点缺少未发送边界或原请求用量证明')
    ledger=audit(directory,persist=False)
    if ledger['unknown_requests'] or ledger['known_failures'] or ledger['issues']:
        raise ValueError('阶段时限边界仍有未核清请求，禁止恢复')
    return proof


def audit(directory, *, persist=True):
    if (directory/'finish-replay.json').exists():
        from .finish_replay import verify
        verify(directory)
        note=read(directory/'finish-replay.json');parent=Path(note['parent'])
        result=audit(parent,persist=False)
        result.update(business_submitted=True,candidate_sha256=note['candidate_sha256'],ready_for_semantic_review=True,
                      completion_source='recorded_finish_replay_v1',finish_replay_sha256=digest(note))
        if persist:save(directory/'execution-ledger.json',result)
        return result
    if (directory/'derived-period.json').exists():
        from .period_reuse import audit_reuse
        return audit_reuse(directory)
    if (directory/'fact-revision-parent.json').exists() or (directory/'review-inheritance.json').exists():
        from .fact_revision import verify
        verify(directory)
    state=read(directory/'run-state.json')
    if not state or state.get('runtime') not in {'pi','dsh'} or state.get('model')!=MODEL:
        raise ValueError('执行器或固定模型身份不符')
    runtime=state['runtime'];requests=[];issues=[]
    for number in range(1,state['requests']+1):
        request_path=directory/(('request-' if runtime=='pi' else 'llm-request-')+str(number)+'.json')
        receipt_path=directory/(('response-' if runtime=='pi' else 'llm-receipt-')+str(number)+'.json')
        request=read(request_path);receipt=read(receipt_path)
        payload=(request or {}).get('payload') if runtime=='pi' else request
        if payload is None:issues.append(dict(request=number,code='missing_request_artifact'))
        elif payload.get('model')!=MODEL:raise ValueError('请求模型与固定模型不符')
        row=dict(number=number,dispatch_boundary='http_payload' if runtime=='pi' else 'provider_input',
                 status=terminal(runtime,receipt),request_file=request_path.name,receipt_file=receipt_path.name,
                 request_file_sha256=hashlib.sha256(request_path.read_bytes()).hexdigest() if request else None,
                 receipt_file_sha256=hashlib.sha256(receipt_path.read_bytes()).hexdigest() if receipt else None)
        if runtime=='pi':
            row.update(http=(read(directory/('http-'+str(number)+'.json')) or {}).get('status'),
                       response_id=(receipt or {}).get('responseId'),usage=(receipt or {}).get('usage'))
        else:row.update(usage=(receipt or {}).get('usage'),finish_reason=(receipt or {}).get('reason'))
        requests.append(row)
    candidate=read(directory/'submitted.json');validation=read(directory/'validation.json')
    signature=digest(candidate) if candidate else None
    if candidate and validation and validation.get('candidate_sha256') not in (None,signature):
        raise ValueError('候选与结构校验记录绑定不符')
    result=dict(version=VERSION,runtime=runtime,runtime_version=state.get('runtime_version'),model=MODEL,
                api=state.get('api','openai-responses'),context_window=state.get('context_window',32768),
                temperature=state.get('temperature'),resume_requests=state.get('resume_requests',0),
                cumulative_requests=state.get('cumulative_requests',state.get('resume_requests',0)+state['requests']),
                resume_parent_sha256=digest(read(directory/'resume-parent.json')) if (directory/'resume-parent.json').exists() else None,
                phase=state.get('phase'),native_state=state['state'],requests=requests,issues=issues,
                completed_requests=sum(r['status']=='completed' for r in requests),
                unknown_requests=sum(r['status']=='unknown' for r in requests),
                known_failures=sum(r['status'] in {'output_limit','provider_failure'} for r in requests),
                business_submitted=candidate is not None,candidate_sha256=signature,
                ready_for_semantic_review=candidate is not None and state['state']=='completed' and bool(requests) and not issues
                    and not any(r['status']=='unknown' for r in requests),
                elapsed_seconds=state.get('elapsed_seconds'),
                implementation_manifest_sha256=digest(read(directory/'implementation-manifest.json'))
                    if (directory/'implementation-manifest.json').exists() else None,
                limitation='provider_input不是HTTP发送确认；已知终态与结果未知分开。本账簿不证明业务语义或底层模型权重。')
    if persist:save(directory/'execution-ledger.json',result)
    return result


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--directory',type=Path,required=True)
    result=audit(parser.parse_args().directory)
    print(json.dumps({key:result[key] for key in ('runtime','native_state','completed_requests','unknown_requests',
                                                'known_failures','business_submitted','ready_for_semantic_review')}))


if __name__=='__main__':main()

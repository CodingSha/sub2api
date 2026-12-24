"""周/月评审共用的持久执行器：单模型槽、原子检查点、有界恢复。"""
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time

from .execution import audit
from .formal import build as formal_report, AssessmentPending
from .inventory import save, file_fingerprint
from .replay_scheduler import local_lock
from .timeline import digest


def read(path):
    return json.loads(path.read_text()) if path.exists() else None


class Incomplete(RuntimeError):
    """原记录保留；本周期有明确技术状态，不能改成缺证或零分。"""


class WindowPaused(RuntimeError):
    """运行窗口关闭或受控停止；下次从原检查点继续。"""


def producer_alive(pid, directory):
    """PID可能被系统复用；只把同目录的Pi生产进程视为原执行。"""
    try:os.kill(pid,0)
    except ProcessLookupError:return False
    if sys.platform=='linux':
        try:arguments=Path(f'/proc/{pid}/cmdline').read_bytes().split(b'\0')
        except FileNotFoundError:return False
        args=[value.decode('utf-8','surrogateescape') for value in arguments]
        return any(Path(value).name=='pi_probe.mjs' for value in args) and any(
            value=='--output' and args[index+1:index+2]==[str(directory.resolve())] for index,value in enumerate(args))
    result=subprocess.run(['ps','-p',str(pid),'-o','command='],capture_output=True,text=True,check=False)
    return bool(re.search(r'pi_probe\.mjs(?:\s|$)',result.stdout) and re.search(
        r'--output\s+'+re.escape(str(directory.resolve()))+r'(?:\s+--|\s*$)',result.stdout))


def recover(parent, target, attempt, *, authorized=False,request_limit=None,contract_repair=None,preserve_implementation=False):
    """仅继承已验证工具检查点；未知的纯生成保留为未采用，不追认成功。"""
    native=read(parent/'run-state.json')
    if not native:raise Incomplete('执行启动状态缺失')
    pid=native.get('producer_pid')
    if pid and producer_alive(pid,parent):raise Incomplete('原执行进程仍存活，不能恢复或并发发送')
    used=native.get('resume_requests',0)+native['requests']
    limit=native['request_limit'] if request_limit is None else request_limit
    inherited=read(parent/'execution-budget.json') or {}
    special=False
    if contract_repair is not None:
        from .contract_repair import validate
        special=(limit==validate(contract_repair) and
            (authorized and native['request_limit']==100 or native['request_limit']==limit and inherited.get('contract_repair')==contract_repair))
        if not special:raise Incomplete('合同缺陷恢复必须明确授权且不重复扩额')
    if not special and (not native['request_limit']<=limit<=min(100,native['request_limit']*2) or (limit>native['request_limit'] and not authorized)):
        raise Incomplete('预算变更须明确授权恢复且上限不超过100；累计已用次数保留')
    if used>=limit:raise Incomplete('累计请求预算耗尽')
    # HTTP认证/请求合同错误由配置解决，禁止不断请求同一错误。
    latest=(read(parent/f"http-{native['requests']}.json") or {}).get('status')
    if latest in {400,401,403,404,422} and not authorized:raise Incomplete('模型认证或请求合同被拒绝')
    target.parent.mkdir(parents=True,exist_ok=True,mode=0o700)
    if target.exists():raise Incomplete('恢复目录已存在，不能覆盖已有记录')
    # 完成全部复制后才原子呈现目录；准备中退出不会留下可被误执行的半目录。
    with tempfile.TemporaryDirectory(prefix='.'+target.name+'-preparing-',dir=target.parent) as temporary:
        staged=Path(temporary)
        note=_prepare_recovery(parent,staged,attempt,used,native,authorized,preserve_implementation)
        if limit!=native['request_limit']:
            budget=read(staged/'execution-budget.json')
            if not budget:raise Incomplete('预算准入缺少原始执行合同')
            budget['max_requests']=limit
            if special:budget['contract_repair']=contract_repair
            save(staged/'execution-budget.json',budget)
            note['budget_revision_count']=1
            note['budget_revision']=dict(kind='explicit_production_budget_revision',automatic=False,
                previous_limit=native['request_limit'],new_limit=limit,used=used,
                previous_budget_sha256=note['files']['execution-budget.json'],
                reason='明确恢复时调整固定上限，所有已用请求及未采用结果保留，不重置累计次数')
            if special:
                note['budget_revision'].update(kind='explicit_production_contract_repair',contract_repair=contract_repair,
                    reason=contract_repair['reason'])
            save(staged/'resume-parent.json',note)
        staged.rename(target)
    return note


def _prepare_recovery(parent, target, attempt, used, native, authorized, preserve_implementation):
    content=['manifest.json','quality-rule.json','task-index.json','task-index.sqlite','task-agent-staged.json',
        'task-reading-progress.json','pending-task-facts.json','prior-task-memory.json','execution-budget.json',
        'assessment-pending.json','execution-policy.json','review-plan.json']
    # 隔离候选的显式检查点随累计账簿继承；正常生产目录没有这些文件。
    content += ['candidate-policy.json','source-dispositions.json','candidate-selection.json',
                'candidate-review-input.json','candidate-review-staged.json','candidate-inventory.json',
                'prior-source-hints.json','capacity-recovery.json','hint-recovery.json','candidate-resolution-input.json','candidate-resolution-staged.json',
                'candidate-resolution-requirements.json','candidate-task-claims.json']
    files={}
    for name in content:
        source=parent/name
        if source.exists():
            files[name]=file_fingerprint(source)['sha256'];shutil.copyfile(source,target/name)
    # 只在同版候选续跑时继承可执行快照。PMJE 及有兼容证明的换版仍重新冻结实现。
    if preserve_implementation:
        implementation_manifest=parent/'implementation-manifest.json'
        if not implementation_manifest.is_file():raise Incomplete('候选冻结实现清单缺失')
        raw_manifest=implementation_manifest.read_bytes()
        manifest=json.loads(raw_manifest).get('files')
        if not isinstance(manifest,dict) or not manifest:raise Incomplete('候选冻结实现清单无效')
        for relative,expected in manifest.items():
            if not re.fullmatch(r'(?:\.\./plan/)?[\w.-]+\.(?:py|cjs|mjs)',relative):
                raise Incomplete('候选冻结实现路径超出登记范围')
            relative_path=Path(relative)
            directory='plan' if relative.startswith('../plan/') else 'rebuild'
            location=Path('implementation/tools/zhiyongli')/directory/relative_path.name
            source=parent/location
            if source.resolve()!=parent.resolve()/location or not source.is_file():
                raise Incomplete('候选冻结实现文件缺失或路径不符：'+relative)
            data=source.read_bytes()
            if hashlib.sha256(data).hexdigest()!=expected:raise Incomplete('候选冻结实现摘要不符：'+relative)
            destination=target/location
            destination.parent.mkdir(parents=True,exist_ok=True,mode=0o700)
            destination.write_bytes(data)
            files[location.as_posix()]=expected
        (target/'implementation-manifest.json').write_bytes(raw_manifest)
        files['implementation-manifest.json']=hashlib.sha256(raw_manifest).hexdigest()
    for folder in ['reads','exposures','context-dispositions','fact-withdrawals','pending-item-dispositions','restored-task-facts']:
        for path in (parent/folder).glob('*.json'):
            relative=str(path.relative_to(parent));files[relative]=file_fingerprint(path)['sha256']
            destination=target/folder/(('inherited-'+path.name) if folder=='exposures' else path.name);destination.parent.mkdir(exist_ok=True,mode=0o700)
            shutil.copyfile(path,destination)
    for name in ['run-state.json','implementation-manifest.json','resume-parent.json','submitted.json','report.json','time-boundary.json','stage-boundary.json',
                 'candidate-upgrade.json','candidate-policy.inherited.json']:
        if name not in files and (parent/name).exists():files[name]=file_fingerprint(parent/name)['sha256']
    for pattern in ['request-*.json','response-*.json','http-*.json']:
        for path in parent.glob(pattern):files[path.name]=file_fingerprint(path)['sha256']
    # 输出上限边界可在没有半截工具调用时安全续接；跨上下文保留每一份证明。
    for path in parent.glob('output-limit-boundary*.json'):
        destination_name=f'output-limit-boundary-inherited-{attempt}-{path.name}'
        if len(destination_name) > 200:
            # 连续上下文轮换会把上一轮文件名嵌套进下一轮；用内容摘要保留可追溯性，
            # 同时把单文件名限制在 macOS/Linux 的安全范围内。
            destination_name=f'output-limit-boundary-inherited-{attempt}-{file_fingerprint(path)["sha256"][:24]}.json'
        destination=target/destination_name
        # resume-parent.files 描述父目录原件，不能登记目标目录的新文件名；
        # 下一轮预算校验会按 parent.directory 重新解析这些键。
        files[path.name]=file_fingerprint(path)['sha256']
        shutil.copyfile(path,destination)
    abandoned=[n for n,receipt in native.get('request_receipts',{}).items() if receipt['state']=='sent_result_unknown']
    note=dict(directory=str(parent.resolve()),files=files,cumulative_requests=used,resume_count=attempt,
        recovery_policy='bounded_checkpoint_recovery_v1',abandoned_uncommitted_requests=abandoned,
        administrator_authorized=authorized,
        reason='原producer已退出且已取得唯一模型槽；仅恢复已校验工具检查点，未采用未知生成，无导入或发布副作用。')
    save(target/'resume-parent.json',note)
    return note


class ProductionRunner:
    def __init__(self,root,*,runtime,model_config,model_slot,request_limit=80,max_attempts=4,repository=None,enforce_window=False):
        self.root=Path(root).resolve();self.runtime=Path(runtime).resolve();self.model_config=Path(model_config).resolve()
        self.model_slot=Path(model_slot).resolve();self.repository=Path(repository or Path(__file__).resolve().parents[3])
        self.request_limit=request_limit;self.max_attempts=max_attempts
        self.enforce_window=enforce_window
        if not 24<=request_limit<=100 or not 1<=max_attempts<=4:raise ValueError('评审预算或恢复次数超出固定边界')

    def _launch(self,directory,slot):
        from .quality_rule import active
        if (directory/'review-plan.json').exists():
            contract='plan_agent_contract.cjs'
        elif active(directory):
            # 只分流有检查点的启动；新作业及既有封口复用仍校验原基础合同。
            contract=('quality_agent_resume_contract.cjs'
                      if (directory/'resume-parent.json').exists() or (directory/'task-agent-staged.json').exists()
                      else 'quality_agent_contract.cjs')
        else:contract='task_agent_contract.cjs'
        command=[os.environ.get('ZHIYONGLI_NODE') or shutil.which('node') or 'node',
            str(self.repository/'tools/zhiyongli/rebuild/pi_probe.mjs'),'--runtime',str(self.runtime),
            '--model-config',str(self.model_config),'--output',str(directory),
            '--contract',str(self.repository/'tools/zhiyongli/rebuild'/contract)]
        if self.enforce_window:command.extend(['--state-root',str(self.root),'--enforce-window','true'])
        with (directory/'launch.log').open('a') as log:
            child=subprocess.Popen(command,cwd=self.repository,stdout=log,stderr=subprocess.STDOUT,
                pass_fds=(slot.fileno(),),start_new_session=True)
            try:child.wait(timeout=960)
            except BaseException:
                # 只终止本执行器建立的进程组，防止超时遗留工具子进程。
                try:os.killpg(child.pid,signal.SIGTERM)
                except ProcessLookupError:pass
                try:child.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    os.killpg(child.pid,signal.SIGKILL);child.wait()
                raise

    def evaluate(self,directory,*,provisional=False,resume_token=None,rules_version=None,reuse_from=()):
        directory=Path(directory).resolve();control=directory/'production-state.json'
        if (directory/'candidate-policy.json').exists():
            raise Incomplete('隔离候选不能接入生产执行器')
        # 所有入口共享同一锁。恢复检查、生成及正式封装在锁内完成。
        with local_lock(self.model_slot) as slot:
            from .empty_source import NOTE as EMPTY_NOTE, prepare as prepare_empty, verify as verify_empty
            # 新执行绑定最终质量规则；既有检查点和历史完成回执不静默升级。
            from .quality_rule import VERSION, active
            from .rules import ASPECT_CANDIDATE
            selected=rules_version or VERSION
            if selected.startswith('plan:'):
                from ..plan.runtime import bind
                bind(directory,selected)
            elif (directory/'review-plan.json').exists() or selected not in {VERSION,ASPECT_CANDIDATE}:
                raise Incomplete('作业规则版本未登记或与冻结方案不符')
            if (directory/'quality-rule.json').exists() and (not active(directory) or selected!=VERSION):
                raise Incomplete('作业与检查点规则不一致')
            if not (directory/'run-state.json').exists() and not (directory/'quality-rule.json').exists() and selected==VERSION:
                save(directory/'quality-rule.json',dict(rule_id=VERSION))
            if (directory/EMPTY_NOTE).exists():return verify_empty(directory,provisional=provisional)
            if (selected==VERSION or selected.startswith('plan:')) and (directory/'task-index.json').exists():
                empty=prepare_empty(directory,provisional=provisional)
                if empty is not None:return empty
            from .closure_reuse import NOTE, build as reused_report, prepare as reuse
            if (directory/NOTE).exists():
                if selected!=VERSION:raise Incomplete('封口复用的作业规则不一致')
                if read(directory/NOTE)['provisional']!=provisional:raise Incomplete('准备复用与正式周期不能混用')
                return reused_report(directory)
            if selected==VERSION and not control.exists():
                for parent in reuse_from:
                    report=reuse(Path(parent['directory']),directory,parent['candidate_sha256'],provisional=provisional)
                    if report is not None:
                        save(control,dict(version=1,state='completed',attempts=[],provisional=provisional,
                            execution_directory=str(directory),report_sha256=report['sha256']))
                        return report
            state=read(control) or dict(version=1,state='queued',attempts=[],provisional=provisional)
            if state.get('provisional',False)!=provisional:raise Incomplete('准备任务与正式周期不能混用完成回执')
            def completed(execution):
                try:report=read(execution/'report.json') if provisional else formal_report(execution)
                except AssessmentPending as error:
                    if not (execution/'assessment-pending.json').exists():
                        save(execution/'assessment-pending.json',dict(reason=str(error),at=time.time()))
                    return None
                state.update(state='completed',execution_directory=str(execution),report_sha256=report['sha256'])
                save(control,state);return report
            if state['state']=='completed':
                report=read(Path(state['execution_directory'])/('report.json' if provisional else 'formal-report.json'))
                if not report or report['sha256']!=state['report_sha256']:raise Incomplete('完成回执与报告不符')
                return report
            rounds=state.setdefault('resume_rounds',[])
            repair=read(directory/'contract-repair-authorization.json')
            limit=self.request_limit
            if repair:
                from .contract_repair import validate
                if not resume_token:raise Incomplete('历史合同修复须有明确恢复授权')
                limit=validate(repair)
            if resume_token and resume_token not in {row['token'] for row in rounds}:
                if len(rounds)>=3:raise Incomplete('三轮管理员恢复额度已用完，须核对故障或创建有依据的新复评')
                start=max((row['number'] for row in state['attempts']),default=0)
                rounds.append(dict(token=resume_token,start=start,at=time.time()))
                state.update(round_start=start,round_limit=start+self.max_attempts)
                save(control,state)
            number=state.get('round_start',0)
            state.setdefault('round_limit',self.max_attempts)
            while number<state['round_limit']:
                if self.enforce_window:
                    from .production_worker import allowed
                    if not allowed(state=self.root,directory=directory) or (self.root/'pause-new-requests').exists() or (self.root/'control/stopping').exists():
                        raise WindowPaused('当前停止发送新请求，已有检查点保留')
                execution=directory if number==0 else directory/'attempts'/str(number+1)
                native=read(execution/'run-state.json')
                if number and not (execution/'manifest.json').exists():
                    parent=directory if number==1 else directory/'attempts'/str(number)
                    try:
                        recover(parent,execution,number,authorized=bool(rounds and number==rounds[-1]['start']),
                            request_limit=limit,contract_repair=repair)
                    except Incomplete as error:
                        state.update(state='needs_attention',reason=str(error));save(control,state)
                        raise
                if native and native['state']=='completed':
                    ledger=audit(execution)
                    if ledger['ready_for_semantic_review']:
                        report=completed(execution)
                        if report:return report
                if native:
                    if native.get('tool_execution_failure') and not resume_token:
                        state.update(state='needs_attention',reason='工具执行故障，停止自动重试，保留检查点等待程序修复')
                        save(control,state);raise Incomplete(state['reason'])
                    if native['state']=='paused' and number not in state.setdefault('window_resumed',[]):
                        state['window_resumed'].append(number);state['round_limit']+=1;save(control,state)
                    number+=1;continue
                manifest=read(execution/'manifest.json')
                if not manifest:raise Incomplete('正式执行入口缺少冻结来源')
                if number:time.sleep(min(2**number,16))
                if not (execution/'execution-budget.json').exists():
                    save(execution/'execution-budget.json',dict(case_id=manifest['case_id'],phase='task_analysis',
                        max_requests=self.request_limit,reason='每轮最多四次检查点尝试；明确管理员恢复至多三轮，累计额度不重置。'))
                state.update(state='running',execution_directory=str(execution))
                state['attempts'].append(dict(number=number+1,started_at=time.time()))
                save(control,state)
                try:self._launch(execution,slot)
                except subprocess.TimeoutExpired:
                    state['attempts'][-1]['timeout']=True
                native=read(execution/'run-state.json')
                state['attempts'][-1].update(state=(native or {}).get('state','startup_failed'),ended_at=time.time())
                save(control,state)
                if native and native.get('tool_execution_failure'):
                    state.update(state='needs_attention',reason='工具执行故障，停止自动重试，保留检查点等待程序修复')
                    save(control,state);raise Incomplete(state['reason'])
                if native and native['state']=='paused':raise WindowPaused('执行窗口关闭，从检查点等待下次运行')
                if native and native['state']=='completed':
                    report=completed(execution)
                    if report:return report
                number+=1
            state.update(state='needs_attention',reason='固定恢复次数用完，保留全部原文和检查点；不生成伪分数')
            save(control,state);raise Incomplete(state['reason'])

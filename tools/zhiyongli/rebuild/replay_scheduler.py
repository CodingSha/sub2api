"""按冻结队列执行周-用户回放；不连接产品数据库，也不发布生产成绩。

调度器只负责把已有的来源分区交给事实层和周期层。模型语义仍由各阶段
合同及确定性校验决定；任何未知、待复核或失败都停在原目录，不自动重发。
"""

from __future__ import annotations

import argparse
from collections import Counter
from datetime import date, timedelta
import math
import json
from pathlib import Path
import subprocess
import sys
import shutil
import fcntl
import os
from contextlib import contextmanager
import time

from .evidence import freeze_period, INTERACTION_POLICY
from .execution import audit
from .inventory import save
from .period import prepare as prepare_period
from .review import packet as prepare_review
from .rules import SCOPED_CANDIDATE,ASPECT_CANDIDATE,rubric
from .resume import prepare as prepare_resume
from .source_sharding import (plan as plan_source_shards, read_plan as read_source_shard_plan,
                              active_plan as active_source_plan,VERSION as SOURCE_PLAN_VERSION)
from .timeline import digest
from .task_groups import prepare as prepare_task_groups


VERSION = "zhiyongli-replay-scheduler-20261129.4"
MODEL = "deepseek-v4.1-flash-local"
RULE_ID = SCOPED_CANDIDATE
DEFAULT_RUNTIME = Path("/Volumes/Gary SSD 1T/CodexWork/scratch/zhiyongli-rebuild-20261127/runtimes/pi")
DEFAULT_MODEL_CONFIG = Path("/Users/garysmini/.codex/private/zhiyongli-review-redesign-20261117/model.json")
EXECUTION_BLOCKED = {
    "needs_receipt_review", "unknown", "provider_failure", "failed_after_known_responses",
    "budget_exhausted", "output_limit", "context_budget_exhausted",
}


class ExecutionSlotBusy(RuntimeError):
    """执行槽被其他客户端占用，没有发送本次请求。"""


@contextmanager
def local_lock(path):
    """同一工作目录的协调器共享OS锁；不根据过期时间猜测模型请求已结束。"""
    path.parent.mkdir(parents=True,exist_ok=True,mode=0o700)
    with path.open('a') as stream:
        try:fcntl.flock(stream.fileno(),fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:raise ExecutionSlotBusy('已有评审协调器占用此执行槽')
        try:yield stream
        finally:fcntl.flock(stream.fileno(),fcntl.LOCK_UN)


def week_window(week_start: str):
    start = date.fromisoformat(week_start)
    if start.weekday() != 0:
        raise ValueError("队列周开始必须是星期一")
    end = start + timedelta(days=7)
    return (start.isoformat() + "T00:00:00+08:00",
            end.isoformat() + "T00:00:00+08:00")


def _json(path):
    return json.loads(Path(path).read_text())


def directory_prefix(row):
    return "user%s-%s" % (row["user_id"], str(row["week_start"]).replace("-", ""))


def continued_directory(directory):
    resumed = directory.with_name(directory.name + "-resume1")
    return resumed if resumed.exists() else directory


def stage_status(directory):
    """读取单个阶段的事实状态，不把目录存在当作成功。"""
    directory = Path(directory)
    if not directory.exists():
        return "not_started"
    if (directory / "review-required.json").exists():
        return "needs_review"
    state_path = directory / "run-state.json"
    if state_path.exists():
        state = _json(state_path)
        if state.get("state") != "completed":
            return str(state.get("state") or "unknown")
    if (directory / "submitted.json").exists():
        return "completed"
    return "prepared"


def row_status(root, row):
    root = Path(root)
    prefix = directory_prefix(row)
    scope = continued_directory(root / (prefix + "-scope"))
    period = continued_directory(root / (prefix + "-period"))
    fact = stage_status(scope)
    fact_review = stage_status(continued_directory(root / (prefix + "-fact-review")))
    period_state = stage_status(period)
    if (root/(prefix+'-dispatch-blocked.json')).exists():
        final='execution_blocked'
    elif period_state == "completed" and (period / "process-report.json").exists():
        final = "completed"
    elif any(state in EXECUTION_BLOCKED for state in (fact, fact_review, period_state)):
        final = "execution_blocked"
    elif "needs_review" in {fact, fact_review, period_state}:
        final = "needs_review"
    elif fact == "completed":
        final = "fact_completed"
    elif fact != "not_started" or period_state != "not_started":
        final = "in_progress"
    else:
        final = "planned"
    return dict(state=final, fact=fact, fact_review=fact_review, period=period_state,
                scope=str(scope), period_directory=str(period))


class ReplayScheduler:
    def __init__(self, root, *, timeline, source, queue, model_config=DEFAULT_MODEL_CONFIG,
                 runtime=DEFAULT_RUNTIME, repository=None, max_candidate_chars=100_000,rule_id=RULE_ID):
        self.root = Path(root).resolve()
        self.timeline = Path(timeline).resolve()
        self.source = Path(source).resolve()
        self.queue_path = Path(queue).resolve()
        self.model_config = Path(model_config).resolve()
        self.runtime = Path(runtime).resolve()
        self.repository = Path(repository or Path(__file__).resolve().parents[3]).resolve()
        self.max_candidate_chars = max_candidate_chars
        rubric(rule_id);self.rule_id=rule_id
        self.data = _json(self.queue_path)
        if self.data.get("version") is None or not isinstance(self.data.get("queue"), list):
            raise ValueError("回放队列格式不符")
        config = _json(self.model_config)
        if config.get("model") != MODEL:
            raise ValueError("调度器只接受固定评审模型")
        if not self.timeline.exists() or not self.source.exists() or not self.runtime.exists():
            raise ValueError("冻结来源、时间线或 Pi 运行时不存在")

    @property
    def rows(self):
        return sorted(self.data["queue"], key=lambda row: row.get("rank", 10 ** 9))

    def plan(self, *, include_long_tail=False):
        result = []
        for row in self.rows:
            current = row_status(self.root, row)
            eligible = current["state"] == "planned"
            if row.get("priority") == "long_tail" and not include_long_tail:
                eligible = False
            if int(row.get("candidate_chars", 0)) > self.max_candidate_chars:
                eligible = False
            result.append({
                "rank": row.get("rank"), "user_id": row["user_id"],
                "week_start": row["week_start"], "priority": row.get("priority"),
                "candidate_chars": row.get("candidate_chars", 0),
                "eligible": eligible, **current,
            })
        return dict(version=VERSION, model=MODEL, rule_id=getattr(self,'rule_id',RULE_ID), queue_sha256=self.data.get("sha256"),
                    max_candidate_chars=self.max_candidate_chars, rows=result,
                    limitations=[
                        "计划读取队列和本地回放目录，不发送模型请求。",
                        "long_tail默认保留，超容量范围必须先分片；待复核和未知阶段不自动重试。",
                    ])

    def _run_command(self, command, *, cwd=None, timeout=3600, log_path=None, pass_fds=()):
        if log_path is None:
            result = subprocess.run(command, cwd=str(cwd or self.repository),pass_fds=pass_fds,
                                    check=False, timeout=timeout,
                                    stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                    text=True)
            output = result.stdout
        else:
            log_path = Path(log_path)
            log_path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            with log_path.open("w", encoding="utf-8") as stream:
                result = subprocess.run(command, cwd=str(cwd or self.repository), check=False,pass_fds=pass_fds,
                                        timeout=timeout, stdout=stream, stderr=subprocess.STDOUT,
                                        text=True)
            output = log_path.read_text(encoding="utf-8")
        if result.returncode != 0:
            raise RuntimeError("执行失败：%s\n%s" % (" ".join(map(str, command)), output[-4000:]))
        return output

    def _freeze(self, row):
        start, end = week_window(row["week_start"])
        prefix = directory_prefix(row)
        scope = self.root / (prefix + "-scope")
        period = self.root / (prefix + "-period")
        if not scope.exists():
            freeze_period(self.timeline, self.source, scope, int(row["user_id"]), start, end, [179, 230], interaction_policy=INTERACTION_POLICY)
        if not period.exists():
            freeze_period(self.timeline, self.source, period, int(row["user_id"]), start, end, [179, 230], interaction_policy=INTERACTION_POLICY)
        return scope, period

    def _budget(self, scope, row):
        """按冻结候选规模写入一次性事实阶段预算，避免长材料被默认18次截断。"""
        target = Path(scope) / "execution-budget.json"
        if target.exists():
            return
        chars = max(0, int(row.get("candidate_chars", 0)))
        # 每约4K候选字符预留一次分页/保存往返；总上限遵守当前合同100次。
        maximum = min(96, max(48, 12 + math.ceil(chars / 4000)))
        save(target, dict(case_id=_json(Path(scope) / "manifest.json")["case_id"],
                          phase="process_evidence", max_requests=maximum,
                          reason="调度器按冻结候选字符规模预留事实分页预算；未知或失败不自动续跑。"))

    def _probe(self, directory, contract):
        runner = self.repository / "tools/zhiyongli/rebuild/pi_probe.mjs"
        command = [os.environ.get('ZHIYONGLI_NODE') or shutil.which('node') or 'node', str(runner), "--runtime", str(self.runtime),
                   "--model-config", str(self.model_config), "--output", str(directory),
                   "--contract", str(self.repository / "tools/zhiyongli/rebuild" / contract)]
        with local_lock(getattr(self,'model_slot_lock',self.root.parent/'control/model-slot.lock')) as slot:
            # 由模型进程共同持锁；协调器异常退出时，仍存活的子进程继续占用执行槽。
            self._run_command(command, log_path=Path(directory) / "scheduler-launch.log",pass_fds=(slot.fileno(),))
        ledger = audit(directory)
        if not ledger["ready_for_semantic_review"]:
            raise RuntimeError("阶段回执未达到可供语义审查状态")

    def _prepare_period(self,period,scope,review):
        rule=getattr(self,'rule_id',RULE_ID)
        options=dict(source_complete=True,fact_review_directories=[review],sequential_items=True)
        if rule==ASPECT_CANDIDATE:options['next_item_in_receipt']=True
        prepare_period(period,[scope],rule,**options)

    def _source_plan(self,scope,base):
        return active_source_plan(scope) or active_source_plan(base)

    def _shard_action(self,plan):
        """已完成片先复查；失败留在本片，不阻止其余片获得下一轮机会。"""
        entries=read_source_shard_plan(plan)['shards']
        for entry in entries:
            fact=continued_directory(Path(entry['directory']))
            review=continued_directory(Path(entry['directory']).with_name(Path(entry['directory']).name+'-fact-review'))
            if stage_status(fact)=='completed' and stage_status(review) in {'not_started','prepared'}:
                return dict(kind='shard_review',fact_directory=str(fact),review_directory=str(review))
        if any(stage_status(continued_directory(Path(entry['directory']))) in {'not_started','prepared'} for entry in entries):
            return dict(kind='source_shard')
        if entries and all(stage_status(continued_directory(Path(entry['directory'])))=='completed' and
                stage_status(continued_directory(Path(entry['directory']).with_name(Path(entry['directory']).name+'-fact-review')))=='completed'
                for entry in entries):
            return dict(kind='period_from_shards')
        return None

    def _shard_progress(self,plan):
        value=read_source_shard_plan(plan);entries=value['shards'];facts=Counter();reviews=Counter();pending=0
        for entry in entries:
            directory=Path(entry['directory'])
            fact_state=stage_status(continued_directory(directory))
            review_state=stage_status(continued_directory(directory.with_name(directory.name+'-fact-review')))
            facts[fact_state]+=1;reviews[review_state]+=1
            pending+=fact_state=='completed' and review_state in {'not_started','prepared'}
        return dict(planned=len(entries),facts=dict(facts),reviews=dict(reviews),ready_for_review=pending,
                    source_plan_sha256=value['sha256'],
                    limitation='分片状态，不代表整周质量通过；未决与失败保留在原分片。')

    def _prepare_sharded_period(self,period,plan,groups=None):
        entries=read_source_shard_plan(plan)['shards']
        facts=[continued_directory(Path(entry['directory'])) for entry in entries]
        reviews=[continued_directory(Path(entry['directory']).with_name(Path(entry['directory']).name+'-fact-review')) for entry in entries]
        options=dict(source_complete=True,fact_review_directories=reviews,sequential_items=True)
        if len(entries)>1:
            if groups is None:raise ValueError('多来源片段须先核对目标连续性，不能把分片当作不同任务')
            options['task_group_directory']=groups
        rule=getattr(self,'rule_id',RULE_ID)
        if rule==ASPECT_CANDIDATE:options['next_item_in_receipt']=True
        value=prepare_period(period,facts,rule,**options)
        if not value['coverage']['all_facts_ready']:
            raise ValueError('来源计划未覆盖完整周期，未发送综合模型请求')
        if value['coverage']['requires_sharding']:
            raise ValueError('整周事实摘要超过周期容量，须另做有界综合，未发送模型请求')

    def execute_row(self, row):
        current = row_status(self.root, row)
        if current["state"] != "planned":
            raise ValueError("该范围当前状态为%s，调度器不自动重试或覆盖" % current["state"])
        scope, period = self._freeze(row)
        self._budget(scope, row)
        scope = self._probe_with_resume(scope, "evidence_contract.cjs")
        review = self.root / (directory_prefix(row) + "-fact-review")
        review.mkdir(mode=0o700, exist_ok=False)
        shutil.copyfile(scope / "manifest.json", review / "manifest.json")
        prepare_review(scope, review,task_fields=True)
        review = self._probe_with_resume(review, "review_contract.cjs")
        self._prepare_period(period,scope,review)
        period = self._probe_with_resume(period, "period_contract.cjs")
        report = period / "process-report.json"
        self._run_command([sys.executable, "-B", "-m", "tools.zhiyongli.rebuild.report",
                           "--directory", str(period), "--output", str(report)])
        self._run_command(["/usr/local/bin/node", str(self.repository / "tools/zhiyongli/rebuild/preview.mjs"),
                           "--report", str(report), "--output", str(period / "process-report.html")])
        return row_status(self.root, row)

    def _probe_with_resume(self, directory, contract):
        try:
            self._probe(directory, contract)
            return directory
        except ExecutionSlotBusy:
            raise
        except RuntimeError:
            if stage_status(directory) != "context_budget_exhausted":
                raise
            resumed = directory.with_name(directory.name + "-resume1")
            prepare_resume(directory, resumed, "在发送前到达上下文边界；继承检查点和原累计预算，仅续跑剩余内容一次。")
            self._probe(resumed, contract)
            return resumed

    def update_queue(self, row):
        for current in self.data["queue"]:
            if current["queue_id"] != row["queue_id"]:
                continue
            status = row_status(self.root, current)
            if status["fact"] == "completed": current["fact_phase"] = "completed"
            current["fact_review_phase"] = status["fact_review"]
            if status["period"] == "completed": current["period_phase"] = "completed"
            if status["state"] == "completed":
                current["state"] = "completed"
                report = Path(status["period_directory"]) / "process-report.json"
                if report.exists() and _json(report).get("calculation", {}).get("status") == "observation_only":
                    current["weekly_score_status"] = "observation_only"
            break
        summary = self.data.setdefault("summary", {})
        summary["fact_completed_count"] = sum(r.get("fact_phase") == "completed" for r in self.data["queue"])
        summary["period_completed_count"] = sum(r.get("period_phase") == "completed" for r in self.data["queue"])
        summary["completed_count"] = sum(r.get("state") == "completed" for r in self.data["queue"])
        summary["observation_only_count"] = sum(r.get("weekly_score_status") == "observation_only" for r in self.data["queue"])
        self.data["sha256"] = digest({key: value for key, value in self.data.items() if key != "sha256"})
        save(self.queue_path, self.data)

    def sync_queue(self):
        """只把已有目录的确定状态回写队列，不发送模型请求。"""
        for row in self.data["queue"]:
            status = row_status(self.root, row)
            source_plan=self._source_plan(Path(status['scope']),self.root/(directory_prefix(row)+'-scope'))
            if source_plan:row['source_shard_progress']=self._shard_progress(source_plan)
            if status["fact"] == "completed":
                row["fact_phase"] = "completed"
            row["fact_review_phase"] = status["fact_review"]
            if status["period"] == "completed":
                row["period_phase"] = "completed"
            if status["state"] == "completed":
                row["state"] = "completed"
                report = Path(status["period_directory"]) / "process-report.json"
                if report.exists() and _json(report).get("calculation", {}).get("status") == "observation_only":
                    row["weekly_score_status"] = "observation_only"
            elif status["state"] == "needs_review":
                row["state"] = "needs_review"
            elif status["state"] == "execution_blocked":
                row["state"] = "execution_blocked"
            elif status['state'] in {'in_progress','fact_completed'}:
                row['state']=status['state']
        summary = self.data.setdefault("summary", {})
        summary["fact_completed_count"] = sum(r.get("fact_phase") == "completed" for r in self.data["queue"])
        summary["period_completed_count"] = sum(r.get("period_phase") == "completed" for r in self.data["queue"])
        summary["completed_count"] = sum(r.get("state") == "completed" for r in self.data["queue"])
        summary["needs_review_count"] = sum(r.get("state") == "needs_review" for r in self.data["queue"])
        summary["execution_blocked_count"] = sum(r.get("state") == "execution_blocked" for r in self.data["queue"])
        summary["observation_only_count"] = sum(r.get("weekly_score_status") == "observation_only" for r in self.data["queue"])
        summary['planned_count']=sum(r.get('state')=='planned' for r in self.data['queue'])
        summary['in_progress_count']=sum(r.get('state') in {'in_progress','fact_completed'} for r in self.data['queue'])
        shards=[row['source_shard_progress'] for row in self.data['queue'] if row.get('source_shard_progress')]
        summary['source_shards_planned_count']=sum(row['planned'] for row in shards)
        summary['source_shard_facts_completed_count']=sum(row['facts'].get('completed',0) for row in shards)
        summary['source_shard_needs_review_count']=sum(row['facts'].get('needs_review',0)+row['reviews'].get('needs_review',0) for row in shards)
        summary['source_shard_execution_blocked_count']=sum(sum(count for state,count in row['facts'].items() if state in EXECUTION_BLOCKED)
            +sum(count for state,count in row['reviews'].items() if state in EXECUTION_BLOCKED) for row in shards)
        summary['source_shard_reviews_completed_count']=sum(row['reviews'].get('completed',0) for row in shards)
        self.data["sha256"] = digest({key: value for key, value in self.data.items() if key != "sha256"})
        save(self.queue_path, self.data)
        return dict(summary)

    def execute(self, *, limit=1, include_long_tail=False, user_id=None, week_start=None):
        if type(limit) is not int or limit <= 0:
            raise ValueError("执行数量必须为正整数")
        selected = []
        for row in self.rows:
            if user_id is not None and str(row["user_id"]) != str(user_id):
                continue
            if week_start is not None and row["week_start"] != week_start:
                continue
            current = row_status(self.root, row)
            if current["state"] != "planned":
                continue
            if row.get("priority") == "long_tail" and not include_long_tail:
                continue
            if int(row.get("candidate_chars", 0)) > self.max_candidate_chars:
                continue
            selected.append(row)
            if len(selected) >= limit:
                break
        results = []
        for row in selected:
            result = self.execute_row(row)
            self.update_queue(row)
            results.append({"queue_id": row["queue_id"], "user_id": row["user_id"],
                            "week_start": row["week_start"], **result})
        return dict(version=VERSION, executed=len(results), results=results,
                    remaining_planned=sum(row_status(self.root, row)["state"] == "planned" for row in self.rows))

    def _selected_row(self, *, user_id, week_start):
        if user_id is None or week_start is None:
            raise ValueError("分片操作必须明确指定 --user-id 和 --week-start")
        matches = [row for row in self.rows if str(row["user_id"]) == str(user_id)
                   and row["week_start"] == week_start]
        if len(matches) != 1:
            raise ValueError("没有唯一匹配的周-用户队列项")
        return matches[0]

    def fair_plan(self,*,include_long_tail=True):
        actions={}
        for row in sorted(self.rows,key=lambda row:(row['week_start'],row.get('rank',0))):
            prefix=directory_prefix(row)
            if (self.root/(prefix+'-dispatch-blocked.json')).exists():continue
            status=row_status(self.root,row);kind=None;details={}
            scope=Path(status['scope']);period=Path(status['period_directory'])
            review=continued_directory(self.root/(prefix+'-fact-review'))
            if status['state']=='completed':continue
            if status['period'] in EXECUTION_BLOCKED|{'needs_review'} or status['fact_review'] in EXECUTION_BLOCKED|{'needs_review'}:continue
            source_plan=self._source_plan(scope,self.root/(prefix+'-scope'))
            if status['period']=='completed':kind='report'
            elif source_plan and include_long_tail:
                details=self._shard_action(source_plan) or {}
                kind=details.pop('kind',None)
                if kind=='period_from_shards' and len(read_source_shard_plan(source_plan)['shards'])>1:
                    group_state=stage_status(continued_directory(self.root/(prefix+'-task-groups')))
                    if group_state in {'not_started','prepared'}:kind='task_groups'
                    elif group_state!='completed':kind=None
            elif status['fact']=='completed':
                if status['fact_review'] in {'not_started','prepared'}:kind='fact_review'
                elif status['fact_review']=='completed':
                    if status['period'] in {'not_started','prepared'}:kind='period'
                    elif status['period']=='completed':kind='report'
            elif status['fact'] in {'not_started','prepared','budget_exhausted','context_budget_exhausted'}:
                sharded=int(row.get('candidate_chars',0))>self.max_candidate_chars or row.get('priority')=='long_tail' or status['fact'] in EXECUTION_BLOCKED
                if not sharded:kind='facts'
                elif include_long_tail:
                    base=self.root/(prefix+'-scope')
                    plan=self._source_plan(scope,base)
                    if plan is None or any(stage_status(continued_directory(Path(s['directory'])))=='prepared' for s in read_source_shard_plan(plan)['shards']):
                        kind='source_shard'
            user=str(row['user_id'])
            if kind and user not in actions:actions[user]=dict(kind=kind,user_id=user,week_start=row['week_start'],queue_id=row['queue_id'],**details)
        users=sorted(actions,key=lambda key:(0,int(key)) if key.isdecimal() else (1,key))
        cursor=self.data.get('dispatch_cursor_user')
        if cursor in users:
            index=users.index(cursor)+1;users=users[index:]+users[:index]
        return dict(actions=[actions[user] for user in users],active_model_clients_limit=1,
                    limitation='每人每轮一个阶段或来源分片；仅控制本工作目录的本机客户端，不证明服务端全局并发或Linux容量。')

    def execute_quantum(self,*,include_long_tail=True):
        """每次只推进一个阶段/来源分片；失败记录后让其他用户继续，不隐式重跑。"""
        with local_lock(self.root.parent/'control/dispatch.lock'):
            self.data=_json(self.queue_path)
            actions=self.fair_plan(include_long_tail=include_long_tail)['actions']
            if not actions:return dict(executed=0,reason='没有可安全推进的阶段')
            action=actions[0];row=self._selected_row(user_id=action['user_id'],week_start=action['week_start'])
            began=time.monotonic();error=None
            try:
                scope,period=self._freeze(row);scope=continued_directory(scope);period=continued_directory(period)
                review=continued_directory(self.root/(directory_prefix(row)+'-fact-review'))
                if action['kind']=='facts':
                    self._budget(scope,row);self._probe_with_resume(scope,'evidence_contract.cjs')
                elif action['kind']=='source_shard':
                    self.execute_shards(user_id=action['user_id'],week_start=action['week_start'],limit=1)
                elif action['kind']=='shard_review':
                    fact=Path(action['fact_directory']);review=Path(action['review_directory'])
                    review.mkdir(exist_ok=True,mode=0o700)
                    if not (review/'manifest.json').exists():shutil.copyfile(fact/'manifest.json',review/'manifest.json')
                    if not (review/'review-packet.json').exists():prepare_review(fact,review,task_fields=True)
                    self._probe_with_resume(review,'review_contract.cjs')
                elif action['kind']=='period_from_shards':
                    groups=continued_directory(self.root/(directory_prefix(row)+'-task-groups'))
                    self._prepare_sharded_period(period,self._source_plan(scope,self.root/(directory_prefix(row)+'-scope')),groups)
                    self._probe_with_resume(period,'period_contract.cjs')
                elif action['kind']=='task_groups':
                    groups=self.root/(directory_prefix(row)+'-task-groups')
                    plan=self._source_plan(scope,self.root/(directory_prefix(row)+'-scope'))
                    facts=[continued_directory(Path(entry['directory'])) for entry in read_source_shard_plan(plan)['shards']]
                    if not (groups/'task-groups-packet.json').exists():prepare_task_groups(period,facts,groups)
                    self._probe_with_resume(groups,'task_groups_contract.cjs')
                elif action['kind']=='fact_review':
                    review.mkdir(exist_ok=True,mode=0o700)
                    if not (review/'manifest.json').exists():shutil.copyfile(scope/'manifest.json',review/'manifest.json')
                    if not (review/'review-packet.json').exists():prepare_review(scope,review,task_fields=True)
                    self._probe_with_resume(review,'review_contract.cjs')
                elif action['kind']=='period':
                    self._prepare_period(period,scope,review);self._probe_with_resume(period,'period_contract.cjs')
                else:
                    report=period/'process-report.json'
                    self._run_command([sys.executable,'-B','-m','tools.zhiyongli.rebuild.report','--directory',str(period),'--output',str(report)])
                    self._run_command(['/usr/local/bin/node',str(self.repository/'tools/zhiyongli/rebuild/preview.mjs'),
                        '--report',str(report),'--output',str(period/'process-report.html')])
            except ExecutionSlotBusy:
                return dict(executed=0,action=action,state='waiting_for_local_slot')
            except (RuntimeError,ValueError,OSError) as failure:
                error=type(failure).__name__
                shard_plan=self._source_plan(Path(row_status(self.root,row)['scope']),self.root/(directory_prefix(row)+'-scope'))
                if action['kind'] not in {'source_shard','shard_review'} or shard_plan is None:
                    save(self.root/(directory_prefix(row)+'-dispatch-blocked.json'),dict(action=action,error_type=error,
                        reason='本阶段已停止，先核对原目录的终态、失败与回执；不自动重发。'))
            self.data['dispatch_cursor_user']=str(row['user_id'])
            counts=self.data.setdefault('dispatch_quanta_by_user',{});counts[str(row['user_id'])]=counts.get(str(row['user_id']),0)+1
            self.sync_queue()
            event=dict(action=action,elapsed_seconds=round(time.monotonic()-began,3),error_type=error,state=row_status(self.root,row)['state'])
            with (self.root.parent/'control/dispatches.ndjson').open('a') as stream:stream.write(json.dumps(event,ensure_ascii=False)+'\n')
            return dict(executed=1,**event)

    def plan_shards(self, *, user_id, week_start, max_chars=80_000, max_groups=16):
        row = self._selected_row(user_id=user_id, week_start=week_start)
        status = row_status(self.root, row)
        if status["fact"] == "completed":
            raise ValueError("事实阶段已经完成，不能把已完成范围重新规划为来源分片")
        scope = Path(status["scope"])
        if not scope.exists():
            raise ValueError("来源范围尚未冻结，不能规划分片")
        previous=self._source_plan(scope,self.root/(directory_prefix(row)+'-scope'))
        inherited=[]
        if previous:
            old=read_source_shard_plan(previous)
            if old['version']==SOURCE_PLAN_VERSION:return old
            scope=Path(old['parent_scope'])
            for entry in old['shards']:
                directory=continued_directory(Path(entry['directory']))
                state=stage_status(directory)
                if state in {'requesting','preparing'}:raise ValueError('旧分片尚无终态，不能在执行期间更换来源计划')
                if state not in {'not_started','prepared'}:inherited.append(dict(entry))
        target=scope/'input-shards-v2'
        value=plan_source_shards(scope,target,max_chars=max_chars,max_groups=max_groups,
                                 capacity_basis='candidate_inputs',inherited=inherited)
        save(scope/'active-source-plan.json',dict(version=SOURCE_PLAN_VERSION,path='input-shards-v2/shard-plan.json',sha256=value['sha256']))
        return value

    def execute_shards(self, *, user_id, week_start, limit=1, max_chars=80_000, max_groups=16):
        if type(limit) is not int or limit <= 0:
            raise ValueError("分片执行数量必须为正整数")
        row = self._selected_row(user_id=user_id, week_start=week_start)
        status = row_status(self.root, row)
        if status["fact"] == "completed":
            raise ValueError("事实阶段已经完成，不能重复执行分片")
        plan = self.plan_shards(user_id=user_id, week_start=week_start,
                                max_chars=max_chars, max_groups=max_groups)
        results = []
        for shard in plan["shards"]:
            if len(results) >= limit:
                break
            directory = Path(shard["directory"])
            current = stage_status(directory)
            if current not in {'not_started','prepared'}:
                continue
            self._budget(directory, {"candidate_chars": shard.get('candidate_chars',shard["chars"])})
            self._probe(directory, "evidence_contract.cjs")
            results.append({"shard_id": shard["shard_id"], "state": stage_status(directory),
                            "directory": str(directory)})
        remaining = sum(stage_status(Path(shard["directory"])) in {"not_started", "prepared"}
                        for shard in plan["shards"])
        return dict(version=VERSION, parent_queue_id=row["queue_id"], shards=len(plan["shards"]),
                    executed=len(results), results=results, remaining=remaining,
                    limitation="分片事实完成后仍需将所有事实候选绑定到周期分片并做整周综合；当前不更新父周为完成。")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--timeline", type=Path, required=True)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--queue", type=Path, required=True)
    parser.add_argument("--model-config", type=Path, default=DEFAULT_MODEL_CONFIG)
    parser.add_argument("--runtime", type=Path, default=DEFAULT_RUNTIME)
    parser.add_argument("--max-candidate-chars", type=int, default=100_000)
    parser.add_argument("--plan", action="store_true")
    parser.add_argument("--sync", action="store_true")
    parser.add_argument("--execute", action="store_true")
    parser.add_argument("--shard-plan", action="store_true")
    parser.add_argument("--execute-shards", action="store_true")
    parser.add_argument('--fair-plan',action='store_true')
    parser.add_argument('--quantum',action='store_true')
    parser.add_argument('--rule-id',default=RULE_ID)
    parser.add_argument("--limit", type=int, default=1)
    parser.add_argument("--include-long-tail", action="store_true")
    parser.add_argument("--user-id")
    parser.add_argument("--week-start")
    args = parser.parse_args()
    modes = [args.plan, args.sync, args.execute, args.shard_plan, args.execute_shards,args.fair_plan,args.quantum]
    if sum(modes) != 1:
        parser.error("必须且只能指定一种计划、同步、整周执行或分片操作")
    scheduler = ReplayScheduler(args.root, timeline=args.timeline, source=args.source,
                                queue=args.queue, model_config=args.model_config,
                                runtime=args.runtime, max_candidate_chars=args.max_candidate_chars,rule_id=args.rule_id)
    if args.fair_plan:result=scheduler.fair_plan(include_long_tail=args.include_long_tail)
    elif args.quantum:result=scheduler.execute_quantum(include_long_tail=args.include_long_tail)
    elif args.plan:
        result = scheduler.plan(include_long_tail=args.include_long_tail)
    elif args.sync:
        result = scheduler.sync_queue()
    elif args.shard_plan:
        result = scheduler.plan_shards(user_id=args.user_id, week_start=args.week_start)
    elif args.execute_shards:
        result = scheduler.execute_shards(user_id=args.user_id, week_start=args.week_start,
                                          limit=args.limit)
    else:
        result = scheduler.execute(limit=args.limit, include_long_tail=args.include_long_tail,
                                   user_id=args.user_id, week_start=args.week_start)
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()

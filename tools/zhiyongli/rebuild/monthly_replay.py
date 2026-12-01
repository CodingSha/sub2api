"""核对整月来源与可复用周事实，不要求先生成完整周总分。"""
import json
from pathlib import Path

from .analysis import validate
from .evidence import Evidence,freeze_period,INTERACTION_POLICY,source_contract_compatibility
from .execution import audit
from .inventory import save
from .replay_scheduler import continued_directory,directory_prefix,stage_status,week_window
from .review import read_packet
from .scores import monthly_assessment
from .source_sharding import read_plan,active_plan
from .timeline import digest


VERSION='zhiyongli-monthly-evidence-plan-20261129.1'


def preflight(scope,candidates):
    """复用边界以来源集合和候选摘要为准，不以周分存在或目录存在代替。"""
    evidence=Evidence(scope);seen=set();reviewed=set();rows=[]
    try:
        period=evidence.manifest['period']
        monthly_assessment([],period['start'][:10],period['end'][:10],source_complete=False)
        desired=set(evidence.allowed)
        for entry in candidates:
            parent=Path(entry['facts']);row=dict(facts=str(parent),review=entry.get('review'),state='facts_pending')
            rows.append(row)
            if stage_status(parent)!='completed':continue
            ledger=audit(parent)
            if not ledger['ready_for_semantic_review']:row['state']='execution_pending';continue
            original=Evidence(parent)
            try:
                ids=set(original.allowed)
                if ids-desired:row['state']='month_fragment_required';continue
                if original.manifest['timeline']!=evidence.manifest['timeline']:
                    raise ValueError('月评事实来自其他时间线')
                if original.manifest.get('interaction_policy')!=evidence.manifest.get('interaction_policy'):
                    try:row['source_equivalence']=source_contract_compatibility(original,evidence)
                    except ValueError:row['state']='source_contract_mismatch';continue
                if ids&seen:raise ValueError('月内事实重复覆盖同一来源，不能混用原候选和修订版本')
                candidate=json.loads((parent/'submitted.json').read_text())
                validate(candidate,original)
                if candidate['judgments']:raise ValueError('月评复用事实，不接收周评分代替事实')
                seen|=ids;row.update(state='fact_review_pending',records=len(ids),candidate_sha256=digest(candidate))
                review=Path(entry['review']) if entry.get('review') else None
                if review is None or stage_status(review)!='completed':continue
                checked=audit(review);packet=read_packet(review)
                result=json.loads((review/'submitted.json').read_text())
                if not checked['ready_for_semantic_review'] or packet['candidate_sha256']!=digest(candidate) or result['candidate_sha256']!=digest(candidate):
                    raise ValueError('月评事实复查没有绑定当前候选')
                reviewed|=ids;row.update(state='ready',review_sha256=digest(result),
                    review_issues=sum(finding['status']!='supported' for finding in result['findings']))
            finally:original.close()
        value=dict(version=VERSION,user_id=str(evidence.manifest['user_id']),case_id=evidence.manifest['case_id'],
            directory=str(Path(scope).resolve()),period=period,interaction_policy=evidence.manifest.get('interaction_policy'),
            candidates=rows,coverage=dict(frozen_records=len(desired),fact_records=len(seen),reviewed_records=len(reviewed),
                missing_fact_records=len(desired-seen),pending_review_records=len(seen-reviewed)),
            ready_to_prepare=seen==desired and reviewed==desired and all(row['state']=='ready' for row in rows),
            qualification='four_dimensions_observed',
            limitation='仅核对整月事实与复查覆盖，不证明月评分、语义质量或评级资格；无周总分不阻止事实复用。')
        value['sha256']=digest(value);return value
    finally:evidence.close()


def build(root,*,timeline,source,queue,cohort_root,month_start,month_end,excluded_service_key_ids,
          overrides=None,policy_by_user=None):
    """为同一冻结导出中的16人生成逐人的真实来源缺口，不发送模型请求。"""
    monthly_assessment([],month_start,month_end,source_complete=False)
    rows=json.loads(Path(queue).read_text())['queue'];root=Path(root);cohort_root=Path(cohort_root)
    overrides=overrides or {};policy_by_user=policy_by_user or {};users=[]
    for user in sorted({str(row['user_id']) for row in rows},key=int):
        directory=root/('user'+user);policy=policy_by_user.get(user,INTERACTION_POLICY)
        start,end=month_start+'T00:00:00+08:00',month_end+'T00:00:00+08:00'
        if not directory.exists():freeze_period(Path(timeline),Path(source),directory,user,start,end,excluded_service_key_ids,interaction_policy=policy)
        e=Evidence(directory)
        try:
            if e.manifest['period']['start']!=start or e.manifest['period']['end']!=end or e.manifest.get('interaction_policy')!=policy:
                raise ValueError('已冻结月来源与本次范围或来源合同不符')
        finally:e.close()
        candidates=[]
        for row in sorted((row for row in rows if str(row['user_id'])==user),key=lambda row:row['week_start']):
            if row['week_start']>=month_end or week_window(row['week_start'])[1][:10]<=month_start:continue
            key=(user,row['week_start'])
            if key in overrides:candidates.append(overrides[key]);continue
            base=cohort_root/(directory_prefix(row)+'-scope');fact=continued_directory(base)
            if stage_status(fact)=='completed':
                review=continued_directory(cohort_root/(directory_prefix(row)+'-fact-review'))
                candidates.append(dict(facts=str(fact),review=str(review) if review.exists() else None))
            else:
                plan=active_plan(fact) or active_plan(base)
                if plan:
                    for shard in read_plan(plan)['shards']:
                        original=Path(shard['directory']);review=continued_directory(original.with_name(original.name+'-fact-review'))
                        candidates.append(dict(facts=str(continued_directory(original)),review=str(review) if review.exists() else None))
                else:candidates.append(dict(facts=str(fact),review=None))
        result=preflight(directory,candidates);save(directory/'monthly-preflight.json',result);users.append(result)
        print(json.dumps(dict(user_id=user,**result['coverage'],ready_to_prepare=result['ready_to_prepare']),ensure_ascii=False),flush=True)
    value=dict(version=VERSION,month_start=month_start,month_end=month_end,users=users,
        qualification='four_dimensions_observed',
        limitation='使用已授权的11月离线导出作为研究全集；不代表生产采集已封口，不因来源缺口补零或生成评级。')
    value['sha256']=digest(value);save(root/'monthly-plan.json',value);return value

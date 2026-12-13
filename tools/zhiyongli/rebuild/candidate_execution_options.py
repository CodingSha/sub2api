"""把已读事实与真实检索回执按原文位置关联，不代替模型判断执行关系。"""
from . import candidate_protocol as protocol


def enabled(version):
    date, revision = version.removeprefix('zhiyongli-evidence-candidate-').split('.')
    return date > '20261210' or date == '20261210' and int(revision) >= 112


def build(directory, evidence, tasks):
    result = {}
    with evidence.citation_validation():
        # 使用原查询及实际交付证明，不能用新造的查询替代原始检索。
        searches = []
        for path in sorted((directory / 'reads').glob('candidate-execution-search-*.json')):
            proof = protocol.load(path)
            if evidence._exposed(proof['result_sha256']):
                searches.append((path.name, protocol.execution_search(directory, evidence, path.name)))
        for task_id, task in sorted(tasks.items()):
            facts = {}
            for fact in task['process']:
                if fact['subject'] != 'tool_feedback' or fact['evidence_stage'] != 'agent_execution':
                    continue
                aliases = set()
                for ref in fact['refs']:
                    citation = evidence.cite(ref)
                    header = evidence._header(evidence._row(citation['event_id']))
                    if header['kind'] == 'tool_result' and not header.get('context_only', False):
                        aliases.add(citation['record_alias'])
                if aliases:
                    facts[fact['id']] = aliases
            options = []
            for name, proof in searches:
                hits = {evidence.reverse.get(row['event_id'], row['event_id'])
                        for row in proof['result']['records']}
                matching = sorted(key for key, aliases in facts.items() if aliases & hits)
                if matching:
                    options.append(dict(execution_search_receipt=protocol.receipt_handle(name),
                                        fact_ids=matching[:12], total_matching_facts=len(matching),
                                        fact_ids_preview_only=len(matching) > 12))
            # 只按精确匹配数量组织目录，不按数量推断任务成功或证据质量。
            options.sort(key=lambda row: (-row['total_matching_facts'], row['execution_search_receipt']))
            result[task_id] = dict(options=options[:3], total_options=len(options),
                                   preview_only=len(options) > 3,
                                   qualifying_tool_fact_ids=sorted(facts)[:12],
                                   total_qualifying_tool_facts=len(facts), facts_preview_only=len(facts) > 12)
    return result

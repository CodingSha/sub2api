"""仅生成独立Go复算输入，不生成正式报告或授予生产导入资格。"""
import argparse
from copy import deepcopy
import json
from pathlib import Path
import re

from .rebuild.backend_bundle import convert
from .rebuild.formal import VERSION as FORMAL_VERSION
from .rebuild.publication_view import publication_report
from .rebuild.timeline import digest
from .rebuild.inventory import save


def bundle(report, *, user_email):
    version=report.get('version','')
    if (not re.fullmatch(r'zhiyongli-evidence-candidate-\d{8}\.\d+',version)
            or report.get('status')!='research_candidate'
            or report.get('candidate_protocol',{}).get('production_import_allowed') is not False
            or report.get('sha256')!=digest({k:v for k,v in report.items() if k!='sha256'})):
        raise ValueError('只接受摘要完整且明确禁止生产导入的研究候选')
    published=publication_report(report)
    # 复用现有展示字段投影；临时类型只存在内存中，返回值保留真实候选身份及原文证明。
    projection=deepcopy(published);projection['version']=FORMAL_VERSION
    projection.pop('sha256');projection['sha256']=digest(projection)
    result=convert(projection,user_email=user_email)
    result['process_report']=published
    result['policy_versions'].update(scale=version,rules=version,rating='research_candidate')
    return dict(schema_version=1,source_name='local-candidate-calculation-verification',reports=[result])


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--report',type=Path,required=True)
    parser.add_argument('--user-email',required=True)
    parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args()
    if args.output.exists():raise ValueError('不覆盖已有独立复算输入')
    value=bundle(json.loads(args.report.read_text()),user_email=args.user_email)
    save(args.output,value)
    print(json.dumps(dict(reports=1,production_import_allowed=False)))


if __name__=='__main__':main()

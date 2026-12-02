"""作者工具入口：audit/validate/calculate；无模型调用和生产副作用。"""
import argparse
import json
from pathlib import Path
from .author import audit_workspace,verify_examples
from .contract import load,validate
from .calculator import calculate


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('operation',choices=['audit','validate','calculate','register'])
    parser.add_argument('path',type=Path)
    parser.add_argument('--judgments',type=Path)
    parser.add_argument('--output',type=Path)
    parser.add_argument('--ready',action='store_true')
    parser.add_argument('--month',action='store_true')
    args=parser.parse_args()
    try:
        if args.operation=='audit':result=audit_workspace(args.path)
        else:
            plan=load(args.path,ready=args.ready or args.operation=='register')
            if args.operation=='register':
                if args.output is None:raise ValueError('register须明确提供登记目录--output')
                from .contract import digest,identity
                verify_examples(args.path if args.path.is_dir() else args.path.parent)
                args.output.mkdir(parents=True,exist_ok=True)
                target=args.output/(digest(identity(plan))+'.json')
                if target.exists() and load(target,ready=True)!=plan:raise ValueError('同身份已登记不同正文，须升级版本')
                if not target.exists():
                    with target.open('x') as stream:stream.write(json.dumps(plan,ensure_ascii=False,indent=2))
                result=dict(registered=True,rule_id=identity(plan),sha256=digest(plan),path=str(target))
                args.output=None
            elif args.operation=='validate':
                result=validate(plan,ready=args.ready)
                directory=args.path if args.path.is_dir() else args.path.parent
                result['examples']=verify_examples(directory)
            else:
                if args.judgments is None:raise ValueError('calculate须提供judgments文件')
                result=calculate(plan,json.loads(args.judgments.read_text()),is_month=args.month)
        if args.output:
            args.output.parent.mkdir(parents=True,exist_ok=True)
            args.output.write_text(json.dumps(result,ensure_ascii=False,indent=2))
        print(json.dumps(result,ensure_ascii=False))
    except (ValueError,KeyError,TypeError,OSError) as error:
        parser.exit(2,str(error)+'\n')


if __name__=='__main__':main()

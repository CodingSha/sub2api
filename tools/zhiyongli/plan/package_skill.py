"""将Skill与同一份标准库方案工具打包，保证离开源码仓库仍可使用。"""
import argparse
from pathlib import Path
import shutil
import tempfile
import zipfile


def package(output):
    repository=Path(__file__).resolve().parents[3]
    source=repository/'skills/zhiyongli-review-plan';output=Path(output).resolve()
    output.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='plan-skill-') as temporary:
        skill=Path(temporary)/source.name
        shutil.copytree(source,skill,ignore=shutil.ignore_patterns('__pycache__','*.pyc'))
        runtime=skill/'scripts/planlib';runtime.mkdir()
        for path in Path(__file__).parent.glob('*.py'):
            if path.name.startswith('test_') or path.name in {'package_skill.py','runtime.py'}:continue
            shutil.copy2(path,runtime/path.name)
        shutil.copy2(repository/'docs/ZHIYONGLI_PLAN_CONTRACT.md',skill/'references/contract.md')
        shutil.copytree(Path(__file__).parent/'examples/independent-four',skill/'references/example',dirs_exist_ok=True)
        with zipfile.ZipFile(output,'w',zipfile.ZIP_DEFLATED) as archive:
            for path in sorted(skill.rglob('*')):
                if path.is_file():archive.write(path,path.relative_to(skill.parent))
    return output


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('output',type=Path)
    print(package(parser.parse_args().output))

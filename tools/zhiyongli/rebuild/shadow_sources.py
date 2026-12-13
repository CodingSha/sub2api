"""接收生产冻结来源的只读副本；只在本机新目录重定位，不接生产任务。"""
import argparse
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import re
import shutil
import sqlite3
import tarfile

from .candidate_run import validate_output
from .evidence import Evidence
from .inventory import save
from .projection import FORMAT, stable_stat
from .timeline import digest


FILES = {'manifest.json', 'indexed/timeline.sqlite', 'indexed/base-timeline.sqlite',
         'report.json', 'quality-rule.json', 'job.json'}


def fingerprint(path):
    sha = hashlib.sha256()
    with path.open('rb') as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b''):
            sha.update(block)
    return sha.hexdigest()


def unpack(archive_path, output, expected_sha256):
    """归档只允许登记的普通文件，先验完整包摘要，再逐文件校验。"""
    if fingerprint(archive_path) != expected_sha256:
        raise ValueError('来源归档摘要不符或尚未下载完成')
    with tarfile.open(archive_path) as archive:
        receipt = json.load(archive.extractfile('export-receipt.json'))
        job = receipt['job']
        if not isinstance(job, str) or not job.isdigit() or set(receipt['files']) != FILES:
            raise ValueError('来源归档文件清单不符合合同')
        expected = {'export-receipt.json', *(job + '/' + name for name in FILES)}
        members = archive.getmembers()
        if len(members) != len(expected) or {row.name for row in members} != expected or any(not row.isfile() for row in members):
            raise ValueError('来源归档存在未登记文件、链接或重复条目')
        raw = output / 'original'; raw.mkdir(mode=0o700)
        for member in members:
            target = raw / member.name
            target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            with archive.extractfile(member) as source, target.open('xb') as destination:
                shutil.copyfileobj(source, destination, length=1024 * 1024)
            target.chmod(0o600)
    for name, proof in receipt['files'].items():
        path = raw / job / name
        if path.stat().st_size != proof['bytes'] or fingerprint(path) != proof['sha256']:
            raise ValueError('来源文件未通过逐文件摘要校验：' + name)
    return receipt, raw / job


def relocate(original, target, *, archive_sha256, receipt):
    """来源正文保持字节一致；新case_id明确登记路径重定位关系。"""
    manifest = json.loads((original / 'manifest.json').read_text())
    before = deepcopy(manifest)
    identity = dict(manifest); case_id = identity.pop('case_id')
    if digest(identity) != case_id:
        raise ValueError('原冻结来源身份不符')
    target.mkdir(mode=0o700)
    timeline = original / 'indexed/timeline.sqlite'
    with sqlite3.connect(timeline.resolve().as_uri() + '?mode=ro', uri=True) as db:
        stamp = json.loads(db.execute("SELECT value FROM settings WHERE key='identity'").fetchone()[0])
    if stamp.get('format') == FORMAT:
        base = original / 'indexed/base-timeline.sqlite'
        if stamp['base']['sha256'] != fingerprint(base):
            raise ValueError('时间线基础文件与原投影摘要不符')
        copied = target / 'timeline.sqlite'
        shutil.copyfile(timeline, copied)
        stamp['base'].update(path=str(base.resolve()), stat=stable_stat(base))
        with sqlite3.connect(copied) as db:
            db.execute("UPDATE settings SET value=? WHERE key='identity'", (json.dumps(stamp, sort_keys=True),))
        timeline = copied
    manifest.update(timeline=str(timeline.resolve()), source_relocation=dict(
        version='zhiyongli-readonly-relocation-20261206.1', original_case_id=case_id,
        original_manifest_sha256=receipt['files']['manifest.json']['sha256'],
        original_timeline_sha256=receipt['files']['indexed/timeline.sqlite']['sha256'],
        archive_sha256=archive_sha256, record_set_sha256=digest(manifest['records'])))
    manifest.pop('case_id'); manifest['case_id'] = digest(manifest)
    save(target / 'manifest.json', manifest)
    evidence = Evidence(target)
    try:
        for event_id in evidence.allowed:
            if evidence._row(event_id)['user_id'] != manifest['user_id']:
                raise ValueError('来源副本混入其他用户记录')
    finally:
        evidence.close()
    if before != json.loads((original / 'manifest.json').read_text()):
        raise ValueError('原冻结清单在重定位中发生变化')
    return manifest


def import_archive(archive_path, output, expected_sha256):
    archive_path, output = Path(archive_path).resolve(), Path(output).resolve()
    validate_output(output, archive_path)
    output.mkdir(parents=True, mode=0o700)
    receipt, original = unpack(archive_path, output, expected_sha256)
    manifest = relocate(original, output / 'period', archive_sha256=expected_sha256, receipt=receipt)
    result = dict(state='source_copy_verified', records=len(manifest['records']),
                  original_case_id=manifest['source_relocation']['original_case_id'],
                  relocated_case_id=manifest['case_id'], production_source_modified=False,
                  production_model_requests=0, production_import_allowed=False)
    save(output / 'source-copy-receipt.json', result)
    return result


def import_cohort(archive_path, output, expected_sha256, expected_jobs):
    """一次流式接收完整冻结集合，零来源作业与有来源作业分别保留。"""
    archive_path, output = Path(archive_path).resolve(), Path(output).resolve()
    validate_output(output, archive_path)
    if fingerprint(archive_path) != expected_sha256:
        raise ValueError('全量来源归档摘要不符或下载未完成')
    maximum = 3 * 1024 ** 3
    if shutil.disk_usage(output.parent).free < maximum + 1500 * 1024 ** 2:
        raise ValueError('本机空间不足以保留来源副本及必要运行余量')
    output.mkdir(parents=True, mode=0o700)
    raw = output / 'original'; raw.mkdir(mode=0o700)
    seen = set(); total = 0; actual = {}; receipt = None
    allowed = FILES | {'formal-report.json'}
    with tarfile.open(archive_path, mode='r|gz') as archive:
        for member in archive:
            match = re.fullmatch(r'jobs/([0-9]+)/(.+)', member.name)
            if member.name == 'export-receipt.json' and receipt is None and member.isfile():
                if member.size > 2 * 1024 ** 2:
                    raise ValueError('来源总回执超过合同容量')
                receipt = json.load(archive.extractfile(member)); continue
            if not match or match[2] not in allowed or not member.isfile() or member.name in seen:
                raise ValueError('全量来源归档存在未登记文件、链接或重复条目')
            total += member.size
            if total > maximum or len(seen) >= expected_jobs * len(allowed):
                raise ValueError('全量来源归档超过已盘点范围')
            seen.add(member.name); target = raw / member.name
            target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            sha = hashlib.sha256()
            with archive.extractfile(member) as source, target.open('xb') as destination:
                for block in iter(lambda: source.read(1024 * 1024), b''):
                    sha.update(block); destination.write(block)
            target.chmod(0o600)
            actual.setdefault(match[1], {})[match[2]] = dict(sha256=sha.hexdigest(), bytes=member.size)
    if not receipt or receipt.get('kind') != 'read_only_week_source_copy' or set(actual) != set(receipt['jobs']) or len(actual) != expected_jobs:
        raise ValueError('全量来源回执、作业数或文件集合不完整')
    required = {'manifest.json', 'indexed/timeline.sqlite', 'indexed/base-timeline.sqlite', 'job.json'}
    for job, proofs in receipt['jobs'].items():
        if set(proofs['files']) != set(actual[job]) or not required <= set(actual[job]):
            raise ValueError('作业来源文件集合不完整')
        for name, proof in actual[job].items():
            if any(proof[key] != proofs['files'][name][key] for key in ('sha256', 'bytes')):
                raise ValueError('作业来源文件摘要不一致')
    periods = output / 'periods'; periods.mkdir(mode=0o700)
    relocated = {}
    for job, proofs in receipt['jobs'].items():
        manifest = relocate(raw / 'jobs' / job, periods / job, archive_sha256=expected_sha256, receipt=proofs)
        relocated[job] = dict(case_id=manifest['case_id'], records=len(manifest['records']))
    result = dict(state='cohort_source_copy_verified', jobs=relocated, records=sum(row['records'] for row in relocated.values()),
                  archive_sha256=expected_sha256, production_source_modified=False,
                  production_model_requests=0, production_import_allowed=False)
    save(output / 'export-receipt.json', receipt)
    save(output / 'source-copy-receipt.json', result)
    return result


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('archive', 'output', 'sha256'):
        parser.add_argument('--' + name, required=True)
    parser.add_argument('--expected-jobs', type=int)
    args = parser.parse_args()
    result = (import_cohort(args.archive, args.output, args.sha256, args.expected_jobs) if args.expected_jobs
              else import_archive(args.archive, args.output, args.sha256))
    print(json.dumps(result))

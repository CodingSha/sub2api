"""一次裁定的完整原生证据：保留两轮原判断，只投影已声明的分歧。"""
from pathlib import Path

from .candidate_release_evidence import build as review_evidence, execution_chain
from .candidate_resolution_evidence import verify as resolution_evidence
from .candidate_resolution_projection import project, report as resolved_report
from .rebuild import candidate_protocol as protocol, candidate_resolution as resolution
from .rebuild.inventory import file_fingerprint
from .rebuild.timeline import digest


VERSION = 'zhiyongli-resolved-evidence-20261210.1'


def build(run, directory):
    """原复核、单次裁定、同实现和累计预算均核清后，才生成待正式准入的证明。"""
    run, directory = Path(run).resolve(), Path(directory).resolve()
    if any((folder/'program-only.json').exists() for folder in (run, directory)):
        raise ValueError('程序结构夹具不能封装为原生裁定')
    base = review_evidence(run, allow_disagreements=True)
    receipt = protocol.load(run/'acceptance.json')
    packet = resolution.inputs(directory)
    if (Path(packet['parent']).resolve() != Path(receipt['assessment_directory']).resolve()
            or Path(packet['reviewed']).resolve() != Path(receipt['review_directory']).resolve()
            or packet['report_sha256'] != base['candidate_report']['sha256']
            or packet['review_sha256'] != digest(base['independent_review'])
            or packet['inherited_requests'] != base['execution_chain'][-1]['cumulative_requests']):
        raise ValueError('裁定不是当前原生初评与完整复核的唯一后续')
    evidence = resolution_evidence(directory)
    rows, files, implementation = execution_chain(directory, require_provider_tools=True,
                                                require_http_body=True, include_adjudication=True)
    boundary = len(base['execution_chain'])
    if (not evidence['same_implementation_chain'] or digest(implementation) != base['implementation_sha256']
            or rows[:boundary] != base['execution_chain'] or len(rows) <= boundary
            or any(row['phase'] != 'candidate_adjudication' for row in rows[boundary:])
            or rows[-1]['state'] != 'completed'
            or evidence['cumulative_requests'] != rows[-1]['cumulative_requests']):
        raise ValueError('裁定链改绑实现、重评前轮、累计用量不符或尚未完整')
    projection = project(directory)
    report = resolved_report(directory)
    proposal = protocol.load(directory/'submitted.json')
    if (proposal['unresolved'] or projection['program_fixture']
            or report['version'] != base['candidate_version']
            or report['resolution_projection']['projection_sha256'] != projection['sha256']):
        raise ValueError('裁定仍未决、属于程序替身或投影身份不符')
    for mapping in (base['execution_artifacts'], evidence['files_sha256']):
        for name, sha in mapping.items():
            if name in files and files[name] != sha:
                raise ValueError('初评、复核与裁定绑定的原件不一致')
            files[name] = sha
    for name in (resolution.PACKET, 'submitted.json', 'validation.json'):
        path = directory/name
        files[str(path)] = file_fingerprint(path)['sha256']
    reservation = Path(packet['reservation'])
    files[str(reservation)] = file_fingerprint(reservation)['sha256']
    if any(file_fingerprint(Path(name))['sha256'] != sha for name, sha in files.items()):
        raise ValueError('封装期间原件发生变化')
    value = dict(version=VERSION, state='resolved_native_evidence_verified',
        candidate_version=base['candidate_version'], implementation_sha256=base['implementation_sha256'],
        independent_review_evidence=base, resolution_packet=packet,
        resolution_reservation=protocol.load(reservation),
        resolution_submission=proposal, resolution_model_evidence=evidence,
        calculation_projection=projection, candidate_report=report,
        execution_chain=rows, execution_artifacts=files,
        cumulative_requests=rows[-1]['cumulative_requests'],
        semantic_correctness_verified=False, production_import_allowed=False)
    value['sha256'] = digest(value)
    return value

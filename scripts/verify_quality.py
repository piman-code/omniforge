"""Run four fixed synthetic conversions with pinned existing local engines.

No installation, downloads, user documents, app launch, or corpus replay.
Run with --output src/.local-runs/GROUP/run-NNN (must not already exist): src/ holds
run_omniforge.py and omniforge/, which project_scope requires of its data root.
A hash-checked candidate copy enables the existing explicit project_scope guard;
it never weakens or patches the engine's path/RSS protections.

--engine-updates ROOT (used by approve_engine.py) runs the same conversions with the engines selected in ROOT,
an engine_updates folder, in place of the bundled ones. That run writes ENGINE-QUALITY-RESULT.json under its own
schema, so it can never stand in for the product gate's QUALITY-RESULT.json.
"""
import argparse
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys

PRODUCT=Path(__file__).resolve().parents[1]
SOURCE=PRODUCT/'src'
REPO=SOURCE   # scope root; needs only what is in this repository
FIXTURES=PRODUCT/'tests/fixtures/quality-v1'
RESOURCES=PRODUCT/'build-inputs/macos-arm64-v1/Contents/Resources'
from quality_contract import compare_result


def digest(path):return hashlib.sha256(path.read_bytes()).hexdigest()
def pins(root):
    return {str(p.relative_to(root)):digest(p) for p in sorted(root.rglob('*'))
            if p.is_file() and not {'__pycache__','.local-runs'}.intersection(p.relative_to(root).parts) and p.suffix!='.pyc'}
def write(path,value):path.write_text(json.dumps(value,ensure_ascii=False,indent=2)+'\n')


def worker(output,updates_root=None):
    candidate=output/'candidate'
    sys.path.insert(0,str(candidate))
    from omniforge import documents,convert as core,tools,portable
    import run_omniforge
    assert Path(documents.__file__).resolve().is_relative_to(candidate),'WRONG_QUALITY_CANDIDATE'
    manifest=json.loads((RESOURCES/'portable-payload.json').read_text())
    portable.verify_files(RESOURCES,manifest)
    tools.PORTABLE_RECEIPTS=portable.bindings(RESOURCES,manifest)
    tools.JAVA=portable.resource_file(RESOURCES,manifest['java'])
    if updates_root is not None:
        # As portable.engine_scope does in the installed app: each selected engine, checked file by file, replaces the bundled one.
        from omniforge import engine_approvals,engine_updates
        loaded=engine_updates.load(updates_root)
        assert loaded['engines'] and not loaded['problems'],'QUALITY_ENGINE_UPDATE_UNUSABLE: '+json.dumps(loaded['problems'])
        runtimes=portable.update_runtimes(RESOURCES,manifest)
        for engine,record in loaded['engines'].items():
            tools.PORTABLE_RECEIPTS[engine]=portable.engine_receipt(engine,record['version'],Path(record['path']),updates_root,
                record['artifacts'],record['source_url'],record['package_hash'],py=runtimes['python'],node=runtimes['node'],java=runtimes['java'])
        engine_approvals.use_fetched(loaded['list'])
        write(output/'ENGINES.json',{engine:tools.active(engine)['version'] for engine in sorted(tools.TARGETS)})
    core.load_installed_runtime()
    baseline=json.loads((FIXTURES/'baseline.json').read_text());results=[]
    with run_omniforge.project_scope(str(REPO)):
        for expected in baseline['results']:
            source=FIXTURES/('synthetic'+expected['format'])
            row={'format':expected['format'],'source_sha256':digest(source)}
            try:
                run,record=documents.convert(source,output/'converted'/expected['format'][1:],timeout=150,
                                             source_root=FIXTURES,expected_source_hash=digest(source))
                row.update(saved=core.is_complete(run),quality=record['quality'],
                    markdown={str(p.relative_to(run/'results')):p.read_text() for p in (run/'results').rglob('*.md')},
                    assets={str(p.relative_to(run/'results')):digest(p) for p in (run/'results').rglob('*') if p.is_file() and p.suffix.lower() in ('.png','.jpg','.jpeg')})
            except Exception as exc:
                row.update(saved=False,error=type(exc).__name__+': '+str(exc))
            results.append(row);write(output/'OBSERVED.json',results)
            print(json.dumps({'format':row['format'],'saved':row.get('saved'),'error':row.get('error')},ensure_ascii=False),flush=True)
        corrupt=FIXTURES/'corrupt.docx'
        try:
            documents.convert(corrupt,output/'corrupt',timeout=30,source_root=FIXTURES,expected_source_hash=digest(corrupt))
            corruption={'passed':False,'error':'CORRUPT_FIXTURE_ACCEPTED'}
        except ValueError as exc:
            corruption={'passed':str(exc)=='SOURCE_FORMAT_UNKNOWN','observed':str(exc)}
        except Exception as exc:
            corruption={'passed':False,'error':type(exc).__name__+': '+str(exc)}
        write(output/'CORRUPT-RESULT.json',corruption)
    return 0


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--worker',action='store_true',help=argparse.SUPPRESS)
    parser.add_argument('--engine-updates',type=Path,help='engine_updates folder whose selected engines replace the bundled ones (approval check only)')
    args=parser.parse_args();output=args.output.absolute()
    updates_root=args.engine_updates.absolute() if args.engine_updates else None
    try:relative=output.relative_to(REPO)
    except ValueError:raise SystemExit('QUALITY_OUTPUT_OUTSIDE_PROJECT')
    if len(relative.parts)!=3 or relative.parts[0]!='.local-runs' or not re.fullmatch(r'run-\d{3,}',relative.parts[2]):
        raise SystemExit('QUALITY_OUTPUT_EXPECTED_LOCAL_RUN')
    if any(p.is_symlink() for p in (output,*output.parents)):raise SystemExit('QUALITY_OUTPUT_SYMLINK')
    if args.worker:return worker(output,updates_root)
    baseline=json.loads((FIXTURES/'baseline.json').read_text())
    for name,expected in baseline['fixtures'].items():
        if digest(FIXTURES/name)!=expected:raise SystemExit('QUALITY_FIXTURE_CHANGED: '+name)
    source=pins(SOURCE)
    output.mkdir(parents=True,exist_ok=False)
    candidate=output/'candidate'
    shutil.copytree(SOURCE,candidate,ignore=shutil.ignore_patterns('__pycache__','*.pyc','.local-runs'))
    if pins(candidate)!=source:raise SystemExit('QUALITY_CANDIDATE_COPY_CHANGED')
    python=RESOURCES/'runtime/python/bin/python3'
    with (output/'worker.log').open('w') as log:
        proc=subprocess.run([str(python),'-B',str(Path(__file__).resolve()),'--worker','--output',str(output),
                             *(['--engine-updates',str(updates_root)] if updates_root else [])],stdout=log,stderr=subprocess.STDOUT,timeout=900)
    observations=json.loads((output/'OBSERVED.json').read_text()) if (output/'OBSERVED.json').is_file() else []
    rows={x['format']:x for x in observations}
    checks=[compare_result(rows.get(row['format'],{}),row) for row in baseline['results']]
    corrupt=json.loads((output/'CORRUPT-RESULT.json').read_text()) if (output/'CORRUPT-RESULT.json').is_file() else {'passed':False,'error':'NOT_RUN'}
    unchanged=source==pins(SOURCE)
    report={'schema':'omniforge.quality-regression.v1','scope':'four fixed synthetic DOCX/HWPX/XLSX/PDF inputs only',
            'source':str(SOURCE),'source_sha256':source,'fixture_sha256':baseline['fixtures'],
            'baseline_sha256':digest(FIXTURES/'baseline.json'),
            'runtime_manifest_sha256':digest(RESOURCES/'portable-payload.json'),
            'worker_exit_code':proc.returncode,'source_unchanged':unchanged,
            'checks':checks,'corrupt_rejected':corrupt,'limitations':baseline['limitations'],
            'passed':proc.returncode==0 and unchanged and corrupt['passed'] and all(r['passed'] for r in checks)}
    name='QUALITY-RESULT.json'
    if updates_root:
        report.update(schema='omniforge.engine-approval-quality.v1',engine_updates=str(updates_root),
                      engines=json.loads((output/'ENGINES.json').read_text()) if (output/'ENGINES.json').is_file() else None)
        name='ENGINE-QUALITY-RESULT.json'
    write(output/name,report)
    print(json.dumps({'report':str(output/name),'passed':report['passed']},ensure_ascii=False))
    return 0 if report['passed'] else 1

if __name__=='__main__':raise SystemExit(main())

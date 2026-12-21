"""Shrink the MD batch database once: keep a count of the links old previews could not find, not a row each.

Older builds stored one `preview_assets` row for every link a preview could not find. The screen shows
the first hundred and a count, and only the rows of links that leave the folder are read back
(`markdown_batch._same_folder_asset`). This keeps every row that is read back, the first hundred of the
others per job and the count, then rebuilds the file so the space returns to the disk.

It changes nothing unless `--apply` is given, never runs while the app holds its lock, and copies the
database to `--backup-dir` first. No job, note, match or saved-file row is touched.
"""
import argparse
import fcntl
import json
import os
import shutil
import sqlite3
import sys
import time
from pathlib import Path

OUTSIDE_ROOT = 'MD_BATCH_ASSET_OUTSIDE_ROOT'
WARNING_ROWS = 100
UNCHANGED = ('jobs', 'job_documents', 'matches', 'artifacts', 'documents', 'scopes')
MARGIN = 1 << 30
BUSY_SECONDS = 30


class Refused(Exception):
    pass


def tally(db):
    """Row counts this run must keep, and the ones it reduces."""
    valid, outside, other = db.execute(
        "SELECT COALESCE(SUM(error=''),0),COALESCE(SUM(error=?),0),COALESCE(SUM(error!='' AND error!=?),0) FROM preview_assets",
        (OUTSIDE_ROOT, OUTSIDE_ROOT)).fetchone()
    tables = {name: db.execute(f'SELECT COUNT(*) FROM {name}').fetchone()[0] for name in UNCHANGED}
    return {'valid_assets': valid, 'outside_root_warnings': outside, 'other_warnings': other, 'tables': tables}


def warnings_by_job(db):
    """job -> (all warnings, warnings other than a link leaving the folder)."""
    return {row[0]: (row[1], row[2]) for row in db.execute(
        "SELECT job,SUM(error!=''),SUM(error!='' AND error!=?) FROM preview_assets GROUP BY job", (OUTSIDE_ROOT,))}


def displayed(db):
    """The warning count the app shows for each job (markdown_batch.status)."""
    columns = {r[1] for r in db.execute('PRAGMA table_info(jobs)')}
    counted = {r[0]: r[1] for r in db.execute("SELECT job,SUM(error!='') FROM preview_assets GROUP BY job")}
    if 'asset_warning_legacy' not in columns:
        return {r[0]: counted.get(r[0], 0) for r in db.execute('SELECT id FROM jobs')}
    summed = {r[0]: r[1] for r in db.execute('SELECT job,COALESCE(SUM(asset_warnings),0) FROM job_documents GROUP BY job')}
    return {job: counted.get(job, 0) if legacy is None else legacy + summed.get(job, 0)
            for job, legacy in db.execute('SELECT id,asset_warning_legacy FROM jobs')}


def plan(db):
    if db.execute('SELECT 1 FROM preview_assets WHERE error IS NULL LIMIT 1').fetchone():
        raise Refused('UNEXPECTED_ROWS')  # the app never writes these; do not guess what they mean
    before = tally(db)
    per_job = warnings_by_job(db)
    kept_other = sum(min(other, WARNING_ROWS) for _, other in per_job.values())
    rows = before['valid_assets'] + before['outside_root_warnings'] + before['other_warnings']
    kept = before['valid_assets'] + before['outside_root_warnings'] + kept_other
    return before, per_job, {'rows': rows, 'rows_kept': kept, 'rows_removed': rows - kept,
                             'jobs_with_warnings': sum(1 for total, _ in per_job.values() if total)}


def compact(db, per_job):
    db.execute('BEGIN IMMEDIATE')
    if 'asset_warning_legacy' not in {r[1] for r in db.execute('PRAGMA table_info(jobs)')}:
        db.execute('ALTER TABLE jobs ADD COLUMN asset_warning_legacy INTEGER')
    if 'asset_warnings' not in {r[1] for r in db.execute('PRAGMA table_info(job_documents)')}:
        db.execute('ALTER TABLE job_documents ADD COLUMN asset_warnings INTEGER')
    # A job the app already counts by number (a preview made after the change) keeps its number.
    db.executemany('UPDATE jobs SET asset_warning_legacy=? WHERE id=? AND asset_warning_legacy IS NULL',
                   [(total, job) for job, (total, _) in per_job.items()])
    db.execute('UPDATE jobs SET asset_warning_legacy=0 WHERE asset_warning_legacy IS NULL')
    db.execute('CREATE TABLE preview_assets_compact(job TEXT,name TEXT,sha TEXT,error TEXT, PRIMARY KEY(job,name))')
    db.execute("INSERT INTO preview_assets_compact SELECT job,name,sha,error FROM preview_assets WHERE error='' OR error=?",
               (OUTSIDE_ROOT,))
    for job, (_, other) in per_job.items():
        if other:
            db.execute("INSERT INTO preview_assets_compact SELECT job,name,sha,error FROM preview_assets "
                       "WHERE job=? AND error!='' AND error!=? ORDER BY name LIMIT ?", (job, OUTSIDE_ROOT, WARNING_ROWS))
    db.execute('DROP TABLE preview_assets')
    db.execute('ALTER TABLE preview_assets_compact RENAME TO preview_assets')
    db.execute('COMMIT')


def size(path):
    return sum(p.stat().st_size for p in (path, Path(str(path) + '-wal')) if p.exists())


def checkpoint(db):
    # Busy means another process still has the database open: its pages would be missing from a copy.
    if db.execute('PRAGMA wal_checkpoint(TRUNCATE)').fetchone()[0]:
        raise Refused('DATABASE_BUSY')


def run(db_path, lock_path, backup_dir=None, apply=False):
    db_path, lock_path = Path(db_path), Path(lock_path)
    if not db_path.is_file() or db_path.is_symlink():
        raise Refused('DATABASE_MISSING')
    if not lock_path.is_file():
        raise Refused('LOCK_MISSING')
    # The window app holds lock_path; the server that opens this database holds server.lock in the state folder.
    server_lock = db_path.parent.parent / 'server.lock'
    with lock_path.open('r+') as lock, (server_lock.open('r+') if server_lock.is_file() else lock_path.open('r+')) as server:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            if server_lock.is_file() and not server_lock.samefile(lock_path):
                fcntl.flock(server, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise Refused('APP_RUNNING') from None
        started = time.monotonic()
        report = {'schema': 'omniforge.markdown-batch-compact.v1', 'database': str(db_path), 'applied': False,
                  'bytes_before': size(db_path)}
        reader = sqlite3.connect(f'file:{db_path}?mode=ro', uri=True)
        try:
            before, per_job, summary = plan(reader)
            shown_before = displayed(reader)
        finally:
            reader.close()
        report.update(before=before, summary=summary)
        if not apply:
            report['elapsed_seconds'] = round(time.monotonic() - started, 1)
            return report
        if backup_dir is None:
            raise Refused('BACKUP_DIR_REQUIRED')
        backup_dir = Path(backup_dir)
        target = backup_dir / db_path.name
        if not backup_dir.is_dir() or target.exists():
            raise Refused('BACKUP_DIR_INVALID')
        db = sqlite3.connect(db_path, isolation_level=None, timeout=BUSY_SECONDS)
        try:
            checkpoint(db)  # the one file then holds everything
            need = db_path.stat().st_size
            if shutil.disk_usage(backup_dir).free < need + MARGIN:
                raise Refused('BACKUP_SPACE_LOW')
            with db_path.open('rb') as source, target.open('xb') as out:
                shutil.copyfileobj(source, out, 1 << 20)
                out.flush()
                os.fsync(out.fileno())
            if target.stat().st_size != need:
                raise Refused('BACKUP_INCOMPLETE')
            report['backup'] = str(target)
            if shutil.disk_usage(db_path.parent).free < MARGIN:
                raise Refused('WORK_SPACE_LOW')
            compact(db, per_job)
            checkpoint(db)
            # Rebuilding writes everything that is left twice: a temporary file, then the log.
            page, pages, free = (db.execute(f'PRAGMA {name}').fetchone()[0] for name in ('page_size', 'page_count', 'freelist_count'))
            report['vacuumed'] = shutil.disk_usage(db_path.parent).free >= (pages - free) * page * 2 + MARGIN
            if report['vacuumed']:
                db.execute('VACUUM')
                checkpoint(db)
            after = tally(db)
            shown_after = displayed(db)
            check = db.execute('PRAGMA integrity_check').fetchone()[0]
        finally:
            db.close()
        report.update(applied=True, after=after, bytes_after=size(db_path), integrity_check=check,
                      displayed_counts_unchanged=shown_before == shown_after,
                      kept_rows_unchanged=(after['valid_assets'] == before['valid_assets']
                                           and after['outside_root_warnings'] == before['outside_root_warnings']
                                           and after['tables'] == before['tables']),
                      elapsed_seconds=round(time.monotonic() - started, 1))
        report['passed'] = (check == 'ok' and report['vacuumed'] and report['displayed_counts_unchanged'] and report['kept_rows_unchanged'])
        return report


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('--db', required=True, help='markdown-batch.sqlite3 of the state folder')
    parser.add_argument('--lock', required=True, help="the app's lock file (lock_path of native-config.json); server.lock of the state folder is taken too")
    parser.add_argument('--backup-dir', help='existing empty folder for the copy made before --apply')
    parser.add_argument('--report', help='new file for the JSON report')
    parser.add_argument('--apply', action='store_true', help='change the database (default: only count)')
    args = parser.parse_args(argv)
    if args.report and os.path.lexists(args.report):
        print(json.dumps({'refused': 'REPORT_EXISTS'}))
        return 2
    try:
        report = run(args.db, args.lock, args.backup_dir, args.apply)
    except Refused as exc:
        print(json.dumps({'refused': str(exc)}))
        return 2
    text = json.dumps(report, ensure_ascii=False, indent=2)
    if args.report:
        with open(args.report, 'x') as out:
            out.write(text)
    print(text)
    return 0 if report.get('passed', True) else 1


if __name__ == '__main__':
    sys.exit(main())

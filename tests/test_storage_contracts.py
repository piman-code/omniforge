"""Synthetic owner API contracts; never read installed or historical state."""
from pathlib import Path
import hashlib
import json
import sqlite3
import sys
import tempfile
import unittest
from unittest.mock import patch

SRC=Path(__file__).resolve().parents[1]/'src'
sys.path.insert(0,str(SRC))
from omniforge import library, markdown_batch as mb, note_operations as notes
from omniforge.web import Application
for module in (library,mb,notes):
    assert Path(module.__file__).resolve().is_relative_to(SRC), module.__file__


def sha(raw):return hashlib.sha256(raw).hexdigest()


class StorageContracts(unittest.TestCase):
    def setUp(self):
        self.root=Path(tempfile.mkdtemp(prefix='omniforge-storage-')).resolve()
        self.state=self.root/'.local-runs/state';self.state.mkdir(parents=True)
        self.output=self.root/'output';self.output.mkdir()

    def markdown(self, **changes):
        folder=self.state/'markdown-batch';folder.mkdir()
        self.db=folder/'markdown-batch.sqlite3'
        value=dict(schema='omniforge.markdown-batch.v1',job_id='job',fingerprint='fingerprint');value.update(changes)
        raw=json.dumps(value).encode();(self.output/'PROCESSING.json').write_bytes(raw)
        with sqlite3.connect(self.db) as db:
            db.execute('CREATE TABLE jobs(id,output,export_id,fingerprint)')
            db.execute('CREATE TABLE artifacts(export,name,sha)')
            db.execute('INSERT INTO jobs VALUES(?,?,?,?)',('job',str(self.output),'export','fingerprint'))
            db.execute('INSERT INTO artifacts VALUES(?,?,?)',('export','PROCESSING.json',sha(raw)))

    def test_markdown_missing_corrupt_and_readonly(self):
        self.assertEqual(mb.verified_generated_output_roots(self.state,lambda p:True),set())
        self.assertFalse((self.state/'markdown-batch').exists())
        self.markdown();before=self.db.read_bytes();self.db.chmod(0o444)
        self.assertEqual(mb.verified_generated_output_roots(self.state,lambda p:True),{self.output})
        self.assertEqual(self.db.read_bytes(),before)
        self.db.chmod(0o600);self.db.write_bytes(b'corrupt')
        self.assertEqual(mb.verified_generated_output_roots(self.state,lambda p:True),set())

    def test_markdown_predicate_precedes_receipt_io(self):
        self.markdown()
        with patch('omniforge.markdown_privacy.read_file',side_effect=AssertionError('unrelated read')):
            self.assertEqual(mb.verified_generated_output_roots(self.state,lambda p:False),set())

    def test_markdown_stale_receipt_and_symlink(self):
        self.markdown();(self.output/'PROCESSING.json').write_text('{}')
        self.assertEqual(mb.verified_generated_output_roots(self.state,lambda p:True),set())
        other=self.root/'alias-state';(other/'markdown-batch').mkdir(parents=True)
        (other/'markdown-batch/markdown-batch.sqlite3').symlink_to(self.db)
        self.assertEqual(mb.verified_generated_output_roots(other,lambda p:True),set())

    def test_markdown_wrong_job_or_fingerprint_even_with_matching_sha(self):
        for field in ('job_id','fingerprint','schema'):
            with self.subTest(field=field):
                self.setUp();self.markdown(**{field:'wrong'})
                self.assertEqual(mb.verified_generated_output_roots(self.state,lambda p:True),set())

    def export(self):
        queue=self.state/'queue';(queue/'export-pins').mkdir(parents=True)
        source=self.root/'source';source.mkdir();(source/'original.pdf').write_bytes(b'original')
        (self.output/'note.md').write_bytes(b'note')
        receipt={'note_path':'note.md','source_sha256':sha(b'original'),'files':[{'path':'note.md','sha256':sha(b'note'),'bytes':4}]}
        pin=queue/'export-pins/job.json';pin.write_text(json.dumps({'receipt':receipt,'run_path':'run','profile_key':'profile'}))
        receipt['_library_pin_sha256']=sha(pin.read_bytes())
        with sqlite3.connect(queue/'queue.sqlite') as db:
            db.execute('CREATE TABLE library_items(job_id,relative_path,export_json,run_path,profile_key)')
            db.execute('INSERT INTO library_items VALUES(?,?,?,?,?)',('job','original.pdf',json.dumps(receipt),'run','profile'))
        binding={'config':{'input_root':str(source),'output_root':str(self.output)},'output_layout':'notes'}
        return queue,binding,receipt

    def test_library_provenance_pin_and_readonly(self):
        queue,binding,receipt=self.export();db=queue/'queue.sqlite';before=db.read_bytes();db.chmod(0o444)
        select=lambda output:lambda name:name if name=='note.md' else None
        with patch.object(library,'load_binding',return_value=binding):
            values=list(library.verified_output_provenance(queue,'qid',select,{'note.md':{'sha256':sha(b'note')}}))
            self.assertEqual(values[0][1]['relative'],'original.pdf')
            self.assertTrue(library.verified_origin_pin(queue,'qid','job',receipt['_library_pin_sha256']))
            self.assertFalse(library.verified_origin_pin(queue,'qid','job','wrong-pin'))
            self.assertFalse(library.verified_origin_pin(queue,'qid','missing','x'))
            self.assertEqual(list(library.verified_output_provenance(queue,'qid',select,{'note.md':{'sha256':'changed'}})),[])
            (queue/'export-pins/job.json').write_text('{}')
            with self.assertRaisesRegex(ValueError,'LIBRARY_EXPORT_PIN_CHANGED'):
                library.verified_origin_pin(queue,'qid','job',receipt['_library_pin_sha256'])
        self.assertEqual(db.read_bytes(),before)
        with library.provenance_database(queue) as connection:
            with self.assertRaises(sqlite3.OperationalError):
                connection.execute('CREATE TABLE forbidden_write(value)')

    def test_bound_provenance_rejects_wrong_owner_replaced_root_and_symlink(self):
        queue,binding,receipt=self.export()
        qid='a'*32;lib='b'*32
        (self.state/'queues').mkdir();owned=self.state/'queues'/qid;queue.rename(owned);queue=owned
        source=Path(binding['config']['input_root'])
        registration=self.state/'libraries'/lib/'registration.json';registration.parent.mkdir(parents=True)
        cfg=dict(id=lib,input_root=str(source),output_root=str(self.output),
                 input_identity=library.identity(source),output_identity=library.identity(self.output))
        registration.write_text(json.dumps(cfg))
        bound=dict(schema='omniforge.library-queue.v1',queue_id=qid,library_id=lib,
                   state_root=str(self.state),registration_sha256=sha(registration.read_bytes()))
        (queue/'library.json').write_text(json.dumps(bound))
        (queue/'queue-created.json').write_text(json.dumps(dict(queue_id=qid,library_sha256=sha((queue/'library.json').read_bytes()))))
        with patch.object(library.core,'PROJECT',self.root):
            self.assertTrue(library.verified_origin_pin(queue,qid,'job',receipt['_library_pin_sha256']))
            with self.assertRaisesRegex(ValueError,'LIBRARY_QUEUE_OWNER_MISMATCH'):
                library.verified_origin_pin(queue,'b'*32,'job',receipt['_library_pin_sha256'])
            preserved=self.root/'preserved-source';source.rename(preserved);source.mkdir()
            with self.assertRaisesRegex(ValueError,'LIBRARY_ROOT_CHANGED'):
                library.verified_origin_pin(queue,qid,'job',receipt['_library_pin_sha256'])
            source.rename(self.root/'replacement-source');source.symlink_to(preserved,target_is_directory=True)
            with self.assertRaises(ValueError):
                library.verified_origin_pin(queue,qid,'job',receipt['_library_pin_sha256'])

    def test_unselected_library_output_never_opens_catalog(self):
        queue=self.state/'missing';queue.mkdir()
        with patch.object(library,'load_binding',return_value={'config':{'output_root':str(self.output)}}):
            self.assertEqual(list(library.verified_output_provenance(queue,'qid',lambda output:None,{})),[])
        self.assertEqual(list(queue.iterdir()),[])

    def test_library_missing_db_does_not_create(self):
        queue=self.state/'missing';queue.mkdir()
        with self.assertRaises(sqlite3.Error):
            with library.provenance_database(queue):pass
        self.assertEqual(list(queue.iterdir()),[])
        (queue/'queue.sqlite').write_bytes(b'corrupt')
        with self.assertRaises(sqlite3.DatabaseError):
            with library.provenance_database(queue) as connection:
                connection.execute('SELECT * FROM library_items')

    def test_registry_limit_and_note_overflow_contract(self):
        from contextlib import contextmanager
        from types import SimpleNamespace
        path=self.state/'registry.sqlite'
        with sqlite3.connect(path) as db:
            db.execute('CREATE TABLE queues(id,path)')
            db.executemany('INSERT INTO queues VALUES(?,?)',[(str(i),'synthetic') for i in range(1002)])
        @contextmanager
        def connect():
            db=sqlite3.connect(path);db.row_factory=sqlite3.Row
            try:yield db
            finally:db.close()
        app=SimpleNamespace(db=connect,libraries=object())
        app.provenance_queues=lambda:Application.provenance_queues(app)
        self.assertEqual(len(app.provenance_queues()),1001)
        with self.assertRaisesRegex(ValueError,'NOTE_OPERATIONS_PROVENANCE_QUEUE_LIMIT'):
            notes.conversion_origins(app,self.output,{})


if __name__=='__main__':unittest.main(verbosity=2)

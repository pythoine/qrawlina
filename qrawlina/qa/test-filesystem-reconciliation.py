#!/usr/bin/env python3
"""Headless scoped discovery, bounded requests and lifecycle wiring."""
import ast, os, sys, tempfile, unittest
from pathlib import Path
from queue import Queue
from threading import Event
from time import monotonic
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
from qrawlina import filesystem_discovery as fs

class ReconciliationTests(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory(); self.addCleanup(temp.cleanup)
        self.root=Path(temp.name)/'root'; self.root.mkdir(); self.job=self.root/'job'; self.job.mkdir()
    def test_scoped_scan_never_enumerates_history(self):
        historical=self.root/'history'; historical.mkdir()
        for i in range(100000): (historical/str(i)).touch()
        for i in range(100): (self.job/f'{i}.txt').touch()
        (self.job/'crawlindo-errors.txt').touch(); calls=[]; real=os.scandir; output=Queue(maxsize=8)
        def tracked(path):
            path=Path(path); calls.append(path); self.assertTrue(path.is_relative_to(self.job)); return real(path)
        start=monotonic()
        with patch.object(fs.os,'scandir',side_effect=tracked):
            result=fs.scan(self.root,Event(),output,scope=('job',))
        elapsed=monotonic()-start
        records=output.get_nowait()
        self.assertEqual(result,fs.ScanResult('complete',100)); self.assertEqual(calls,[self.job])
        self.assertEqual({r.parts for r in records},{('job',f'{i}.txt') for i in range(100)})
        print(f'Scoped benchmark: 100 job records, 100000 historical files, 0 historical enumerations, {elapsed:.4f}s',flush=True)
    def test_scoped_permission_and_missing(self):
        with patch.object(fs.os,'scandir',side_effect=PermissionError('injected')):
            self.assertEqual(fs.scan(self.root,Event(),Queue(),scope=('job',)).state,'incomplete')
        self.assertEqual(fs.scan(self.root,Event(),Queue(),scope=('absent',)).state,'missing')
        for scope in [('..',),(str(self.job),)]: self.assertEqual(fs.scan(self.root,Event(),Queue(),scope=scope).state,'incomplete')
    def test_scope_symlink_and_alias(self):
        outside=self.root.parent/'outside'; outside.mkdir(); (outside/'file').touch()
        historical=self.root/'old'; historical.mkdir(); f=historical/'file'; f.touch()
        try:
            (self.job/'alias').symlink_to(f); (self.job/'outside').symlink_to(outside/'file'); (self.root/'linked').symlink_to(outside,target_is_directory=True)
            alias=self.root.parent/'root-alias'; alias.symlink_to(self.root,target_is_directory=True)
        except (OSError,NotImplementedError) as exc: self.skipTest(str(exc))
        self.assertEqual(fs.scan(self.root,Event(),Queue(),scope=('linked',)).state,'incomplete')
        q=Queue(); self.assertEqual(fs.scan(self.root,Event(),q,scope=('job',)),fs.ScanResult('complete')); self.assertTrue(q.empty())
        (self.job/'real').touch(); q=Queue()
        self.assertEqual(fs.inspect_paths(alias,(self.job/'real',),Event(),q),fs.ScanResult('complete',1)); self.assertEqual(q.get_nowait()[0].parts,('job','real'))
    def test_individual_inspection_is_not_scan(self):
        f=self.job/'done.pdf'; f.write_bytes(b'1234'); q=Queue()
        with patch.object(fs.os,'scandir',side_effect=AssertionError('unexpected enumeration')):
            result=fs.inspect_paths(self.root,(f,self.job/'crawlindo-errors.txt'),Event(),q)
        self.assertEqual(result,fs.ScanResult('complete',1)); record=q.get_nowait()[0]; self.assertEqual(record.size,4); self.assertEqual(record.parts,('job','done.pdf'))
    def test_request_bounds_and_coalescing(self):
        r=fs.PendingRequests()
        for i in range(fs.MAX_PENDING_FILES+50): r.add_file(self.job/str(i),('job',)); r.add_file(self.job/str(i),('job',))
        self.assertEqual(len(r.files),fs.MAX_PENDING_FILES); self.assertEqual(list(r.scopes),[('job',)])
        self.assertEqual(len(r.take_files()),fs.BATCH_SIZE); self.assertEqual(r.take_scope(),('job',))
        for i in range(fs.MAX_PENDING_SCOPES+1): r.add_scope((str(i),))
        self.assertEqual(list(r.scopes),[()]); r.add_scope(('other',)); self.assertEqual(list(r.scopes),[()]); r.clear(); self.assertFalse(r.files or r.scopes)
    def test_freshness_and_scoped_absence(self):
        f=fs.Freshness(); old=f.next(); new=f.next(); key=('job','a'); f.commit(key,new)
        self.assertFalse(f.allows(key,old)); self.assertTrue(f.allows(key,new)); f.complete(('job',),new)
        self.assertFalse(f.allows(('job','deleted'),old)); self.assertTrue(f.allows(('other','a'),old))
        f.complete((),f.next()); self.assertFalse(f.allows(('other','a'),new)); f.reset_history(); self.assertTrue(f.allows(key,f.next()))
    def test_lifecycle_wiring(self):
        tree=ast.parse((Path(__file__).resolve().parents[1]/'qrawlina.py').read_text()); classes={n.name:n for n in tree.body if isinstance(n,ast.ClassDef)}
        for name in ('_QrawlinaLegacyWindow','QrawlinaWindow'):
            methods={n.name:n for n in classes[name].body if isinstance(n,ast.FunctionDef)}
            for method in ('start_crawl','_crawl_completed','_worker_finished'):
                calls=[n.func.attr for n in ast.walk(methods[method]) if isinstance(n,ast.Call) and isinstance(n.func,ast.Attribute)]
                self.assertNotIn('_refresh_download_tree',calls)
                if method=='_worker_finished': self.assertIn('_queue_job_reconciliation',calls)
        base={n.name:n for n in classes['_QrawlinaLegacyWindow'].body if isinstance(n,ast.FunctionDef)}
        for name in ('_add_download_tree_path','_queue_job_reconciliation'):
            calls=[n.func.attr for n in ast.walk(base[name]) if isinstance(n,ast.Call) and isinstance(n.func,ast.Attribute)]
            self.assertFalse({'resolve','stat','scandir','is_dir'} & set(calls))
if __name__=='__main__': unittest.main(verbosity=2)

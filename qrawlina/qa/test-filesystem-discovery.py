#!/usr/bin/env python3
"""Headless filesystem discovery, resource bounds and cancellation gates."""
from pathlib import Path
from queue import Empty, Queue
from threading import Event, Thread
from time import monotonic, sleep
import os, platform, sys, tempfile, unittest
from unittest.mock import patch
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from qrawlina import filesystem_discovery as fs


def collect(root):
    queue=Queue(maxsize=fs.QUEUE_BATCHES); cancel=Event(); results=[]; errors=[]
    def run():
        try: results.append(fs.scan(root,cancel,queue))
        except BaseException as exc: errors.append(exc)
    worker=Thread(target=run); started=monotonic(); worker.start()
    records=[]; first=None; peak=0
    try:
        while worker.is_alive() or not queue.empty():
            peak=max(peak,queue.qsize())
            try: batch=queue.get(timeout=.05)
            except Empty:
                if monotonic()-started>120: raise TimeoutError('scan test timeout')
                continue
            if first is None: first=monotonic()-started
            assert isinstance(batch,tuple) and 0<len(batch)<=fs.BATCH_SIZE
            records.extend(batch)
        worker.join()
        if errors: raise errors[0]
        return results[0],records,first,monotonic()-started,peak
    finally:
        cancel.set(); worker.join(5)


class DiscoveryTests(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory(); self.addCleanup(temp.cleanup)
        self.root=Path(temp.name)/'root'; self.root.mkdir()

    def test_empty_missing_non_directory(self):
        for root,expected in [(self.root,'complete'),(self.root/'missing','missing')]:
            result,records,*_=collect(root)
            self.assertEqual((result.state,records),(expected,[]))
        f=self.root/'file'; f.touch(); self.assertEqual(collect(f)[0].state,'missing')

    def test_nested_unicode_metadata_and_exclusions(self):
        d=self.root/'job'/'日本語'; d.mkdir(parents=True)
        f=d/'résumé.pdf'; f.write_bytes(b'12345')
        for name in ('crawlindo-errors.txt','crawlindo-crawl-log.txt','qrawlina-crawl-log.txt','.crawlindo-part-42'): (d/name).touch()
        result,records,*_=collect(self.root)
        self.assertEqual(result,fs.ScanResult('complete',1,0))
        self.assertEqual(records,[fs.FileRecord(('job','日本語','résumé.pdf'),str(f),5,f.stat().st_mtime)])

    def test_symlink_boundaries_and_root_alias(self):
        inner=self.root/'inner'; inner.mkdir(); target=inner/'one.txt'; target.touch()
        outside=self.root.parent/'outside.txt'; outside.touch()
        try:
            (inner/'loop').symlink_to(self.root,target_is_directory=True)
            (self.root/'alias.txt').symlink_to(target)
            (self.root/'escape.txt').symlink_to(outside)
            (self.root/'broken').symlink_to(self.root/'absent')
            alias=self.root.parent/'alias'; alias.symlink_to(self.root,target_is_directory=True)
        except (OSError,NotImplementedError) as exc: self.skipTest(str(exc))
        result,records,*_=collect(alias)
        self.assertEqual(result.state,'incomplete')
        self.assertEqual({r.parts for r in records},{('inner','one.txt')})
        self.assertEqual(len(records),2)
        self.assertTrue(all(Path(r.path).is_relative_to(alias) for r in records))

    def test_permission_failure_and_disappearing_file(self):
        d=self.root/'denied'; d.mkdir(); (d/'hidden').touch(); (self.root/'visible').touch()
        real=os.scandir
        def restricted(path):
            if Path(path)==d: raise PermissionError('injected')
            return real(path)
        with patch.object(fs.os,'scandir',side_effect=restricted): result,records,*_=collect(self.root)
        self.assertEqual(result,fs.ScanResult('incomplete',1,1))
        self.assertEqual([r.parts for r in records],[('visible',)])
        self.assertEqual(fs.file_record(self.root/'vanished',self.root),(None,True))
        with patch.object(fs.os,'scandir',side_effect=PermissionError('injected')):
            self.assertEqual(collect(self.root)[0],fs.ScanResult('incomplete',errors=1))

    def test_metadata_failure(self):
        f=self.root/'file'; f.touch()
        with patch.object(Path,'stat',side_effect=PermissionError('injected')), patch.object(Path,'resolve',return_value=f):
            record,failed=fs.file_record(f,self.root)
        self.assertTrue(failed); self.assertEqual(record,fs.FileRecord(('file',),str(f),None,None))

    def test_cancel_before_scan(self):
        cancel=Event(); cancel.set()
        with patch.object(fs.os,'scandir',side_effect=AssertionError('should not enumerate')):
            self.assertEqual(fs.scan(self.root,cancel,Queue()),fs.ScanResult('cancelled'))

    def test_cancel_during_traversal(self):
        for i in range(200): (self.root/str(i)).touch()
        cancel=Event(); queue=Queue(maxsize=8); real=fs.file_record; calls=[]
        def cancelling(path,root):
            calls.append(path)
            if len(calls)==5: cancel.set()
            return real(path,root)
        with patch.object(fs,'file_record',side_effect=cancelling): result=fs.scan(self.root,cancel,queue)
        self.assertEqual(result.state,'cancelled'); self.assertEqual(len(calls),5); self.assertTrue(queue.empty())

    def test_cancel_under_backpressure(self):
        for i in range(1200): (self.root/str(i)).touch()
        queue=Queue(maxsize=fs.QUEUE_BATCHES); cancel=Event(); results=[]
        worker=Thread(target=lambda:results.append(fs.scan(self.root,cancel,queue))); worker.start()
        try:
            deadline=monotonic()+5
            while not queue.full() and monotonic()<deadline: sleep(.001)
            self.assertEqual(queue.qsize(),fs.QUEUE_BATCHES); sleep(.08); self.assertTrue(worker.is_alive())
            start=monotonic(); cancel.set(); worker.join(2)
            self.assertFalse(worker.is_alive()); self.assertEqual(results[0].state,'cancelled')
            print(f'Cancellation under full queue: {monotonic()-start:.4f}s',flush=True)
        finally: cancel.set(); worker.join(2)

    def test_stress_datasets(self):
        print(f'Scan benchmark: {platform.platform()} Python {platform.python_version()}; logical CPUs={os.cpu_count()}',flush=True)
        previous=0
        for count in (1000,10000,50000,100000):
            for i in range(previous,count):
                folder=self.root/f'{i//1000:03}'
                if i%1000==0: folder.mkdir()
                (folder/f'{i:06}.txt').touch()
            previous=count
            result,records,first,elapsed,peak=collect(self.root)
            self.assertEqual(result,fs.ScanResult('complete',count,0)); self.assertEqual(len(records),count)
            self.assertEqual({r.parts for r in records},{(f'{i//1000:03}',f'{i:06}.txt') for i in range(count)})
            self.assertLessEqual(peak,fs.QUEUE_BATCHES)
            print(f'{count} files: first batch={first:.4f}s, total={elapsed:.4f}s, sampled queue peak={peak}/{fs.QUEUE_BATCHES}',flush=True)
            del records

if __name__=='__main__': unittest.main(verbosity=2)

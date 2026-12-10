#!/usr/bin/env python3
"""Real-widget reconciliation tests; no network."""
from pathlib import Path
import importlib.util, unittest
from unittest.mock import patch
spec=importlib.util.spec_from_file_location('discovery_tests',Path(__file__).with_name('test-filesystem-discovery-qt.py'))
module=importlib.util.module_from_spec(spec); spec.loader.exec_module(module)

@unittest.skipIf(module.QApplication is None,'PyQt6 unavailable')
class QtReconciliationTests(unittest.TestCase):
    setUpClass=classmethod(module.QtDiscoveryTests.setUpClass.__func__)
    tearDownClass=classmethod(module.QtDiscoveryTests.tearDownClass.__func__)
    setUp=module.QtDiscoveryTests.setUp
    cleanup_window=module.QtDiscoveryTests.cleanup_window
    until=module.QtDiscoveryTests.until
    idle=module.QtDiscoveryTests.idle
    choose=module.QtDiscoveryTests.choose

    def test_same_root_retains_selection_expansion_and_items(self):
        w=self.window; job=self.root/'job'; job.mkdir(); keep=job/'keep.pdf'; keep.write_bytes(b'a'); gone=job/'gone.txt'; gone.touch()
        w.show(); self.until(self.idle)
        folder=w._download_tree_items[('job',)]; item=w._download_tree_items[('job','keep.pdf')]
        folder.setExpanded(True); w.download_tree.setCurrentItem(item)
        keep.write_bytes(b'new contents'); gone.unlink(); (job/'new.txt').touch()
        self.choose(self.root); self.until(self.idle)
        self.assertIs(w._download_tree_items[('job','keep.pdf')],item)
        self.assertIs(w.download_tree.currentItem(),item); self.assertTrue(folder.isExpanded())
        self.assertEqual(item.text(1),'12 B'); self.assertNotIn(('job','gone.txt'),w._download_tree_items)
        self.assertIn(('job','new.txt'),w._download_tree_items)

    def test_scoped_deletion_and_search(self):
        w=self.window; old=self.root/'old'; old.mkdir(); (old/'historical.txt').touch()
        job=self.root/'job'; job.mkdir(); f=job/'match.pdf'; f.touch(); (job/'other.txt').touch()
        w.show(); self.until(self.idle); w.download_search.setText('pdf')
        self.until(lambda:w._download_tree_items[('job','other.txt')].isHidden())
        f.unlink(); (old/'historical.txt').unlink(); w._queue_job_reconciliation(job); self.until(self.idle)
        self.assertNotIn(('job','match.pdf'),w._download_tree_items)
        self.assertTrue(w._download_tree_items[('job',)].isHidden())
        self.assertIn(('old','historical.txt'),w._download_tree_items)

    def test_incomplete_scan_does_not_remove(self):
        w=self.window; f=self.root/'old.txt'; f.touch(); w.show(); self.until(self.idle); f.unlink()
        with patch.object(self.module,'scan',return_value=self.module.ScanResult('incomplete',errors=1)):
            self.choose(self.root); self.until(self.idle)
        self.assertIn(('old.txt',),w._download_tree_items); self.assertEqual(w._discovery_notice_kind,'incomplete')

    def test_file_directory_transitions(self):
        w=self.window; path=self.root/'change'; path.touch(); w.show(); self.until(self.idle)
        path.unlink(); path.mkdir(); (path/'child.txt').touch(); self.choose(self.root); self.until(self.idle)
        self.assertEqual(w._download_tree_items[('change',)].text(2),'Folder')
        self.assertIn(('change','child.txt'),w._download_tree_items)
        (path/'child.txt').unlink(); path.rmdir(); path.touch(); self.choose(self.root); self.until(self.idle)
        self.assertEqual(set(w._download_tree_items),{('change',)})
        self.assertNotEqual(w._download_tree_items[('change',)].text(2),'Folder')

    def test_completion_scope_on_all_outcomes(self):
        w=self.window; w.show(); self.until(self.idle)
        from types import SimpleNamespace
        for label,failed,summary in [('success',False,{'stopped':False}),('stop',False,{'stopped':True}),('failure',True,None)]:
            job=self.root/label; job.mkdir(); (job/'done.txt').touch()
            fake=SimpleNamespace(folder=str(job),summary=summary,error_message='injected',failed=failed,deleteLater=lambda:None)
            w.worker=fake
            with patch.object(w,'_crawl_completed'),patch.object(w,'_crawl_failed'),patch.object(w,'_automatic_export_session_log'),patch.object(self.module,'scan',wraps=self.module.scan) as scan:
                w._worker_finished(); self.until(self.idle)
                self.assertEqual(scan.call_count,1); self.assertEqual(scan.call_args.kwargs['scope'],(label,))
            self.assertIn((label,'done.txt'),w._download_tree_items)

if __name__=='__main__': unittest.main(verbosity=2)

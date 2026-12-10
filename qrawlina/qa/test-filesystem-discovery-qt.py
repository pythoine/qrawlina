#!/usr/bin/env python3
"""Actual Qt discovery/GUI integration gates, isolated from the network and home."""
from pathlib import Path
from threading import Event
from time import monotonic, sleep
import os, sys, tempfile, unittest
from unittest.mock import patch
os.environ.setdefault('QT_QPA_PLATFORM','offscreen')
try:
    from PyQt6.QtCore import QTimer
    from PyQt6.QtWidgets import QApplication, QFileDialog, QMessageBox
except ImportError:
    QApplication=None
sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
from qrawlina.filesystem_discovery import FileRecord, ScanResult, put_batch

@unittest.skipIf(QApplication is None,'PyQt6 unavailable')
class QtDiscoveryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.home=tempfile.TemporaryDirectory()
        cls.env=patch.dict(os.environ,{'HOME':cls.home.name,'USERPROFILE':cls.home.name}); cls.env.start()
        from qrawlina import qrawlina
        cls.module=qrawlina
        cls.app=QApplication.instance() or QApplication([])

    @classmethod
    def tearDownClass(cls):
        cls.env.stop(); cls.home.cleanup()

    def setUp(self):
        temp=tempfile.TemporaryDirectory(); self.addCleanup(temp.cleanup)
        self.base=Path(temp.name); self.root=self.base/'root'; self.root.mkdir()
        config=self.base/'config'; config.mkdir()
        for name,value in [('CONFIG_DIRECTORY',config),('CONFIG_FILE',config/'qrawlina.conf'),('LEGACY_EXP9_CONFIG_FILE',config/'old.conf'),('DEFAULT_DOWNLOAD_FOLDER',self.root)]:
            p=patch.object(self.module,name,value); p.start(); self.addCleanup(p.stop)
        self.window=self.module.QrawlinaWindow()
        self.addCleanup(self.cleanup_window)

    def cleanup_window(self):
        w=self.window
        if w.worker is not None:
            w.worker.stop(); w.worker.wait(5000)
            self.app.processEvents()
        w._wait_discovery_on_exit(); w.close(); self.app.processEvents()

    def until(self,predicate,timeout=5):
        deadline=monotonic()+timeout
        while not predicate() and monotonic()<deadline:
            self.app.processEvents(); sleep(.002)
        self.assertTrue(predicate(),'timed out waiting for GUI condition')

    def idle(self):
        w=self.window
        return (w._discovery_worker is None and w._metadata_worker is None
                and w._discovery_pending is None and not w._requests.files
                and not w._requests.scopes and not w._removing and not w._clear_tree_pending)

    def choose(self,root):
        with patch.object(QFileDialog,'getExistingDirectory',return_value=str(root)):
            self.window.choose_folder()

    def test_startup_progressive_search_and_live_precedence(self):
        w=self.window; entered=Event(); proceed=Event()
        pdf=self.root/'job'/'file.pdf'; pdf.parent.mkdir(); pdf.write_bytes(b'new contents')
        older=FileRecord(('job','file.pdf'),str(pdf),1,1)
        other=FileRecord(('job','other.txt'),str(pdf.parent/'other.txt'),2,2)
        def controlled(root,cancel,output,**kwargs):
            entered.set(); put_batch(output,(other,),cancel)
            deadline=monotonic()+5
            while not (proceed.is_set() or cancel.is_set()) and monotonic()<deadline: sleep(.005)
            if cancel.is_set(): return ScanResult('cancelled')
            put_batch(output,(older,),cancel); return ScanResult('complete',2)
        with patch.object(self.module,'scan',side_effect=controlled):
            self.assertFalse(entered.is_set()); self.assertIsNone(w._discovery_worker)
            w.show(); self.assertTrue(w.isVisible()); self.assertTrue(w.start_action.isEnabled())
            self.until(lambda:entered.is_set() and ('job','other.txt') in w._download_tree_items)
            self.assertFalse(self.idle())
            w.download_search.setText('pdf')
            self.until(lambda:w._download_tree_items[('job','other.txt')].isHidden())
            w.log_tabs.setCurrentIndex(w._review_index('activity')); tab=w.log_tabs.currentIndex()
            w._append_log(f'PDF: {pdf}')
            self.until(lambda:('job','file.pdf') in w._download_tree_items)
            proceed.set(); self.until(self.idle)
            item=w._download_tree_items[('job','file.pdf')]
            self.assertEqual(item.text(1),'12 B'); self.assertFalse(item.isHidden())
            self.assertFalse(w._download_tree_items[('job',)].isHidden())
            self.assertEqual(len(w._download_tree_items),3); self.assertEqual(w.log_tabs.currentIndex(),tab)
            w.download_search.clear(); self.until(lambda:not w._download_tree_items[('job','other.txt')].isHidden())
            self.assertTrue(w.download_tree.isSortingEnabled())

    def test_folder_switch_coalesces_and_discards_late_batch(self):
        w=self.window; a=self.root; b=self.base/'b'; c=self.base/'c'; b.mkdir(); c.mkdir(); (c/'current.txt').touch()
        entered=Event(); release=Event(); calls=[]; original=self.module.scan
        def controlled(root,cancel,output,**kwargs):
            calls.append(root)
            if root==a:
                entered.set(); release.wait(3)
                # Deliberately ignore cancellation for an already-produced late batch.
                output.put_nowait((FileRecord(('obsolete.txt',),str(a/'obsolete.txt'),0,0),))
                return ScanResult('complete',1)
            return original(root,cancel,output,**kwargs)
        with patch.object(self.module,'scan',side_effect=controlled):
            w.show(); self.until(entered.is_set)
            self.choose(b); self.choose(c); release.set(); self.until(self.idle)
        self.assertEqual(calls,[a,c]); self.assertEqual(set(w._download_tree_items),{('current.txt',)})
        generation=w._discovery_generation
        with patch.object(QFileDialog,'getExistingDirectory',return_value=''): w.choose_folder()
        self.assertEqual(w._discovery_generation,generation)

    def test_empty_missing_and_incomplete_notices(self):
        w=self.window; w.show(); self.until(self.idle)
        self.assertEqual(w._discovery_notice_kind,'empty'); self.assertIn('No downloaded files',w._discovery_notice.text(0))
        self.choose(self.root/'missing'); self.until(self.idle)
        self.assertIn('No download folder selected',w._discovery_notice.text(0))
        with patch.object(self.module,'scan',return_value=ScanResult('incomplete',errors=2)):
            self.choose(self.root); self.until(self.idle)
        self.assertEqual(w._discovery_notice_kind,'incomplete')
        self.assertIn('2 filesystem errors',w.download_tree.toolTip())

    def test_close_while_discovering(self):
        entered=Event(); cancelled=Event(); w=self.window
        def controlled(root,cancel,output,**kwargs):
            entered.set()
            if cancel.wait(5): cancelled.set()
            return ScanResult('cancelled')
        with patch.object(self.module,'scan',side_effect=controlled):
            w.show(); self.until(entered.is_set); w.close()
            self.until(lambda:not w.isVisible() and self.idle())
        self.assertTrue(cancelled.is_set())

    def test_start_stop_while_scan_running(self):
        w=self.window; entered=Event(); started=Event()
        def controlled(root,cancel,output,**kwargs):
            entered.set(); cancel.wait(5); return ScanResult('cancelled')
        class Summary:
            def to_dict(self): return {'stopped':True,'downloaded_files':1,'errors':0,'visited':1}
        class Crawler:
            def __init__(self,url,folder,**kwargs): self.folder=Path(folder)
            def crawl(self,stop_event,on_log,on_progress):
                f=self.folder/'complete.txt'; f.write_text('complete'); on_log(f'FILE: {f}'); started.set()
                stop_event.wait(5); return Summary()
        with patch.object(self.module,'scan',side_effect=controlled), patch.object(self.module,'SiteCrawler',Crawler), patch.object(QMessageBox,'information'):
            w.show(); self.until(entered.is_set); w.url_edit.setText('https://example.org/'); w.start_crawl()
            self.until(lambda:started.is_set() and any(k[-1]=='complete.txt' for k in w._download_tree_items)); w.stop_crawl()
            self.until(lambda:w.worker is None); self.assertTrue(any(k[-1]=='complete.txt' for k in w._download_tree_items))
            w.close(); self.until(lambda:not w.isVisible() and self.idle())

    def test_large_tree_heartbeat(self):
        # This is a real-widget timing measurement, not a hard machine-independent latency threshold.
        w=self.window; count=100000
        for i in range(count):
            d=self.root/f'{i//1000:03}'
            if i%1000==0: d.mkdir()
            (d/f'{i:06}.txt').touch()
        times=[]; timer=QTimer(); timer.setInterval(10); timer.timeout.connect(lambda:times.append(monotonic())); timer.start()
        start=monotonic(); w.show(); shown=monotonic()
        try: self.until(self.idle,timeout=180)
        finally: timer.stop()
        elapsed=monotonic()-start; gaps=sorted(b-a for a,b in zip(times,times[1:]))
        self.assertEqual(sum(len(k)==2 for k in w._download_tree_items),count)
        self.assertTrue(gaps)
        print(f'Qt 100000 files: show={shown-start:.3f}s, total={elapsed:.3f}s, heartbeat p95={gaps[int(.95*(len(gaps)-1))]*1000:.1f}ms',flush=True)

if __name__=='__main__': unittest.main(verbosity=2)

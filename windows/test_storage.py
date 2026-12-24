import hashlib
import io
import os
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch

import app_update
import callsign_audio
from local_retention import INSTALLER, old_snapshots, old_installers, prune
from shared_log import SharedLog, ID, parse
import speech_model


class Response(io.BytesIO):
    def geturl(self):
        return 'https://example.org/model'


class StorageTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        self.store = SharedLog(self.folder)
        self.store.initialize()

    def fill(self, count):
        for n in range(count):
            self.store.commit([], [{ID: str(n), 'CALL': 'LA1XYZ', 'QSO_DATE': '20261224',
                                    'TIME_ON': f'1200{n:02}', 'MODE': 'FT8'}])

    def test_retains_latest_twenty_real_snapshots_only(self):
        self.fill(26)
        folder = self.store.path.parent / 'backups'
        files = list(folder.glob('*.adi'))
        self.assertEqual(len(files), 20)
        self.assertEqual(sorted(len(parse(f.read_text())) for f in files), list(range(6, 26)))
        self.assertEqual(len(self.store.read()), 26)
        self.store.commit([], [])
        self.assertEqual(set(files), set(folder.glob('*.adi')))

    def test_existing_history_cleanup_spares_exports_and_cloud(self):
        self.fill(1)
        folder = self.store.path.parent / 'backups'
        keep = [folder/'manual.adi',folder/'20261224-123456-1234abcd-other.adi',
                self.folder/'cloud/backups/old.json',folder/'other/20261224-123456-1234abcd-hamnavigator.adi']
        for p in keep:
            p.parent.mkdir(exist_ok=True, parents=True)
            p.write_bytes(b'unchanged')
        for n in range(26):
            p = folder / f'20261224-1200{n:02}-abcdef12-hamnavigator.adi'
            p.write_bytes(self.store.path.read_bytes())
            os.utime(p, (1000000000 + n, 1000000000 + n))
        self.assertEqual(len(old_snapshots(self.store.path)), 7)
        self.assertEqual(len(self.store.initialize()), 1)
        self.assertEqual(len(list(folder.glob('*-hamnavigator.adi'))),20)
        self.assertTrue(all(p.read_bytes() == b'unchanged' for p in keep))

    def test_failed_write_does_not_expire_a_backup(self):
        self.fill(20)
        previous = self.store.path.read_bytes()
        with patch('shared_log.atomic', side_effect=OSError('disk full')), self.assertRaises(OSError):
            self.store.commit(self.store.read(), [])
        self.assertEqual(self.store.path.read_bytes(), previous)
        self.assertEqual(len(old_snapshots(self.store.path)),1)

    def cache(self):
        for name in ['v1.9.8','v1.9.9','v1.9.10','v1.9.99-beta','extras']:
            file = self.folder / name / INSTALLER
            file.parent.mkdir()
            file.write_bytes(b'old')
        (self.folder/'v1.9.8/other.exe').write_bytes(b'other')
        (self.folder/'v1.9.8/file.part').touch()

    def download(self, data):
        return app_update.download_update(
            dict(version='1.10.0', url='https://example.org/installer', size=3,
                 sha256=hashlib.sha256(b'new').hexdigest()),
            self.folder, lambda *_: None, threading.Event(), lambda *a, **k: Response(data))

    def test_verified_download_trims_numeric_versions_only(self):
        self.cache()
        self.assertEqual(self.download(b'new').read_bytes(), b'new')
        self.assertTrue((self.folder/'v1.9.10'/INSTALLER).exists())
        self.assertFalse((self.folder/'v1.9.9').exists())
        self.assertFalse((self.folder/'v1.9.8'/INSTALLER).exists())
        for p in ['v1.9.8/other.exe','v1.9.8/file.part','extras/'+INSTALLER,'v1.9.99-beta/'+INSTALLER]:
            self.assertTrue((self.folder/p).exists())

    def test_corrupt_download_does_not_prune(self):
        self.cache()
        with self.assertRaises(ValueError):
            self.download(b'bad')
        self.assertEqual(len(list(self.folder.rglob(INSTALLER))),5)

    def test_locked_file_can_be_retried(self):
        self.cache()
        with patch.object(Path,'unlink',side_effect=PermissionError('locked')), self.assertLogs('local_retention'):
            prune(old_installers,self.folder)
        self.assertEqual(len(old_installers(self.folder)),1)
        prune(old_installers,self.folder)
        self.assertEqual(old_installers(self.folder),[])


class SpeechTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)/'models/whisper-small'
        self.audio = callsign_audio.CallsignListener()
        self.m = self.audio.speech = speech_model.SpeechModel(self.folder)
        self.files = {name: (len(name),hashlib.sha256(name.encode()).hexdigest()) for name in speech_model.FILES}
        task = patch.object(speech_model, 'FILES', self.files)
        task.start()
        self.addCleanup(task.stop)

    def install(self):
        def get(url, timeout):
            self.assertTrue(url.startswith(speech_model.SOURCE))
            return Response(url.rsplit('/',1)[-1].encode())
        with patch('urllib.request.urlopen',side_effect=get):
            self.audio.manage_model('download')
            self.m.thread.join(5)
        self.assertTrue(self.audio.snapshot()['model_ready'])

    def test_optional_local_and_remove_only_verified_files(self):
        with patch('urllib.request.urlopen', side_effect=AssertionError('automatic network request')):
            self.assertFalse(self.audio.snapshot()['model_ready'])
            with self.assertRaises(ValueError):
                self.audio.require_model()
        self.install()
        extra=self.folder/'my-notes.txt'
        extra.write_text('mine')
        self.m.check()
        self.audio.manage_model('remove')
        self.m.thread.join(5)
        self.assertEqual(list(self.folder.iterdir()),[extra])

    def test_removal_never_deletes_modified_model(self):
        self.install()
        (self.folder/'model.bin').write_bytes(b'X'*9)
        self.audio.manage_model('remove')
        self.m.thread.join(5)
        self.assertTrue(self.m.status()['model_error'])
        self.assertEqual(len(list(self.folder.iterdir())),4)

    def test_corrupt_download_is_rejected_and_temp_files_removed(self):
        with patch('urllib.request.urlopen',return_value=Response(b'X'*len('config.json'))):
            self.audio.manage_model('download')
            self.m.thread.join(5)
        self.assertFalse(self.m.ready())
        self.assertTrue(self.m.status()['model_error'])
        self.assertEqual(list(self.folder.iterdir()),[])

    def test_background_download_cancels_and_disallows_duplicate(self):
        began,finish = threading.Event(),threading.Event()
        def get(url, timeout):
            began.set()
            finish.wait(3)
            return Response(b'config.json')
        with patch('urllib.request.urlopen',side_effect=get):
            self.audio.manage_model('download')
            self.assertTrue(began.wait(2))
            self.assertEqual(self.audio.snapshot()['model_task'],'download')
            with self.assertRaises(ValueError):
                self.audio.manage_model('download')
            self.audio.manage_model('cancel')
            finish.set()
            self.m.thread.join(5)
            self.assertEqual(list(self.folder.iterdir()),[])
            self.assertFalse(self.audio.snapshot()['model_task'])
        self.install()

    def test_busy_listener_does_not_remove_or_download(self):
        self.audio.state['processing'] = True
        for action in ['download','remove']:
            with self.assertRaises(ValueError):
                self.audio.manage_model(action)


if __name__ == '__main__':
    unittest.main()

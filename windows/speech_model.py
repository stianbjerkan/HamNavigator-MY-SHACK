"""Opt-in Whisper Small for local callsign recognition. No user audio is uploaded."""
import hashlib
import logging
import os
from pathlib import Path
import stat
import threading
import urllib.error
import urllib.request
import uuid

from local_retention import regular
import ui_language

SOURCE = ('https://huggingface.co/Systran/faster-whisper-small/resolve/'
          '536b0662742c02347bc0e980a01041f333bce120/')
FILES = {
    'config.json': (2370, 'b55496ac7940a7ae47d2c01eab40edfd8701feec1229d9cce3b40014383fb828'),
    'tokenizer.json': (2203239, 'fb7b63191e9bb045082c79fd742a3106a12c99513ab30df4a0d47fa6cb6fd0ab'),
    'vocabulary.txt': (459861, '34ce3fe1c5041027b3f8d42912270993f986dbc4bb34cf27f951e34a1e453913'),
    'model.bin': (483546902, '3e305921506d8872816023e4c273e75d2419fb89b24da97b4fe7bce14170d671'),
}
TOTAL = sum(size for size, _ in FILES.values())


class Cancelled(Exception):
    pass


class ModelError(Exception):
    pass


def verify(path, expected, cancel=None):
    digest = hashlib.sha256()
    with path.open('rb') as stream:
        while chunk := stream.read(1024 * 1024):
            if cancel and cancel.is_set():
                raise Cancelled()
            digest.update(chunk)
    if digest.hexdigest() != expected:
        raise ModelError('Filkontrollen feilet. Den lokale filen ble ikke endret.')


class SpeechModel:
    def __init__(self, directory):
        self.path = Path(directory)
        self.lock = threading.Lock()
        self.cancel = threading.Event()
        self.task = ''
        self.error = ''
        self.percent = 0
        self.thread = None

    def safe_folder(self):
        return regular(self.path.parent, stat.S_ISDIR) and regular(self.path, stat.S_ISDIR)

    def ready(self):
        return self.safe_folder() and all(
            regular(self.path / name, stat.S_ISREG) and (self.path / name).stat().st_size == size
            for name, (size, _) in FILES.items())

    def status(self):
        with self.lock:
            return dict(model_task=self.task, model_percent=self.percent,
                        model_error=ui_language.t(self.error) if self.error else '',
                        model_ready=not self.task and self.ready())

    def check(self):
        if not self.ready():
            raise ModelError('Last ned talemodellen i Kallesignallytter først.')
        for name, (_, checksum) in FILES.items():
            verify(self.path / name, checksum)

    def start(self, action):
        with self.lock:
            if action == 'cancel' and self.task == 'download':
                self.cancel.set()
                return
            if self.task or action not in ('download', 'remove'):
                raise ValueError(ui_language.t('Vent til talemodellen er ferdig behandlet.'))
            self.cancel.clear()
            self.error = ''
            self.percent = 0
            self.task = action
            self.thread = threading.Thread(target=self._run, name='Whisper-' + action, daemon=False)
            try:
                self.thread.start()
            except RuntimeError:
                self.task = ''
                raise

    def _run(self):
        error = ''
        try:
            if self.task == 'remove':
                # Only remove the four verified distribution files, never user files.
                self.check()
                for name in reversed(FILES):
                    (self.path / name).unlink()
            else:
                self._download()
        except Cancelled:
            pass
        except ModelError as exc:
            error = str(exc)
        except (urllib.error.URLError, TimeoutError, ConnectionError):
            error = 'Kunne ikke laste ned talemodellen. Kontroller nettet og prøv igjen.'
        except OSError:
            logging.exception('Failed to update local speech model')
            error = 'Kontroller ledig plass og skrivetilgang til modellmappen.'
        except Exception:
            logging.exception('Speech model operation failed')
            error = 'Kunne ikke behandle talemodellen. Prøv igjen.'
        finally:
            with self.lock:
                self.error = error
                self.task = ''

    def _download(self):
        for folder in (self.path.parent, self.path):
            folder.mkdir(exist_ok=True)
            if not regular(folder, stat.S_ISDIR):
                raise ModelError('Kontroller ledig plass og skrivetilgang til modellmappen.')
        received = 0
        for name, (size, checksum) in FILES.items():
            if self.cancel.is_set():
                raise Cancelled()
            target = self.path / name
            if os.path.lexists(target):
                if not regular(target, stat.S_ISREG):
                    raise ModelError('Kontroller ledig plass og skrivetilgang til modellmappen.')
                verify(target, checksum, self.cancel)
                received += size
                continue
            part = target.with_name('.' + name + '.' + uuid.uuid4().hex + '.part')
            try:
                digest = hashlib.sha256()
                length = 0
                with urllib.request.urlopen(SOURCE + name, timeout=30) as response, part.open('xb') as f:
                    if not response.geturl().startswith('https://'):
                        raise ModelError('Filkontrollen feilet. Den lokale filen ble ikke endret.')
                    while chunk := response.read(1024 * 1024):
                        if self.cancel.is_set():
                            raise Cancelled()
                        length += len(chunk)
                        if length > size:
                            raise ModelError('Filkontrollen feilet. Den lokale filen ble ikke endret.')
                        digest.update(chunk)
                        f.write(chunk)
                        with self.lock:
                            self.percent = (received + length) * 100 // TOTAL
                    f.flush()
                    os.fsync(f.fileno())
                if self.cancel.is_set():
                    raise Cancelled()
                if length != size or digest.hexdigest() != checksum or os.path.lexists(target):
                    raise ModelError('Filkontrollen feilet. Den lokale filen ble ikke endret.')
                part.rename(target)
                received += length
            finally:
                part.unlink(missing_ok=True)

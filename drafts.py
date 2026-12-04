"""Store one recoverable edit per executable, using an atomic local snapshot."""

from dataclasses import dataclass
from hashlib import sha256
import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile


@dataclass(frozen=True)
class DraftStore:
    path: Path

    @classmethod
    def for_executable(cls, executable):
        identity = sha256(os.path.normcase(str(Path(executable).resolve())).encode()).hexdigest()[:24]
        directory = Path(os.environ.get('LOCALAPPDATA') or (Path.home() / 'AppData' / 'Local'))
        return cls(directory / 'EditorPDF' / identity / 'rascunho.bin')

    def save(self, data, filename, signature_fields):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        metadata = json.dumps({'filename': filename, 'signature_fields': signature_fields}).encode()
        with NamedTemporaryFile(dir=self.path.parent, delete=False) as stream:
            temporary = Path(stream.name)
            try:
                stream.write(metadata + b'\n')
                stream.write(data)
                stream.flush()
                os.fsync(stream.fileno())
                stream.close()
                temporary.replace(self.path)
            finally:
                stream.close()
                temporary.unlink(missing_ok=True)

    def load(self):
        with self.path.open('rb') as stream:
            metadata = json.loads(stream.readline(65_536))
            return stream.read(), metadata['filename'], metadata['signature_fields']

    def discard(self):
        self.path.unlink(missing_ok=True)

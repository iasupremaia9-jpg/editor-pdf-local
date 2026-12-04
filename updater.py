"""Install verified desktop releases from the project's public GitHub repository."""

from hashlib import sha256
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import time
from urllib.request import Request, urlopen

VERSION = '0.3.1'
REPOSITORY = 'iasupremaia9-jpg/editor-pdf-local'
ASSET = 'Editor-de-PDF-Windows-x64.exe'
RELEASES = f'https://api.github.com/repos/{REPOSITORY}/releases/latest'
HEADERS = {'User-Agent': f'Editor-de-PDF/{VERSION}'}


def latest_release():
    with urlopen(Request(RELEASES, headers=HEADERS), timeout=12) as response:
        release = json.load(response)
    tag = release.get('tag_name', '')
    if release.get('prerelease') or release.get('draft') or not re.fullmatch(r'v\d+\.\d+\.\d+', tag):
        return None
    version = tag[1:]
    if tuple(map(int, version.split('.'))) <= tuple(map(int, VERSION.split('.'))):
        return None
    expected = f'https://github.com/{REPOSITORY}/releases/download/{tag}/{ASSET}'
    for asset in release.get('assets', []):
        digest = asset.get('digest') or ''
        if (asset.get('browser_download_url') == expected and re.fullmatch(r'sha256:[0-9a-f]{64}', digest)
                and 0 < asset.get('size', 0) <= 250 * 1024 * 1024):
            return {'version': version, 'url': expected, 'digest': digest[7:], 'size': asset['size']}
    raise ValueError('A nova versão ainda não tem um instalador verificável para Windows.')


def restart(executable, *args):
    environment = dict(os.environ, PYINSTALLER_RESET_ENVIRONMENT='1')
    subprocess.Popen([str(executable), *map(str, args)], env=environment)


def stage_release(release):
    target = Path(sys.executable).resolve()
    stage = Path(tempfile.mkdtemp(prefix=f'.{target.name}.update-', dir=target.parent))
    binary = stage / ASSET
    digest = sha256()
    length = 0
    try:
        with urlopen(Request(release['url'], headers=HEADERS), timeout=40) as response, binary.open('xb') as file:
            while chunk := response.read(1024 * 1024):
                length += len(chunk)
                if length > release['size']:
                    raise ValueError('O tamanho do download é diferente do publicado.')
                digest.update(chunk)
                file.write(chunk)
        if length != release['size'] or digest.hexdigest() != release['digest']:
            raise ValueError('A integridade do download não pôde ser confirmada.')
        restart(binary, '--aplicar-atualizacao', target)
    except Exception:
        binary.unlink(missing_ok=True)
        stage.rmdir()
        raise


def valid_stage(stage, target):
    prefix = f'.{target.name}.update-'
    return stage.parent == target.parent and stage.name.startswith(prefix) and len(stage.name) > len(prefix)


def install_staged(target):
    staged = Path(sys.executable).resolve()
    target = Path(target).resolve()
    if staged.name != ASSET or not valid_stage(staged.parent, target) or not target.is_file():
        raise ValueError('O destino da atualização não pôde ser confirmado.')
    replacement = staged.with_name('replacement.tmp')
    try:
        shutil.copyfile(staged, replacement)
        for attempt in range(90):
            try:
                os.replace(replacement, target)
                break
            except PermissionError:
                if attempt == 89:
                    raise ValueError('Feche outras janelas do Editor de PDF e tente atualizar novamente.')
                time.sleep(.5)
    finally:
        replacement.unlink(missing_ok=True)
    restart(target, '--limpar-atualizacao', staged.parent)


def clean_stage(stage):
    stage = Path(stage).resolve()
    if not valid_stage(stage, Path(sys.executable).resolve()):
        return
    for _ in range(60):
        try:
            (stage / ASSET).unlink(missing_ok=True)
            stage.rmdir()
            return
        except FileNotFoundError:
            return
        except OSError:
            time.sleep(.5)

import base64
import json
from collections import defaultdict
from hashlib import sha256
from io import BytesIO
import re
from pathlib import Path
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Lock
from urllib.error import URLError
from urllib.request import urlopen
from urllib.parse import urlsplit, parse_qs, quote
import webbrowser

ROOT = Path(__file__).resolve().parent
TESSDATA = ROOT / 'tessdata'
EDITOR_PORT = 65212
sys.path.insert(0, str(ROOT / 'dependencias'))
import pymupdf as pdf

pdf.TOOLS.set_small_glyph_heights(True)


def spans(page):
    result = []
    for block in page.get_text('dict', flags=pdf.TEXTFLAGS_DICT & ~pdf.TEXT_PRESERVE_IMAGES)['blocks']:
        for line in block.get('lines', []):
            if line['dir'] == (1.0, 0.0) and not line['wmode']:
                result.extend(span for span in line['spans'] if span['text'].strip())
    return result


def font_key(name):
    key = re.sub(r'[^a-z0-9]', '', re.sub(r'^[A-Z]{6}\+', '', name).lower())
    return key.removesuffix('regular')


def restore_font_mapping(page, font, name):
    try:
        from fontTools.ttLib import TTFont, newTable
        from fontTools.ttLib.tables._c_m_a_p import CmapSubtable
    except ImportError:
        return font

    glyphs = defaultdict(set)
    for trace in page.get_texttrace():
        if font_key(trace['font']) == font_key(name):
            for codepoint, glyph, *_ in trace['chars']:
                if 0 < codepoint <= 0x10ffff and glyph > 0:
                    glyphs[codepoint].add(glyph)
    if not glyphs:
        return font
    try:
        with TTFont(BytesIO(font.buffer)) as original:
            names = original.getGlyphOrder()
            mapping = dict(original.getBestCmap() or {})
            for codepoint, indices in glyphs.items():
                if len(indices) == 1 and not font.has_glyph(codepoint):
                    glyph = next(iter(indices))
                    if glyph < len(names):
                        mapping[codepoint] = names[glyph]
            if not mapping:
                return font
            table = CmapSubtable.newSubtable(12)
            table.platformID, table.platEncID, table.language = 3, 10, 0
            table.cmap = mapping
            original['cmap'] = newTable('cmap')
            original['cmap'].tableVersion = 0
            original['cmap'].tables = [table]
            data = BytesIO()
            original.save(data)
        return pdf.Font(fontbuffer=data.getvalue())
    except Exception:
        # The original may use a font format that cannot be read as OpenType.
        return font


def original_font(page, name, value):
    key = font_key(name)
    buffers = set()
    for xref, _, _, base_name, *_ in page.get_fonts():
        if xref and font_key(base_name) == key:
            _, _, _, buffer = page.parent.extract_font(xref)
            if buffer:
                buffers.add(buffer)
    if len(buffers) == 1:
        try:
            font = pdf.Font(fontbuffer=next(iter(buffers)))
            if any(not font.has_glyph(ord(c)) for c in value):
                font = restore_font_mapping(page, font, name)
            return font, None
        except (RuntimeError, ValueError):
            pass
    if not buffers:
        standard = next((font for font in pdf.Base14_fontdict.values()
                         if font_key(font) == key), None)
        if standard and standard not in {'Symbol', 'ZapfDingbats'}:
            return pdf.Font(fontname=standard), standard
    raise ValueError(f'Não foi possível reutilizar a fonte original ({name}).')


def replace_span(page, items, index, value, removals, insertions):
    span = items[index]
    if value == span['text']:
        return False
    if any(ord(c) < 32 or ord(c) == 127 for c in value):
        raise ValueError('Digitar apenas uma linha por trecho.')
    if any(a.type[0] == pdf.PDF_ANNOT_REDACT for a in page.annots()):
        raise ValueError('A página tem marcações de redação pendentes.')
    box = pdf.Rect(span['bbox'])
    region = pdf.Rect(box.x0 + .001, box.y0 + .001, box.x1 - .001, box.y1 - .001)
    if region.is_empty or any(i != index and region.intersects(pdf.Rect(s['bbox'])) for i, s in enumerate(items)):
        raise ValueError('Há trechos sobrepostos. A alteração foi cancelada.')
    if value:
        font, standard = original_font(page, span['font'], value)
        missing = ''.join(dict.fromkeys(c for c in value if not font.has_glyph(ord(c))))
        if missing:
            raise ValueError(f'A fonte original ({span["font"]}) não tem estes caracteres: {missing}')
        if standard:
            try:
                value.encode('cp1252')
            except UnicodeEncodeError as error:
                raise ValueError(f'O texto contém caracteres incompatíveis com {standard} neste PDF.') from error
        size = span['size']
        if font.text_length(value, fontsize=size) > box.width + 0.25:
            raise ValueError('O novo texto não cabe no trecho com o tamanho original da fonte.')
        insertions.append((span['origin'], value, size, font, standard, pdf.sRGB_to_pdf(span['color'])))
    removals.append(region)
    return True


def apply_edits(data, edits):
    if not edits:
        return data
    with pdf.open(stream=data, filetype='pdf') as doc:
        if not doc.permissions & pdf.PDF_PERM_MODIFY:
            raise ValueError('Este PDF permite visualização e restringe alterações.')
        changed = False
        for number, updates in edits.items():
            page = doc[number]
            items = spans(page)
            removals, insertions = [], []
            for index, value in updates.items():
                try:
                    changed |= replace_span(page, items, index, value, removals, insertions)
                except ValueError as error:
                    raise ValueError(f'Página {number + 1}. {error}') from error
            if removals:
                for region in removals:
                    page.add_redact_annot(region, fill=False, cross_out=False)
                page.apply_redactions(images=0, graphics=0, text=0)
            for origin, value, size, font, standard, color in insertions:
                name = standard
                if name is None:
                    name = 'EditorFont' + sha256(font.buffer).hexdigest()[:24]
                    page.insert_font(fontname=name, fontbuffer=font.buffer)
                page.insert_text(origin, value, fontsize=size, fontname=name, color=color)
        return doc.tobytes(garbage=4, deflate=True) if changed else data


def find_matches(data, term):
    if not term.strip() or len(term) > 300:
        raise ValueError('Digite um termo de busca de até 300 caracteres.')
    pattern = re.compile(''.join('[ \u00a0]' if c in ' \u00a0' else re.escape(c) for c in term), re.IGNORECASE)
    with pdf.open(stream=data, filetype='pdf') as doc:
        for number, page in enumerate(doc):
            for index, span in enumerate(spans(page)):
                value = span['text']
                for match in pattern.finditer(value):
                    yield dict(page=number, index=index, text=value, start=match.start(), end=match.end())


def search(data, term):
    from itertools import islice
    matches = list(islice(find_matches(data, term), 501))
    if len(matches) > 500:
        raise ValueError('Mais de 500 ocorrências. Use um termo mais específico.')
    return matches


def replace_matches(data, payload):
    if payload['version'] != sha256(data).hexdigest():
        raise ValueError('O PDF mudou. Pesquise novamente antes de aplicar.')
    matches = search(data, payload['term'])
    replacement = payload['replacement']
    selected = sorted(set(payload['selected']), reverse=True)
    if not selected or selected[-1] < 0 or selected[0] >= len(matches):
        raise ValueError('Selecione pelo menos uma ocorrência válida.')
    edits = defaultdict(dict)
    for match_id in selected:
        match = matches[match_id]
        page_edits = edits[match['page']]
        index = match['index']
        value = page_edits.get(index, match['text'])
        page_edits[index] = value[:match['start']] + replacement + value[match['end']:]
    return apply_edits(data, edits)


def recognize_page(data, number, language):
    if language not in {'por', 'eng', 'por+eng'}:
        raise ValueError('Selecione um idioma disponível.')
    with pdf.open(stream=data, filetype='pdf') as doc:
        if not doc.permissions & pdf.PDF_PERM_COPY:
            raise ValueError('Este PDF restringe a extração de texto.')
        if not 0 <= number < len(doc):
            raise ValueError('Página inválida.')
        page = doc[number]
        dpi = max(1, min(300, int(72 * 4200 / max(page.rect.width, page.rect.height))))
        recognized = page.get_textpage_ocr(language=language, dpi=dpi, full=True, tessdata=str(TESSDATA))
        return page.get_text(textpage=recognized, sort=True).strip()


class Editor(BaseHTTPRequestHandler):
    lock = Lock()
    data = None
    previous = None
    filename = 'documento.pdf'
    signature_fields = False

    def send(self, body, kind='application/json', status=200, filename=None):
        self.send_response(status)
        self.send_header('Content-Type', kind)
        self.send_header('Cache-Control', 'no-store')
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('Cross-Origin-Resource-Policy', 'same-origin')
        if filename:
            self.send_header('Content-Disposition', "attachment; filename*=UTF-8''" + quote(filename, safe=''))
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def result(self, value, status=200):
        self.send(json.dumps(value).encode(), status=status)

    def do_GET(self):
        with self.lock:
            self.get()

    def get(self):
        if self.headers.get('Host') != f'127.0.0.1:{self.server.server_port}':
            self.send_error(403)
            return
        path = urlsplit(self.path)
        try:
            if path.path == '/':
                self.send((ROOT / 'editor.html').read_bytes(), 'text/html; charset=utf-8')
            elif path.path == '/editor-health':
                self.send(b'editor-pdf-ocr', 'text/plain')
            elif path.path == '/download' and self.data:
                name = Path(self.filename).stem + ' - editado.pdf'
                self.send(self.data, 'application/pdf', filename=name if self.previous else self.filename)
            elif path.path == '/page' and self.data:
                number = int(parse_qs(path.query)['n'][0])
                with pdf.open(stream=self.data, filetype='pdf') as doc:
                    page = doc[number]
                    scale = min(1.5, 1500 / max(page.rect.width, page.rect.height))
                    image = page.get_pixmap(matrix=pdf.Matrix(scale, scale))
                    regions = []
                    for span in spans(page):
                        rect = pdf.Rect(span['bbox']) * page.rotation_matrix
                        x0, y0, x1, y1 = rect
                        regions.append([span['text'], x0 / page.rect.width, y0 / page.rect.height,
                                        (x1-x0) / page.rect.width, (y1-y0) / page.rect.height,
                                        span['font'], span['size']])
                    self.result(dict(image=base64.b64encode(image.tobytes()).decode(), regions=regions,
                                     count=len(doc), name=self.filename, undo=self.previous is not None,
                                     signatureFields=self.signature_fields))
            else:
                self.send_error(404)
        except Exception as error:
            self.result(dict(error=str(error)), 400)

    def do_POST(self):
        with self.lock:
            self.post()

    def post(self):
        host = f'127.0.0.1:{self.server.server_port}'
        if self.headers.get('Host') != host or self.headers.get('Origin') != 'http://' + host:
            self.send_error(403)
            return
        try:
            length = int(self.headers['Content-Length'])
            if not 0 <= length <= 100 * 1024 * 1024:
                raise ValueError('O limite por arquivo é de 100 MB.')
            body = self.rfile.read(length)
            state = type(self)
            if self.path == '/open':
                with pdf.open(stream=body, filetype='pdf') as doc:
                    if not doc.is_pdf or doc.needs_pass or not len(doc):
                        raise ValueError('Abra um PDF válido sem senha.')
                    signature_fields = doc.get_sigflags() > 0 or any(
                        field.field_type == pdf.PDF_WIDGET_TYPE_SIGNATURE
                        for page in doc for field in page.widgets()
                    )
                state.data, state.previous = body, None
                state.signature_fields = signature_fields
                state.filename = parse_qs(urlsplit(self.headers.get('X-Filename', '?')).query).get('name', ['documento.pdf'])[0]
            elif self.path == '/edit' and self.data:
                edit = json.loads(body)
                updated = apply_edits(self.data, {edit['page']: {edit['index']: edit['text']}})
                if updated != self.data:
                    state.previous, state.data = self.data, updated
            elif self.path == '/search' and self.data:
                term = json.loads(body)['term']
                self.result(dict(matches=search(self.data, term), version=sha256(self.data).hexdigest()))
                return
            elif self.path == '/replace' and self.data:
                updated = replace_matches(self.data, json.loads(body))
                if updated != self.data:
                    state.previous, state.data = self.data, updated
            elif self.path == '/ocr' and self.data:
                options = json.loads(body)
                self.result(dict(text=recognize_page(self.data, options['page'], options['language'])))
                return
            elif self.path == '/undo' and self.previous:
                state.data, state.previous = self.previous, None
            else:
                self.send_error(404)
                return
            self.result(dict(ok=True))
        except Exception as error:
            self.result(dict(error=str(error)), 400)


def main():
    import argparse
    from threading import Thread

    parser = argparse.ArgumentParser()
    parser.add_argument('--porta', type=int, default=EDITOR_PORT)
    parser.add_argument('--sem-navegador', action='store_true')
    options = parser.parse_args()
    url = f'http://127.0.0.1:{options.porta}/'
    open_browser = not options.sem_navegador
    try:
        server = ThreadingHTTPServer(('127.0.0.1', options.porta), Editor)
    except OSError:
        try:
            with urlopen(url + 'editor-health', timeout=2) as response:
                existing_editor = response.read(64) == b'editor-pdf-ocr'
        except (URLError, TimeoutError):
            existing_editor = False
        if not existing_editor:
            print(f'Não foi possível abrir o editor. A porta {options.porta} está ocupada.', flush=True)
            return 1
        if open_browser:
            webbrowser.open(url)
        return 0
    with server:
        print(f'Editor aberto em {url}. Mantenha esta janela aberta durante o uso.', flush=True)
        if open_browser:
            Thread(target=webbrowser.open, args=(url,), daemon=True).start()
        server.serve_forever()


if __name__ == '__main__':
    sys.exit(main())


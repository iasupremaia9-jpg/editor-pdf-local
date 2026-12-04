import base64
import json
from collections import defaultdict
from hashlib import sha256
from io import BytesIO
import re
from secrets import token_urlsafe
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
ROBOTO_REGULAR = ROOT / 'fonts' / 'Roboto-Regular.ttf'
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
    embedded = None
    if len(buffers) == 1:
        try:
            embedded = pdf.Font(fontbuffer=next(iter(buffers)))
            if any(not embedded.has_glyph(ord(c)) for c in value):
                embedded = restore_font_mapping(page, embedded, name)
            if all(embedded.has_glyph(ord(c)) for c in value):
                return embedded, None
        except (RuntimeError, ValueError):
            pass
    if key == 'roboto' and ROBOTO_REGULAR.is_file():
        return pdf.Font(fontfile=str(ROBOTO_REGULAR)), None
    if embedded is not None:
        return embedded, None
    if not buffers:
        standard = next((font for font in pdf.Base14_fontdict.values()
                         if font_key(font) == key), None)
        if standard and standard not in {'Symbol', 'ZapfDingbats'}:
            return pdf.Font(fontname=standard), standard
    raise ValueError(f'Não foi possível reutilizar a fonte original ({name}).')


def available_width(page, items, index, box):
    right = page.cropbox.width - 8
    for other_index, span in enumerate(items):
        other = pdf.Rect(span['bbox'])
        if other_index != index and other.x1 > box.x1 and other.y0 < box.y1 and other.y1 > box.y0:
            right = min(right, other.x0 - 2)
    for _, coordinates in page.get_bboxlog():
        other = pdf.Rect(coordinates)
        if other.x0 >= box.x1 - 0.25 and other.y0 < box.y1 and other.y1 > box.y0:
            right = min(right, other.x0 - 2)
    for other in [a.rect for a in page.annots()] + [w.rect for w in page.widgets()]:
        if other.x1 > box.x1 and other.y0 < box.y1 and other.y1 > box.y0:
            right = min(right, other.x0 - 2)
    return max(box.width, right - box.x0)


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
        width = font.text_length(value, fontsize=size)
        if width > box.width + 0.25 and width > available_width(page, items, index, box):
            raise ValueError('O novo texto não cabe no espaço livre desta linha com o tamanho original da fonte.')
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


def render_page(page, clip=None, width=1800):
    bounds = clip if clip is not None else page.rect
    if clip is not None:
        scale = min(2.5, 1500 / max(bounds.width, bounds.height))
    else:
        scale = min(width / bounds.width, 4400 / max(bounds.width, bounds.height),
                    (12_000_000 / (bounds.width * bounds.height)) ** 0.5)
    image = page.get_pixmap(matrix=pdf.Matrix(scale, scale), clip=clip)
    return base64.b64encode(image.tobytes()).decode()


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
        text = page.get_text(textpage=recognized, sort=True).strip()
        native = [pdf.Rect(line['bbox']) for block in page.get_text('dict', flags=0)['blocks']
                  for line in block.get('lines', [])]
        scanned = [pdf.Rect(image['bbox']) for image in page.get_image_info()] if not page.rotation else []
        lines = [(pdf.Rect(line['bbox']), ''.join(span['text'] for span in line['spans']))
                 for block in page.get_text('dict', textpage=recognized, sort=True)['blocks']
                 for line in block.get('lines', []) if line['dir'] == (1.0, 0.0)]
        editable = []
        editable_page = bool(doc.permissions & pdf.PDF_PERM_MODIFY)
        obstacles = native + [a.rect for a in page.annots()] + [w.rect for w in page.widgets()]
        for index, (box, value) in enumerate(lines):
            region = box + (-0.75, -0.75, 0.75, 0.75)
            if (editable_page and value.strip() and region in page.rect and any(region in image for image in scanned)
                    and not any(region.intersects(other) for other in obstacles)
                    and not any(j != index and region.intersects(other) for j, (other, _) in enumerate(lines))):
                editable.append({'text': value, 'box': list(region)})
        return text, editable


def preview_scan_edit(data, number, line, value):
    if value == line['text']:
        raise ValueError('Digite um texto diferente para gerar a prévia.')
    if len(value) > 500 or any(ord(c) < 32 or ord(c) == 127 for c in value):
        raise ValueError('Digite apenas uma linha de até 500 caracteres.')
    with pdf.open(stream=data, filetype='pdf') as doc:
        page = doc[number]
        if any(a.type[0] == pdf.PDF_ANNOT_REDACT for a in page.annots()):
            raise ValueError('A página tem marcações de redação pendentes.')
        region = pdf.Rect(line['box'])
        context = (region + (-18, -14, 18, 14)) & page.rect
        before = render_page(page, context)
        sample = page.get_pixmap(matrix=pdf.Matrix(2, 2), clip=region, alpha=False)
        edge = [sample.pixel(x, y) for x in (0, sample.width - 1) for y in (0, sample.height - 1)]
        fill = tuple(sorted(color[i] for color in edge)[2] / 255 for i in range(3))
        font = pdf.Font(fontname='helv')
        try:
            value.encode('cp1252')
        except UnicodeEncodeError as error:
            raise ValueError('A fonte usada na imagem não suporta algum caractere digitado.') from error
        if any(not font.has_glyph(ord(c)) for c in value):
            raise ValueError('A fonte usada na imagem não suporta algum caractere digitado.')
        size = min((region.height - 1.5) / (font.ascender - font.descender),
                   (region.width - 1.5) / max(font.text_length(value, fontsize=1), 0.01))
        if value and size < 5:
            raise ValueError('O novo texto não cabe no trecho escaneado.')
        page.add_redact_annot(region, fill=fill, cross_out=False)
        page.apply_redactions(images=2, graphics=0, text=1)
        if value:
            color = (1, 1, 1) if sum(fill) / 3 < 0.45 else (0, 0, 0)
            point = (region.x0 + 0.75, region.y0 + (region.height + size * (font.ascender + font.descender)) / 2)
            page.insert_text(point, value, fontsize=size, fontname='helv', color=color)
        return doc.tobytes(garbage=4, deflate=True), before, render_page(page, context)


class Editor(BaseHTTPRequestHandler):
    lock = Lock()
    data = None
    original = None
    history = ()
    draft_store = None
    filename = 'documento.pdf'
    signature_fields = False
    ocr_lines = None
    scan_preview = None

    @classmethod
    def change_document(cls, data, history):
        if cls.draft_store:
            if data == cls.original:
                cls.draft_store.discard()
            else:
                cls.draft_store.save(data, cls.filename, cls.signature_fields)
        cls.data, cls.history = data, history
        cls.ocr_lines = cls.scan_preview = None

    @classmethod
    def record_change(cls, updated):
        if updated == cls.data:
            return
        history = (*cls.history, cls.data)[-10:]
        total = sum(map(len, history))
        while len(history) > 1 and total > 150 * 1024 * 1024:
            total -= len(history[0])
            history = history[1:]
        cls.change_document(updated, history)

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
            elif path.path == '/draft':
                self.result(dict(available=bool(self.draft_store and self.draft_store.path.is_file())))
            elif path.path == '/download' and self.data:
                name = Path(self.filename).stem + ' - editado.pdf'
                self.send(self.data, 'application/pdf', filename=name if self.data != self.original else self.filename)
            elif path.path == '/page' and self.data:
                query = parse_qs(path.query)
                number = int(query['n'][0])
                width = max(640, min(4400, int(query.get('width', ['1800'])[0])))
                with pdf.open(stream=self.data, filetype='pdf') as doc:
                    page = doc[number]
                    image = render_page(page, width=width)
                    regions = []
                    for span in spans(page):
                        rect = pdf.Rect(span['bbox']) * page.rotation_matrix
                        x0, y0, x1, y1 = rect
                        regions.append([span['text'], x0 / page.rect.width, y0 / page.rect.height,
                                        (x1-x0) / page.rect.width, (y1-y0) / page.rect.height,
                                        span['font'], span['size']])
                    self.result(dict(image=image, regions=regions, pageWidth=page.rect.width, pageHeight=page.rect.height,
                                     count=len(doc), name=self.filename, undo=bool(self.history),
                                     undoCount=len(self.history), dirty=self.data != self.original,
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
                if self.draft_store and self.draft_store.path.is_file():
                    if self.headers.get('X-Discard-Draft') != '1':
                        self.result(dict(error='Já existe um rascunho local.', draftConflict=True), 409)
                        return
                    self.draft_store.discard()
                state.data = state.original = body
                state.history = ()
                state.signature_fields = signature_fields
                state.filename = parse_qs(urlsplit(self.headers.get('X-Filename', '?')).query).get('name', ['documento.pdf'])[0]
            elif self.path == '/draft-recover' and self.draft_store:
                if self.data is not None:
                    raise ValueError('Feche o documento atual antes de recuperar um rascunho.')
                data, name, signature_fields = self.draft_store.load()
                with pdf.open(stream=data, filetype='pdf') as doc:
                    if not doc.is_pdf or doc.needs_pass or not len(doc):
                        raise ValueError('O rascunho local está incompleto.')
                state.data, state.original, state.history = data, None, ()
                state.filename, state.signature_fields = name, signature_fields
            elif self.path == '/draft-discard' and self.draft_store and self.data is None:
                self.draft_store.discard()
            elif self.path == '/edit' and self.data:
                edit = json.loads(body)
                updated = apply_edits(self.data, {edit['page']: {edit['index']: edit['text']}})
                state.record_change(updated)
            elif self.path == '/search' and self.data:
                term = json.loads(body)['term']
                self.result(dict(matches=search(self.data, term), version=sha256(self.data).hexdigest()))
                return
            elif self.path == '/replace' and self.data:
                updated = replace_matches(self.data, json.loads(body))
                state.record_change(updated)
            elif self.path == '/ocr' and self.data:
                options = json.loads(body)
                number = options['page']
                text, lines = recognize_page(self.data, number, options['language'])
                state.ocr_lines = (self.data, number, lines)
                state.scan_preview = None
                self.result(dict(text=text, lines=[line['text'] for line in lines]))
                return
            elif self.path == '/ocr-preview' and self.ocr_lines:
                edit = json.loads(body)
                original, number, lines = self.ocr_lines
                if original is not self.data or number != edit['page'] or not 0 <= edit['index'] < len(lines):
                    raise ValueError('Reconheça o texto da página novamente.')
                state.scan_preview = None
                updated, before, after = preview_scan_edit(original, number, lines[edit['index']], edit['text'])
                token = token_urlsafe(24)
                state.scan_preview = (original, updated, token)
                self.result(dict(before=before, after=after, token=token))
                return
            elif self.path == '/ocr-apply' and self.scan_preview:
                original, updated, token = self.scan_preview
                if original is not self.data or json.loads(body)['token'] != token:
                    raise ValueError('O PDF mudou. Gere uma nova prévia.')
                state.record_change(updated)
            elif self.path == '/undo' and self.history:
                state.change_document(self.history[-1], self.history[:-1])
            else:
                self.send_error(404)
                return
            if self.path in {'/open', '/edit', '/replace', '/undo'}:
                state.ocr_lines = state.scan_preview = None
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


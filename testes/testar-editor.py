import json
import os
from pathlib import Path
import subprocess
import sys

sys.path.insert(0, os.environ.get('EDITOR_CI_SOURCE', str(Path(__file__).resolve().parents[1])))
import editor


def example_pdf():
    pdf = editor.pdf
    with pdf.open() as document:
        page = document.new_page()
        xref = page.insert_font(fontname='SourceRoboto', fontfile=str(editor.ROBOTO_REGULAR))
        page.insert_text((48, 85), 'Relatorio local e dados anteriores', fontname='SourceRoboto', fontsize=8)
        _, refs = document.xref_get_key(xref, 'DescendantFonts')
        descendant = int(refs.strip('[]').split()[0])
        _, reference = document.xref_get_key(descendant, 'FontDescriptor')
        document.xref_set_key(int(reference.split()[0]), 'FontFile2', 'null')
        return document.tobytes(garbage=4)


def main(address):
    def request(route, body=None):
        command = ['curl.exe', '--noproxy', '*', '--fail', '--silent', '--show-error',
                   '--max-time', '15', '-H', 'Origin: ' + address, address + route]
        if isinstance(body, dict):
            body = json.dumps(body).encode()
        if body is not None:
            command.extend(['--data-binary', '@-'])
        return subprocess.check_output(command, input=body)

    assert request('/editor-health') == b'editor-pdf-ocr'
    original = example_pdf()
    request('/open', original)
    page = json.loads(request('/page?n=0&width=1650'))
    assert page['image'] and page['regions'][0][6] == 8
    assert request('/download') == original
    replacement = 'Edição já revisada'
    request('/edit', {'page': 0, 'index': 0, 'text': replacement})
    with editor.pdf.open(stream=request('/download'), filetype='pdf') as result:
        span = editor.spans(result[0])[0]
        assert span['text'].replace(chr(160), ' ') == replacement
        assert editor.font_key(span['font']) == 'roboto'
        assert span['size'] == 8
    request('/undo', b'')
    assert request('/download') == original
    print('Abertura, edição em Roboto Regular 8 pt, exportação e desfazer passaram.')


if __name__ == '__main__':
    main(sys.argv[1])

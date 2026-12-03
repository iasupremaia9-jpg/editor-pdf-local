# Editor de PDF Local

Edite texto selecionável, pesquise e substitua trechos em várias páginas e baixe uma cópia do PDF. O OCR reconhece texto em páginas escaneadas em português e inglês para pesquisa e cópia. Os documentos são processados no computador onde o editor é executado.

## Baixar para Windows

Na [versão de teste v0.1.0](https://github.com/iasupremaia9-jpg/editor-pdf-local/releases/tag/v0.1.0), baixe **Editor.de.PDF.exe** em **Assets** e abra o arquivo pelo Explorador do Windows. O aplicativo abre o editor no navegador e inclui o OCR.

## Executar no Windows com Python

Com o Python 3.12 instalado, baixe o código em **Code → Download ZIP**, extraia a pasta e abra o PowerShell nessa pasta.

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
powershell -NoProfile -ExecutionPolicy RemoteSigned -File .\instalar-ocr.ps1
.\.venv\Scripts\python.exe editor.py
```

O editor abre no navegador. Mantenha o terminal aberto enquanto estiver usando. Se quiser abrir manualmente, use `http://127.0.0.1:65212/`.

- O OCR é feito por página. O texto reconhecido pode ser pesquisado e copiado.
- A fonte usada para substituir um trecho pode diferir da original.
- Salvar uma cópia editada de um PDF assinado pode invalidar a assinatura digital da cópia.

## Licença

GNU AGPL v3. Os modelos de idioma do Tesseract são distribuídos com a licença incluída no diretório de dados do OCR.

# Editor de PDF Local

Edite texto selecionável, pesquise e substitua trechos em várias páginas e baixe uma cópia do PDF. O OCR reconhece texto em páginas escaneadas em português e inglês para pesquisa, cópia e edição de trechos com prévia. Os documentos são processados no computador onde o editor é executado.

## Baixar para Windows

Baixe **Editor-de-PDF-Windows-x64.exe** na [versão mais recente](https://github.com/iasupremaia9-jpg/editor-pdf-local/releases/latest) e abra pelo Explorador. A versão desktop abre em uma janela própria.

A partir da v0.2.0, use **Verificar atualizações** dentro do aplicativo. Se houver uma nova versão oficial, salve o PDF em edição e clique em **Atualizar e reiniciar**. O aplicativo verifica o download e substitui o executável no mesmo caminho.

### Recuperação de edições

A partir da v0.5.0, o aplicativo para Windows guarda um rascunho local do último PDF editado nas pastas do perfil do Windows. Se o editor fechar, use **Recuperar edição** na tela inicial. O botão **Desfazer** guarda até 10 etapas durante a sessão, sujeito ao tamanho do documento. Exporte o PDF em **Salvar cópia**. O rascunho pode ser descartado na tela inicial.

## Executar no Windows com Python

Com o Python 3.12 instalado, baixe o código em **Code → Download ZIP**, extraia a pasta e abra o PowerShell nessa pasta.

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
powershell -NoProfile -ExecutionPolicy RemoteSigned -File .\instalar-ocr.ps1
powershell -NoProfile -ExecutionPolicy RemoteSigned -File .\instalar-fontes.ps1
.\.venv\Scripts\python.exe editor.py
```

A barra de ferramentas agrupa navegação e zoom de um lado e edição, busca e OCR do outro. Use **Salvar cópia** no topo para exportar o PDF.

Use o controle **Zoom da página** para ampliar a visualização com uma prévia em maior resolução. O PDF baixado sem edições mantém o conteúdo do arquivo original.

O editor abre no navegador. Mantenha o terminal aberto enquanto estiver usando. Se quiser abrir manualmente, use `http://127.0.0.1:65212/`.

- Para editar uma linha escaneada, abra **Reconhecer texto (OCR)**, selecione o trecho e gere uma prévia. A edição modifica a área da imagem com uma fonte aproximada.
- A edição de texto selecionável mantém a fonte e o tamanho quando podem ser reutilizados. Quando a Roboto Regular do PDF não está disponível, o editor usa a cópia oficial que acompanha o aplicativo. Se o texto novo precisar de mais largura, o editor só avança pelo espaço livre na mesma linha.
- Salvar uma cópia editada de um PDF assinado pode invalidar a assinatura digital da cópia.

## Licença

GNU AGPL v3. Os modelos de idioma do Tesseract são distribuídos com a licença incluída no diretório de dados do OCR.

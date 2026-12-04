"""Windows desktop entry point for the local PDF editor."""

import ctypes
from http.server import ThreadingHTTPServer
import os
import sys
from threading import Thread
from urllib.error import HTTPError

import updater


class UpdateControls:
    def __init__(self):
        self.available = None

    def check_update(self):
        self.available = None
        try:
            self.available = updater.latest_release()
        except HTTPError as error:
            if error.code == 404:
                self.available = None
            else:
                return {'error': 'O GitHub não conseguiu consultar as atualizações. Tente novamente depois.'}
        except Exception as error:
            return {'error': str(error)}
        return {'version': self.available['version'] if self.available else None}

    def apply_update(self):
        if not self.available:
            return {'error': 'Verifique se existe uma atualização antes de continuar.'}
        try:
            updater.stage_release(self.available)
        except Exception as error:
            return {'error': str(error)}
        # The verified updater is running. Exit without waiting for the webview
        # callback to return, so the helper can replace the executable.
        os._exit(0)


def main():
    try:
        if len(sys.argv) == 3 and sys.argv[1] == '--aplicar-atualizacao':
            updater.install_staged(sys.argv[2])
            return 0
        if len(sys.argv) == 3 and sys.argv[1] == '--limpar-atualizacao':
            Thread(target=updater.clean_stage, args=(sys.argv[2],), daemon=True).start()

        import webview
        from drafts import DraftStore
        from editor import Editor

        class DesktopEditor(Editor):
            draft_store = DraftStore.for_executable(sys.executable if getattr(sys, 'frozen', False) else __file__)

            def log_message(self, format, *args):
                pass

        webview.settings['ALLOW_DOWNLOADS'] = True
        with ThreadingHTTPServer(('127.0.0.1', 0), DesktopEditor) as server:
            server_thread = Thread(target=server.serve_forever, daemon=True)
            server_thread.start()
            try:
                controls = UpdateControls() if getattr(sys, 'frozen', False) else None
                webview.create_window(
                    f'Editor de PDF {updater.VERSION}',
                    f'http://127.0.0.1:{server.server_port}/',
                    width=1100,
                    height=780,
                    min_size=(540, 480),
                    js_api=controls,
                )
                webview.start(gui='edgechromium')
            finally:
                server.shutdown()
                server_thread.join()
    except Exception as error:
        ctypes.windll.user32.MessageBoxW(
            None, str(error), 'Erro ao abrir o Editor de PDF', 0x10
        )
        return 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main())

from __future__ import annotations

import argparse
import logging
import queue
import threading
import tkinter as tk

from .config import load_config
from .gui.confirmation_window import ConfirmationWindow
from .gui.tray import TrayIcon
from .logging_config import setup_logging
from .session import Session, SessionManager
from .watcher import Watcher

logger = logging.getLogger(__name__)

POLL_QUEUE_MS = 500


class App:
    def __init__(self, config_path: str):
        self.config = load_config(config_path)
        setup_logging(self.config)

        self.ready_queue: "queue.Queue[Session]" = queue.Queue()
        self.session_manager = SessionManager(self.config, self.ready_queue)
        self.watcher = Watcher(self.config, self.session_manager)

        self.deferred_sessions: list[Session] = []
        self._current_window: ConfirmationWindow | None = None

        self.root = tk.Tk()
        self.root.withdraw()
        self.root.title("PhotoDermato")
        self.root.protocol("WM_DELETE_WINDOW", self.quit)

        self.tray = TrayIcon(
            is_paused=lambda: self.watcher.is_paused,
            on_toggle_pause=self._toggle_pause,
            on_quit=self.quit,
            list_deferred=self._deferred_labels,
            on_resume_deferred=self._requeue_deferred,
        )

    def run(self) -> None:
        threading.Thread(target=self.watcher.run, daemon=True).start()
        self.tray.start()
        self.root.after(POLL_QUEUE_MS, self._poll_ready_sessions)
        logger.info("PhotoDermato démarré.")
        self.root.mainloop()

    def quit(self) -> None:
        logger.info("Arrêt demandé.")
        self.watcher.stop()
        self.tray.stop()
        self.root.quit()

    def _toggle_pause(self) -> None:
        if self.watcher.is_paused:
            self.watcher.resume()
        else:
            self.watcher.pause()

    def _deferred_labels(self) -> list[tuple[str, Session]]:
        return [
            (f"IPP {session.ipp or 'inconnu'} - {len(session.photos)} photo(s)", session)
            for session in self.deferred_sessions
        ]

    def _requeue_deferred(self, session: Session) -> None:
        self.deferred_sessions = [s for s in self.deferred_sessions if s is not session]
        self.ready_queue.put(session)

    def _poll_ready_sessions(self) -> None:
        if self._current_window is None:
            try:
                session = self.ready_queue.get_nowait()
            except queue.Empty:
                session = None
            if session is not None:
                self._open_confirmation(session)
        self.root.after(POLL_QUEUE_MS, self._poll_ready_sessions)

    def _open_confirmation(self, session: Session) -> None:
        self._current_window = ConfirmationWindow(
            self.root, session, self.config, on_resolved=self._on_session_resolved
        )

    def _on_session_resolved(self, action: str, session: Session) -> None:
        self._current_window = None
        if action == "deferred":
            self.deferred_sessions.append(session)
        self.tray.refresh()


def main() -> None:
    parser = argparse.ArgumentParser(description="PhotoDermato - tri des photos médicales")
    parser.add_argument("--config", default="config.json", help="Chemin vers config.json")
    args = parser.parse_args()

    app = App(args.config)
    app.run()


if __name__ == "__main__":
    main()

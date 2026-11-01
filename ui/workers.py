"""Lavori in background per l'anteprima degli effetti (QThreadPool + segnali).

L'elaborazione pesante (bilaterale, K-means, retini) non deve mai girare sul
thread dell'interfaccia: ogni richiesta diventa un ``QRunnable`` che emette il
risultato con un segnale. Il renderer scarta i risultati "vecchi" confrontando
la chiave della richiesta con quella corrente.
"""

from __future__ import annotations

import traceback
from collections.abc import Callable

import numpy as np
from PySide6.QtCore import QObject, QRunnable, QThreadPool, Signal

from models.document import EffectParams


class _Signals(QObject):
    finished = Signal(str, object)  # chiave, array RGB (o None)
    failed = Signal(str, str)  # chiave, messaggio d'errore


class EffectJob(QRunnable):
    """Elabora un'immagine con un effetto in un thread del pool."""

    def __init__(self, key: str, image: np.ndarray, params: EffectParams) -> None:
        super().__init__()
        self.key = key
        self.image = image
        self.params = params
        self.signals = _Signals()
        self.setAutoDelete(True)

    def run(self) -> None:  # eseguito nel thread del pool
        try:
            from effects.engine import apply_effect

            result = apply_effect(self.image, self.params, image_id=self.key)
            self.signals.finished.emit(self.key, result)
        except Exception as exc:  # pragma: no cover - difensivo
            traceback.print_exc()
            self.signals.failed.emit(self.key, str(exc))


class EffectRunner(QObject):
    """Piccolo orchestratore: una richiesta alla volta per elemento.

    I lavori sono tenuti vivi da un dizionario: se il job (o i suoi segnali)
    fosse raccolto dal garbage collector prima della fine del thread, l'emissione
    del risultato fallirebbe con "Signal source has been deleted".
    """

    def __init__(self, on_done: Callable[[str, np.ndarray | None], None], parent: QObject | None = None) -> None:
        super().__init__(parent)
        self.pool = QThreadPool.globalInstance()
        self.pool.setMaxThreadCount(max(2, self.pool.maxThreadCount()))
        self._on_done = on_done
        self._jobs: dict[str, EffectJob] = {}

    def submit(self, key: str, image: np.ndarray, params: EffectParams) -> None:
        """Avvia (o sostituisce) il lavoro per ``key``."""
        job = EffectJob(key, image, params)
        job.signals.finished.connect(self._done)
        job.signals.failed.connect(self._failed)
        self._jobs[key] = job  # riferimento forte fino alla fine del lavoro
        self.pool.start(job)

    def _done(self, key: str, result: object) -> None:
        self._jobs.pop(key, None)
        self._on_done(key, result)  # type: ignore[arg-type]

    def _failed(self, key: str, message: str) -> None:
        self._jobs.pop(key, None)
        print(f"[effetti] errore su {key}: {message}")
        self._on_done(key, None)

    def wait(self, msec: int = 200) -> bool:
        """Attende (brevemente) la fine dei lavori in corso."""
        return self.pool.waitForDone(msec)

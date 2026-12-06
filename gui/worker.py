"""Фоновые задачи: сеть и диск не должны подвешивать окно."""
import traceback

from PySide6.QtCore import QThread, Signal

from core.installer import InstallError
from core.modrinth import ModrinthError


class Task(QThread):
    """Выполняет fn() в отдельном потоке и сообщает о результате одним сигналом outcome(task, результат, ошибка).

    Сигнал подключают только к методам QObject (не к lambda): так Qt доставит его в главный поток.
    """

    outcome = Signal(object, object, str)
    progress = Signal(str)

    def __init__(self, fn, with_log=False):
        super().__init__()
        self._fn, self._with_log = fn, with_log
        self.on_done = None  # поля ниже заполняет окно
        self.busy = False
        self.quiet = False

    def run(self):
        try:
            kwargs = {"log": self.progress.emit} if self._with_log else {}
            self.outcome.emit(self, self._fn(**kwargs), "")
        except (ModrinthError, InstallError, OSError) as e:
            self.outcome.emit(self, None, str(e))
        except Exception as e:  # ошибка самой программы: окно не должно застрять в состоянии «занято»
            traceback.print_exc()
            self.outcome.emit(self, None, f"Ошибка программы: {e!r}")

from PySide6.QtCore import QObject, Signal, Slot

from .db import Database


class MediaWorker(QObject):
    finished = Signal(object)
    failed = Signal(str)

    def __init__(self, path, operation):
        super().__init__()
        self.path = path
        self.operation = operation

    @Slot()
    def run(self):
        try:
            db = Database(self.path, existing=True)
            try:
                result = self.operation(db)
            finally:
                db.close()
        except Exception as exc:
            self.failed.emit(str(exc))
        else:
            self.finished.emit(result)

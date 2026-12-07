"""Desktop UI for Unlimited-SVG: file picker, drag & drop and a live SVG preview.

Start:  python svg_ui.py [image]

The UI is English by default and switches to German on a German system.
Force a language with the environment variable UNLIMITED_SVG_LANG=en|de.
"""

import base64
import os
import subprocess
import sys
import threading
import time
import traceback
from pathlib import Path
from xml.etree import ElementTree

# Started with another Python (e.g. "python svg_ui.py")? Restart with the project
# environment, because the packages are only installed there.
VENV = Path(__file__).resolve().parent / ".venv-svg-hf"
if __name__ == "__main__" and Path(sys.prefix).resolve() != VENV:
    python = VENV / "Scripts" / "python.exe"
    if not python.exists():
        sys.exit(f"Environment missing: {VENV} – see UI_GUIDE.md for setup")
    sys.exit(subprocess.call([str(python), __file__, *sys.argv[1:]]))

# Order matters: torch and transformers must be imported before PySide6,
# otherwise loading the model crashes on Windows (heap error 0xc0000374).
import torch  # noqa: F401, I001
import transformers  # noqa: F401
from PIL import Image, ImageOps
from PySide6.QtCore import QLocale, QObject, Qt, QThread, QTimer, Signal, Slot
from PySide6.QtGui import QAction, QFontDatabase, QImage, QKeySequence, QPixmap, QTextCursor
from PySide6.QtWebEngineWidgets import QWebEngineView
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QDoubleSpinBox, QFileDialog, QHBoxLayout, QLabel,
    QMainWindow, QPlainTextEdit, QPushButton, QSpinBox, QSplitter, QVBoxLayout, QWidget,
)

from svg_engine import Engine, close_partial_svg, crop_to_aspect, flatten_alpha

ROOT = Path(__file__).resolve().parent
OUTPUTS = ROOT / "outputs"
EXTENSIONS = {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".gif", ".tif", ".tiff"}

# ---------- Localization ----------
TEXTS = {
    "en": {
        "title": "Unlimited-SVG – Live Preview",
        "title_file": "Unlimited-SVG – {name}",
        "drop_hint": "Drop an image here\nor click to choose a file",
        "open": "Open image…",
        "generate": "Generate",
        "stop": "Stop",
        "save": "Save SVG…",
        "copy": "Copy SVG",
        "temperature": "Temperature",
        "temperature_tip": "0–0.3 for diagrams, logos, CAD and text; 0.5–0.8 for photos "
                           "(avoids repetition loops).",
        "max_tokens": "Max tokens",
        "autostart": "Start immediately",
        "crop": "Crop to image aspect",
        "pane_original": "Original",
        "pane_preview": "SVG preview (live)",
        "pane_code": "SVG code",
        "choose_title": "Choose image",
        "choose_filter": "Images ({pattern})",
        "save_title": "Save SVG",
        "loading_model": "Loading model…",
        "model_ready": "Model ready.",
        "model_failed": "Could not load the model: {error}",
        "image_failed": "Could not open the image: {error}",
        "image_queued": "Model is still loading – image is queued.",
        "cancelling_previous": "Cancelling the previous run…",
        "image_loaded": "Image loaded.",
        "analyzing": "Analyzing image…",
        "stopping": "Stopping…",
        "drawing": "Drawing… {progress}",
        "progress": "{tokens} tokens · {seconds:.0f} s",
        "rate": " · {rate:.0f} tokens/s",
        "done_saved": "Done: {progress} – saved as {path}",
        "done_invalid": "Done, but the SVG is invalid: {error}",
        "stopped": "Stopped",
        "limit": "Token limit reached",
        "incomplete": "{reason}: {progress} – SVG is incomplete.",
        "oom": "Not enough GPU memory. Close other GPU programs and try again.",
        "error": "Error: {message}",
        "saved": "Saved: {path}",
        "save_failed": "Saving failed: {error}",
        "copied": "SVG copied to the clipboard.",
    },
    "de": {
        "title": "Unlimited-SVG – Live-Vorschau",
        "title_file": "Unlimited-SVG – {name}",
        "drop_hint": "Bild hierher ziehen\noder klicken, um eine Datei auszuwählen",
        "open": "Bild öffnen…",
        "generate": "Generieren",
        "stop": "Stopp",
        "save": "SVG speichern…",
        "copy": "SVG kopieren",
        "temperature": "Temperatur",
        "temperature_tip": "0–0.3 für Diagramme, Logos, CAD und Text; 0.5–0.8 für Fotos "
                           "(verhindert Wiederholschleifen).",
        "max_tokens": "Max. Tokens",
        "autostart": "Sofort starten",
        "crop": "Auf Bildformat zuschneiden",
        "pane_original": "Original",
        "pane_preview": "SVG-Vorschau (live)",
        "pane_code": "SVG-Code",
        "choose_title": "Bild auswählen",
        "choose_filter": "Bilder ({pattern})",
        "save_title": "SVG speichern",
        "loading_model": "Modell wird geladen…",
        "model_ready": "Modell bereit.",
        "model_failed": "Modell konnte nicht geladen werden: {error}",
        "image_failed": "Bild konnte nicht geöffnet werden: {error}",
        "image_queued": "Modell wird noch geladen – Bild ist vorgemerkt.",
        "cancelling_previous": "Vorheriger Lauf wird abgebrochen…",
        "image_loaded": "Bild geladen.",
        "analyzing": "Bild wird analysiert…",
        "stopping": "Wird angehalten…",
        "drawing": "Zeichnet… {progress}",
        "progress": "{tokens} Tokens · {seconds:.0f} s",
        "rate": " · {rate:.0f} Tokens/s",
        "done_saved": "Fertig: {progress} – gespeichert als {path}",
        "done_invalid": "Fertig, aber SVG ist fehlerhaft: {error}",
        "stopped": "Angehalten",
        "limit": "Token-Limit erreicht",
        "incomplete": "{reason}: {progress} – SVG ist unvollständig.",
        "oom": "Zu wenig Grafikspeicher. Andere GPU-Programme schließen und erneut versuchen.",
        "error": "Fehler: {message}",
        "saved": "Gespeichert: {path}",
        "save_failed": "Speichern fehlgeschlagen: {error}",
        "copied": "SVG in die Zwischenablage kopiert.",
    },
}


def detect_language():
    forced = os.environ.get("UNLIMITED_SVG_LANG", "").strip().lower()[:2]
    if forced in TEXTS:
        return forced
    return "de" if QLocale.system().language() == QLocale.Language.German else "en"


LANGUAGE = detect_language()


def tr(key, **values):
    return TEXTS[LANGUAGE][key].format(**values)


# The SVG is shown as an <img>, so it can neither run scripts nor fetch anything.
PREVIEW_PAGE = """<!doctype html><meta charset="utf-8">
<style>
 html,body{margin:0;height:100%;background:#1e1f22;overflow:hidden}
 img{position:absolute;inset:8px;width:calc(100% - 16px);height:calc(100% - 16px);object-fit:contain}
</style>
<img id="view" hidden>
<script>
 let latest = 0;
 function show(data) {
   const id = ++latest;
   const view = document.getElementById('view');
   if (!data) { view.hidden = true; view.removeAttribute('src'); return; }
   const next = new Image();
   next.onload = () => { if (id === latest) { view.src = next.src; view.hidden = false; } };
   next.src = 'data:image/svg+xml;base64,' + data;
 }
</script>"""


class Worker(QObject):
    """Runs in its own thread so the window stays responsive."""

    loaded = Signal()
    load_failed = Signal(str)
    chunk = Signal(str, int)
    finished = Signal(str, int, bool)
    failed = Signal(str)

    def __init__(self):
        super().__init__()
        self.engine = Engine()
        self.stop = threading.Event()

    @Slot()
    def load(self):
        try:
            self.engine.load()
            self.loaded.emit()
        except Exception as error:
            traceback.print_exc()
            self.load_failed.emit(str(error))

    @Slot(str, float, int)
    def run(self, path, temperature, max_tokens):
        try:
            text, tokens = self.engine.generate(
                path, temperature, max_tokens, self.chunk.emit, self.stop
            )
            self.finished.emit(text, tokens, self.stop.is_set())
        except Exception as error:
            traceback.print_exc()
            self.failed.emit(f"{type(error).__name__}: {error}")


class ImagePane(QLabel):
    clicked = Signal()

    def __init__(self):
        super().__init__(tr("drop_hint"))
        self.pixmap_full = None
        self.setAlignment(Qt.AlignCenter)
        self.setMinimumSize(240, 240)
        self.setCursor(Qt.PointingHandCursor)
        self.highlight(False)

    def highlight(self, on):
        color = "#4c9aff" if on else "#55585e"
        self.setStyleSheet(
            f"background:#1e1f22;color:#b8bbc2;border:2px dashed {color};border-radius:6px"
        )

    def set_image(self, pixmap):
        self.pixmap_full = pixmap
        self.rescale()

    def rescale(self):
        if self.pixmap_full:
            self.setPixmap(self.pixmap_full.scaled(
                self.size() * 0.97, Qt.KeepAspectRatio, Qt.SmoothTransformation))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.rescale()

    def sizeHint(self):
        return self.minimumSize()

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.clicked.emit()


def titled(title, widget):
    box = QWidget()
    layout = QVBoxLayout(box)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.addWidget(QLabel(f"<b>{title}</b>"))
    layout.addWidget(widget, 1)
    return box


class MainWindow(QMainWindow):
    request_run = Signal(str, float, int)

    def __init__(self):
        super().__init__()
        self.setWindowTitle(tr("title"))
        self.resize(1500, 800)
        self.setAcceptDrops(True)

        self.path = None
        self.job_path = None
        self.size_original = None
        self.raw = ""
        self.tokens = 0
        self.ready = False
        self.busy = False
        self.pending = False  # start requested while loading or running
        self.dirty = False
        self.preview_ready = False
        self.started = 0.0
        self.first_token = 0.0

        self.open_button = QPushButton(tr("open"))
        self.run_button = QPushButton(tr("generate"))
        self.stop_button = QPushButton(tr("stop"))
        self.save_button = QPushButton(tr("save"))
        self.copy_button = QPushButton(tr("copy"))
        self.temperature = QDoubleSpinBox()
        self.temperature.setRange(0.0, 1.5)
        self.temperature.setSingleStep(0.1)
        self.temperature.setToolTip(tr("temperature_tip"))
        self.max_tokens = QSpinBox()
        self.max_tokens.setRange(256, 30000)
        self.max_tokens.setSingleStep(1000)
        self.max_tokens.setValue(30000)
        self.autostart = QCheckBox(tr("autostart"))
        self.autostart.setChecked(True)
        self.crop = QCheckBox(tr("crop"))
        self.crop.setChecked(True)

        bar = QHBoxLayout()
        for widget in (self.open_button, self.run_button, self.stop_button):
            bar.addWidget(widget)
        bar.addSpacing(16)
        bar.addWidget(QLabel(tr("temperature")))
        bar.addWidget(self.temperature)
        bar.addWidget(QLabel(tr("max_tokens")))
        bar.addWidget(self.max_tokens)
        bar.addWidget(self.autostart)
        bar.addWidget(self.crop)
        bar.addStretch(1)
        bar.addWidget(self.copy_button)
        bar.addWidget(self.save_button)

        self.image_pane = ImagePane()
        self.preview = QWebEngineView()
        self.preview.setAcceptDrops(False)  # drops should reach the main window
        self.preview.setContextMenuPolicy(Qt.NoContextMenu)
        self.preview.setMinimumWidth(240)
        self.preview.loadFinished.connect(self.on_preview_ready)
        self.preview.setHtml(PREVIEW_PAGE)
        self.code = QPlainTextEdit()
        self.code.setReadOnly(True)
        self.code.setAcceptDrops(False)
        self.code.viewport().setAcceptDrops(False)
        self.code.setFont(QFontDatabase.systemFont(QFontDatabase.FixedFont))
        self.code.setLineWrapMode(QPlainTextEdit.WidgetWidth)

        splitter = QSplitter()
        splitter.addWidget(titled(tr("pane_original"), self.image_pane))
        splitter.addWidget(titled(tr("pane_preview"), self.preview))
        splitter.addWidget(titled(tr("pane_code"), self.code))
        splitter.setSizes([550, 550, 400])

        central = QWidget()
        layout = QVBoxLayout(central)
        layout.addLayout(bar)
        layout.addWidget(splitter, 1)
        self.setCentralWidget(central)

        self.open_button.clicked.connect(self.choose_file)
        self.image_pane.clicked.connect(self.choose_file)
        self.run_button.clicked.connect(self.start)
        self.stop_button.clicked.connect(self.cancel)
        self.save_button.clicked.connect(self.save)
        self.copy_button.clicked.connect(self.copy)
        self.crop.toggled.connect(lambda _: self.refresh_preview())
        for sequence, slot in ((QKeySequence.Open, self.choose_file),
                               (QKeySequence.Save, self.save),
                               (QKeySequence("Ctrl+Return"), self.start),
                               (QKeySequence("Esc"), self.cancel)):
            action = QAction(self)
            action.setShortcut(sequence)
            action.triggered.connect(slot)
            self.addAction(action)

        self.timer = QTimer(self)
        self.timer.setInterval(400)
        self.timer.timeout.connect(self.tick)

        self.thread = QThread(self)
        self.worker = Worker()
        self.worker.moveToThread(self.thread)
        self.thread.started.connect(self.worker.load)
        self.request_run.connect(self.worker.run)
        self.worker.loaded.connect(self.on_loaded)
        self.worker.load_failed.connect(self.on_load_failed)
        self.worker.chunk.connect(self.on_chunk)
        self.worker.finished.connect(self.on_finished)
        self.worker.failed.connect(self.on_failed)
        self.thread.start()

        self.status(tr("loading_model"))
        self.update_buttons()

    # ---------- Input ----------
    def dropped_file(self, event):
        for url in event.mimeData().urls():
            if url.isLocalFile() and Path(url.toLocalFile()).suffix.lower() in EXTENSIONS:
                return url.toLocalFile()
        return None

    def dragEnterEvent(self, event):
        if self.dropped_file(event):
            event.acceptProposedAction()
            self.image_pane.highlight(True)

    def dragLeaveEvent(self, event):
        self.image_pane.highlight(False)

    def dropEvent(self, event):
        self.image_pane.highlight(False)
        path = self.dropped_file(event)
        if path:
            event.acceptProposedAction()
            self.open_image(path)

    def choose_file(self):
        pattern = " ".join(f"*{ext}" for ext in sorted(EXTENSIONS))
        start = str(Path(self.path).parent) if self.path else str(ROOT / "assets")
        path, _ = QFileDialog.getOpenFileName(
            self, tr("choose_title"), start, tr("choose_filter", pattern=pattern))
        if path:
            self.open_image(path)

    def open_image(self, path):
        try:
            with Image.open(path) as source:
                image = flatten_alpha(ImageOps.exif_transpose(source))
        except Exception as error:
            self.status(tr("image_failed", error=error))
            return
        data = image.tobytes()
        qimage = QImage(data, image.width, image.height, image.width * 3, QImage.Format_RGB888)
        self.image_pane.set_image(QPixmap.fromImage(qimage.copy()))

        if self.busy:
            self.worker.stop.set()
            self.job_path = None  # discard output of the running job
        self.path = path
        self.size_original = image.size
        self.raw, self.tokens = "", 0
        self.code.clear()
        self.show_svg(None)
        self.pending = self.autostart.isChecked()
        self.setWindowTitle(tr("title_file", name=Path(path).name))
        if not self.ready:
            self.status(tr("image_queued"))
        elif self.busy:
            self.status(tr("cancelling_previous"))
        else:
            self.status(tr("image_loaded"))
            if self.pending:
                self.start()
        self.update_buttons()

    # ---------- Generation ----------
    def start(self):
        if not (self.ready and self.path) or self.busy:
            return
        self.pending = False
        self.busy = True
        self.raw, self.tokens = "", 0
        self.job_path = self.path
        self.worker.stop.clear()
        self.code.clear()
        self.show_svg(None)
        self.started, self.first_token = time.monotonic(), 0.0
        self.timer.start()
        self.status(tr("analyzing"))
        self.update_buttons()
        self.request_run.emit(self.path, self.temperature.value(), self.max_tokens.value())

    def cancel(self):
        self.pending = False
        if self.busy:
            self.worker.stop.set()
            self.status(tr("stopping"))

    @Slot()
    def on_loaded(self):
        self.ready = True
        self.status(tr("model_ready"))
        if self.pending:
            self.start()
        self.update_buttons()

    @Slot(str)
    def on_load_failed(self, message):
        self.status(tr("model_failed", error=message))

    @Slot(str, int)
    def on_chunk(self, text, tokens):
        if self.job_path != self.path:
            return  # stale: another image was opened in the meantime
        if not self.first_token:
            self.first_token = time.monotonic()
        self.raw += text
        self.tokens = tokens
        self.dirty = True
        bar = self.code.verticalScrollBar()
        follow = bar.value() >= bar.maximum() - 4
        cursor = QTextCursor(self.code.document())
        cursor.movePosition(QTextCursor.End)
        cursor.insertText(text)
        if follow:
            bar.setValue(bar.maximum())

    def tick(self):
        if self.dirty:
            self.dirty = False
            self.refresh_preview()
        if self.tokens and not self.worker.stop.is_set():
            self.status(tr("drawing", progress=self.progress()))

    def progress(self):
        elapsed = time.monotonic() - self.started
        decoding = time.monotonic() - (self.first_token or time.monotonic())
        text = tr("progress", tokens=self.tokens, seconds=elapsed)
        if decoding > 1:
            text += tr("rate", rate=self.tokens / decoding)
        return text

    @Slot(str, int, bool)
    def on_finished(self, text, tokens, stopped):
        summary = self.progress()
        self.end_job()
        if self.job_path == self.path:
            self.tokens = tokens
            self.refresh_preview()
            svg = self.current_svg()
            complete = "</svg>" in self.raw
            if svg and complete:
                try:
                    ElementTree.fromstring(svg)
                    OUTPUTS.mkdir(exist_ok=True)
                    target = OUTPUTS / f"{Path(self.path).stem}.svg"
                    target.write_text(svg, encoding="utf-8")
                    self.status(tr("done_saved", progress=summary, path=target))
                except Exception as error:
                    self.status(tr("done_invalid", error=error))
            else:
                reason = tr("stopped") if stopped else tr("limit")
                self.status(tr("incomplete", reason=reason, progress=summary))
        else:
            self.status(tr("image_loaded"))
        self.after_job()

    @Slot(str)
    def on_failed(self, message):
        self.end_job()
        if "out of memory" in message.lower():
            self.status(tr("oom"))
        else:
            self.status(tr("error", message=message))
        self.after_job()

    def end_job(self):
        self.busy = False
        self.dirty = False
        self.timer.stop()

    def after_job(self):
        if self.pending:
            self.start()
        self.update_buttons()

    # ---------- Output ----------
    def current_svg(self):
        svg = close_partial_svg(self.raw)
        if svg and self.crop.isChecked():
            svg = crop_to_aspect(svg, self.size_original)
        return svg

    def on_preview_ready(self, ok):
        self.preview_ready = ok
        self.refresh_preview()

    def refresh_preview(self):
        self.show_svg(self.current_svg())
        self.update_buttons()

    def show_svg(self, svg):
        if not self.preview_ready:
            return
        data = base64.b64encode(svg.encode("utf-8")).decode("ascii") if svg else ""
        self.preview.page().runJavaScript(f"show('{data}')")

    def save(self):
        svg = self.current_svg()
        if not svg:
            return
        OUTPUTS.mkdir(exist_ok=True)
        suggestion = OUTPUTS / f"{Path(self.path).stem}.svg"
        target, _ = QFileDialog.getSaveFileName(
            self, tr("save_title"), str(suggestion), "SVG (*.svg)")
        if target:
            try:
                Path(target).write_text(svg, encoding="utf-8")
                self.status(tr("saved", path=target))
            except OSError as error:
                self.status(tr("save_failed", error=error))

    def copy(self):
        svg = self.current_svg()
        if svg:
            QApplication.clipboard().setText(svg)
            self.status(tr("copied"))

    def status(self, text):
        self.statusBar().showMessage(text)

    def update_buttons(self):
        self.run_button.setEnabled(self.ready and bool(self.path) and not self.busy)
        self.stop_button.setEnabled(self.busy)
        has_svg = "<svg" in self.raw
        self.save_button.setEnabled(has_svg)
        self.copy_button.setEnabled(has_svg)

    def closeEvent(self, event):
        self.worker.stop.set()
        self.thread.quit()
        if not self.thread.wait(15000):
            self.thread.terminate()
        super().closeEvent(event)


def main():
    app = QApplication(sys.argv)
    window = MainWindow()
    window.show()
    arguments = app.arguments()[1:]
    if arguments:
        window.open_image(str(Path(arguments[0]).resolve()))
    sys.exit(app.exec())


if __name__ == "__main__":
    main()

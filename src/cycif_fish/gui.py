"""Minimal GUI: edit the project file, see the status grid, run / stop.
Runs the same `cycif-fish run` command line in a subprocess."""

import pathlib
import sys

from PySide6.QtCore import QProcess, QProcessEnvironment, Qt, QUrl
from PySide6.QtGui import QColor, QDesktopServices, QFont
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QFileDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from . import __version__, config, pipeline

COLORS = {
    "done": "#b7e1b0",
    "stale": "#f7d08a",
    "ready": "#bcd4f2",
    "waiting": "#e0e0e0",
}
HINT = (
    "use {name} for the sample name and * as a wildcard, e.g. D:/data/{name}_*.ome.tiff"
)


def _to_text(v, kind=None):
    sep = "; " if kind == "paths" else ", "
    return (
        sep.join(str(x) for x in v)
        if isinstance(v, list)
        else ("" if v is None else str(v))
    )


def _from_text(text, kind):
    text = text.strip()
    if not text:
        return None
    if kind == "paths":  # paths may contain spaces and commas: separate with ;
        return [x.strip() for x in text.split(";") if x.strip()]
    items = [x for x in text.replace(",", " ").split()]
    if kind == "ints":
        return [int(x) for x in items]
    if kind == "strs":
        return items
    if kind == "threshs":
        return [x if x == "default" else float(x) for x in items]
    if kind == "int":
        return int(text)
    return text


class Window(QWidget):
    def __init__(self, project=None):
        super().__init__()
        self.setWindowTitle(f"cycif-fish {__version__}")
        self.resize(1100, 850)
        self.overrides = {}
        self.proc = None
        self.dirty = False  # edited since the project file was opened / saved

        # project file row
        self.project = QLineEdit(placeholderText="project file (.toml)")
        top = QHBoxLayout()
        top.addWidget(QLabel("Project"))
        top.addWidget(self.project, 1)
        for label, fn in [
            ("Open…", self.open),
            ("Save as…", self.save_as),
            ("Save", self.save),
        ]:
            b = QPushButton(label)
            b.clicked.connect(fn)
            top.addWidget(b)

        # settings form, generated from config.KEYS
        form = QFormLayout()
        self.fields = {}
        for key, (default, kind, help) in config.KEYS.items():
            hint = HINT + ("; separate several files with ;" if kind == "paths" else "")
            edit = QLineEdit(
                placeholderText=_to_text(default)
                or (hint if kind in ("path", "paths") else "")
            )
            edit.setToolTip(help + ("\n" + hint if kind in ("path", "paths") else ""))
            row = QHBoxLayout()
            row.addWidget(edit, 1)
            if kind in ("path", "paths", "dir"):
                b = QPushButton("…")
                b.setFixedWidth(30)
                b.clicked.connect(lambda _, e=edit, k=kind: self.browse(e, k))
                row.addWidget(b)
            if key == "sample_sheet":
                b = QPushButton("Open", toolTip="open the sheet, e.g. in Excel")
                b.clicked.connect(lambda _, e=edit: self.open_file(e.text()))
                row.addWidget(b)
            form.addRow(QLabel(key, toolTip=help), row)
            self.fields[key] = edit
            edit.textChanged.connect(self.edited)
        self.slides = QPlainTextEdit(
            placeholderText="one sample name per line; with a sample sheet, empty = all its samples"
        )
        self.slides.setMaximumHeight(70)
        self.slides.textChanged.connect(self.edited)
        form.addRow("samples", self.slides)
        self.base_note = QLabel()
        form.addRow("", self.base_note)
        self.override_note = QLabel()
        form.addRow("", self.override_note)
        settings_box = QGroupBox(
            "Settings (hover a name for help; empty = default shown in grey)"
        )
        settings_box.setLayout(form)

        # actions
        actions = QHBoxLayout()
        self.step_boxes = {}
        for st in pipeline.STEPS:
            cb = QCheckBox(st, checked=True, toolTip=pipeline.STEP_HELP[st])
            self.step_boxes[st] = cb
            actions.addWidget(cb)
        self.force = QCheckBox(
            "force", toolTip="re-run the selected steps even if up to date"
        )
        actions.addWidget(self.force)
        actions.addStretch()
        self.btn_status = QPushButton("Check status")
        self.btn_run = QPushButton("Run")
        self.btn_stop = QPushButton("Stop", enabled=False)
        self.btn_status.clicked.connect(self.refresh)
        self.btn_run.clicked.connect(self.run)
        self.btn_stop.clicked.connect(self.stop)
        for b in (self.btn_status, self.btn_run, self.btn_stop):
            actions.addWidget(b)

        self.table = QTableWidget(0, len(pipeline.STEPS))
        self.table.setHorizontalHeaderLabels(pipeline.STEPS)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.table.setEditTriggers(QTableWidget.NoEditTriggers)
        legend = QLabel(
            "  ".join(
                f'<span style="background:{c}">&nbsp;{s}&nbsp;</span>'
                for s, c in COLORS.items()
            )
            + "  — hover a cell for details"
        )
        self.log = QPlainTextEdit(readOnly=True)
        self.log.setFont(QFont("Consolas", 9))

        bottom = QWidget()
        bl = QVBoxLayout(bottom)
        bl.setContentsMargins(0, 0, 0, 0)
        bl.addLayout(actions)
        bl.addWidget(legend)
        bl.addWidget(self.table, 3)
        bl.addWidget(self.log, 2)
        split = QSplitter(Qt.Vertical)
        split.addWidget(settings_box)
        split.addWidget(bottom)
        split.setStretchFactor(1, 1)

        lay = QVBoxLayout(self)
        lay.addLayout(top)
        lay.addWidget(split, 1)

        if project:
            self.load(project)
        self.show_base()

    # ---------------------------------------------------------------- file io
    def browse(self, edit, kind):
        start = edit.text().split(";")[0].split("{")[0] or str(pathlib.Path.home())
        if kind == "dir":
            path = QFileDialog.getExistingDirectory(self, "Folder", start)
        elif kind == "paths":
            path = "; ".join(QFileDialog.getOpenFileNames(self, "Files", start)[0])
        else:
            path = QFileDialog.getOpenFileName(self, "File", start)[0]
        if path:
            edit.setText(path)

    def edited(self):
        self.dirty = True

    def show_base(self):
        self.base_note.setText(
            f"relative paths are relative to {self.base() or pathlib.Path.cwd()}"
        )

    def open_file(self, path):
        if path:
            path = config._rel(path, self.base() or pathlib.Path.cwd())
            QDesktopServices.openUrl(QUrl.fromLocalFile(path))

    def open(self):
        path = QFileDialog.getOpenFileName(self, "Project file", "", "TOML (*.toml)")[0]
        if path:
            self.load(path)

    def load(self, path):
        try:
            settings, names, self.overrides = config.read(path)
        except Exception as e:
            return QMessageBox.critical(self, "Cannot read project", str(e))
        self.project.setText(str(path))
        self.fill(settings, names)
        self.dirty = False
        self.show_base()
        self.override_note.setText(
            f"per-sample overrides in the file (kept on save): {', '.join(self.overrides)}"
            if self.overrides
            else ""
        )
        self.refresh()

    def fill(self, settings, names=None):
        for k, edit in self.fields.items():
            edit.setText(_to_text(settings.get(k), config.KEYS[k][1]))
        if names is not None:
            self.slides.setPlainText("\n".join(names))

    def collect(self):
        settings = {}
        for k, edit in self.fields.items():
            v = _from_text(edit.text(), config.KEYS[k][1])
            if v is not None:
                settings[k] = v
        return settings, self.slides.toPlainText().split()

    def save(self):
        if not self.project.text():
            return self.save_as()
        try:
            settings, names = self.collect()
            config.write(self.project.text(), settings, names, self.overrides)
        except Exception as e:
            QMessageBox.critical(self, "Cannot save", str(e))
            return False
        self.dirty = False
        return True

    def save_as(self):
        path = QFileDialog.getSaveFileName(
            self, "Save project file", self.project.text(), "TOML (*.toml)"
        )[0]
        if not path:
            return False
        # keep relative paths pointing at the same files from the new folder
        old = self.base() or pathlib.Path.cwd()
        new = pathlib.Path(path).resolve().parent
        if old != new:
            self.fill(config.rebase(self.collect()[0], old, new))
            self.overrides = {
                n: config.rebase(d, old, new) for n, d in self.overrides.items()
            }
        self.project.setText(path)
        self.show_base()
        return self.save()

    def base(self):
        """folder relative paths are relative to: the project file's"""
        p = self.project.text()
        return pathlib.Path(p).resolve().parent if p else None

    # ---------------------------------------------------------------- status / run
    def refresh(self):
        try:
            settings, names = self.collect()
            jobs = config.jobs(settings, names, self.overrides, base=self.base())
        except Exception as e:
            self.log.appendPlainText(f"settings: {e}")
            return
        self.table.setRowCount(len(jobs))
        self.table.setVerticalHeaderLabels([pipeline.label(s) for s in jobs])
        for r, s in enumerate(jobs):
            for c, st in enumerate(pipeline.STEPS):
                try:
                    state, detail = pipeline.state(s, st)
                except Exception as e:
                    state, detail = "waiting", str(e)
                item = QTableWidgetItem(state)
                item.setBackground(QColor(COLORS[state]))
                item.setToolTip(detail or pipeline.STEP_HELP[st])
                self.table.setItem(r, c, item)

    def run(self):
        # the run reads the project file: save edits first (and only then)
        if (self.dirty or not self.project.text()) and not self.save():
            return
        steps = [st for st, cb in self.step_boxes.items() if cb.isChecked()]
        args = ["-m", "cycif_fish", "run", self.project.text(), "--steps", *steps]
        if self.force.isChecked():
            args.append("--force")
        self.log.appendPlainText(f"$ cycif-fish {' '.join(args[2:])}")
        self.proc = QProcess(self)
        self.proc.setProcessChannelMode(QProcess.MergedChannels)
        env = QProcessEnvironment.systemEnvironment()
        env.insert("PYTHONUNBUFFERED", "1")
        env.insert("PYTHONIOENCODING", "utf-8")
        self.proc.setProcessEnvironment(env)
        self.proc.readyReadStandardOutput.connect(
            lambda: self.log.appendPlainText(
                bytes(self.proc.readAllStandardOutput())
                .decode("utf-8", errors="replace")
                .rstrip()
            )
        )
        self.proc.finished.connect(self.finished)
        self.proc.start(sys.executable, args)
        self.btn_run.setEnabled(False)
        self.btn_stop.setEnabled(True)

    def stop(self):
        if self.proc:
            self.proc.kill()

    def finished(self, code, _status):
        self.log.appendPlainText(f"-- finished (exit code {code})")
        self.btn_run.setEnabled(True)
        self.btn_stop.setEnabled(False)
        self.refresh()


def main(project=None):
    app = QApplication.instance() or QApplication(sys.argv)
    w = Window(project)
    w.show()
    return app.exec()

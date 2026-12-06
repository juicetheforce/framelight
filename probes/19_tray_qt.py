"""Tray option C: Qt's QSystemTrayIcon via PySide6 (on KDE it speaks
StatusNotifierItem natively). Same menu as the other tray probes; logs
import time, CPU and RSS; exits by itself after TIMEOUT s.
Uses the system python3-pyside6 package (venv with --system-site-packages).
"""
import json, sys, time, resource
T0 = time.perf_counter()
from PySide6.QtGui import QAction, QColor, QIcon, QPainter, QPixmap
from PySide6.QtWidgets import QApplication, QMenu, QSystemTrayIcon
from PySide6.QtCore import QTimer
IMPORT_S = time.perf_counter() - T0
TIMEOUT = float(sys.argv[1]) if len(sys.argv) > 1 else 180


def log(**kw):
    print(json.dumps(kw), flush=True)


app = QApplication(sys.argv[:1])
app.setQuitOnLastWindowClosed(False)
pm = QPixmap(22, 22); pm.fill(QColor(230, 230, 230))
p = QPainter(pm); p.setPen(QColor(40, 40, 40)); p.drawRect(0, 0, 21, 21); p.end()
tray = QSystemTrayIcon(QIcon(pm))
tray.setToolTip("Framelight probe (Qt)")
menu = QMenu()
title = QAction("Framelight tray probe (Qt/PySide6)"); title.setEnabled(False); menu.addAction(title)
menu.addSeparator()
hello = QAction("Say hello"); hello.triggered.connect(lambda: log(ev="menu_click", item="Say hello")); menu.addAction(hello)
how = {"v": "timeout"}
quit_ = QAction("Quit"); menu.addAction(quit_)
quit_.triggered.connect(lambda: (how.update(v="quit_via_menu"), log(ev="menu_click", item="Quit"), app.quit()))
tray.setContextMenu(menu)
tray.show()
QTimer.singleShot(int(TIMEOUT * 1000), app.quit)
log(ev="starting", tray_available=QSystemTrayIcon.isSystemTrayAvailable(), import_s=round(IMPORT_S, 3))
app.exec()
ru = resource.getrusage(resource.RUSAGE_SELF)
log(ev=how["v"]); log(ev="end", cpu_s=round(ru.ru_utime + ru.ru_stime, 3), maxrss_mb=round(ru.ru_maxrss / 1024, 1))

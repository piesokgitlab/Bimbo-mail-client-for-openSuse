"""Qt window hosting the interface, and the bridge between the two."""
import json
import os
import shutil
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

UI = Path(__file__).resolve().parent / "ui"
ICON = UI / "icon.svg"
START = "piesok://ui/index.html"
JS, CSS = "text/javascript", "text/css"
UI_FILES = {"index.html": "text/html", "styles.css": CSS, "icon.svg": "image/svg+xml", "qwebchannel.js": JS,
            **{f"{n}.js": JS for n in ("i18n", "strings", "data", "icons", "popup", "editor", "settings", "crypto", "app")}}


def main():
    selftest = "--selftest" in sys.argv
    if selftest:
        # never touch the real mailbox data
        tmp = tempfile.mkdtemp(prefix="piesok-selftest-")
        os.environ["XDG_DATA_HOME"], os.environ["XDG_CONFIG_HOME"] = tmp, tmp

    from PySide6.QtCore import QBuffer, QByteArray, QDir, QFile, QIODevice, QLockFile, QObject, QRect, QSettings, Qt, QTimer, QUrl, Signal, Slot
    from PySide6.QtGui import QColor, QDesktopServices, QFont, QFontMetrics, QIcon, QKeySequence, QPainter, QShortcut
    from PySide6.QtNetwork import QLocalServer, QLocalSocket
    from PySide6.QtPrintSupport import QPrintDialog, QPrinter
    from PySide6.QtWebChannel import QWebChannel
    from PySide6.QtWebEngineCore import (QWebEnginePage, QWebEngineProfile, QWebEngineSettings, QWebEngineUrlRequestInterceptor, QWebEngineUrlRequestJob,
                                        QWebEngineUrlScheme, QWebEngineUrlSchemeHandler)
    from PySide6.QtWebEngineWidgets import QWebEngineView
    from PySide6.QtWidgets import QApplication, QDialog, QFileDialog, QMenu, QMessageBox, QSystemTrayIcon

    import shiboken6
    from html import escape

    from . import mail
    from .api import SAFE_OPEN, Api, safe_name
    from .config import data_dir, new_id

    scheme = QWebEngineUrlScheme(b"piesok")
    scheme.setSyntax(QWebEngineUrlScheme.Syntax.Host)
    scheme.setFlags(QWebEngineUrlScheme.Flag.SecureScheme)
    QWebEngineUrlScheme.registerScheme(scheme)  # must happen before the application object

    app = QApplication(sys.argv)
    app.setApplicationName("Piesok Mail")
    app.setDesktopFileName("piesok-mail")
    app.setWindowIcon(QIcon(str(ICON)))

    channel_name = str(data_dir() / "socket")
    lock = QLockFile(str(data_dir() / "lock"))
    if not lock.tryLock(100):
        # hand over to the running instance, which may be hidden in the tray
        other = QLocalSocket()
        other.connectToServer(channel_name)
        if other.waitForConnected(1000):
            other.write(next((a for a in sys.argv[1:] if a.lower().startswith("mailto:")), "show").encode())
            other.waitForBytesWritten(1000)
            return 0
        QMessageBox.information(None, "Piesok Mail", "Piesok Mail is already running.\nPiesok Mail už beží.")
        return 0

    def open_external(url):
        scheme = url.scheme().lower()
        if scheme == "mailto":
            bridge.send_event("mailto", url.path())
        elif scheme in ("http", "https"):
            QDesktopServices.openUrl(url)

    class UiFiles(QWebEngineUrlSchemeHandler):
        """Serves the interface and nothing else."""
        def requestStarted(self, job):
            name = job.requestUrl().path().lstrip("/")
            if job.requestUrl().host() == "print" and name in print_pages:
                buffer = QBuffer(job)
                buffer.setData(print_pages[name])
                buffer.open(QIODevice.OpenModeFlag.ReadOnly)
                job.reply(b"text/html", buffer)
                return
            if job.requestUrl().host() != "ui" or name not in UI_FILES:
                job.fail(QWebEngineUrlRequestJob.Error.UrlNotFound)
                return
            if name == "qwebchannel.js":
                source = QFile(":/qtwebchannel/qwebchannel.js")
                source.open(QIODevice.OpenModeFlag.ReadOnly)
                data = source.readAll()
            else:
                data = QByteArray((UI / name).read_bytes())
            buffer = QBuffer(job)
            buffer.setData(data)
            buffer.open(QIODevice.OpenModeFlag.ReadOnly)
            job.reply(UI_FILES[name].encode(), buffer)

    class Page(QWebEnginePage):
        def acceptNavigationRequest(self, url, kind, main_frame):
            if main_frame:
                return url.toString() == START
            if url.scheme() in ("about", "data"):
                return True
            open_external(url)  # a link inside a message
            return False

        def javaScriptConsoleMessage(self, level, message, line, source):
            if os.environ.get("PIESOK_DEBUG"):
                print(f"console: {message} ({Path(source).name}:{line})", file=sys.stderr)
            if level == QWebEnginePage.JavaScriptConsoleMessageLevel.ErrorMessageLevel:
                print(f"UI: {message} ({Path(source).name}:{line})", file=sys.stderr)
                if selftest:
                    app.exit(2)

    class PrintPage(QWebEnginePage):
        """Holds one message while it is printed: no scripts, no going anywhere else."""
        def acceptNavigationRequest(self, url, kind, main_frame):
            return url.scheme() == "piesok" and url.host() == "print"

        def javaScriptConsoleMessage(self, level, message, line, source):
            pass

    def print_job(document, printer=None, pdf=None):
        token = new_id("p")
        print_pages[token] = QByteArray(document.encode("utf-8", "replace"))
        sheet = QWebEngineView()
        content = PrintPage(profile, sheet)
        sheet.setPage(content)
        content.settings().setAttribute(QWebEngineSettings.WebAttribute.JavascriptEnabled, False)
        content.settings().setAttribute(QWebEngineSettings.WebAttribute.LocalContentCanAccessFileUrls, False)
        sheet.resize(800, 1100)
        print_jobs[token] = (sheet, printer)

        def done(ok):
            if print_jobs.pop(token, None) is None:
                return
            print_pages.pop(token, None)
            bridge.send_event("printed", {"ok": bool(ok), "pdf": bool(pdf)})
            sheet.deleteLater()

        def loaded(ok):
            if not ok:
                done(False)
            elif pdf:
                content.printToPdf(pdf)
            else:
                sheet.print(printer)

        content.loadFinished.connect(loaded)
        content.pdfPrintingFinished.connect(lambda path, ok: done(ok))
        sheet.printFinished.connect(done)
        content.load(QUrl(f"piesok://print/{token}"))

    class Blocker(QWebEngineUrlRequestInterceptor):
        def interceptRequest(self, info):
            scheme = info.requestUrl().scheme()
            if scheme in ("piesok", "data", "about"):
                return
            # only pictures, and only when the message frame's own policy allows them
            if scheme in ("http", "https") and info.resourceType() == info.ResourceType.ResourceTypeImage:
                return
            info.block(True)

    class Bridge(QObject):
        reply = Signal(str)
        event = Signal(str)
        browse = Signal(str)
        unread = Signal(int)
        GUI = {"quit_request", "quit_now", "quit_cancel", "pick_files", "save_attachment", "open_attachment", "export_file", "import_file", "ready", "notify", "pick_key_file", "save_key_file", "print_mail", "pick_thunderbird", "open_help"}
        WORK = {"state", "messages", "search", "body", "set_flag", "set_pin", "move", "delete_forever", "create_folder",
                "delete_folder", "save_rules", "run_rules", "save_prefs", "save_account", "remove_account", "test_account",
                "sync", "set_signature", "set_images", "forward_files", "save_draft", "open_draft", "discard_draft", "send",
                "crypto_state", "crypto_generate", "crypto_assign", "crypto_trust", "crypto_recipients", "crypto_inspect",
                "crypto_import", "crypto_from_attachment", "crypto_export", "crypto_attach_key", "drop_stash", "add_data",
                "thunderbird_scan", "thunderbird_import",
                "oauth_sign_in", "oauth_cancel", "save_panel"}

        def __init__(self):
            super().__init__()
            self.pool = ThreadPoolExecutor(max_workers=6)
            self.api = Api(self.send_event)
            # sign-in runs on a worker thread, the browser must be started from this one
            self.browse.connect(self.open_browser)
            self.api.open_url = self.browse.emit
            app.aboutToQuit.connect(self.api.oauth_cancel)

        @Slot(str)
        def open_browser(self, url):
            QDesktopServices.openUrl(QUrl(url))

        def send_event(self, name, data):
            self.event.emit(json.dumps([name, data]))

        def run(self, call_id, function, args):
            try:
                out = {"id": call_id, "ok": True, "value": function(*args)}
                text = json.dumps(out)
            except Exception as e:
                code, detail = mail.describe(e)
                text = json.dumps({"id": call_id, "ok": False, "error": {"code": code, "detail": str(detail)[:300]}})
            self.reply.emit(text)
            self.unread.emit(self.api.store.unread_count())  # any call may have changed it

        @Slot(int, str, str)
        def call(self, call_id, method, args):
            if method in self.WORK:
                self.pool.submit(self.run, call_id, getattr(self.api, method), json.loads(args))
            elif method in self.GUI:
                self.run(call_id, getattr(self, method), json.loads(args))

        # ----- things that need the window -----
        def ready(self):
            if selftest:
                print("selftest ok")
                QTimer.singleShot(200, lambda: app.exit(0))
            elif len(sys.argv) > 1 and sys.argv[1].lower().startswith("mailto:"):
                self.send_event("mailto", QUrl(sys.argv[1]).path())

        def quit_request(self):
            quit_app()

        def quit_now(self):
            quit_timer.stop()
            QTimer.singleShot(0, lambda: app.exit(0))  # quit() could be vetoed by the window

        def quit_cancel(self):
            quit_timer.stop()
            show_window()

        def notify(self, title, text):
            # sender and subject are foreign text and Plasma renders markup in notifications
            tray.showMessage(str(title), escape(str(text), quote=False), app.windowIcon(), 6000)

        def pick_files(self):
            paths, _ = QFileDialog.getOpenFileNames(view, "Piesok Mail")
            return self.api.add_files(paths)

        def print_mail(self, msg_id, images, how):
            document = self.api.print_document(msg_id, images)
            title = mail.clean_text(document["subject"])[:80]
            if how == "pdf":
                name = safe_name(title.replace("/", "-") or "mail")
                path, _ = QFileDialog.getSaveFileName(view, "Piesok Mail", str(Path.home() / f"{name}.pdf"), "PDF (*.pdf)")
                if path:
                    if not path.lower().endswith(".pdf"):
                        # the dialog asked about overwriting the name as typed, not the one with the suffix
                        stem, n = path, 1
                        path = stem + ".pdf"
                        while os.path.exists(path):
                            n += 1
                            path = f"{stem} ({n}).pdf"
                    print_job(document["html"], pdf=path)
                return bool(path)
            printer = QPrinter(QPrinter.PrinterMode.HighResolution)
            printer.setDocName(title or "Piesok Mail")
            if QPrintDialog(printer, view).exec() != QDialog.DialogCode.Accepted:
                return False
            print_job(document["html"], printer=printer)
            return True

        def save_attachment(self, msg_id, index):
            name, data = self.api.attachment(msg_id, index)
            path, _ = QFileDialog.getSaveFileName(view, "Piesok Mail", str(Path.home() / name))
            if path:
                Path(path).write_bytes(data)
            return bool(path)

        def open_attachment(self, msg_id, index):
            name, data = self.api.attachment(msg_id, index)
            if "." not in name or name.rsplit(".", 1)[-1].lower() not in SAFE_OPEN:
                return self.save_attachment(msg_id, index)  # never launch programs or scripts
            folder = Path(tempfile.mkdtemp(prefix="open-", dir=data_dir()))
            path = folder / name
            path.write_bytes(data)
            opened.append(folder)
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))
            return True

        def export_file(self, passphrase, with_passwords):
            text = self.api.export_data(passphrase, with_passwords)
            path, _ = QFileDialog.getSaveFileName(view, "Piesok Mail", str(Path.home() / "piesok-mail-settings.json"), "JSON (*.json)")
            if not path:
                return False
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                os.fchmod(f.fileno(), 0o600)  # also when an older file is overwritten
                f.write(text)
            return True

        def import_file(self, passphrase, path=""):
            if not path or path != self.last_import:
                path, _ = QFileDialog.getOpenFileName(view, "Piesok Mail", str(Path.home()), "JSON (*.json)")
            if not path:
                return None
            if Path(path).stat().st_size > 20_000_000:  # thousands of contacts fit
                raise mail.MailError("badfile")
            try:
                content = Path(path).read_text("utf-8")
            except UnicodeDecodeError:
                raise mail.MailError("badfile")
            try:
                return self.api.import_data(content, passphrase)
            except mail.MailError as e:
                if e.code != "needpass":
                    raise
                self.last_import = path
                return {"needPass": path}

        def open_help(self, which):
            # fixed addresses only: the interface names a page, it cannot choose one
            url = {"gmail": "https://myaccount.google.com/apppasswords", "icloud": "https://account.apple.com/"}.get(which)
            if url:
                self.open_browser(url)

        def pick_thunderbird(self):
            dialog = QFileDialog(view, "Thunderbird", str(Path.home()))
            dialog.setFileMode(QFileDialog.FileMode.Directory)
            dialog.setFilter(dialog.filter() | QDir.Filter.Hidden)  # .thunderbird is a hidden folder
            path = dialog.selectedFiles()[0] if dialog.exec() else ""
            return self.api.thunderbird_add_profile(path) if path else None

        def pick_key_file(self):
            path, _ = QFileDialog.getOpenFileName(view, "Piesok Mail", str(Path.home()),
                                                  "Keys and certificates (*.asc *.gpg *.pgp *.key *.p12 *.pfx *.pem *.crt *.cer *.der);;All files (*)")
            if not path:
                return None
            if Path(path).stat().st_size > 2_000_000:
                raise mail.MailError("badkey")
            return self.api.add_files([path])[0]["token"]

        def save_key_file(self, token):
            source = self.api.stash_path(token)
            try:
                path, _ = QFileDialog.getSaveFileName(view, "Piesok Mail", str(Path.home() / source.name))
                if not path:
                    return False
                fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
                with os.fdopen(fd, "wb") as f:
                    os.fchmod(f.fileno(), 0o600)
                    f.write(source.read_bytes())
                return True
            finally:
                self.api.drop_stash(token)  # never leave a copy of a key behind

        last_import = None

    class Window(QWebEngineView):
        def closeEvent(self, event):
            window.setValue("geometry", self.saveGeometry())
            if session_ending:
                event.accept()  # never hold up a logout
                return
            event.ignore()
            if not has_tray or bridge.api.settings.prefs["onclose"] == "quit":
                quit_app()
                return
            self.hide()  # keeps checking mail; quit from the tray menu or with Ctrl+Q
            if not window.value("trayHintShown"):
                window.setValue("trayHintShown", "1")
                tray.showMessage("Piesok Mail", text("still"), app.windowIcon(), 8000)

    def text(key):
        texts = {"open": ("Open Piesok Mail", "Otvoriť Piesok Mail"), "new": ("New mail", "Nová správa"), "unread": ("unread", "neprečítané"),
                 "sync": ("Synchronize", "Synchronizovať"), "quit": ("Quit", "Ukončiť"),
                 "still": ("Still running here. Right-click the icon to quit.",
                           "Aplikácia beží ďalej tu. Ukončíte ju pravým tlačidlom na ikonu.")}
        return texts[key][1 if bridge.api.settings.prefs["lang"] == "sk" else 0]

    def show_window():
        view.setWindowState(view.windowState() & ~Qt.WindowState.WindowMinimized)
        view.show()
        view.raise_()
        view.activateWindow()

    def quit_app():
        # the page saves an unfinished message first; the timer covers a page that no longer answers
        quit_timer.start(8000)
        bridge.send_event("quit", None)

    def tray_click(reason):
        if reason == QSystemTrayIcon.ActivationReason.Trigger:
            if view.isVisible() and not view.isMinimized() and view.isActiveWindow():
                view.hide()
            else:
                show_window()

    def from_other_instance():
        peer = server.nextPendingConnection()

        def read():
            message = bytes(peer.readAll()).decode("utf-8", "replace")
            show_window()
            if message.lower().startswith("mailto:"):
                bridge.send_event("mailto", QUrl(message).path())

        peer.readyRead.connect(read)

    quit_timer = QTimer()
    quit_timer.setSingleShot(True)
    quit_timer.timeout.connect(lambda: app.exit(0))
    session_ending = []
    app.commitDataRequest.connect(lambda _: session_ending.append(True))  # logout or shutdown
    app.setQuitOnLastWindowClosed(False)

    opened, print_pages, print_jobs = [], {}, {}
    bridge = Bridge()
    view = Window()
    profile = QWebEngineProfile()  # off the record: no cookies or cache on disk
    page = Page(profile, view)
    view.setPage(page)
    blocker = Blocker()
    profile.setUrlRequestInterceptor(blocker)
    files = UiFiles()
    profile.installUrlSchemeHandler(b"piesok", files)
    s = page.settings()
    attr = QWebEngineSettings.WebAttribute
    s.setAttribute(attr.LocalContentCanAccessFileUrls, False)
    s.setAttribute(attr.PluginsEnabled, False)
    page.newWindowRequested.connect(lambda request: open_external(request.requestedUrl()))
    page.linkHovered.connect(lambda url: bridge.send_event("hover", url[:300]))
    channel = QWebChannel(page)
    channel.registerObject("bridge", bridge)
    page.setWebChannel(channel)
    view.setContextMenuPolicy(Qt.ContextMenuPolicy.DefaultContextMenu)
    view.setWindowTitle("Piesok Mail")
    # handled by the window: the page does not see keys pressed while the message frame has the focus
    printing = QShortcut(QKeySequence("Ctrl+P"), view)
    printing.activated.connect(lambda: bridge.send_event("print", None))

    tray = QSystemTrayIcon(app.windowIcon())
    tray.setToolTip("Piesok Mail")
    shown = [0]

    def show_unread(n):
        if n == shown[0]:
            return
        shown[0] = n
        icon = app.windowIcon()
        if n:
            picture = icon.pixmap(64, 64)
            picture.setDevicePixelRatio(1)
            painter = QPainter(picture)
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            label = str(n) if n < 100 else "99+"
            font = QFont(app.font())
            font.setBold(True)
            font.setPixelSize(40 if n < 10 else 34 if n < 100 else 27)
            painter.setFont(font)
            width = max(44, QFontMetrics(font).horizontalAdvance(label) + 10)
            box = QRect(64 - width, 20, width, 44)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor("#d90429"))
            painter.drawRoundedRect(box, 22, 22)
            painter.setPen(QColor("white"))
            painter.drawText(box, Qt.AlignmentFlag.AlignCenter, label)
            painter.end()
            icon = QIcon(picture)
        tray.setIcon(icon)
        tray.setToolTip(f"Piesok Mail – {text('unread')}: {n}" if n else "Piesok Mail")

    bridge.unread.connect(show_unread)
    show_unread(bridge.api.store.unread_count())
    menu = QMenu()
    actions = {key: menu.addAction("") for key in ("open", "new", "sync")}
    menu.addSeparator()
    actions["quit"] = menu.addAction("")
    actions["open"].triggered.connect(show_window)
    actions["new"].triggered.connect(lambda: (show_window(), bridge.send_event("compose", None)))
    actions["sync"].triggered.connect(lambda: bridge.send_event("sync", None))
    actions["quit"].triggered.connect(quit_app)

    def translate():
        for key, action in actions.items():
            action.setText(text(key))

    translate()
    menu.aboutToShow.connect(translate)  # follows a language change
    tray.setContextMenu(menu)
    tray.activated.connect(tray_click)
    has_tray = not selftest and QSystemTrayIcon.isSystemTrayAvailable()
    server = QLocalServer()
    if not selftest:
        tray.show()
        QLocalServer.removeServer(channel_name)  # left over after a crash; the lock is ours
        server.setSocketOptions(QLocalServer.SocketOption.UserAccessOption)
        server.newConnection.connect(from_other_instance)
        server.listen(channel_name)

    window = QSettings("piesok", "piesok-mail")
    geometry = window.value("geometry")
    if geometry:
        view.restoreGeometry(geometry)
    else:
        view.resize(1360, 820)
    view.load(QUrl(START))
    view.show()
    if selftest:
        QTimer.singleShot(30000, lambda: app.exit(1))

    code = app.exec()
    if not selftest:
        window.setValue("geometry", view.saveGeometry())
    # disappear at once, even if a running send or sync needs a moment to finish
    view.hide()
    tray.hide()
    server.close()
    app.processEvents()
    bridge.pool.shutdown(wait=True, cancel_futures=True)  # let a running send finish
    bridge.api.engine.close()
    for folder in opened:
        shutil.rmtree(folder, ignore_errors=True)
    # the pages have to go before their profile, otherwise Qt crashes on exit
    for sheet, _ in print_jobs.values():
        shiboken6.delete(sheet)
    shiboken6.delete(page)
    shiboken6.delete(view)
    shiboken6.delete(profile)
    return code

"""Dependency-free diagnostic bootstrap. Importing this module has no side effects."""
from __future__ import annotations

from datetime import datetime
import faulthandler
import os
from pathlib import Path
import re
import stat
import sys
import threading
import traceback

APP_VERSION = "0.3.5"
CRASH_DIAGNOSTIC_NAME = "qrawlina-crash-diagnostic.log"


def diagnostic_path():
    return Path.home() / ".config" / "brunonlinespace" / "qrawlina" / CRASH_DIAGNOSTIC_NAME


def write_console(text, *, error=False):
    try:
        stream = sys.stderr if error else sys.stdout
        if stream is not None:
            stream.write(text + "\n")
            stream.flush()
    except Exception:
        pass


def redact(text):
    # Remove URL userinfo and entire query/fragment, including signed URLs.
    def url(match):
        value = match.group()
        scheme, rest = value.split("://", 1)
        # Query/fragment may occur immediately after the host.
        base = re.split(r"[?#]", rest, maxsplit=1)[0]
        host, slash, path = base.partition("/")
        if "@" in host:
            host = "[redacted]@" + host.rsplit("@", 1)[1]
        return scheme + "://" + host + slash + path + ("?[redacted]" if "?" in rest or "#" in rest else "")
    text = re.sub(r"(?i)https?://[^\s<>\"']+", url, text)
    text = re.sub(r"(?i)(\b(?:Bearer|Basic)\s+)[^\s,;]+", r"\1[redacted]", text)
    return re.sub(r"(?i)(\b(?:password|passwd|token|api[_-]?key|secret|authorization|cookie)\b\s*[:=]\s*)(?:\"[^\"]*\"|'[^']*'|[^\s,;]+)", r"\1[redacted]", text)


def format_exception(exc_type, exc, tb):
    try:
        return redact("".join(traceback.format_exception(exc_type, exc, tb)))
    except Exception:
        return f"{getattr(exc_type, '__name__', 'Exception')}: traceback formatting failed\n"


def exception_message(exc):
    try:
        message = str(exc)
        return message if message.strip() else type(exc).__name__
    except Exception:
        return type(exc).__name__


class Diagnostics:
    def __init__(self, path=None):
        self.path = path
        self.stream = None
        self.active = False
        self.native_owned = False
        self.main_failed = False
        self.lock = threading.RLock()
        self.previous_main = self.previous_thread = None
        self.main_hook = self.thread_hook = None

    def _open(self):
        path = self.path if self.path is not None else diagnostic_path()
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        if os.name == "posix":
            path.parent.chmod(0o700)
        flags = os.O_WRONLY | os.O_CREAT | os.O_APPEND | getattr(os, "O_BINARY", 0)
        flags |= getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
        fd = os.open(path, flags, 0o600)
        try:
            if not stat.S_ISREG(os.fstat(fd).st_mode):
                raise OSError("Diagnostic target is not a regular file")
            if os.name == "posix":
                os.fchmod(fd, 0o600)
            stream = os.fdopen(fd, "a", encoding="utf-8", errors="backslashreplace", buffering=1)
        except BaseException:
            os.close(fd)
            raise
        return stream

    def write(self, text):
        with self.lock:
            try:
                if self.stream is None:
                    return False
                if self.stream.write(text) != len(text):
                    return False
                self.stream.flush()
                return True
            except Exception:
                return False

    def stage(self, text):
        return self.write(f"[{datetime.now().isoformat(timespec='seconds')}] {text}\n")

    def record(self, exc_type, exc, tb, *, context, formatted=None):
        details = formatted if formatted is not None else format_exception(exc_type, exc, tb)
        ok = self.write(f"\nEXCEPTION [{datetime.now().isoformat(timespec='seconds')}] {redact(context)}\n{details}\n")
        write_console("Exception recorded in Qrawlina diagnostic log." if ok else
                      "Qrawlina could not record exception in diagnostic log.\n" + details, error=True)
        return ok

    def install(self):
        with self.lock:
            if self.active:
                return
            # If disabling a previous native handler failed, do not reopen its fd.
            if self.stream is not None:
                return
            self.active = True
            self.main_failed = False
            try:
                self.stream = self._open()
                if not self.write(f"\n=== Qrawlina {APP_VERSION} session {datetime.now().isoformat(timespec='seconds')} pid={os.getpid()} ===\nPython {sys.version.split()[0]} platform={sys.platform}\n"):
                    raise OSError("Diagnostic header write failed")
            except Exception:
                if self.stream is not None:
                    try:
                        self.stream.close()
                    except Exception:
                        pass
                self.stream = None
                write_console("Qrawlina diagnostic file unavailable; continuing without file diagnostics.", error=True)
            if self.stream is not None:
                try:
                    if not faulthandler.is_enabled():
                        faulthandler.enable(file=self.stream, all_threads=True)
                        self.native_owned = True
                    else:
                        self.stage("Native fault handler already enabled externally; left unchanged")
                except Exception:
                    self.stage("Native fault handler unavailable; Python diagnostics remain active")
            self.previous_main, self.previous_thread = sys.excepthook, threading.excepthook
            previous_main, previous_thread = self.previous_main, self.previous_thread

            def main_hook(exc_type, exc, tb):
                self.main_failed = True
                try:
                    self.record(exc_type, exc, tb, context="unhandled main thread")
                finally:
                    previous_main(exc_type, exc, tb)

            def thread_hook(args):
                try:
                    if args.exc_type is not SystemExit:
                        self.record(args.exc_type, args.exc_value, args.exc_traceback,
                                    context=f"Python thread {getattr(args.thread, 'name', '<unknown>')}")
                finally:
                    previous_thread(args)

            self.main_hook, self.thread_hook = main_hook, thread_hook
            sys.excepthook, threading.excepthook = main_hook, thread_hook
            self.stage("BOOTSTRAP diagnostic hooks installed")

    def finish(self, code, *, outcome="ORDERLY EXIT"):
        with self.lock:
            if self.active:
                if outcome == "ORDERLY EXIT" and code == 0 and not self.main_failed:
                    outcome = "CLEAN EXIT"
                elif outcome == "ORDERLY EXIT" and self.main_failed:
                    outcome = "EXIT AFTER UNHANDLED EXCEPTION"
                self.stage(f"{outcome} code={code}")
                if sys.excepthook is self.main_hook:
                    sys.excepthook = self.previous_main
                if threading.excepthook is self.thread_hook:
                    threading.excepthook = self.previous_thread
                self.active = False
            if self.native_owned:
                try:
                    faulthandler.disable()
                    self.native_owned = False
                except Exception:
                    # Keep the stream alive rather than leave a native handler on a closed fd.
                    write_console("Qrawlina could not disable native diagnostics; keeping stream open.", error=True)
                    return
            if self.stream is not None:
                try:
                    self.stream.close()
                except Exception:
                    pass
                self.stream = None


DIAGNOSTICS = Diagnostics()


def launch(argv=None, *, loader=None):
    """Run the application within one diagnostic session, including dependency imports."""
    args = list(sys.argv[1:] if argv is None else argv)
    if "--version" in args:
        write_console(f"Qrawlina {APP_VERSION}")
        return 0
    DIAGNOSTICS.install()
    code = 1
    outcome = "FAILED EXIT"
    try:
        DIAGNOSTICS.stage("IMPORT loading application dependencies")
        if loader is None:
            from . import qrawlina as module
        else:
            module = loader()
        DIAGNOSTICS.stage("IMPORT application dependencies loaded")
        code = module.main(args)
        outcome = "ORDERLY EXIT"
        return code
    except KeyboardInterrupt as exc:
        outcome, code = "INTERRUPTED EXIT", 130
        DIAGNOSTICS.record(type(exc), exc, exc.__traceback__, context="launcher interrupted")
        raise
    except SystemExit as exc:
        code = exc.code if isinstance(exc.code, int) else (0 if exc.code is None else 1)
        outcome = "SYSTEM EXIT"
        raise
    except BaseException as exc:
        DIAGNOSTICS.record(type(exc), exc, exc.__traceback__, context="launcher failure")
        raise
    finally:
        DIAGNOSTICS.finish(code, outcome=outcome)

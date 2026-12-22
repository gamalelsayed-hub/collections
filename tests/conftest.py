import gc
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


import pytest  # noqa: E402


@pytest.fixture(scope="session")
def qapp():
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])
    yield app
    # the screens the tests built are deleted while the application still exists
    for w in app.topLevelWidgets():
        w.close()
        w.deleteLater()
    app.processEvents()
    gc.collect()


def pytest_sessionfinish(session, exitstatus):
    session.config._final_status = int(exitstatus)


def pytest_unconfigure(config):
    """On Windows the process crashed while exiting (0xC0000409 / access violation inside Qt's libraries as they were
    unloaded), turning a green run into a failed build. The results are already printed: end the process at once,
    without unloading the libraries (os._exit still runs that step, TerminateProcess does not)."""
    status = getattr(config, "_final_status", None)
    if sys.platform == "win32" and status is not None:
        import ctypes
        sys.stdout.flush()
        sys.stderr.flush()
        kernel = ctypes.windll.kernel32
        kernel.TerminateProcess(kernel.GetCurrentProcess(), status)

import copy
import json
import shutil
import time
from pathlib import Path
from threading import Event

import numpy as np
import pytest
from PyQt6.QtCore import (
    QMimeData,
    QPoint,
    QPointF,
    QRectF,
    Qt,
    QThread,
    QTimer,
    QUrl,
)
from PyQt6.QtGui import QDragEnterEvent, QPixmap, QWheelEvent
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import (
    QApplication,
    QDialog,
    QFileDialog,
    QMessageBox,
    QTextBrowser,
)

from conftest import triangle
from zoomer import __version__, gui, widgets
from zoomer.backend import (
    ImageClass,
    get_supported_video_formats,
    load_project,
    save_project,
)
from zoomer.widgets import NewProjectDialog


@pytest.fixture
def window(qapp, tmp_path, proj_data, no_dialogs):
    project_path = tmp_path / "demo.zmr"
    save_project(str(project_path), proj_data)
    main = gui.MainApp(proj_data, project_path, {}, tmp_path / "zoomer.cfg")
    main.set_image_workspace(proj_data["images_data"], tmp_path)
    main.show()
    yield main
    main.close()


def stub_dialogs(monkeypatch, tmp_path, name="Fresh"):
    monkeypatch.setattr(NewProjectDialog, "exec", lambda self: 1)
    monkeypatch.setattr(NewProjectDialog, "project_name", lambda self: name)
    monkeypatch.setattr(
        NewProjectDialog,
        "settings",
        lambda self: {
            "format": get_supported_video_formats()[0][0],
            "size": [640, 360],
            "FPS": 30,
            "duration": 3,
            "interpolation_method": "log",
        },
    )
    monkeypatch.setattr(
        QFileDialog,
        "getSaveFileName",
        staticmethod(lambda *a, **k: (str(tmp_path / name), "")),
    )


@pytest.mark.parametrize(
    ("size", "start_empty", "input_tab"),
    [
        ((1000, 700), False, False),
        ((1200, 900), True, False),
        ((1200, 900), True, True),
        ((1000, 1000), False, False),
    ],
)
def test_initial_preview_and_editor_image_heights_match(
    qapp, tmp_path, proj_data, no_dialogs, size, start_empty, input_tab
):
    initial_data = None if start_empty else proj_data
    main = gui.MainApp(initial_data, cfg_path=tmp_path / "zoomer.cfg")
    main.resize(*size)
    main.set_image_workspace(main.proj_data["images_data"], tmp_path)
    main.show()
    if start_empty:
        QApplication.processEvents()
        if input_tab:
            area = main.image_files_and_preview_area.preview_area
            area.tabs.setCurrentWidget(area.input_image_label)
        main._apply_restored_config(proj_data)
    QTest.qWait(100)

    preview = main.image_files_and_preview_area.preview_area
    preview_canvas = (
        preview.input_image_label if input_tab else preview.fusion_image_label
    )
    pixmap = preview_canvas._source_pixmap
    assert not pixmap.isNull()
    preview_image_height = min(
        preview_canvas.height(),
        preview_canvas.width() * pixmap.height() / pixmap.width(),
    )
    for index in range(2):
        canvas = main.image_fusion_editor.pair_splitter.widget(index).editor
        image_rect = QRectF(
            canvas.image_to_widget(QPointF(0, 0)),
            canvas.image_to_widget(
                QPointF(canvas.image.width(), canvas.image.height())
            ),
        )
        visible_height = image_rect.intersected(QRectF(canvas.rect())).height()
        assert visible_height == pytest.approx(preview_image_height, abs=2)
    main.workspace_splitter.moveSplitter(500, 1)
    sizes = main.workspace_splitter.sizes()
    main._show_pair(1)
    QTest.qWait(20)
    assert main.workspace_splitter.sizes() == sizes
    main.close()


def test_initial_balance_respects_divider_moved_before_loading(
    qapp, tmp_path, proj_data, no_dialogs
):
    main = gui.MainApp(cfg_path=tmp_path / "zoomer.cfg")
    main.resize(1200, 900)
    main.set_image_workspace([], tmp_path)
    main.show()
    QApplication.processEvents()
    main.workspace_splitter.moveSplitter(450, 1)
    sizes = main.workspace_splitter.sizes()
    main._apply_restored_config(proj_data)
    QTest.qWait(100)
    assert main.workspace_splitter.sizes() == sizes
    main.close()


def test_fusion_editor_can_shrink_to_enlarge_preview(window):
    window.resize(1200, 900)
    QTest.qWait(20)
    splitter = window.workspace_splitter
    splitter.setSizes([600, 300])
    QApplication.processEvents()

    preview_height, editor_height = splitter.sizes()
    assert 0 < editor_height <= 410
    assert preview_height > editor_height
    for index in range(2):
        column = window.image_fusion_editor.pair_splitter.widget(index)
        assert column.editor.height() > 0
        for name in ("zoomAllButton", "zoomPointsButton", "zoomFrameButton"):
            button = column.findChild(widgets.QToolButton, name)
            assert button.isVisible()
            assert button.geometry().bottom() < column.height()

    splitter.setSizes([350, 550])
    QApplication.processEvents()
    assert splitter.sizes()[1] > editor_height


def test_window_and_splitter_resize_preserve_image_views(window):
    window.resize(1200, 900)
    QTest.qWait(250)
    area = window.image_files_and_preview_area.preview_area
    area.tabs.setCurrentWidget(area.fusion_image_label)
    preview = area.fusion_image_label
    assert not preview._source_pixmap.isNull()
    preview._zoom = 1.8
    preview._pan = QPointF(25, -18)
    editors = [
        window.image_fusion_editor.pair_splitter.widget(index).editor
        for index in range(2)
    ]
    for editor in editors:
        editor.scale *= 1.4
        editor.pan += QPointF(24, -16)

    def views():
        bounds = preview.contentsRect()
        pixmap = preview._source_pixmap
        fit = min(
            bounds.width() / pixmap.width(), bounds.height() / pixmap.height()
        )
        values = [
            preview._zoom,
            preview._pan.x() / fit,
            preview._pan.y() / fit,
        ]
        for editor in editors:
            fit = min(
                editor.width() / editor.image.width(),
                editor.height() / editor.image.height(),
            )
            center = editor.widget_to_image(
                QPointF(editor.width() / 2, editor.height() / 2)
            )
            values.extend((editor.scale / fit, center.x(), center.y()))
        return values

    original = views()
    window.workspace_splitter.moveSplitter(450, 1)
    QTest.qWait(20)
    assert views() == pytest.approx(original)
    window.resize(1400, 1000)
    QTest.qWait(20)
    assert views() == pytest.approx(original)
    window.image_files_and_preview_area.moveSplitter(500, 1)
    QTest.qWait(20)
    assert views() == pytest.approx(original)


class TestHelp:
    @pytest.mark.parametrize(
        ("label", "expected_text", "expected_link"),
        [
            ("How to use", "Align image pairs", None),
            (
                "Source code",
                "source code",
                "https://github.com/sergio-schmiegelow/zoomer",
            ),
            ("License", "GNU General Public", "gnu.org/licenses/gpl-3.0.html"),
        ],
    )
    def test_menu_opens_help_page(
        self, window, monkeypatch, label, expected_text, expected_link
    ):
        displayed = []

        def capture_dialog(dialog):
            browser = dialog.findChild(QTextBrowser)
            displayed.append((dialog.windowTitle(), browser.toPlainText()))
            if expected_link:
                assert expected_link in browser.toHtml()
            return 0

        monkeypatch.setattr(QDialog, "exec", capture_dialog)
        help_menu = next(
            action.menu()
            for action in window.menuBar().actions()
            if action.text() == "&Help"
        )
        action = next(a for a in help_menu.actions() if a.text() == label)
        action.trigger()
        assert displayed[0][0] == label
        assert expected_text in displayed[0][1]

    def test_link_failure_is_reported(self, window, monkeypatch):
        opened = []
        warnings = []
        url = QUrl("https://github.com/sergio-schmiegelow/zoomer")
        monkeypatch.setattr(
            gui.QDesktopServices,
            "openUrl",
            lambda url: opened.append(url.toString()) or False,
        )
        monkeypatch.setattr(
            QMessageBox,
            "warning",
            lambda _parent, title, text: warnings.append((title, text)),
        )

        def click_link(dialog):
            dialog.findChild(QTextBrowser).anchorClicked.emit(url)
            return 0

        monkeypatch.setattr(QDialog, "exec", click_link)
        help_menu = next(
            action.menu()
            for action in window.menuBar().actions()
            if action.text() == "&Help"
        )
        next(
            action
            for action in help_menu.actions()
            if action.text() == "Source code"
        ).trigger()
        assert opened == [url.toString()]
        assert warnings and url.toString() in warnings[0][1]


class TestProjects:
    def test_project_is_clean_until_edited_then_title_marks_dirty(
        self, window
    ):
        assert not window._project_modified
        window._image_edited(
            0, "frame", {"upper_left": (2, 3), "width": 50, "height": 25}
        )
        assert window._project_modified
        assert window.windowTitle().endswith(" *")

    def test_new_project_creates_zmr_and_updates_title(
        self, window, tmp_path, monkeypatch
    ):
        stub_dialogs(monkeypatch, tmp_path)
        window.new_project()
        saved = json.loads((tmp_path / "Fresh.zmr").read_text())
        recovered = json.loads((tmp_path / gui.AUTOSAVE_FILENAME).read_text())
        assert saved["project_name"] == "Fresh"
        assert recovered["project_name"] == "Fresh"
        assert saved["video_data"]["size"] == [640, 360]
        assert saved["images_data"] == []
        assert window.windowTitle() == f"Zoomer {__version__} - Fresh"

    def test_new_project_rejects_path_separators(
        self, window, tmp_path, monkeypatch, no_dialogs
    ):
        stub_dialogs(monkeypatch, tmp_path, name="a/b")
        window.new_project()
        assert no_dialogs
        assert not (tmp_path / "a").exists()

    def test_open_project_loads_images_and_remembers_it(
        self, window, tmp_path, proj_file, monkeypatch
    ):
        other = tmp_path / "other.zmr"
        other.write_text(proj_file.read_text())
        monkeypatch.setattr(
            QFileDialog,
            "getOpenFileName",
            staticmethod(lambda *a, **k: (str(other), "")),
        )
        window.open_project()
        assert window.proj_filename == str(other)
        assert len(window.proj_image_entries) == 3
        cfg = json.loads((tmp_path / "zoomer.cfg").read_text())
        assert cfg["last_project"] == str(other.resolve())

    def test_loading_banner_animates_until_project_is_loaded(
        self, window, tmp_path, proj_file, monkeypatch
    ):
        monkeypatch.setattr(
            QFileDialog,
            "getOpenFileName",
            staticmethod(lambda *args, **kwargs: (str(proj_file), "")),
        )
        finished_loading = Event()
        observed = {}

        def slow_load(filename):
            observed["worker_thread"] = (
                QThread.currentThread() != QApplication.instance().thread()
            )
            if not finished_loading.wait(3):
                raise TimeoutError("Loading was not released")
            return load_project(filename)

        def observe_banner():
            dialog = QApplication.activeModalWidget()
            observed["visible"] = dialog.isVisible()
            observed["label"] = dialog.findChild(gui.QLabel).text()
            observed["spinner_running"] = dialog.spinner._timer.isActive()
            observed["angle"] = dialog.spinner._angle
            dialog.reject()
            observed["reject_kept_visible"] = dialog.isVisible()
            finished_loading.set()

        monkeypatch.setattr(gui, "load_project", slow_load)
        QTimer.singleShot(180, observe_banner)
        window.open_project()
        assert observed == {
            "worker_thread": True,
            "visible": True,
            "label": "Loading project",
            "spinner_running": True,
            "angle": observed["angle"],
            "reject_kept_visible": True,
        }
        assert observed["angle"] != 0
        assert QApplication.activeModalWidget() is None
        assert window.proj_filename == str(proj_file)

    def test_loading_failure_closes_banner_and_keeps_project(
        self, window, monkeypatch, no_dialogs
    ):
        previous_data = window.proj_data.copy()
        previous_filename = window.proj_filename
        monkeypatch.setattr(
            QFileDialog,
            "getOpenFileName",
            staticmethod(lambda *args, **kwargs: ("missing.zmr", "")),
        )

        def fail_load(_filename):
            raise ValueError("load failed")

        monkeypatch.setattr(gui, "load_project", fail_load)
        window.open_project()
        assert QApplication.activeModalWidget() is None
        assert window.proj_data == previous_data
        assert window.proj_filename == previous_filename
        assert "load failed" in no_dialogs[-1][-1]

    def test_save_as_forces_zmr_suffix(self, window, tmp_path, monkeypatch):
        monkeypatch.setattr(
            QFileDialog,
            "getSaveFileName",
            staticmethod(lambda *a, **k: (str(tmp_path / "copy.json"), "")),
        )
        window.save_as()
        assert (tmp_path / "copy.zmr").exists()
        assert window.windowTitle() == f"Zoomer {__version__} - copy"

    def test_save_as_and_autosave_use_their_own_directories(
        self, window, tmp_path, monkeypatch
    ):
        project_dir = tmp_path / "projects"
        project_dir.mkdir()
        recovery_dir = tmp_path / "recovery"
        recovery_dir.mkdir()
        window.recovery_path = recovery_dir / gui.AUTOSAVE_FILENAME
        monkeypatch.setattr(
            QFileDialog,
            "getSaveFileName",
            staticmethod(lambda *a, **k: (str(project_dir / "copy.zmr"), "")),
        )
        assert window.save_as()
        for path in (project_dir / "copy.zmr", window.recovery_path):
            saved = json.loads(path.read_text())
            assert saved["images_data"][0]["image"] == "../image0.png"
            loaded = load_project(str(path))
            assert (
                loaded["images_data"][0]["image"].get_image_path()
                == (tmp_path / "image0.png").resolve()
            )

    def test_save_as_cannot_overwrite_recovery_file(
        self, window, tmp_path, monkeypatch, no_dialogs
    ):
        recovery_path = tmp_path / gui.AUTOSAVE_FILENAME
        recovery_path.write_text("recovery sentinel")
        monkeypatch.setattr(
            QFileDialog,
            "getSaveFileName",
            staticmethod(lambda *a, **k: (str(recovery_path), "")),
        )
        window.save_as()
        assert recovery_path.read_text() == "recovery sentinel"
        assert window.proj_filename == str(tmp_path / "demo.zmr")
        assert no_dialogs

    def test_edits_are_autosaved_without_overwriting_named_project(
        self, window, tmp_path
    ):
        named_path = tmp_path / "demo.zmr"
        original_named_data = load_project(str(named_path))
        window._image_edited(
            0, "frame", {"upper_left": (1, 2), "width": 100, "height": 50}
        )
        recovery_path = tmp_path / gui.AUTOSAVE_FILENAME
        recovered = load_project(str(recovery_path))
        named_after_edit = load_project(str(named_path))
        assert recovered["images_data"][0]["frame"] == [[1, 2], [101, 52]]
        assert (
            named_after_edit["images_data"][0]["frame"]
            == original_named_data["images_data"][0]["frame"]
        )

    def test_save_project_writes_named_file_and_keeps_recovery(
        self, window, tmp_path
    ):
        window._image_edited(
            0, "frame", {"upper_left": (3, 4), "width": 80, "height": 40}
        )
        recovery_path = tmp_path / gui.AUTOSAVE_FILENAME
        window.save_project()
        named = load_project(str(tmp_path / "demo.zmr"))
        recovered = load_project(str(recovery_path))
        expected_frame = [[3, 4], [83, 44]]
        assert named["images_data"][0]["frame"] == expected_frame
        assert recovered["images_data"][0]["frame"] == expected_frame

    def test_save_action_has_ctrl_s_shortcut(self, window):
        actions = window.file_menu_action.menu().actions()
        save_action = next(
            action for action in actions if action.text() == "Save project"
        )
        assert (
            save_action.shortcut().matches(gui.QKeySequence.StandardKey.Save)
            == gui.QKeySequence.SequenceMatch.ExactMatch
        )

    def test_save_without_named_project_prompts_for_a_name(
        self, window, tmp_path, monkeypatch
    ):
        window.proj_filename = None
        monkeypatch.setattr(
            QFileDialog,
            "getSaveFileName",
            staticmethod(
                lambda *args, **kwargs: (str(tmp_path / "recovered"), "")
            ),
        )
        window.save_project()
        assert window.proj_filename == str(tmp_path / "recovered.zmr")
        assert (tmp_path / "recovered.zmr").is_file()
        assert (tmp_path / gui.AUTOSAVE_FILENAME).is_file()


class TestCfgOptions:
    def test_toggles_are_persisted(self, window, tmp_path):
        window.cfg_auto_open_last_project_action.setChecked(True)
        window.cfg_frame_crosshair_action.setChecked(False)
        cfg = json.loads((tmp_path / "zoomer.cfg").read_text())
        assert cfg["auto_open_last_project"] is True
        assert cfg["frame_crosshair"] is False

    def test_crosshair_toggle_reaches_editors(self, window):
        window.cfg_frame_crosshair_action.setChecked(False)
        editor = window.image_fusion_editor
        assert editor.cfg_frame_crosshair_enabled is False
        assert all(
            editor.pair_splitter.widget(i).editor.cfg_frame_crosshair_enabled
            is False
            for i in range(2)
        )

    def test_marker_thickness_persists_and_updates_both_editors(
        self, window, tmp_path
    ):
        spin = window.cfg_marker_thickness_spin
        assert (spin.minimum(), spin.maximum(), spin.value()) == (1, 10, 2)
        spin.setValue(5)
        saved = json.loads((tmp_path / "zoomer.cfg").read_text())
        assert saved["marker_thickness"] == 5
        editor = window.image_fusion_editor
        assert editor.cfg_marker_thickness == 5
        assert all(
            editor.pair_splitter.widget(index).editor.cfg_marker_thickness == 5
            for index in range(2)
        )

    def test_defaults(self, qapp, tmp_path):
        main = gui.MainApp(cfg_path=tmp_path / "zoomer.cfg")
        assert main.cfg_frame_crosshair_action.isChecked()
        assert main.cfg_marker_thickness_spin.value() == 2
        assert not main.cfg_auto_open_last_project_action.isChecked()
        assert main.windowTitle() == f"Zoomer {__version__} - No project"


class TestMain:
    @pytest.mark.parametrize("recover", [False, True])
    def test_startup_loading_shows_animated_banner(
        self, qapp, tmp_path, proj_file, monkeypatch, recover
    ):
        cfg_path = tmp_path / "zoomer.cfg"
        recovery_path = tmp_path / gui.AUTOSAVE_FILENAME
        if recover:
            cfg_path.write_text("{}")
            recovery_path.write_text(proj_file.read_text())
            monkeypatch.setattr(
                QMessageBox,
                "question",
                staticmethod(
                    lambda *args, **kwargs: QMessageBox.StandardButton.Yes
                ),
            )
        else:
            cfg_path.write_text(
                json.dumps(
                    {
                        "auto_open_last_project": True,
                        "last_project": str(proj_file),
                    }
                )
            )

        finished_loading = Event()
        observed = {}

        def slow_load(filename):
            if not finished_loading.wait(3):
                raise TimeoutError("Loading was not released")
            return load_project(filename)

        def observe_banner():
            dialog = QApplication.activeModalWidget()
            observed["visible"] = dialog.isVisible()
            observed["parent_visible"] = dialog.parentWidget().isVisible()
            observed["label"] = dialog.findChild(gui.QLabel).text()
            observed["angle"] = dialog.spinner._angle
            finished_loading.set()

        monkeypatch.setattr(gui, "load_project", slow_load)
        monkeypatch.setattr(QApplication, "exec", lambda _app: 0)
        QTimer.singleShot(180, observe_banner)
        assert gui.main(["--config", str(cfg_path)]) == 0
        assert observed["visible"] and observed["parent_visible"]
        assert observed["label"] == "Loading project"
        assert observed["angle"] != 0
        assert QApplication.activeModalWidget() is None

    @pytest.mark.parametrize("separate_directories", [False, True])
    def test_skips_recovery_prompt_when_autosave_matches_named_project(
        self, qapp, tmp_path, proj_file, monkeypatch, separate_directories
    ):
        cfg_dir = tmp_path / "config" if separate_directories else tmp_path
        cfg_dir.mkdir(exist_ok=True)
        cfg_path = cfg_dir / "zoomer.cfg"
        recovery_path = cfg_dir / gui.AUTOSAVE_FILENAME
        save_project(str(recovery_path), load_project(str(proj_file)))
        if separate_directories:
            assert json.loads(recovery_path.read_text()) != json.loads(
                proj_file.read_text()
            )
        cfg_path.write_text(
            json.dumps(
                {
                    "auto_open_last_project": True,
                    "last_project": str(proj_file),
                }
            )
        )
        observed = {}

        class Capture(gui.MainApp):
            def __init__(self, *args, **kwargs):
                super().__init__(*args, **kwargs)
                observed["window"] = self

        def unexpected_recovery_prompt(*_args, **_kwargs):
            pytest.fail("matching autosave should not ask for recovery")

        monkeypatch.setattr(gui, "MainApp", Capture)
        monkeypatch.setattr(
            QMessageBox, "question", staticmethod(unexpected_recovery_prompt)
        )
        monkeypatch.setattr(QApplication, "exec", lambda _app: 0)

        assert gui.main(["--config", str(cfg_path)]) == 0
        recovered = load_project(str(recovery_path))
        original = load_project(str(proj_file))
        assert [
            entry["image"].get_image_path()
            for entry in recovered["images_data"]
        ] == [
            entry["image"].get_image_path()
            for entry in original["images_data"]
        ]
        assert observed["window"].proj_filename == str(proj_file)
        assert (
            observed["window"].windowTitle() == f"Zoomer {__version__} - Demo"
        )

    def test_offers_recovery_when_autosave_differs_from_named_project(
        self, qapp, tmp_path, proj_file, monkeypatch
    ):
        cfg_path = tmp_path / "zoomer.cfg"
        recovery_path = tmp_path / gui.AUTOSAVE_FILENAME
        recovered_data = json.loads(proj_file.read_text())
        recovered_data["project_name"] = "Recovered changes"
        recovery_path.write_text(json.dumps(recovered_data))
        cfg_path.write_text(
            json.dumps(
                {
                    "auto_open_last_project": True,
                    "last_project": str(proj_file),
                }
            )
        )
        observed = {}

        class Capture(gui.MainApp):
            def __init__(self, *args, **kwargs):
                super().__init__(*args, **kwargs)
                observed["window"] = self

        monkeypatch.setattr(gui, "MainApp", Capture)
        monkeypatch.setattr(
            QMessageBox,
            "question",
            staticmethod(
                lambda *args, **kwargs: QMessageBox.StandardButton.Yes
            ),
        )
        monkeypatch.setattr(QApplication, "exec", lambda _app: 0)

        assert gui.main(["--config", str(cfg_path)]) == 0
        recovered_window = observed["window"]
        assert recovered_window.proj_filename is None
        assert (
            recovered_window.proj_data["project_name"] == "Recovered changes"
        )
        assert recovered_window._project_modified

    def test_offers_recovery_for_same_paths_pointing_to_different_images(
        self, qapp, tmp_path, proj_file, monkeypatch
    ):
        cfg_dir = tmp_path / "config"
        cfg_dir.mkdir()
        recovery_path = cfg_dir / gui.AUTOSAVE_FILENAME
        recovery_path.write_text(proj_file.read_text())
        for index in range(3):
            shutil.copyfile(
                tmp_path / f"image{index}.png",
                cfg_dir / f"image{index}.png",
            )
        cfg_path = cfg_dir / "zoomer.cfg"
        cfg_path.write_text(
            json.dumps(
                {
                    "auto_open_last_project": True,
                    "last_project": str(proj_file),
                }
            )
        )
        prompts = []

        def decline_recovery(*args):
            prompts.append(args)
            return QMessageBox.StandardButton.No

        monkeypatch.setattr(
            QMessageBox, "question", staticmethod(decline_recovery)
        )
        monkeypatch.setattr(QApplication, "exec", lambda _app: 0)
        assert gui.main(["--config", str(cfg_path)]) == 0
        assert len(prompts) == 1
        assert prompts[0][1] == "Recover autosave"

    def test_declining_recovery_discards_autosave(
        self, qapp, tmp_path, proj_file, monkeypatch
    ):
        cfg_path = tmp_path / "zoomer.cfg"
        cfg_path.write_text("{}")
        recovery_path = tmp_path / gui.AUTOSAVE_FILENAME
        recovery_path.write_text(proj_file.read_text())
        observed = {}

        class Capture(gui.MainApp):
            def __init__(self, *args, **kwargs):
                super().__init__(*args, **kwargs)
                observed["window"] = self

        monkeypatch.setattr(gui, "MainApp", Capture)
        monkeypatch.setattr(
            QMessageBox,
            "question",
            staticmethod(
                lambda *args, **kwargs: QMessageBox.StandardButton.No
            ),
        )
        monkeypatch.setattr(
            QApplication,
            "exec",
            lambda _app: 0,
        )
        monkeypatch.setattr(gui.QTimer, "singleShot", lambda *_args: None)

        assert gui.main(["--config", str(cfg_path)]) == 0
        assert not recovery_path.exists()
        assert observed["window"].proj_filename is None

    def test_startup_offers_recovery_and_does_not_assign_named_project(
        self, qapp, tmp_path, proj_file, monkeypatch
    ):
        cfg_path = tmp_path / "zoomer.cfg"
        cfg_path.write_text("{}")
        recovery_path = tmp_path / gui.AUTOSAVE_FILENAME
        recovery_path.write_text(proj_file.read_text())
        observed = {}

        class Capture(gui.MainApp):
            def __init__(self, *args, **kwargs):
                super().__init__(*args, **kwargs)
                observed["window"] = self

        monkeypatch.setattr(gui, "MainApp", Capture)
        monkeypatch.setattr(
            QMessageBox,
            "question",
            staticmethod(
                lambda *args, **kwargs: QMessageBox.StandardButton.Yes
            ),
        )
        monkeypatch.setattr(
            QApplication,
            "exec",
            lambda _app: 0,
        )

        assert gui.main(["--config", str(cfg_path)]) == 0
        recovered_window = observed["window"]
        assert recovered_window.proj_filename is None
        assert recovered_window.proj_data["project_name"] == "Demo"
        assert len(recovered_window.proj_image_entries) == 3

    def test_auto_opens_the_last_project(
        self, qapp, tmp_path, proj_file, monkeypatch, no_dialogs
    ):
        cfg = tmp_path / "zoomer.cfg"
        cfg.write_text(
            json.dumps(
                {
                    "auto_open_last_project": True,
                    "frame_crosshair": False,
                    "last_project": str(proj_file),
                }
            )
        )
        observed = {}

        class Capture(gui.MainApp):
            def __init__(self, *args, **kwargs):
                super().__init__(*args, **kwargs)
                observed["window"] = self

        def fake_exec(_app):
            window = observed["window"]
            observed["title"] = window.windowTitle()
            observed["entries"] = len(window.proj_image_entries)
            observed["crosshair"] = (
                window.cfg_frame_crosshair_action.isChecked()
            )
            return 0

        monkeypatch.setattr(gui, "MainApp", Capture)
        monkeypatch.setattr(QApplication, "exec", fake_exec)
        assert gui.main(["--config", str(cfg)]) == 0
        assert observed["title"] == f"Zoomer {__version__} - Demo"
        assert observed["entries"] == 3
        assert observed["crosshair"] is False


class TestClosePrompt:
    def dirty_window(self, window):
        window._image_edited(
            0, "frame", {"upper_left": (4, 5), "width": 60, "height": 30}
        )
        assert window._project_modified
        return window

    def test_close_save_writes_named_project(
        self, window, tmp_path, monkeypatch
    ):
        window = self.dirty_window(window)
        monkeypatch.setattr(
            QMessageBox,
            "question",
            staticmethod(
                lambda *args, **kwargs: QMessageBox.StandardButton.Save
            ),
        )
        assert window.close()
        saved = load_project(str(tmp_path / "demo.zmr"))
        assert saved["images_data"][0]["frame"] == [[4, 5], [64, 35]]
        assert not window._project_modified

    def test_close_discard_removes_recovery_and_closes(
        self, window, tmp_path, monkeypatch
    ):
        window = self.dirty_window(window)
        recovery_path = tmp_path / gui.AUTOSAVE_FILENAME
        assert recovery_path.exists()
        monkeypatch.setattr(
            QMessageBox,
            "question",
            staticmethod(
                lambda *args, **kwargs: QMessageBox.StandardButton.Discard
            ),
        )
        assert window.close()
        assert not recovery_path.exists()
        assert not window._project_modified

    def test_close_cancel_keeps_window_open_and_dirty(
        self, window, monkeypatch
    ):
        window = self.dirty_window(window)
        monkeypatch.setattr(
            QMessageBox,
            "question",
            staticmethod(
                lambda *args, **kwargs: QMessageBox.StandardButton.Cancel
            ),
        )
        assert not window.close()
        assert window._project_modified


class TestHistory:
    def test_undo_and_redo_a_frame_edit(self, window):
        original = [list(p) for p in window.proj_image_entries[0]["frame"]]
        window._image_edited(
            0, "frame", {"upper_left": (5, 5), "width": 80, "height": 40}
        )
        edited = [list(p) for p in window.proj_image_entries[0]["frame"]]
        window.undo()
        assert window.proj_data["images_data"][0]["frame"] == original
        window.redo()
        assert window.proj_data["images_data"][0]["frame"] == edited

    def test_a_drag_is_a_single_history_step(self, window):
        for step in range(5):
            window._image_edited(
                0,
                "frame",
                {"upper_left": (step, 0), "width": 80, "height": 40},
            )
        assert len(window._undo_stack) == 1

    def test_history_keeps_ten_steps(self, window):
        for step in range(15):
            window._edit_burst_timer.stop()
            window._alpha_range_edited(0, [0.0, 0.5 + step / 100])
        assert len(window._undo_stack) == gui.HISTORY_LIMIT == 10

    def test_new_edit_clears_redo(self, window):
        window._alpha_range_edited(0, [0.1, 0.9])
        window.undo()
        assert window._redo_stack
        window._edit_burst_timer.stop()
        window._alpha_range_edited(0, [0.2, 0.8])
        assert not window._redo_stack

    def test_history_stores_filenames_not_images(self, window):
        window._alpha_range_edited(0, [0.1, 0.9])
        snapshot = window._undo_stack[-1]
        assert all(
            isinstance(e["image"], str) for e in snapshot["images_data"]
        )

    def test_undo_reuses_images_and_recreates_removed_ones(self, window):
        organizer = window.image_files_and_preview_area.image_files_organizer
        before = [e["image"] for e in window.proj_image_entries]
        organizer.image_list.takeItem(2)
        organizer._emit_image_files_changed()
        assert len(window.proj_image_entries) == 2
        window.undo()
        after = [e["image"] for e in window.proj_image_entries]
        assert after[0] is before[0] and after[1] is before[1]
        assert isinstance(after[2], ImageClass) and after[2] is not before[2]
        assert after[2].get_image_path() == before[2].get_image_path()

    def test_undo_with_missing_file_keeps_state(self, window, tmp_path):
        organizer = window.image_files_and_preview_area.image_files_organizer
        removed = window.proj_image_entries[2]["image"].get_image_path()
        organizer.image_list.takeItem(2)
        organizer._emit_image_files_changed()
        removed.unlink()
        window.undo()
        assert len(window.proj_image_entries) == 2
        assert window._undo_stack


class TestVideoPreview:
    def preview(self, window):
        return window.image_files_and_preview_area.preview_area.video_preview

    def test_preview_follows_the_project(self, window):
        QTest.qWait(500)
        assert self.preview(window)._total_frames == 10

    def test_preview_includes_pauses(self, window):
        window.proj_video_settings.update(pause_before=0.2, pause_after=0.3)
        window._refresh_video_preview()
        assert self.preview(window)._total_frames == 15

    def test_video_settings_save_pauses_and_refresh_preview(
        self, window, tmp_path, monkeypatch
    ):
        def accept_settings(dialog):
            dialog.video_settings.pause_before_spin.setValue(0.2)
            dialog.video_settings.pause_after_spin.setValue(0.3)
            return 1

        monkeypatch.setattr(gui.VideoSettingsDialog, "exec", accept_settings)
        window.open_video_settings()
        window._refresh_video_preview()
        assert self.preview(window)._total_frames == 15
        window.save_project()
        settings = load_project(str(tmp_path / "demo.zmr"))["video_data"]
        assert settings["pause_before"] == 0.2
        assert settings["duration"] == 1
        assert settings["pause_after"] == 0.3

    def test_calculation_errors_are_shown_on_the_canvas(self, window):
        window._image_edited(1, "prev_points", triangle(1.0))
        QTest.qWait(500)
        preview = self.preview(window)
        assert "increasing" in preview.canvas.text()
        assert not preview.slider.isEnabled()

    def test_decreasing_zoom_is_available_in_preview(self, window):
        window._image_edited(1, "prev_points", triangle(5))
        window._image_edited(2, "prev_points", triangle(5))
        area = window.image_files_and_preview_area.preview_area
        area.tabs.setCurrentWidget(area.video_preview)
        window._refresh_video_preview()
        preview = area.video_preview
        assert preview.slider.isEnabled()
        preview.end_button.click()
        assert preview.slider.value() == preview.slider.maximum()
        assert not preview.canvas._source_pixmap.isNull()
        index, alpha = window._video_generator._indexes_size_alphas_list[-1]
        assert index == 1
        assert alpha == pytest.approx(1)

    def test_fewer_than_two_images_shows_a_hint(self, qapp, tmp_path):
        main = gui.MainApp(
            None, tmp_path / "empty.zmr", {}, tmp_path / "zoomer.cfg"
        )
        main.set_image_workspace([], tmp_path)
        main._refresh_video_preview()
        assert "two images" in self.preview(main).canvas.text()

    def test_removing_images_updates_or_clears_all_previews(self, window):
        area = window.image_files_and_preview_area.preview_area
        organizer = window.image_files_and_preview_area.image_files_organizer
        video = area.video_preview
        area.tabs.setCurrentWidget(video)
        window._refresh_video_preview()
        assert not video.canvas._source_pixmap.isNull()
        assert not area._fusion_pixmap.isNull()
        video.play()
        assert video.is_playing()

        organizer.image_list.setCurrentRow(1)
        previous_fusion = area._fusion_pixmap.toImage()
        QTest.keyClick(organizer.image_list, Qt.Key.Key_Delete)
        assert len(window.proj_image_entries) == 2
        assert organizer.image_list.currentRow() == 1
        selected_image = window.proj_image_entries[1]["image"]
        expected = QPixmap.fromImage(selected_image.get_qt_image()).toImage()
        assert area._input_pixmap.toImage() == expected
        assert not area._fusion_pixmap.isNull()
        assert area._fusion_pixmap.toImage() != previous_fusion
        assert video.canvas._source_pixmap.isNull()
        assert not video.slider.isEnabled()
        assert not video.is_playing()
        area.tabs.setCurrentWidget(video)
        QTest.qWait(300)
        assert not video.canvas._source_pixmap.isNull()
        assert video.slider.isEnabled()
        generator = window._video_generator
        expected_frame = generator.generate_video_frame_on_position(
            video.slider.value()
        )
        expected_video = QPixmap.fromImage(
            widgets._array_to_qimage(expected_frame)
        ).toImage()
        assert video.canvas._source_pixmap.toImage() == expected_video

        QTest.keyClick(organizer.image_list, Qt.Key.Key_Delete)
        assert len(window.proj_image_entries) == 1
        assert not area._input_pixmap.isNull()
        assert area._fusion_pixmap.isNull()
        assert area.fusion_image_label.text() == "Fusion preview unavailable"
        assert video.canvas._source_pixmap.isNull()
        assert not video.slider.isEnabled()
        assert "two images" in video.canvas.text()

        QTest.keyClick(organizer.image_list, Qt.Key.Key_Delete)
        assert not window.proj_image_entries
        assert area._input_pixmap.isNull()
        assert area.input_image_label.text() == "Select an image to preview"
        assert area._fusion_pixmap.isNull()
        assert video.canvas._source_pixmap.isNull()
        QTest.qWait(300)
        assert "two images" in video.canvas.text()
        assert not video.slider.isEnabled()

    def test_undo_removal_restores_fusion_and_video_previews(self, window):
        area = window.image_files_and_preview_area.preview_area
        organizer = window.image_files_and_preview_area.image_files_organizer
        organizer.image_list.setCurrentRow(2)
        QTest.keyClick(organizer.image_list, Qt.Key.Key_Delete)
        QTest.keyClick(organizer.image_list, Qt.Key.Key_Delete)
        assert area._fusion_pixmap.isNull()
        window.undo()
        assert len(window.proj_image_entries) == 2
        assert not area._fusion_pixmap.isNull()
        QTest.qWait(300)
        assert area.video_preview.slider.isEnabled()


class TestAutomaticPreviewSelection:
    def test_organizer_input_shows_input_preview(self, window):
        area = window.image_files_and_preview_area.preview_area
        organizer = window.image_files_and_preview_area.image_files_organizer
        area.tabs.setCurrentWidget(area.video_preview)
        item = organizer.image_list.item(organizer.image_list.currentRow())
        position = organizer.image_list.visualItemRect(item).center()
        QTest.mouseClick(
            organizer.image_list.viewport(),
            Qt.MouseButton.LeftButton,
            pos=position,
        )
        assert area.tabs.currentWidget() is area.input_image_label

        area.tabs.setCurrentWidget(area.video_preview)
        QTest.keyClick(organizer.image_list, Qt.Key.Key_Down)
        assert area.tabs.currentWidget() is area.input_image_label

    def test_fusion_editor_input_shows_fusion_preview(self, window):
        area = window.image_files_and_preview_area.preview_area
        editor = window.image_fusion_editor
        area.tabs.setCurrentWidget(area.video_preview)
        QTest.mouseClick(editor.next_button, Qt.MouseButton.LeftButton)
        assert area.tabs.currentWidget() is area.fusion_image_label

        area.tabs.setCurrentWidget(area.input_image_label)
        canvas = editor.pair_splitter.widget(0).editor
        QTest.mouseClick(canvas, Qt.MouseButton.LeftButton)
        assert area.tabs.currentWidget() is area.fusion_image_label

        area.tabs.setCurrentWidget(area.input_image_label)
        position = QPointF(canvas.rect().center())
        wheel = QWheelEvent(
            position,
            position,
            QPoint(),
            QPoint(0, 120),
            Qt.MouseButton.NoButton,
            Qt.KeyboardModifier.NoModifier,
            Qt.ScrollPhase.NoScrollPhase,
            False,
        )
        QApplication.sendEvent(canvas, wheel)
        assert area.tabs.currentWidget() is area.fusion_image_label

    def test_dragging_files_into_organizer_shows_input_preview(self, window):
        area = window.image_files_and_preview_area.preview_area
        organizer = window.image_files_and_preview_area.image_files_organizer
        area.tabs.setCurrentWidget(area.video_preview)
        mime = QMimeData()
        path = window.proj_image_entries[0]["image"].get_image_path()
        mime.setUrls([QUrl.fromLocalFile(str(path))])
        event = QDragEnterEvent(
            QPoint(5, 5),
            Qt.DropAction.CopyAction,
            mime,
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
        )
        QApplication.sendEvent(organizer.image_list.viewport(), event)
        assert area.tabs.currentWidget() is area.input_image_label

    def test_programmatic_updates_leave_preview_unchanged(self, window):
        area = window.image_files_and_preview_area.preview_area
        area.tabs.setCurrentWidget(area.video_preview)
        window._show_pair(0)
        window._refresh_video_preview()
        QTest.mouseMove(window.image_fusion_editor.next_button)
        assert area.tabs.currentWidget() is area.video_preview

    def test_export_keeps_video_preview_selected(self, window):
        area = window.image_files_and_preview_area.preview_area
        area.tabs.setCurrentWidget(area.video_preview)
        window._video_export_job = object()
        try:
            QTest.mouseClick(
                window.image_fusion_editor.next_button,
                Qt.MouseButton.LeftButton,
            )
            assert area.tabs.currentWidget() is area.video_preview
        finally:
            window._video_export_job = None


class TestVideoExport:
    def test_export_job_writes_pause_frames(self, window, monkeypatch):
        window.proj_video_settings.update(pause_before=0.2, pause_after=0.3)
        window._refresh_video_preview()
        generator = window._video_generator
        written = []
        monkeypatch.setattr(generator, "open_video_writer", lambda: True)
        monkeypatch.setattr(generator, "close_video_writer", lambda: None)
        monkeypatch.setattr(
            generator,
            "generate_video_frame",
            lambda index, alpha: (index, alpha),
        )
        monkeypatch.setattr(generator, "save_video_frame", written.append)
        job = gui._VideoExportJob(generator, generator.get_total_frames())
        job.run()
        assert not job.error_message
        assert len(written) == 15
        assert written[:3] == [written[2]] * 3
        assert written[-4:] == [written[-4]] * 4
        assert written[2] != written[-4]

    def prepare_generator(self, window, monkeypatch, frame_count=4):
        QTest.qWait(300)
        generator = window._video_generator
        calls = []

        monkeypatch.setattr(
            generator,
            "perform_video_calculations",
            lambda: (calls.append("calculate") or True, None),
        )
        monkeypatch.setattr(
            generator,
            "get_total_frames",
            lambda: calls.append("total") or frame_count,
        )
        monkeypatch.setattr(
            generator,
            "open_video_writer",
            lambda: calls.append("open") or True,
        )

        def generate(position):
            calls.append(("generate", position))
            return np.full((90, 160, 3), position, dtype=np.uint8)

        monkeypatch.setattr(
            generator, "generate_video_frame_on_position", generate
        )
        monkeypatch.setattr(
            generator,
            "save_video_frame",
            lambda frame: calls.append(("save", int(frame[0, 0, 0]))),
        )
        monkeypatch.setattr(
            generator,
            "close_video_writer",
            lambda: calls.append("close"),
        )
        return generator, calls

    def test_export_uses_preview_generator_and_updates_video_tab(
        self, window, tmp_path, monkeypatch
    ):
        generator, calls = self.prepare_generator(window, monkeypatch)
        monkeypatch.setattr(
            QFileDialog,
            "getSaveFileName",
            staticmethod(lambda *a, **k: (str(tmp_path / "export.avi"), "")),
        )
        monkeypatch.setattr(
            QMessageBox,
            "information",
            staticmethod(lambda *args, **kwargs: None),
        )

        window.select_export_filename()
        QTest.qWait(500)

        preview_area = window.image_files_and_preview_area.preview_area
        preview = preview_area.video_preview
        assert preview_area.tabs.currentWidget() is preview
        assert window._video_generator is generator
        assert generator.filename == str(tmp_path / "export.avi")
        assert calls[:3] == ["calculate", "total", "open"]
        assert [call for call in calls if isinstance(call, tuple)] == [
            ("generate", 0),
            ("save", 0),
            ("generate", 1),
            ("save", 1),
            ("generate", 2),
            ("save", 2),
            ("generate", 3),
            ("save", 3),
        ]
        assert calls[-1] == "close"
        assert preview.canvas._source_pixmap.width() == 160
        assert preview.slider.value() == 3
        assert preview.slider.isEnabled()
        assert not preview.export_banner.isVisible()
        assert window.file_menu_action.isEnabled()

    def test_export_interrupt_stops_after_current_frame_and_closes_writer(
        self, window, tmp_path, monkeypatch
    ):
        _generator, calls = self.prepare_generator(
            window, monkeypatch, frame_count=20
        )

        def slow_generate(position):
            time.sleep(0.08)
            calls.append(("generate", position))
            return np.full((90, 160, 3), position, dtype=np.uint8)

        monkeypatch.setattr(
            window._video_generator,
            "generate_video_frame_on_position",
            slow_generate,
        )
        monkeypatch.setattr(
            QFileDialog,
            "getSaveFileName",
            staticmethod(lambda *a, **k: (str(tmp_path / "cancel.avi"), "")),
        )
        window.select_export_filename()
        preview = (
            window.image_files_and_preview_area.preview_area.video_preview
        )
        assert preview.export_banner.isVisible()
        QTimer.singleShot(20, preview.export_interrupt_button.click)
        QTest.qWait(350)

        generated = [call for call in calls if isinstance(call, tuple)]
        assert 0 < len(generated) < 40
        assert calls[-1] == "close"
        assert not preview.export_banner.isVisible()
        assert "interrupted" in preview.position_label.text().lower()
        assert window.file_menu_action.isEnabled()

    def test_selected_project_format_sets_export_extension(
        self, window, tmp_path, monkeypatch
    ):
        supported_format = get_supported_video_formats()[0][0]
        window.proj_video_settings["format"] = supported_format
        self.prepare_generator(window, monkeypatch, frame_count=0)
        target = tmp_path / "chosen.other"
        monkeypatch.setattr(
            QFileDialog,
            "getSaveFileName",
            staticmethod(lambda *a, **k: (str(target), "")),
        )
        monkeypatch.setattr(
            QMessageBox,
            "information",
            staticmethod(lambda *args, **kwargs: None),
        )

        window.select_export_filename()
        QTest.qWait(300)

        assert Path(window.export_filename).suffix == f".{supported_format}"


class TestAlignment:
    def fake_alignment(self, proj, index, num_points):
        points0 = [[1, 2], [3, 4], [5, 6], [7, 8]][:num_points]
        points1 = [[7, 8], [9, 10], [11, 12], [13, 14]][:num_points]
        proj["images_data"][index]["next_points"] = np.array(
            points0, dtype=np.float32
        )
        proj["images_data"][index + 1]["prev_points"] = np.array(
            points1, dtype=np.float32
        )
        return True

    def test_point_count_is_per_pair_undoable_and_saved(
        self, window, tmp_path
    ):
        editor = window.image_fusion_editor
        entries = window.proj_image_entries
        original0 = copy.deepcopy(entries[0]["next_points"])
        original1 = copy.deepcopy(entries[1]["prev_points"])
        editor.point_count_selector.setCurrentIndex(1)
        assert entries[0]["next_points"][:3] == original0
        assert entries[1]["prev_points"][:3] == original1
        assert len(entries[0]["next_points"]) == 4
        assert len(entries[1]["prev_points"]) == 4
        assert len(entries[1]["next_points"]) == 3
        assert len(entries[2]["prev_points"]) == 3
        recovered = load_project(str(tmp_path / gui.AUTOSAVE_FILENAME))
        assert len(recovered["images_data"][0]["next_points"]) == 4

        window._navigate_pair(1)
        assert editor.point_count_selector.currentData() == 3
        window._navigate_pair(0)
        assert editor.point_count_selector.currentData() == 4
        window.undo()
        assert editor.point_count_selector.currentData() == 3
        window.redo()
        assert editor.point_count_selector.currentData() == 4
        assert window.save_project()
        saved = load_project(str(tmp_path / "demo.zmr"))
        assert len(saved["images_data"][0]["next_points"]) == 4
        assert len(saved["images_data"][1]["prev_points"]) == 4

    def test_initial_fourth_marker_can_be_selected(self, window):
        editor = window.image_fusion_editor
        editor.point_count_selector.setCurrentIndex(1)
        QTest.qWait(20)
        canvas = editor.pair_splitter.widget(0).editor
        position = canvas.image_to_widget(canvas.points[3]).toPoint()
        QTest.mousePress(canvas, Qt.MouseButton.LeftButton, pos=position)
        assert canvas._drag_mode == "point"
        assert canvas._drag_point == 3
        QTest.mouseRelease(canvas, Qt.MouseButton.LeftButton, pos=position)

    def test_reordering_keeps_every_pair_consistent(self, window):
        window.image_fusion_editor.point_count_selector.setCurrentIndex(1)
        paths = window._paths_for_entries()
        window._organizer_files_changed([paths[0], paths[2], paths[1]])
        entries = window.proj_image_entries
        assert entries[0]["prev_points"] is None
        assert entries[-1]["next_points"] is None
        for first, second in zip(entries, entries[1:]):
            assert len(first["next_points"]) == len(second["prev_points"])
        assert len(entries[0]["next_points"]) == 4
        assert len(entries[1]["prev_points"]) == 4
        assert window.save_project()

    def test_four_point_auto_alignment_receives_pair_count(
        self, window, monkeypatch
    ):
        window.image_fusion_editor.point_count_selector.setCurrentIndex(1)
        counts = []

        def alignment(proj, index, count):
            counts.append(count)
            return self.fake_alignment(proj, index, count)

        monkeypatch.setattr(gui, "auto_align_images", alignment)
        monkeypatch.setattr(gui, "calculate_pair_correlation", lambda *_: 1.0)
        window.image_fusion_editor.find_alignment_button.click()
        QTest.qWait(400)
        assert counts == [4]
        assert len(window.proj_image_entries[0]["next_points"]) == 4
        assert len(window.proj_image_entries[1]["prev_points"]) == 4

    def test_low_correlation_result_is_rejected(
        self, window, monkeypatch, no_dialogs
    ):
        monkeypatch.setattr(gui, "auto_align_images", self.fake_alignment)
        monkeypatch.setattr(
            gui, "calculate_pair_correlation", lambda *_args: 0.1
        )
        window.cfg_correlation_threshold_spin.setValue(0.5)
        before = [list(p) for p in window.proj_image_entries[0]["next_points"]]
        window.image_fusion_editor.find_alignment_button.click()
        QTest.qWait(400)
        assert window.proj_image_entries[0]["next_points"] == before
        assert not window._undo_stack
        assert "too low (0.10)" in no_dialogs[-1][1]

    def test_result_is_applied_as_plain_lists(self, window, monkeypatch):
        monkeypatch.setattr(gui, "auto_align_images", self.fake_alignment)
        monkeypatch.setattr(
            gui, "calculate_pair_correlation", lambda *_args: 1.0
        )
        window.image_fusion_editor.find_alignment_button.click()
        QTest.qWait(400)
        entries = window.proj_image_entries
        assert entries[0]["next_points"] == [[1, 2], [3, 4], [5, 6]]
        assert entries[1]["prev_points"] == [[7, 8], [9, 10], [11, 12]]
        assert len(window._undo_stack) == 1
        json.dumps(window.proj_data["images_data"][0]["next_points"])

    def test_failure_leaves_the_project_untouched(
        self, window, monkeypatch, no_dialogs
    ):
        before = [list(p) for p in window.proj_image_entries[0]["next_points"]]
        monkeypatch.setattr(gui, "auto_align_images", lambda p, i, n: False)
        window.image_fusion_editor.find_alignment_button.click()
        QTest.qWait(400)
        assert window.proj_image_entries[0]["next_points"] == before
        assert not window._undo_stack
        assert no_dialogs

    def test_interrupt_discards_the_result(self, window, monkeypatch):
        def slow(proj, index, num_points):
            QTest.qWait(0)
            import time

            time.sleep(0.3)
            return self.fake_alignment(proj, index, num_points)

        monkeypatch.setattr(gui, "auto_align_images", slow)
        before = [list(p) for p in window.proj_image_entries[0]["next_points"]]
        editor = window.image_fusion_editor
        editor.find_alignment_button.click()
        assert editor.alignment_banner.isVisible()
        editor.alignment_interrupt_button.click()
        assert not editor.alignment_banner.isVisible()
        QTest.qWait(600)
        assert window.proj_image_entries[0]["next_points"] == before
        assert not window._undo_stack

"""Behavior tests for bulk skill selection in the TUI."""

from __future__ import annotations

import asyncio
import logging
from typing import Dict, List, Optional

import pytest
from textual.app import App, ComposeResult
from textual.css.query import TooManyMatches
from textual.widgets import Checkbox, Static

from claude_ctx_py.tui.dialogs import (
    BulkSkillOperationDialog,
    BulkSkillSelectionDialog,
)
from claude_ctx_py.tui.main import AgentTUI, BulkSkillOperationResult
from claude_ctx_py.tui.widgets import AdaptiveFooter


pytestmark = [pytest.mark.unit, pytest.mark.tui]


class BulkSkillDialogApp(App[None]):
    """Minimal host app for mounting the bulk skill dialog."""

    def __init__(self, skills: List[tuple[str, str, bool]]) -> None:
        super().__init__()
        self.skills = skills
        self.result: Optional[Dict[str, List[str]]] = None

    def on_mount(self) -> None:
        self.push_screen(
            BulkSkillSelectionDialog(self.skills),
            callback=self._capture_result,
        )

    def _capture_result(self, result: Optional[Dict[str, List[str]]]) -> None:
        self.result = result


class BulkCategoryDialogApp(App[None]):
    """Minimal host app for the existing category bulk dialog."""

    def __init__(self) -> None:
        super().__init__()
        self.result: object = "pending"

    def on_mount(self) -> None:
        self.push_screen(
            BulkSkillOperationDialog(
                [
                    ("security", "lock", 2),
                    ("testing", "flask", 3),
                ],
                operation="enable",
            ),
            callback=self._capture_result,
        )

    def _capture_result(self, result: Optional[Dict[str, List[str]]]) -> None:
        self.result = result


class BulkSkillActionApp(App[None]):
    """Minimal real Textual host for the AgentTUI bulk-selection action."""

    def __init__(self) -> None:
        super().__init__()
        self.current_view = "skills"
        self.skills = [{"slug": "one", "name": "One", "installed": False}]
        self._bulk_skill_selection_open = False
        self.applied: List[tuple[str, List[str]]] = []

    def action_bulk_select_skills(self) -> None:
        AgentTUI.action_bulk_select_skills(self)  # type: ignore[arg-type]

    def _handle_bulk_skill_selection(
        self, result: Optional[Dict[str, List[str]]]
    ) -> None:
        AgentTUI._handle_bulk_skill_selection(self, result)  # type: ignore[arg-type]

    def _push_bulk_selection(
        self, dialog: BulkSkillSelectionDialog, callback: object
    ) -> None:
        AgentTUI._push_bulk_selection(  # type: ignore[arg-type]
            self,
            dialog,
            callback,  # type: ignore[arg-type]
        )

    _bulk_operation_from_result = staticmethod(AgentTUI._bulk_operation_from_result)

    def _notify_bulk_result(
        self, summary: str, operation_result: BulkSkillOperationResult
    ) -> None:
        AgentTUI._notify_bulk_result(  # type: ignore[arg-type]
            self, summary, operation_result
        )

    def _apply_bulk_skill_operation(
        self, operation: str, selected_slugs: List[str]
    ) -> BulkSkillOperationResult:
        self.applied.append((operation, selected_slugs))
        return BulkSkillOperationResult(successful=1, skipped=0, failures=[])

    def load_skills(self) -> None:
        return None

    def update_view(self) -> None:
        return None


class FooterApp(App[None]):
    """Minimal host app for rendering the adaptive footer."""

    def compose(self) -> ComposeResult:
        yield AdaptiveFooter(id="footer")


def test_dialog_renders_markup_like_skill_name_as_plain_text() -> None:
    app = BulkSkillDialogApp(
        [
            ("bracket-skill", "Skill [not-a-rich-style]", False),
            ("active-skill", "Active Skill", True),
        ]
    )

    async def exercise_dialog() -> None:
        async with app.run_test() as pilot:
            await pilot.pause()
            inactive_checkbox = app.screen.query_one("#bulk-skill-0", Checkbox)
            active_checkbox = app.screen.query_one("#bulk-skill-1", Checkbox)

            assert (
                inactive_checkbox.label.plain == "Skill [not-a-rich-style] (inactive)"
            )
            assert active_checkbox.label.plain == "Active Skill (active)"
            assert inactive_checkbox.label.spans[0].style.dim is True
            active_style = active_checkbox.label.spans[0].style
            assert active_style.foreground is not None
            assert active_style.foreground.ansi == 2
            hint = app.screen.query_one("#dialog-hint", Static)
            assert str(hint.render()) == (
                "Tab/Shift+Tab move • Space toggle • a all • n none\n"
                "e enable • d disable • Esc cancel"
            )
            assert hint.content_region.height >= 2

    asyncio.run(exercise_dialog())


def test_dialog_select_all_then_enable_returns_display_order() -> None:
    app = BulkSkillDialogApp(
        [
            ("first", "First", False),
            ("second", "Second", True),
        ]
    )

    async def exercise_dialog() -> None:
        async with app.run_test() as pilot:
            await pilot.pause()
            await pilot.press("a")
            await pilot.press("e")
            await pilot.pause()

            assert app.result == {"enable": ["first", "second"]}

    asyncio.run(exercise_dialog())


def test_bulk_select_action_completes_in_real_textual_runtime() -> None:
    app = BulkSkillActionApp()

    async def exercise_action() -> None:
        async with app.run_test() as pilot:
            app.action_bulk_select_skills()
            app.action_bulk_select_skills()
            await pilot.pause()

            assert isinstance(app.screen, BulkSkillSelectionDialog)
            assert (
                sum(
                    isinstance(screen, BulkSkillSelectionDialog)
                    for screen in app.screen_stack
                )
                == 1
            )

            await pilot.press("a")
            await pilot.press("e")
            await pilot.pause()

            assert app.applied == [("enable", ["one"])]
            assert app._bulk_skill_selection_open is False

            app.action_bulk_select_skills()
            await pilot.pause()

            assert isinstance(app.screen, BulkSkillSelectionDialog)

    asyncio.run(exercise_action())


def test_bulk_select_real_callback_discards_result_after_view_change() -> None:
    app = BulkSkillActionApp()

    async def exercise_action() -> None:
        async with app.run_test() as pilot:
            app.action_bulk_select_skills()
            await pilot.pause()
            app.current_view = "agents"

            await pilot.press("a")
            await pilot.press("e")
            await pilot.pause()

            assert app.applied == []
            assert app._bulk_skill_selection_open is False

    asyncio.run(exercise_action())


def test_dialog_disable_returns_only_checked_skills() -> None:
    app = BulkSkillDialogApp(
        [
            ("first", "First", False),
            ("second", "Second", True),
        ]
    )

    async def exercise_dialog() -> None:
        async with app.run_test() as pilot:
            await pilot.pause()
            app.screen.query_one("#bulk-skill-1", Checkbox).value = True
            await pilot.press("d")
            await pilot.pause()

            assert app.result == {"disable": ["second"]}

    asyncio.run(exercise_dialog())


def test_dialog_returns_noncontiguous_selection_in_display_order() -> None:
    app = BulkSkillDialogApp(
        [
            ("first", "First", False),
            ("second", "Second", False),
            ("third", "Third", False),
        ]
    )

    async def exercise_dialog() -> None:
        async with app.run_test() as pilot:
            await pilot.pause()
            app.screen.query_one("#bulk-skill-2", Checkbox).value = True
            app.screen.query_one("#bulk-skill-0", Checkbox).value = True
            await pilot.press("e")
            await pilot.pause()

            assert app.result == {"enable": ["first", "third"]}

    asyncio.run(exercise_dialog())


def test_dialog_select_none_warns_instead_of_dismissing_empty_operation() -> None:
    app = BulkSkillDialogApp(
        [
            ("first", "First", False),
            ("second", "Second", True),
        ]
    )
    notices: List[Dict[str, object]] = []

    async def exercise_dialog() -> None:
        async with app.run_test() as pilot:
            await pilot.pause()
            dialog = app.screen
            dialog.notify = (  # type: ignore[method-assign]
                lambda message, **kwargs: notices.append({"message": message, **kwargs})
            )

            await pilot.press("a")
            await pilot.press("n")
            await pilot.press("e")
            await pilot.pause()

            assert app.screen is dialog
            assert app.result is None
            assert notices == [
                {
                    "message": "Select at least one skill",
                    "severity": "warning",
                    "timeout": 2,
                }
            ]

    asyncio.run(exercise_dialog())


def test_dialog_empty_enable_button_warns_without_dismissing() -> None:
    app = BulkSkillDialogApp([("first", "First", False)])
    notices: List[Dict[str, object]] = []

    async def exercise_dialog() -> None:
        async with app.run_test() as pilot:
            await pilot.pause()
            dialog = app.screen
            dialog.notify = (  # type: ignore[method-assign]
                lambda message, **kwargs: notices.append({"message": message, **kwargs})
            )

            await pilot.click("#enable")
            await pilot.pause()

            assert app.screen is dialog
            assert app.result is None
            assert notices == [
                {
                    "message": "Select at least one skill",
                    "severity": "warning",
                    "timeout": 2,
                }
            ]

    asyncio.run(exercise_dialog())


def test_empty_dialog_warns_instead_of_dismissing() -> None:
    app = BulkSkillDialogApp([])
    notices: List[Dict[str, object]] = []

    async def exercise_dialog() -> None:
        async with app.run_test() as pilot:
            await pilot.pause()
            dialog = app.screen
            dialog.notify = (  # type: ignore[method-assign]
                lambda message, **kwargs: notices.append({"message": message, **kwargs})
            )

            await pilot.press("a")
            await pilot.press("d")
            await pilot.pause()

            assert app.screen is dialog
            assert app.result is None
            assert notices == [
                {
                    "message": "Select at least one skill",
                    "severity": "warning",
                    "timeout": 2,
                }
            ]

    asyncio.run(exercise_dialog())


def test_dialog_escape_cancels_without_an_operation() -> None:
    app = BulkSkillDialogApp([("first", "First", False)])
    app.result = {"unexpected": ["value"]}

    async def exercise_dialog() -> None:
        async with app.run_test() as pilot:
            await pilot.pause()
            await pilot.press("escape")
            await pilot.pause()

            assert app.result is None

    asyncio.run(exercise_dialog())


@pytest.mark.parametrize(
    ("button_id", "selected_index", "expected"),
    [
        ("enable", 0, {"enable": ["first"]}),
        ("disable", 1, {"disable": ["second"]}),
        ("cancel", None, None),
    ],
)
def test_dialog_buttons_dispatch_selected_operation(
    button_id: str,
    selected_index: Optional[int],
    expected: Optional[Dict[str, List[str]]],
) -> None:
    app = BulkSkillDialogApp(
        [
            ("first", "First", False),
            ("second", "Second", True),
        ]
    )
    app.result = {"unexpected": ["value"]}

    async def exercise_dialog() -> None:
        async with app.run_test() as pilot:
            await pilot.pause()
            if selected_index is not None:
                app.screen.query_one(
                    f"#bulk-skill-{selected_index}", Checkbox
                ).value = True
            await pilot.click(f"#{button_id}")
            await pilot.pause()

            assert app.result == expected

    asyncio.run(exercise_dialog())


def test_category_dialog_select_bindings_and_confirm_preserve_behavior() -> None:
    app = BulkCategoryDialogApp()

    async def exercise_dialog() -> None:
        async with app.run_test() as pilot:
            await pilot.pause()
            hint = app.screen.query_one("#dialog-hint", Static)
            assert str(hint.render()) == (
                "Tab/Shift+Tab move • Space toggle • a all • n none\n"
                "Enter to enable • Esc cancel"
            )
            assert hint.content_region.height >= 2
            await pilot.press("n")
            assert all(not checkbox.value for checkbox in app.screen.query(Checkbox))

            await pilot.press("a")
            assert all(checkbox.value for checkbox in app.screen.query(Checkbox))

            await pilot.press("n")
            app.screen.query_one("#bulk-security", Checkbox).value = True
            await pilot.press("enter")
            await pilot.pause()

            assert app.result == {"enable": ["security"]}

    asyncio.run(exercise_dialog())


def test_category_dialog_confirms_multiple_categories_in_display_order() -> None:
    app = BulkCategoryDialogApp()

    async def exercise_dialog() -> None:
        async with app.run_test() as pilot:
            await pilot.pause()
            await pilot.press("enter")
            await pilot.pause()

            assert app.result == {"enable": ["security", "testing"]}

    asyncio.run(exercise_dialog())


def test_category_dialog_escape_uses_shared_cancel_behavior() -> None:
    app = BulkCategoryDialogApp()

    async def exercise_dialog() -> None:
        async with app.run_test() as pilot:
            await pilot.pause()
            await pilot.press("escape")
            await pilot.pause()

            assert app.result is None

    asyncio.run(exercise_dialog())


def test_category_dialog_missing_checkbox_is_skipped(
    caplog: pytest.LogCaptureFixture,
) -> None:
    app = BulkCategoryDialogApp()
    notices: List[Dict[str, object]] = []

    async def exercise_dialog() -> None:
        async with app.run_test() as pilot:
            await pilot.pause()
            dialog = app.screen
            dialog.notify = (  # type: ignore[method-assign]
                lambda message, **kwargs: notices.append({"message": message, **kwargs})
            )

            assert dialog._checked_indices(["bulk-does-not-exist"]) == []
            assert notices == [
                {
                    "message": "1 selection is no longer available",
                    "severity": "warning",
                    "timeout": 3,
                }
            ]

    with caplog.at_level(
        logging.WARNING,
        logger="claude_ctx_py.tui.dialogs.codex_skills_dialogs",
    ):
        asyncio.run(exercise_dialog())

    assert "Missing checkboxes during bulk selection: bulk-does-not-exist" in (
        caplog.text
    )


def test_category_dialog_duplicate_checkbox_match_aborts_operation(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    app = BulkCategoryDialogApp()
    notices: List[Dict[str, object]] = []

    async def exercise_dialog() -> None:
        async with app.run_test() as pilot:
            await pilot.pause()
            dialog = app.screen
            dialog.notify = (  # type: ignore[method-assign]
                lambda message, **kwargs: notices.append({"message": message, **kwargs})
            )

            def raise_too_many_matches(*_args: object, **_kwargs: object) -> None:
                raise TooManyMatches()

            monkeypatch.setattr(dialog, "query_one", raise_too_many_matches)

            assert dialog._checked_indices(["bulk-security"]) is None
            assert notices == [
                {
                    "message": (
                        "Bulk selection could not be applied because "
                        "the dialog is inconsistent"
                    ),
                    "severity": "error",
                    "timeout": 5,
                }
            ]

    with caplog.at_level(
        logging.ERROR,
        logger="claude_ctx_py.tui.dialogs.codex_skills_dialogs",
    ):
        asyncio.run(exercise_dialog())

    assert "Multiple checkboxes matched during bulk selection: bulk-security" in (
        caplog.text
    )


def test_category_dialog_unrelated_lookup_errors_propagate(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    app = BulkCategoryDialogApp()

    async def exercise_dialog() -> None:
        async with app.run_test() as pilot:
            await pilot.pause()
            dialog = app.screen

            def raise_runtime_error(*_args: object, **_kwargs: object) -> None:
                raise RuntimeError("unexpected query failure")

            monkeypatch.setattr(dialog, "query_one", raise_runtime_error)

            with pytest.raises(RuntimeError, match="unexpected query failure"):
                dialog._checked_indices(["bulk-security"])

    asyncio.run(exercise_dialog())


def _bare_skills_app() -> AgentTUI:
    app = AgentTUI()
    app.skills = [
        {"slug": "inactive", "name": "Inactive", "installed": False},
        {"slug": "active", "name": "Active", "installed": True},
        {"slug": "failing", "name": "Failing", "installed": False},
    ]
    return app


def test_bulk_enable_deduplicates_skips_and_reports_missing_skills(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    app = _bare_skills_app()
    activated: List[str] = []

    def activate(slug: str) -> tuple[int, str]:
        activated.append(slug)
        return 0, f"activated {slug}"

    monkeypatch.setattr("claude_ctx_py.tui.main.skill_activate", activate)

    result = app._apply_bulk_skill_operation(
        "enable",
        ["inactive", "active", "missing", "inactive"],
    )

    assert activated == ["inactive"]
    assert result.successful == 1
    assert result.skipped == 1
    assert result.failures == ["missing: skill is no longer available"]


def test_bulk_enable_reports_malformed_skill_entry_as_unavailable() -> None:
    app = _bare_skills_app()
    app.skills.append({"name": "Malformed", "slug": None, "installed": False})

    result = app._apply_bulk_skill_operation("enable", ["malformed"])

    assert result.successful == 0
    assert result.skipped == 0
    assert result.failures == ["malformed: skill is no longer available"]


@pytest.mark.parametrize(
    ("message", "expected_detail"),
    [
        ("", "unknown error"),
        ("\n\npermission denied\nmore detail", "permission denied"),
        ("\x1b[31mfailed\x1b[0m", "failed"),
    ],
)
def test_bulk_enable_normalizes_failure_messages(
    monkeypatch: pytest.MonkeyPatch,
    message: str,
    expected_detail: str,
) -> None:
    app = _bare_skills_app()

    monkeypatch.setattr(
        "claude_ctx_py.tui.main.skill_activate",
        lambda _slug: (1, message),
    )

    result = app._apply_bulk_skill_operation("enable", ["failing"])

    assert result.successful == 0
    assert result.skipped == 0
    assert result.failures == [f"Failing: {expected_detail}"]


def test_bulk_disable_calls_deactivate_for_active_skill(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    app = _bare_skills_app()
    deactivated: List[str] = []

    def deactivate(slug: str) -> tuple[int, str]:
        deactivated.append(slug)
        return 0, f"deactivated {slug}"

    monkeypatch.setattr("claude_ctx_py.tui.main.skill_deactivate", deactivate)

    result = app._apply_bulk_skill_operation("disable", ["active", "inactive"])

    assert deactivated == ["active"]
    assert result.successful == 1
    assert result.skipped == 1
    assert result.failures == []


def test_bulk_select_binding_conflict_is_scoped_by_view() -> None:
    class ActionScope:
        def __init__(self, current_view: str) -> None:
            self.current_view = current_view

    skills_scope = ActionScope("skills")
    assets_scope = ActionScope("assets")

    assert (
        AgentTUI.check_action(  # type: ignore[arg-type]
            skills_scope, "bulk_select_skills", ()
        )
        is True
    )
    assert (
        AgentTUI.check_action(  # type: ignore[arg-type]
            skills_scope, "asset_change_source", ()
        )
        is False
    )
    assert (
        AgentTUI.check_action(  # type: ignore[arg-type]
            assets_scope, "asset_change_source", ()
        )
        is True
    )
    assert (
        AgentTUI.check_action(  # type: ignore[arg-type]
            assets_scope, "bulk_select_skills", ()
        )
        is False
    )


def test_bulk_select_action_ignores_non_skills_view() -> None:
    app = _bare_skills_app()
    app.__dict__["_reactive_current_view"] = "agents"
    pushed: List[bool] = []

    def push_screen(*_args: object, **_kwargs: object) -> None:
        pushed.append(True)

    app.push_screen = push_screen  # type: ignore[method-assign]

    app.action_bulk_select_skills()

    assert pushed == []


def test_bulk_select_action_opens_dialog_with_result_callback() -> None:
    app = _bare_skills_app()
    app.__dict__["_reactive_current_view"] = "skills"
    screens: List[object] = []
    callbacks: List[object] = []

    def push_screen(
        screen: object, callback: object = None, wait_for_dismiss: bool = False
    ) -> None:
        assert wait_for_dismiss is False
        screens.append(screen)
        callbacks.append(callback)

    app.push_screen = push_screen  # type: ignore[method-assign]

    app.action_bulk_select_skills()
    app.action_bulk_select_skills()

    assert len(screens) == 1
    assert isinstance(screens[0], BulkSkillSelectionDialog)
    assert screens[0].skills == [
        ("inactive", "Inactive", False),
        ("active", "Active", True),
        ("failing", "Failing", False),
    ]
    assert callbacks == [app._handle_bulk_skill_selection]

    app._handle_bulk_skill_selection(None)
    app.action_bulk_select_skills()

    assert len(screens) == 2


def test_bulk_select_action_recovers_when_dialog_cannot_open() -> None:
    app = _bare_skills_app()
    app.__dict__["_reactive_current_view"] = "skills"

    def push_screen(*_args: object, **_kwargs: object) -> None:
        raise RuntimeError("screen unavailable")

    app.push_screen = push_screen  # type: ignore[method-assign]

    with pytest.raises(RuntimeError, match="screen unavailable"):
        app.action_bulk_select_skills()

    assert app._bulk_skill_selection_open is False


def test_bulk_select_action_warns_when_no_skills_are_available() -> None:
    app = _bare_skills_app()
    app.__dict__["_reactive_current_view"] = "skills"
    app.skills = []
    notices: List[Dict[str, object]] = []
    app.notify = (  # type: ignore[method-assign]
        lambda message, **kwargs: notices.append({"message": message, **kwargs})
    )

    app.action_bulk_select_skills()

    assert notices == [
        {
            "message": "No skills found",
            "severity": "warning",
            "timeout": 2,
        }
    ]


def test_bulk_select_action_routes_enable_and_refreshes_after_success() -> None:
    app = _bare_skills_app()
    app.__dict__["_reactive_current_view"] = "skills"
    applied: List[tuple[str, List[str]]] = []
    refreshed: List[str] = []
    notices: List[Dict[str, object]] = []

    def apply_operation(
        operation: str, selected_slugs: List[str]
    ) -> BulkSkillOperationResult:
        applied.append((operation, selected_slugs))
        return BulkSkillOperationResult(successful=1, skipped=1, failures=[])

    app._apply_bulk_skill_operation = apply_operation  # type: ignore[method-assign]
    app.load_skills = lambda: refreshed.append("load")  # type: ignore[method-assign]
    app.update_view = lambda: refreshed.append("view")  # type: ignore[method-assign]
    app.notify = (  # type: ignore[method-assign]
        lambda message, **kwargs: notices.append({"message": message, **kwargs})
    )

    app._handle_bulk_skill_selection({"enable": ["inactive", "active"]})

    assert applied == [("enable", ["inactive", "active"])]
    assert refreshed == ["load", "view"]
    assert app.status_message == "Enabled 1 selected skill, 1 already enabled"
    assert notices == [
        {
            "message": "Enabled 1 selected skill, 1 already enabled",
            "severity": "information",
            "timeout": 2,
        }
    ]


@pytest.mark.parametrize(
    ("failures", "expected_details"),
    [
        (
            ["one", "two", "three"],
            "3 failed: one; two; three",
        ),
        (
            ["one", "two", "three", "four", "five"],
            "5 failed: one; two; three; and 2 more",
        ),
    ],
)
def test_bulk_select_action_reports_failure_boundary_without_refresh(
    failures: List[str],
    expected_details: str,
) -> None:
    app = _bare_skills_app()
    app.__dict__["_reactive_current_view"] = "skills"
    refreshed: List[str] = []
    notices: List[Dict[str, object]] = []

    app._apply_bulk_skill_operation = (  # type: ignore[method-assign]
        lambda _operation, _selected: BulkSkillOperationResult(
            successful=0,
            skipped=0,
            failures=failures,
        )
    )
    app.load_skills = lambda: refreshed.append("load")  # type: ignore[method-assign]
    app.update_view = lambda: refreshed.append("view")  # type: ignore[method-assign]
    app.notify = (  # type: ignore[method-assign]
        lambda message, **kwargs: notices.append({"message": message, **kwargs})
    )

    app._handle_bulk_skill_selection({"disable": ["active"]})

    assert refreshed == []
    assert app.status_message == "Disabled 0 selected skills"
    assert notices == [
        {
            "message": f"Disabled 0 selected skills; {expected_details}",
            "severity": "error",
            "timeout": 5,
        }
    ]


def test_bulk_select_action_cancel_does_not_apply_operation() -> None:
    app = _bare_skills_app()
    app.__dict__["_reactive_current_view"] = "skills"
    applied: List[bool] = []

    app._apply_bulk_skill_operation = (  # type: ignore[method-assign]
        lambda _operation, _selected: applied.append(True)
    )

    app._handle_bulk_skill_selection(None)

    assert applied == []


def test_bulk_select_callback_ignores_result_after_view_change() -> None:
    app = _bare_skills_app()
    app.__dict__["_reactive_current_view"] = "agents"
    app._bulk_skill_selection_open = True
    applied: List[bool] = []
    pushed: List[object] = []

    app._apply_bulk_skill_operation = (  # type: ignore[method-assign]
        lambda _operation, _selected: applied.append(True)
    )

    app._handle_bulk_skill_selection({"enable": ["inactive"]})

    assert applied == []
    assert app._bulk_skill_selection_open is False

    app.__dict__["_reactive_current_view"] = "skills"
    app.push_screen = (  # type: ignore[method-assign]
        lambda screen, **_kwargs: pushed.append(screen)
    )
    app.action_bulk_select_skills()

    assert len(pushed) == 1
    assert isinstance(pushed[0], BulkSkillSelectionDialog)


def test_bulk_select_action_ignores_unrecognized_dialog_result() -> None:
    app = _bare_skills_app()
    app.__dict__["_reactive_current_view"] = "skills"
    applied: List[bool] = []

    app._apply_bulk_skill_operation = (  # type: ignore[method-assign]
        lambda _operation, _selected: applied.append(True)
    )

    app._handle_bulk_skill_selection({"unexpected": ["inactive"]})

    assert applied == []


def test_bulk_select_action_prefers_enable_when_result_contains_both_operations() -> (
    None
):
    app = _bare_skills_app()
    app.__dict__["_reactive_current_view"] = "skills"
    applied: List[tuple[str, List[str]]] = []

    def apply_operation(
        operation: str, selected_slugs: List[str]
    ) -> BulkSkillOperationResult:
        applied.append((operation, selected_slugs))
        return BulkSkillOperationResult(successful=0, skipped=1, failures=[])

    app._apply_bulk_skill_operation = apply_operation  # type: ignore[method-assign]
    app.notify = lambda *_args, **_kwargs: None  # type: ignore[method-assign]

    app._handle_bulk_skill_selection({"enable": ["inactive"], "disable": ["active"]})

    assert applied == [("enable", ["inactive"])]


def test_bulk_select_action_reports_already_disabled_without_refresh() -> None:
    app = _bare_skills_app()
    app.__dict__["_reactive_current_view"] = "skills"
    refreshed: List[str] = []
    notices: List[Dict[str, object]] = []

    app._apply_bulk_skill_operation = (  # type: ignore[method-assign]
        lambda _operation, _selected: BulkSkillOperationResult(
            successful=0,
            skipped=1,
            failures=[],
        )
    )
    app.load_skills = lambda: refreshed.append("load")  # type: ignore[method-assign]
    app.update_view = lambda: refreshed.append("view")  # type: ignore[method-assign]
    app.notify = (  # type: ignore[method-assign]
        lambda message, **kwargs: notices.append({"message": message, **kwargs})
    )

    app._handle_bulk_skill_selection({"disable": ["inactive"]})

    assert refreshed == []
    assert app.status_message == "Disabled 0 selected skills, 1 already disabled"
    assert notices == [
        {
            "message": "Disabled 0 selected skills, 1 already disabled",
            "severity": "information",
            "timeout": 2,
        }
    ]


def test_skills_footer_renders_bulk_select_shortcut() -> None:
    app = FooterApp()

    async def exercise_footer() -> None:
        async with app.run_test(size=(200, 24)) as pilot:
            await pilot.pause()
            footer = app.query_one("#footer", AdaptiveFooter)
            footer.update_view("skills")

            assert "Bulk Select" in str(footer.render())

    asyncio.run(exercise_footer())

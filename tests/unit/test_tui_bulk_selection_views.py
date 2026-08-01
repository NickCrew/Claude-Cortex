"""Behavior tests for bulk selection in Agents and LLM Skills views."""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Callable, Dict, List, Optional

import pytest
from textual.app import App
from textual.widgets import Button, Checkbox, Static

from claude_ctx_py.core.agents import AgentGraphNode
from claude_ctx_py.tui.dialogs import BulkSkillSelectionDialog
from claude_ctx_py.tui.main import AgentTUI, BulkSkillOperationResult
from claude_ctx_py.tui.widgets import AdaptiveFooter


pytestmark = [pytest.mark.unit, pytest.mark.tui]


def _agent(slug: str, status: str) -> AgentGraphNode:
    return AgentGraphNode(
        name=slug.replace("-", " ").title(),
        slug=slug,
        path=Path(f"/agents/{slug}.md"),
        category="testing",
        tier="standard",
        status=status,
    )


def _bare_app() -> AgentTUI:
    app = AgentTUI()
    app.agents = [
        _agent("inactive-agent", "inactive"),
        _agent("active-agent", "active"),
    ]
    app.skills = [
        {
            "slug": "shared-skill",
            "name": "Shared Skill",
            "source": "claude",
            "installed": False,
        }
    ]
    app.provider_native_skills = [
        {
            "slug": "native-skill",
            "name": "Native Skill",
            "source": "codex",
        }
    ]
    app.provider_skills_status = {"shared-skill": True}
    app.active_provider = "codex"
    return app


class ConfiguredDialogApp(App[None]):
    """Host a customized bulk-selection dialog in a real Textual runtime."""

    def on_mount(self) -> None:
        self.push_screen(
            BulkSkillSelectionDialog(
                [("linked", "Linked Skill", True), ("unlinked", "New Skill", False)],
                title="Bulk Select LLM Skills",
                item_label="LLM skills",
                active_label="linked",
                inactive_label="unlinked",
                enable_label="Link",
                disable_label="Unlink",
            )
        )


class FooterApp(App[None]):
    """Host the adaptive footer for view-specific shortcut checks."""

    def compose(self):  # type: ignore[no-untyped-def]
        yield AdaptiveFooter(id="footer")


def test_configured_dialog_uses_agent_operation_copy() -> None:
    app = ConfiguredDialogApp()

    async def exercise_dialog() -> None:
        async with app.run_test() as pilot:
            await pilot.pause()

            assert "Bulk Select LLM Skills" in str(
                app.screen.query_one("#dialog-title", Static).render()
            )
            assert "Choose any LLM skills" in str(
                app.screen.query_one("#dialog-description", Static).render()
            )
            assert (
                app.screen.query_one("#bulk-skill-0", Checkbox).label.plain
                == "Linked Skill (linked)"
            )
            assert (
                app.screen.query_one("#bulk-skill-1", Checkbox).label.plain
                == "New Skill (unlinked)"
            )
            assert app.screen.query_one("#enable", Button).label.plain == (
                "Link Selected (e)"
            )
            assert app.screen.query_one("#disable", Button).label.plain == (
                "Unlink Selected (d)"
            )
            hint = str(app.screen.query_one("#dialog-hint", Static).render())
            assert "Tab/Shift+Tab move" in hint
            assert "Space toggle" in hint
            assert "e link" in hint

    asyncio.run(exercise_dialog())


@pytest.mark.parametrize("view", ["agents", "skills", "codex_skills"])
def test_bulk_select_binding_is_enabled_in_supported_views(view: str) -> None:
    class ActionScope:
        current_view = view

    assert (
        AgentTUI.check_action(  # type: ignore[arg-type]
            ActionScope(), "bulk_select_skills", ()
        )
        is True
    )


def test_bulk_select_binding_is_disabled_outside_supported_views() -> None:
    class ActionScope:
        current_view = "assets"

    assert (
        AgentTUI.check_action(  # type: ignore[arg-type]
            ActionScope(), "bulk_select_skills", ()
        )
        is False
    )


@pytest.mark.parametrize(
    ("view", "expected"),
    [("skills", True), ("agents", False)],
)
def test_plain_string_action_owner_remains_view_scoped(
    view: str, expected: bool
) -> None:
    class ActionScope:
        current_view = view

    assert (
        AgentTUI.check_action(  # type: ignore[arg-type]
            ActionScope(), "enable_skills_by_category", ()
        )
        is expected
    )


def test_agents_action_opens_configured_picker() -> None:
    app = _bare_app()
    app.__dict__["_reactive_current_view"] = "agents"
    dialogs: List[BulkSkillSelectionDialog] = []
    callbacks: List[object] = []

    def push_bulk_selection(dialog: BulkSkillSelectionDialog, callback: object) -> None:
        dialogs.append(dialog)
        callbacks.append(callback)

    app._push_bulk_selection = push_bulk_selection  # type: ignore[method-assign]

    app.action_bulk_select_skills()

    assert dialogs[0].skills == [
        ("inactive-agent", "Inactive Agent", False),
        ("active-agent", "Active Agent", True),
    ]
    assert dialogs[0]._selection_title == "Bulk Select Agents"
    assert dialogs[0]._enable_label == "Activate"
    assert dialogs[0]._disable_label == "Deactivate"
    assert callbacks == [app._handle_bulk_agent_selection]


def test_new_bulk_views_warn_instead_of_opening_empty_picker() -> None:
    app = _bare_app()
    notices: List[tuple[str, str]] = []
    dialogs: List[BulkSkillSelectionDialog] = []
    app.notify = (  # type: ignore[method-assign]
        lambda message, **kwargs: notices.append((message, kwargs["severity"]))
    )
    app._push_bulk_selection = (  # type: ignore[method-assign]
        lambda dialog, _callback: dialogs.append(dialog)
    )

    app.__dict__["_reactive_current_view"] = "agents"
    app.agents = []
    app.action_bulk_select_skills()

    app.__dict__["_reactive_current_view"] = "codex_skills"
    app.skills = []
    app.provider_native_skills = []
    app.action_bulk_select_skills()

    assert notices == [
        ("No agents found", "warning"),
        ("No LLM skills found", "warning"),
    ]
    assert dialogs == []


def test_bulk_action_ignores_unsupported_view() -> None:
    app = _bare_app()
    app.__dict__["_reactive_current_view"] = "assets"
    dialogs: List[BulkSkillSelectionDialog] = []
    app._push_bulk_selection = (  # type: ignore[method-assign]
        lambda dialog, _callback: dialogs.append(dialog)
    )

    app.action_bulk_select_skills()

    assert dialogs == []


@pytest.mark.parametrize("view", ["agents", "codex_skills"])
def test_new_bulk_views_respect_open_dialog_guard(view: str) -> None:
    app = _bare_app()
    app.__dict__["_reactive_current_view"] = view
    app._bulk_skill_selection_open = True
    dialogs: List[BulkSkillSelectionDialog] = []
    app._push_bulk_selection = (  # type: ignore[method-assign]
        lambda dialog, _callback: dialogs.append(dialog)
    )

    app.action_bulk_select_skills()

    assert dialogs == []


def test_bulk_agent_operation_activates_deactivates_and_skips(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    app = _bare_app()
    activated: List[str] = []
    deactivated: List[str] = []

    monkeypatch.setattr(
        "claude_ctx_py.tui.main.agent_activate",
        lambda name: (activated.append(name) or 0, f"activated {name}"),
    )
    monkeypatch.setattr(
        "claude_ctx_py.tui.main.agent_deactivate",
        lambda name: (deactivated.append(name) or 0, f"deactivated {name}"),
    )

    enabled = app._apply_bulk_agent_operation(
        "enable", ["inactive-agent", "active-agent", "missing", "inactive-agent"]
    )
    disabled = app._apply_bulk_agent_operation(
        "disable", ["active-agent", "inactive-agent"]
    )

    assert activated == ["Inactive Agent"]
    assert enabled == BulkSkillOperationResult(
        successful=1,
        skipped=1,
        failures=["missing: agent is no longer available"],
    )
    assert deactivated == ["Active Agent"]
    assert disabled == BulkSkillOperationResult(successful=1, skipped=1, failures=[])


def test_bulk_agent_operation_reports_clean_cli_failure(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    app = _bare_app()
    monkeypatch.setattr(
        "claude_ctx_py.tui.main.agent_activate",
        lambda _name: (1, "\x1b[31mactivation failed\x1b[0m"),
    )

    result = app._apply_bulk_agent_operation("enable", ["inactive-agent"])

    assert result == BulkSkillOperationResult(
        successful=0,
        skipped=0,
        failures=["Inactive Agent: activation failed"],
    )


def test_agent_callback_refreshes_once_and_requests_restart() -> None:
    app = _bare_app()
    app.__dict__["_reactive_current_view"] = "agents"
    refreshed: List[str] = []
    restarted: List[bool] = []
    notices: List[str] = []
    app._apply_bulk_agent_operation = (  # type: ignore[method-assign]
        lambda _operation, _selected: BulkSkillOperationResult(1, 1, [])
    )
    app.load_agents = lambda: refreshed.append("load")  # type: ignore[method-assign]
    app.update_view = lambda: refreshed.append("view")  # type: ignore[method-assign]
    app._show_restart_required = (  # type: ignore[method-assign]
        lambda: restarted.append(True)
    )
    app.notify = (  # type: ignore[method-assign]
        lambda message, **_kwargs: notices.append(message)
    )

    app._handle_bulk_agent_selection({"enable": ["inactive-agent", "active-agent"]})

    assert refreshed == ["load", "view"]
    assert restarted == [True]
    assert app.status_message == "Activated 1 selected agent, 1 already active"
    assert notices == ["Activated 1 selected agent, 1 already active"]


def test_agent_disable_callback_uses_inactive_summary() -> None:
    app = _bare_app()
    app.__dict__["_reactive_current_view"] = "agents"
    notices: List[str] = []
    app._apply_bulk_agent_operation = (  # type: ignore[method-assign]
        lambda _operation, _selected: BulkSkillOperationResult(1, 1, [])
    )
    app.load_agents = lambda: None  # type: ignore[method-assign]
    app.update_view = lambda: None  # type: ignore[method-assign]
    app._show_restart_required = lambda: None  # type: ignore[method-assign]
    app.notify = (  # type: ignore[method-assign]
        lambda message, **_kwargs: notices.append(message)
    )

    app._handle_bulk_agent_selection({"disable": ["active-agent"]})

    assert app.status_message == "Deactivated 1 selected agent, 1 already inactive"
    assert notices == ["Deactivated 1 selected agent, 1 already inactive"]


def test_agent_callback_discards_result_after_view_switch() -> None:
    app = _bare_app()
    app.__dict__["_reactive_current_view"] = "skills"
    app._bulk_skill_selection_open = True
    applied: List[bool] = []
    app._apply_bulk_agent_operation = (  # type: ignore[method-assign]
        lambda *_args: applied.append(True)
    )

    app._handle_bulk_agent_selection({"enable": ["inactive-agent"]})

    assert applied == []
    assert app._bulk_skill_selection_open is False


def test_agent_callback_does_not_refresh_without_success() -> None:
    app = _bare_app()
    app.__dict__["_reactive_current_view"] = "agents"
    refreshed: List[str] = []
    notices: List[str] = []
    app._apply_bulk_agent_operation = (  # type: ignore[method-assign]
        lambda *_args: BulkSkillOperationResult(0, 1, ["activation failed"])
    )
    app.load_agents = lambda: refreshed.append("load")  # type: ignore[method-assign]
    app.update_view = lambda: refreshed.append("view")  # type: ignore[method-assign]
    app._show_restart_required = (  # type: ignore[method-assign]
        lambda: refreshed.append("restart")
    )
    app.notify = (  # type: ignore[method-assign]
        lambda message, **_kwargs: notices.append(message)
    )

    app._handle_bulk_agent_selection({"enable": ["inactive-agent"]})

    assert refreshed == []
    assert notices == [
        "Activated 0 selected agents, 1 already active; 1 failed: activation failed"
    ]


def test_llm_skills_action_uses_source_qualified_options(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    app = _bare_app()
    app.__dict__["_reactive_current_view"] = "codex_skills"
    dialogs: List[BulkSkillSelectionDialog] = []
    callbacks: List[Callable[[Optional[Dict[str, List[str]]]], None]] = []
    handled: List[tuple[object, object, object]] = []

    monkeypatch.setattr(
        app,
        "_is_provider_skill_linked",
        lambda skill, _provider: skill.get("source") == "claude",
    )
    app._push_bulk_selection = (  # type: ignore[method-assign]
        lambda dialog, callback: (dialogs.append(dialog), callbacks.append(callback))
    )
    app._handle_bulk_provider_skill_selection = (  # type: ignore[method-assign]
        lambda result, provider, entries: handled.append((result, provider, entries))
    )

    app.action_bulk_select_skills()

    assert dialogs[0].skills == [
        ("codex:native-skill", "Native Skill [codex]", False),
        ("claude:shared-skill", "Shared Skill [claude]", True),
    ]
    assert dialogs[0]._selection_title == "Bulk Select Codex Skills"
    assert dialogs[0]._active_label == "linked"
    assert dialogs[0]._inactive_label == "unlinked"
    assert dialogs[0]._enable_label == "Link"
    assert dialogs[0]._disable_label == "Unlink"

    callbacks[0]({"enable": ["claude:shared-skill"]})

    assert handled == [
        (
            {"enable": ["claude:shared-skill"]},
            "codex",
            {
                "codex:native-skill": {
                    "slug": "native-skill",
                    "name": "Native Skill",
                    "source": "codex",
                },
                "claude:shared-skill": app.skills[0],
            },
        )
    ]


def test_provider_skill_linked_status_uses_real_source_state(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    app = _bare_app()
    app.provider_skills_status = {"shared": True}
    native_root = tmp_path / "native"
    native_source = native_root / "native"
    native_source.mkdir(parents=True)
    target = tmp_path / ".codex" / "skills" / "native"
    target.parent.mkdir(parents=True)
    target.symlink_to(native_source)
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    monkeypatch.setattr(
        "claude_ctx_py.tui.main._resolve_provider_native_skills_dir",
        lambda _provider: native_root,
    )

    assert (
        app._is_provider_skill_linked({"slug": "shared", "source": "claude"}, "codex")
        is True
    )
    assert (
        app._is_provider_skill_linked(
            {"slug": "missing-shared", "source": "claude"}, "codex"
        )
        is False
    )
    assert (
        app._is_provider_skill_linked({"slug": "native", "source": "codex"}, "codex")
        is True
    )

    target.unlink()
    target.symlink_to(tmp_path / "different-source")

    assert (
        app._is_provider_skill_linked({"slug": "native", "source": "codex"}, "codex")
        is False
    )


@pytest.mark.parametrize("provider", ["codex", "gemini"])
def test_provider_skill_target_path_uses_provider_home(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    provider: str,
) -> None:
    monkeypatch.setattr(Path, "home", lambda: tmp_path)

    assert AgentTUI._provider_skill_target_path(  # type: ignore[arg-type]
        provider, "skill-name"
    ) == (tmp_path / f".{provider}" / "skills" / "skill-name")


def test_bulk_provider_link_uses_source_directory_for_native_skills(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    app = _bare_app()
    linked: List[tuple[str, str, Optional[Path]]] = []
    native_root = tmp_path / "native"
    entries = {
        "codex:native": {
            "slug": "native",
            "name": "Native Skill",
            "source": "codex",
        },
        "claude:shared": {
            "slug": "shared",
            "name": "Shared Skill",
            "source": "claude",
        },
    }
    monkeypatch.setattr(app, "_is_provider_skill_linked", lambda *_args: False)
    monkeypatch.setattr(
        "claude_ctx_py.tui.main._resolve_provider_native_skills_dir",
        lambda _provider: native_root,
    )

    def link(
        slug: str, provider: str, source_dir: Optional[Path] = None
    ) -> tuple[int, str]:
        linked.append((slug, provider, source_dir))
        return 0, f"linked {slug}"

    monkeypatch.setattr("claude_ctx_py.tui.main.link_provider_skill", link)

    result = app._apply_bulk_provider_skill_operation(
        "enable", ["codex:native", "claude:shared"], "codex", entries
    )

    assert linked == [
        ("native", "codex", native_root),
        ("shared", "codex", None),
    ]
    assert result == BulkSkillOperationResult(successful=2, skipped=0, failures=[])


def test_llm_skills_dialog_title_falls_back_to_provider_key(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    app = _bare_app()
    app.__dict__["_reactive_current_view"] = "codex_skills"
    app.active_provider = "future-provider"  # type: ignore[assignment]
    dialogs: List[BulkSkillSelectionDialog] = []
    monkeypatch.setattr(app, "_is_provider_skill_linked", lambda *_args: False)
    app._push_bulk_selection = (  # type: ignore[method-assign]
        lambda dialog, _callback: dialogs.append(dialog)
    )

    app.action_bulk_select_skills()

    assert dialogs[0]._selection_title == "Bulk Select future-provider Skills"


def test_bulk_provider_link_skips_already_linked_skill(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    app = _bare_app()
    linked: List[str] = []
    monkeypatch.setattr(app, "_is_provider_skill_linked", lambda *_args: True)
    monkeypatch.setattr(
        "claude_ctx_py.tui.main.link_provider_skill",
        lambda slug, *_args, **_kwargs: (linked.append(slug) or 0, "linked"),
    )

    result = app._apply_bulk_provider_skill_operation(
        "enable",
        ["claude:shared"],
        "codex",
        {
            "claude:shared": {
                "slug": "shared",
                "name": "Shared Skill",
                "source": "claude",
            }
        },
    )

    assert linked == []
    assert result == BulkSkillOperationResult(successful=0, skipped=1, failures=[])


def test_bulk_provider_link_reports_unknown_cli_failure(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    app = _bare_app()
    entries = {
        "claude:shared": {
            "slug": "shared",
            "name": "Shared Skill",
            "source": "claude",
        }
    }
    monkeypatch.setattr(app, "_is_provider_skill_linked", lambda *_args: False)
    monkeypatch.setattr(
        "claude_ctx_py.tui.main.link_provider_skill",
        lambda *_args, **_kwargs: (1, ""),
    )

    result = app._apply_bulk_provider_skill_operation(
        "enable", ["claude:shared"], "codex", entries
    )

    assert result == BulkSkillOperationResult(
        successful=0,
        skipped=0,
        failures=["Shared Skill: unknown error"],
    )


def test_bulk_provider_operation_reports_missing_selection() -> None:
    app = _bare_app()

    result = app._apply_bulk_provider_skill_operation(
        "enable", ["claude:missing"], "codex", {}
    )

    assert result == BulkSkillOperationResult(
        successful=0,
        skipped=0,
        failures=["claude:missing: skill is no longer available"],
    )


def test_bulk_provider_link_rejects_duplicate_target_before_linking(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    app = _bare_app()
    linked: List[tuple[str, str, Optional[Path]]] = []
    native_root = tmp_path / "native"
    entries = {
        "codex:same": {"slug": "same", "name": "Native Same", "source": "codex"},
        "claude:same": {"slug": "same", "name": "Shared Same", "source": "claude"},
    }

    monkeypatch.setattr(app, "_is_provider_skill_linked", lambda *_args: False)
    monkeypatch.setattr(
        "claude_ctx_py.tui.main._resolve_provider_native_skills_dir",
        lambda _provider: native_root,
    )

    def link(
        slug: str, provider: str, source_dir: Optional[Path] = None
    ) -> tuple[int, str]:
        linked.append((slug, provider, source_dir))
        return 0, f"linked {slug}"

    monkeypatch.setattr("claude_ctx_py.tui.main.link_provider_skill", link)

    result = app._apply_bulk_provider_skill_operation(
        "enable", ["codex:same", "claude:same"], "codex", entries
    )

    assert linked == []
    assert result.successful == 0
    assert result.skipped == 0
    assert result.failures == [
        "same: multiple selected sources use the same provider target"
    ]


def test_bulk_provider_link_rejects_collision_when_one_source_is_linked(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    app = _bare_app()
    linked: List[tuple[str, str, Optional[Path]]] = []
    entries = {
        "codex:same": {"slug": "same", "name": "Native Same", "source": "codex"},
        "claude:same": {"slug": "same", "name": "Shared Same", "source": "claude"},
    }

    monkeypatch.setattr(
        app,
        "_is_provider_skill_linked",
        lambda skill, _provider: skill["source"] == "codex",
    )
    monkeypatch.setattr(
        "claude_ctx_py.tui.main.link_provider_skill",
        lambda slug, provider, source_dir=None: (
            linked.append((slug, provider, source_dir)) or 0,
            f"linked {slug}",
        ),
    )

    result = app._apply_bulk_provider_skill_operation(
        "enable", ["codex:same", "claude:same"], "codex", entries
    )

    assert linked == []
    assert result == BulkSkillOperationResult(
        successful=0,
        skipped=0,
        failures=["same: multiple selected sources use the same provider target"],
    )


def test_bulk_provider_unlink_processes_duplicate_target_once(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    app = _bare_app()
    unlinked: List[tuple[str, str]] = []
    target = tmp_path / "same"
    target.symlink_to(tmp_path / "source")
    entries = {
        "codex:same": {"slug": "same", "name": "Native Same", "source": "codex"},
        "claude:same": {"slug": "same", "name": "Shared Same", "source": "claude"},
    }

    monkeypatch.setattr(
        app, "_provider_skill_target_path", lambda _provider, _slug: target
    )

    def unlink(slug: str, provider: str) -> tuple[int, str]:
        unlinked.append((slug, provider))
        return 0, f"unlinked {slug}"

    monkeypatch.setattr("claude_ctx_py.tui.main.unlink_provider_skill", unlink)

    result = app._apply_bulk_provider_skill_operation(
        "disable", ["codex:same", "claude:same"], "codex", entries
    )

    assert unlinked == [("same", "codex")]
    assert result == BulkSkillOperationResult(successful=1, skipped=1, failures=[])


def test_bulk_provider_unlink_removes_link_from_different_source(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    app = _bare_app()
    shared_source = tmp_path / "shared" / "same"
    shared_source.mkdir(parents=True)
    target = tmp_path / ".codex" / "skills" / "same"
    target.parent.mkdir(parents=True)
    target.symlink_to(shared_source)
    monkeypatch.setattr(Path, "home", lambda: tmp_path)

    result = app._apply_bulk_provider_skill_operation(
        "disable",
        ["codex:same"],
        "codex",
        {
            "codex:same": {
                "slug": "same",
                "name": "Native Same",
                "source": "codex",
            }
        },
    )

    assert target.is_symlink() is False
    assert result == BulkSkillOperationResult(successful=1, skipped=0, failures=[])


def test_bulk_provider_unlink_skips_missing_target(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    app = _bare_app()
    unlinked: List[str] = []
    monkeypatch.setattr(
        app,
        "_provider_skill_target_path",
        lambda _provider, _slug: tmp_path / "missing",
    )
    monkeypatch.setattr(
        "claude_ctx_py.tui.main.unlink_provider_skill",
        lambda slug, _provider: (unlinked.append(slug) or 0, "unlinked"),
    )

    result = app._apply_bulk_provider_skill_operation(
        "disable",
        ["claude:shared"],
        "codex",
        {
            "claude:shared": {
                "slug": "shared",
                "name": "Shared Skill",
                "source": "claude",
            }
        },
    )

    assert unlinked == []
    assert result == BulkSkillOperationResult(successful=0, skipped=1, failures=[])


def test_provider_callback_refreshes_active_provider() -> None:
    app = _bare_app()
    app.__dict__["_reactive_current_view"] = "codex_skills"
    refreshed: List[str] = []
    notices: List[str] = []
    app._apply_bulk_provider_skill_operation = (  # type: ignore[method-assign]
        lambda _operation, _selected, _provider, _entries: BulkSkillOperationResult(
            1, 1, []
        )
    )
    app.load_provider_skills_status = (  # type: ignore[method-assign]
        lambda: refreshed.append("status")
    )
    app.load_provider_native_skills = (  # type: ignore[method-assign]
        lambda: refreshed.append("native")
    )
    app.update_view = lambda: refreshed.append("view")  # type: ignore[method-assign]
    app.notify = (  # type: ignore[method-assign]
        lambda message, **_kwargs: notices.append(message)
    )

    app._handle_bulk_provider_skill_selection(
        {"enable": ["claude:shared-skill"]},
        "codex",
        {"claude:shared-skill": app.skills[0]},
    )

    assert refreshed == ["status", "native", "view"]
    assert app.status_message == "Linked 1 selected skill to Codex, 1 already linked"
    assert notices == ["Linked 1 selected skill to Codex, 1 already linked"]


def test_provider_disable_callback_uses_unlinked_summary() -> None:
    app = _bare_app()
    app.__dict__["_reactive_current_view"] = "codex_skills"
    notices: List[str] = []
    app._apply_bulk_provider_skill_operation = (  # type: ignore[method-assign]
        lambda _operation, _selected, _provider, _entries: BulkSkillOperationResult(
            1, 1, []
        )
    )
    app.load_provider_skills_status = lambda: None  # type: ignore[method-assign]
    app.load_provider_native_skills = lambda: None  # type: ignore[method-assign]
    app.update_view = lambda: None  # type: ignore[method-assign]
    app.notify = (  # type: ignore[method-assign]
        lambda message, **_kwargs: notices.append(message)
    )

    app._handle_bulk_provider_skill_selection(
        {"disable": ["claude:shared-skill"]},
        "codex",
        {"claude:shared-skill": app.skills[0]},
    )

    assert (
        app.status_message == "Unlinked 1 selected skill from Codex, 1 already unlinked"
    )
    assert notices == ["Unlinked 1 selected skill from Codex, 1 already unlinked"]


def test_provider_callback_does_not_refresh_without_success() -> None:
    app = _bare_app()
    app.__dict__["_reactive_current_view"] = "codex_skills"
    refreshed: List[str] = []
    notices: List[str] = []
    app._apply_bulk_provider_skill_operation = (  # type: ignore[method-assign]
        lambda *_args: BulkSkillOperationResult(0, 1, ["link failed"])
    )
    app.load_provider_skills_status = (  # type: ignore[method-assign]
        lambda: refreshed.append("status")
    )
    app.load_provider_native_skills = (  # type: ignore[method-assign]
        lambda: refreshed.append("native")
    )
    app.update_view = lambda: refreshed.append("view")  # type: ignore[method-assign]
    app.notify = (  # type: ignore[method-assign]
        lambda message, **_kwargs: notices.append(message)
    )

    app._handle_bulk_provider_skill_selection(
        {"enable": ["claude:shared-skill"]},
        "codex",
        {"claude:shared-skill": app.skills[0]},
    )

    assert refreshed == []
    assert notices == [
        "Linked 0 selected skills to Codex, 1 already linked; 1 failed: link failed"
    ]


def test_provider_callback_discards_result_after_provider_switch() -> None:
    app = _bare_app()
    app.__dict__["_reactive_current_view"] = "codex_skills"
    app.active_provider = "gemini"
    app._bulk_skill_selection_open = True
    applied: List[bool] = []
    app._apply_bulk_provider_skill_operation = (  # type: ignore[method-assign]
        lambda *_args: applied.append(True)
    )

    app._handle_bulk_provider_skill_selection(
        {"enable": ["claude:shared-skill"]},
        "codex",
        {"claude:shared-skill": app.skills[0]},
    )

    assert applied == []
    assert app._bulk_skill_selection_open is False


def test_provider_callback_discards_result_after_view_switch() -> None:
    app = _bare_app()
    app.__dict__["_reactive_current_view"] = "skills"
    app._bulk_skill_selection_open = True
    applied: List[bool] = []
    app._apply_bulk_provider_skill_operation = (  # type: ignore[method-assign]
        lambda *_args: applied.append(True)
    )

    app._handle_bulk_provider_skill_selection(
        {"enable": ["claude:shared-skill"]},
        "codex",
        {"claude:shared-skill": app.skills[0]},
    )

    assert applied == []
    assert app._bulk_skill_selection_open is False


def test_bulk_callbacks_ignore_cancel_without_side_effects() -> None:
    app = _bare_app()
    applied: List[str] = []
    notices: List[str] = []
    app._apply_bulk_skill_operation = (  # type: ignore[method-assign]
        lambda *_args: applied.append("skills")
    )
    app._apply_bulk_agent_operation = (  # type: ignore[method-assign]
        lambda *_args: applied.append("agents")
    )
    app._apply_bulk_provider_skill_operation = (  # type: ignore[method-assign]
        lambda *_args: applied.append("provider")
    )
    app.notify = (  # type: ignore[method-assign]
        lambda message, **_kwargs: notices.append(message)
    )

    for view, callback in (
        ("skills", lambda: app._handle_bulk_skill_selection(None)),
        ("agents", lambda: app._handle_bulk_agent_selection(None)),
        (
            "codex_skills",
            lambda: app._handle_bulk_provider_skill_selection(None, "codex", {}),
        ),
    ):
        app.__dict__["_reactive_current_view"] = view
        app._bulk_skill_selection_open = True
        callback()
        assert app._bulk_skill_selection_open is False

    assert applied == []
    assert notices == []


def test_bulk_operation_ignores_unexpected_result_shape() -> None:
    assert AgentTUI._bulk_operation_from_result({"unexpected": []}) is None


def test_push_bulk_selection_resets_guard_when_push_fails(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    app = _bare_app()
    dialog = BulkSkillSelectionDialog([])

    def fail_push(*_args: object, **_kwargs: object) -> None:
        raise RuntimeError("push failed")

    monkeypatch.setattr(app, "push_screen", fail_push)

    with pytest.raises(RuntimeError, match="push failed"):
        app._push_bulk_selection(dialog, lambda _result: None)

    assert app._bulk_skill_selection_open is False

    monkeypatch.setattr(app, "push_screen", lambda *_args, **_kwargs: None)
    app._push_bulk_selection(dialog, lambda _result: None)

    assert app._bulk_skill_selection_open is True


def test_bulk_failure_notification_truncates_details() -> None:
    app = _bare_app()
    notices: List[tuple[str, str]] = []
    app.notify = (  # type: ignore[method-assign]
        lambda message, **kwargs: notices.append((message, kwargs["severity"]))
    )

    app._notify_bulk_result(
        "Activated 0 selected agents",
        BulkSkillOperationResult(
            successful=0,
            skipped=0,
            failures=["one", "two", "three", "four", "five"],
        ),
    )

    assert notices == [
        (
            "Activated 0 selected agents; 5 failed: one; two; three; and 2 more",
            "error",
        )
    ]


def test_bulk_success_notification_uses_information_severity() -> None:
    app = _bare_app()
    notices: List[tuple[str, str, int]] = []
    app.notify = (  # type: ignore[method-assign]
        lambda message, **kwargs: notices.append(
            (message, kwargs["severity"], kwargs["timeout"])
        )
    )

    app._notify_bulk_result(
        "Activated 1 selected agent",
        BulkSkillOperationResult(successful=1, skipped=0, failures=[]),
    )

    assert notices == [("Activated 1 selected agent", "information", 2)]


@pytest.mark.parametrize("view", ["agents", "codex_skills"])
def test_footer_shows_bulk_select_in_new_views(view: str) -> None:
    app = FooterApp()

    async def exercise_footer() -> None:
        async with app.run_test(size=(200, 24)) as pilot:
            await pilot.pause()
            footer = app.query_one("#footer", AdaptiveFooter)
            footer.update_view(view)
            assert "Bulk Select" in str(footer.render())

    asyncio.run(exercise_footer())

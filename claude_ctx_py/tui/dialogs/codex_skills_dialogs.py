"""Codex skills management dialogs for TUI."""

from __future__ import annotations

import logging
from typing import Dict, List, Literal, Optional, Tuple

from rich.text import Text
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Container, Horizontal, Vertical, VerticalScroll
from textual.css.query import NoMatches, TooManyMatches
from textual.screen import ModalScreen
from textual.widgets import Button, Checkbox, Static

from ...tui_icons import Icons


_logger = logging.getLogger(__name__)


class _BulkCheckboxDialog(ModalScreen[Optional[Dict[str, List[str]]]]):
    """Shared selection actions for checkbox-based bulk dialogs."""

    CSS = """
    _BulkCheckboxDialog #dialog-hint {
        height: auto;
    }
    """

    SELECTION_HINT = "Tab/Shift+Tab move • Space toggle • a all • n none"

    def _checked_indices(self, checkbox_ids: List[str]) -> Optional[List[int]]:
        """Return selected indices, or ``None`` when lookup must abort.

        A missing widget may occur if the dialog is rebuilt while an action is
        dispatched, so missing items are skipped with one consolidated warning.
        Duplicate matches indicate an invalid widget tree, so the current bulk
        action is aborted with an error while the TUI remains running.
        """
        selected: List[int] = []
        missing_ids: List[str] = []
        for index, checkbox_id in enumerate(checkbox_ids):
            try:
                checkbox = self.query_one(f"#{checkbox_id}", Checkbox)
            except NoMatches:
                missing_ids.append(checkbox_id)
                continue
            except TooManyMatches:
                _logger.error(
                    "Multiple checkboxes matched during bulk selection: %s",
                    checkbox_id,
                )
                self.log.error(
                    f"Multiple checkboxes matched during bulk selection: {checkbox_id}"
                )
                self.notify(
                    "Bulk selection could not be applied because the dialog is inconsistent",
                    severity="error",
                    timeout=5,
                )
                return None
            if checkbox.value:
                selected.append(index)

        if missing_ids:
            _logger.warning(
                "Missing checkboxes during bulk selection: %s",
                ", ".join(missing_ids),
            )
            self.log.warning(
                "Missing checkboxes during bulk selection: " + ", ".join(missing_ids)
            )
            count = len(missing_ids)
            item_label = "selection is" if count == 1 else "selections are"
            self.notify(
                f"{count} {item_label} no longer available",
                severity="warning",
                timeout=3,
            )
        return selected

    def action_select_all(self) -> None:
        """Select every listed item."""
        for checkbox in self.query(Checkbox):
            checkbox.value = True

    def action_select_none(self) -> None:
        """Clear every selected item."""
        for checkbox in self.query(Checkbox):
            checkbox.value = False

    def action_cancel(self) -> None:
        """Cancel without applying an operation."""
        self.dismiss(None)


class BulkSkillOperationDialog(_BulkCheckboxDialog):
    """Dialog for bulk linking/unlinking skills by category."""

    CSS = """
    BulkSkillOperationDialog {
        align: center middle;
    }

    BulkSkillOperationDialog #dialog {
        width: 70;
        max-width: 90%;
        padding: 1 2;
        background: $surface;
        border: thick $primary;
        opacity: 1;
    }

    BulkSkillOperationDialog #dialog-title {
        text-align: center;
        text-style: bold;
        padding-bottom: 1;
    }

    BulkSkillOperationDialog #category-list {
        height: auto;
        max-height: 40;
        padding: 1;
    }

    BulkSkillOperationDialog .category-row {
        padding: 0 0 1 0;
    }

    BulkSkillOperationDialog #dialog-buttons {
        width: 100%;
        align: center middle;
        padding-top: 1;
    }
    """

    BINDINGS = [
        Binding("escape", "cancel", "Cancel"),
        Binding("enter", "confirm", "Confirm"),
        Binding("a", "select_all", "Select All"),
        Binding("n", "select_none", "Select None"),
    ]

    # Verb shown in the title/buttons per operation. "link"/"unlink" drive the
    # provider (LLM Skills) view; "enable"/"disable" drive the Claude Skills
    # view. The dialog is otherwise identical, so it serves both.
    _OPERATION_LABELS: Dict[str, str] = {
        "link": "Link",
        "unlink": "Unlink",
        "enable": "Enable",
        "disable": "Disable",
    }

    def __init__(
        self,
        categories: List[Tuple[str, str, int]],
        operation: Literal["link", "unlink", "enable", "disable"],
    ):
        """Initialize bulk operation dialog.

        Args:
            categories: List of (category_key, category_icon, skill_count) tuples
            operation: which bulk operation this dialog drives
        """
        super().__init__()
        self.categories = categories
        self.operation = operation
        self.selected: List[str] = []

    def compose(self) -> ComposeResult:
        """Compose the dialog."""
        operation_text = self._OPERATION_LABELS.get(
            self.operation, self.operation.capitalize()
        )
        operation_verb = operation_text.lower()

        with Container(id="dialog", classes="visible"):
            with Vertical():
                yield Static(
                    f"{Icons.CODE} [bold]Bulk {operation_text} Skills[/bold]",
                    id="dialog-title",
                )

                yield Static(
                    f"[dim]Select categories to {operation_verb} all skills:[/dim]"
                )

                with VerticalScroll(id="category-list"):
                    for category_key, icon, count in self.categories:
                        yield Checkbox(
                            f"{icon} {category_key} ({count} skills)",
                            value=True,  # Pre-select all
                            id=f"bulk-{category_key}",
                            classes="category-row",
                        )

                yield Static(
                    f"[dim]{self.SELECTION_HINT}\n"
                    f"Enter to {operation_verb} • Esc cancel[/dim]",
                    id="dialog-hint",
                )

                with Horizontal(id="dialog-buttons"):
                    yield Button(
                        f"{operation_text} Selected", variant="primary", id="confirm"
                    )
                    yield Button("Cancel", variant="default", id="cancel")

    def action_confirm(self) -> None:
        """Confirm the operation."""
        category_ids = [
            f"bulk-{category_key}" for category_key, _, _ in self.categories
        ]
        checked_indices = self._checked_indices(category_ids)
        if checked_indices is None:
            return
        selected = [self.categories[index][0] for index in checked_indices]

        self.dismiss({self.operation: selected})

    def on_button_pressed(self, event: Button.Pressed) -> None:
        """Handle button presses."""
        if event.button.id == "confirm":
            self.action_confirm()
        else:
            self.action_cancel()


class BulkSkillSelectionDialog(_BulkCheckboxDialog):
    """Select arbitrary skills and enable or disable them together."""

    CSS = """
    BulkSkillSelectionDialog {
        align: center middle;
    }

    BulkSkillSelectionDialog #dialog {
        width: 80;
        max-width: 95%;
        padding: 1 2;
        background: $surface;
        border: thick $primary;
        opacity: 1;
    }

    BulkSkillSelectionDialog #dialog-title {
        text-align: center;
        text-style: bold;
        padding-bottom: 1;
    }

    BulkSkillSelectionDialog #skill-list {
        height: auto;
        max-height: 55vh;
        padding: 1;
    }

    BulkSkillSelectionDialog .skill-row {
        padding: 0 0 1 0;
    }

    BulkSkillSelectionDialog #dialog-buttons {
        width: 100%;
        align: center middle;
        padding-top: 1;
    }
    """

    BINDINGS = [
        Binding("escape", "cancel", "Cancel"),
        Binding("e", "enable", "Enable Selected"),
        Binding("d", "disable", "Disable Selected"),
        Binding("a", "select_all", "Select All"),
        Binding("n", "select_none", "Select None"),
    ]

    def __init__(
        self,
        skills: List[Tuple[str, str, bool]],
        *,
        title: str = "Bulk Select Skills",
        item_label: str = "skills",
        active_label: str = "active",
        inactive_label: str = "inactive",
        enable_label: str = "Enable",
        disable_label: str = "Disable",
    ) -> None:
        """Initialize the skill picker.

        Args:
            skills: List of (slug, display_name, is_active) tuples.
            title: Dialog title.
            item_label: Plural label used in the dialog instructions.
            active_label: State label for active items.
            inactive_label: State label for inactive items.
            enable_label: User-facing label for the positive operation.
            disable_label: User-facing label for the negative operation.
        """
        super().__init__()
        self.skills = skills
        self._selection_title = title
        self._item_label = item_label
        self._active_label = active_label
        self._inactive_label = inactive_label
        self._enable_label = enable_label
        self._disable_label = disable_label

    def compose(self) -> ComposeResult:
        """Compose the dialog."""
        with Container(id="dialog", classes="visible"):
            with Vertical():
                yield Static(
                    f"{Icons.CODE} [bold]{self._selection_title}[/bold]",
                    id="dialog-title",
                )
                yield Static(
                    f"[dim]Choose any {self._item_label}, then apply one operation "
                    "to the selection.[/dim]",
                    id="dialog-description",
                )

                with VerticalScroll(id="skill-list"):
                    for index, (_, name, is_active) in enumerate(self.skills):
                        label = Text(name)
                        label.append(
                            (
                                f" ({self._active_label})"
                                if is_active
                                else f" ({self._inactive_label})"
                            ),
                            style="green" if is_active else "dim",
                        )
                        yield Checkbox(
                            label,
                            value=False,
                            id=f"bulk-skill-{index}",
                            classes="skill-row",
                        )

                yield Static(
                    f"[dim]{self.SELECTION_HINT}\n"
                    f"e {self._enable_label.lower()} • "
                    f"d {self._disable_label.lower()} • Esc cancel[/dim]",
                    id="dialog-hint",
                )

                with Horizontal(id="dialog-buttons"):
                    yield Button(
                        f"{self._enable_label} Selected (e)",
                        variant="success",
                        id="enable",
                    )
                    yield Button(
                        f"{self._disable_label} Selected (d)",
                        variant="warning",
                        id="disable",
                    )
                    yield Button("Cancel (Esc)", variant="default", id="cancel")

    def _selected_slugs(self) -> Optional[List[str]]:
        """Return selected skill slugs in display order."""
        checkbox_ids = [f"bulk-skill-{index}" for index in range(len(self.skills))]
        checked_indices = self._checked_indices(checkbox_ids)
        if checked_indices is None:
            return None
        return [self.skills[index][0] for index in checked_indices]

    def _dismiss_operation(self, operation: Literal["enable", "disable"]) -> None:
        """Dismiss with the selected operation when at least one skill is checked."""
        selected = self._selected_slugs()
        if selected is None:
            return
        if not selected:
            self.notify(
                "Select at least one skill",
                severity="warning",
                timeout=2,
            )
            return
        self.dismiss({operation: selected})

    def action_enable(self) -> None:
        """Enable the selected skills."""
        self._dismiss_operation("enable")

    def action_disable(self) -> None:
        """Disable the selected skills."""
        self._dismiss_operation("disable")

    def on_button_pressed(self, event: Button.Pressed) -> None:
        """Handle operation and cancel buttons."""
        if event.button.id == "enable":
            self.action_enable()
        elif event.button.id == "disable":
            self.action_disable()
        else:
            self.action_cancel()

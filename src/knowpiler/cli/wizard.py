"""
Guided collection wizard (C9, C10, C12, C14) -- an interface over core.

Every rule (disjoint inputs, file types, duplicates, scope) lives in core and
comes back as Result/Problem objects. This module only turns them into
prompts. All prompting goes through the small `Prompter` interface, so the
flow can be tested with scripted answers, and a TUI or web form can later
supply its own implementation without touching the flow.

The wizard collects into an in-memory draft Manifest and never saves it:
`run_wizard` returns the draft (keep) or None (discard), and the caller
saves once (C9).
"""
from __future__ import annotations

from pathlib import Path
from typing import List, Optional, Protocol, Sequence, Tuple

from InquirerPy import inquirer
from InquirerPy.base.control import Choice
from prompt_toolkit.document import Document
from prompt_toolkit.validation import ValidationError, Validator
from rich.console import Console
from rich.markup import escape

from knowpiler.core import discover
from knowpiler.core import manifest as mf
from knowpiler.core.utils import clean_path


class Prompter(Protocol):
    def say(self, text: str, style: Optional[str] = None) -> None: ...
    def text(self, message: str) -> str: ...
    def select(self, message: str, choices: Sequence[str]) -> int: ...
    def checkbox(self, message: str, choices: Sequence[Tuple[str, bool]]) -> List[int]: ...
    def path(self, message: str, *, directory: bool) -> str: ...  # "" = skipped
    def confirm(self, message: str, default: bool = False) -> bool: ...


class _PathValidator(Validator):
    """Accepts an empty line (skip) or an existing folder/file, after clean_path()."""

    def __init__(self, directory: bool) -> None:
        self._directory = directory

    def validate(self, document: Document) -> None:
        raw = document.text
        if not raw.strip():
            return
        candidate = Path(clean_path(raw)).expanduser()
        ok = candidate.is_dir() if self._directory else candidate.is_file()
        if not ok:
            kind = "folder" if self._directory else "file"
            raise ValidationError(
                message=f"Not an existing {kind} (press Enter on an empty line to skip)",
                cursor_position=len(raw),
            )


class InquirerPrompter:
    """The real terminal implementation of Prompter."""

    def __init__(self, console: Optional[Console] = None) -> None:
        self._console = console or Console()

    def say(self, text: str, style: Optional[str] = None) -> None:
        self._console.print(escape(text), style=style)

    def text(self, message: str) -> str:
        return inquirer.text(message=message).execute()

    def select(self, message: str, choices: Sequence[str]) -> int:
        return inquirer.select(
            message=message,
            choices=[Choice(value=i, name=label) for i, label in enumerate(choices)],
            max_height="70%",
        ).execute()

    def checkbox(self, message: str, choices: Sequence[Tuple[str, bool]]) -> List[int]:
        return inquirer.checkbox(
            message=message,
            choices=[Choice(value=i, name=label, enabled=on) for i, (label, on) in enumerate(choices)],
            max_height="70%",
        ).execute()

    def path(self, message: str, *, directory: bool) -> str:
        return inquirer.filepath(
            message=message,
            only_directories=directory,
            validate=_PathValidator(directory),
            filter=clean_path,
        ).execute()

    def confirm(self, message: str, default: bool = False) -> bool:
        return inquirer.confirm(message=message, default=default).execute()


# ---------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------
def _describe(entry) -> str:
    if hasattr(entry, "label"):  # InputEntry
        return f"{entry.id}  {entry.label}  ({entry.path})"
    return f"{entry.id}  {Path(entry.path).name}  [{entry.role}]"  # EvidenceEntry


def _report(ui: Prompter, res: mf.Result) -> None:
    ui.say(f"✓ {res.status.replace('_', ' ')}: {_describe(res.entry)}", "green")


def _label_of(draft: mf.Manifest, input_id: Optional[str]) -> str:
    for inp in draft.inputs:
        if inp.id == input_id:
            return inp.label
    return input_id or "the existing input"


KIND_LABELS = {
    "code": "code  (source code without a package.json / pyproject.toml, e.g. plain scripts)",
    "docs": "docs  (a folder of documents)",
    "hardware": "hardware  (CAD, PCB, firmware, schematics)",
    "data": "data  (datasets)",
    "other": "other",
}


def _kind_for(ui: Prompter, path: str) -> str:
    """A folder with codebase markers is code. Otherwise ask what it holds."""
    folder = Path(clean_path(path)).expanduser()
    if not folder.is_dir() or discover.has_code_markers(folder):
        return "code"  # not a folder: let core report it; marked: obviously code
    kinds = list(mf.SUGGESTED_KINDS)
    pick = ui.select(
        f"'{folder.name}' has no codebase markers (package.json, pyproject.toml, ...). What does it hold?",
        [KIND_LABELS.get(k, k) for k in kinds],
    )
    return kinds[pick]


def _ask_role(ui: Prompter, path: str, last_role: Optional[str]) -> str:
    """Pick a role for a discovered document. Roles come from ROLES, filtered by file type."""
    roles = [r for r in mf.ROLES if mf.check_evidence_path(r, path) is None]
    specific = [r for r in roles if r != "other"]
    if len(specific) == 1:
        return specific[0]  # e.g. .pptx can only be a presentation: no need to ask
    ordered = ([last_role] if last_role in roles else []) + [r for r in roles if r != last_role]
    pick = ui.select(f"What is '{Path(path).name}'?", [mf.ROLES[r].label for r in ordered])
    return ordered[pick]


def _ask_scope(draft: mf.Manifest, ui: Prompter, path: str) -> Optional[List[str]]:
    """Ask which input a file describes, only when it sits outside every input and
    there are several. Returns None to let core infer the scope."""
    if len(draft.inputs) < 2 or mf.inputs_containing(draft, path):
        return None
    options = ["Whole project (all inputs)"] + [f"Only {i.label}  ({i.id})" for i in draft.inputs]
    pick = ui.select(f"Which part of the project does '{Path(path).name}' describe?", options)
    return [] if pick == 0 else [draft.inputs[pick - 1].id]


# ---------------------------------------------------------------------------
# Adding with interactive recovery (C12, C13)
# ---------------------------------------------------------------------------
def _add_input(draft: mf.Manifest, ui: Prompter, path: str, kind: Optional[str] = "code"):
    """Add a folder input, offering replace / retry / skip when core rejects it.

    kind=None asks what the folder holds when it has no codebase markers."""
    while True:
        chosen_kind = kind if kind is not None else _kind_for(ui, path)
        res = mf.add_input(draft, path, kind=chosen_kind)
        if res.ok:
            _report(ui, res)
            return res.entry

        prob = res.problems[0]
        ui.say(f"✗ {prob.message}", "red")
        options: List[Tuple[str, str]] = []
        if "replace_existing" in prob.suggested_fixes and prob.conflicting_id:
            options.append(("replace", f"Replace '{_label_of(draft, prob.conflicting_id)}' with this folder"))
        if "retry" in prob.suggested_fixes:
            options.append(("retry", "Try another folder path"))
        options.append(("skip", "Skip this folder"))

        action = options[ui.select("What now?", [label for _, label in options])][0]
        if action == "replace":
            res = mf.add_input(draft, path, kind=chosen_kind, replace_id=prob.conflicting_id)
            if res.ok:
                _report(ui, res)
                return res.entry
            ui.say(f"✗ {res.problems[0].message}", "red")
            return None
        if action == "retry":
            path = ui.path("Folder path (Enter to cancel):", directory=True)
            if not path:
                return None
            continue
        return None


def _add_evidence(
    draft: mf.Manifest, ui: Prompter, path: str, role: str, subtype: Optional[str] = None
):
    """Add an evidence file, offering save-as-other / retry / skip when core rejects it."""
    scope = _ask_scope(draft, ui, path)
    while True:
        res = mf.add_evidence(draft, path, role=role, subtype=subtype, scope=scope)
        if res.ok:
            _report(ui, res)
            return res.entry

        prob = res.problems[0]
        ui.say(f"✗ {prob.message}", "red")
        options: List[Tuple[str, str]] = []
        if "retry" in prob.suggested_fixes:
            options.append(("retry", "Try another file path"))
        if "save_as_other" in prob.suggested_fixes:
            options.append(("other", "Save it under role 'other' (normalize may skip conversion)"))
        options.append(("skip", "Skip this file"))

        action = options[ui.select("What now?", [label for _, label in options])][0]
        if action == "other":
            res = mf.add_evidence(draft, path, role="other", scope=scope)
            if res.ok:
                _report(ui, res)
                return res.entry
            ui.say(f"✗ {res.problems[0].message}", "red")
            return None
        if action == "retry":
            path = ui.path("File path (Enter to cancel):", directory=False)
            if not path:
                return None
            scope = _ask_scope(draft, ui, path)
            continue
        return None


# ---------------------------------------------------------------------------
# Step 1: optional folder drop and suggestions (C1, C14)
# ---------------------------------------------------------------------------
def _choose_inputs(draft: mf.Manifest, ui: Prompter, folder: str, inputs) -> List[Path]:
    marked = [s for s in inputs if s.kind_hint]       # folders with codebase markers
    unmarked = [s for s in inputs if not s.kind_hint]  # plain subfolders (nothing recognised)

    if not marked and unmarked:
        labels = [(f"{Path(s.path).name}  ({s.reason})", False) for s in unmarked]
        picked = ui.checkbox("Subfolders to add (Space toggles, Enter confirms):", labels)
        roots: List[Path] = []
        for i in picked:
            entry = _add_input(draft, ui, unmarked[i].path, kind=None)  # asks what it holds
            if entry:
                roots.append(Path(entry.path))
        return roots

    if not marked:
        ui.say("Nothing to suggest as a codebase here. Add folders from the menu.", "dim")
        return []

    if len(marked) > 1:
        pick = ui.select(
            f"Found {len(marked)} folders with codebase markers. What should be analyzed?",
            [
                f"Pick from the {len(marked)} detected folders",
                "Use the dropped folder itself as one codebase",
                "Skip (add folders from the menu instead)",
            ],
        )
        if pick == 1:
            entry = _add_input(draft, ui, folder)
            return [Path(entry.path)] if entry else []
        if pick == 2:
            return []

    labels = [
        (f"{Path(s.path).name}  ({s.file_count} files · {s.reason})", s.precheck) for s in marked
    ]
    picked = ui.checkbox("Folders to analyze (Space toggles, Enter confirms):", labels)
    roots = []
    for i in picked:
        entry = _add_input(draft, ui, marked[i].path, kind=marked[i].kind_hint or "code")
        if entry:
            roots.append(Path(entry.path))
    return roots


def _choose_evidence(draft: mf.Manifest, ui: Prompter, folder: str, docs, roots: List[Path]) -> None:
    root_set = set(roots)
    candidates = []
    for s in docs:
        if s.role == "readme":
            # A README is offered only for an input the user actually selected,
            # and pre-checked because its location gives its scope deterministically.
            if Path(s.path).parent in root_set:
                candidates.append((s, True))
        else:
            candidates.append((s, False))  # stray documents are never pre-checked
    if not candidates:
        return

    base = Path(folder).expanduser().resolve()

    def rel(p: Path) -> str:
        try:
            return str(p.relative_to(base))
        except ValueError:
            return p.name

    labels = []
    for s, on in candidates:
        kind_text = "readme" if s.role == "readme" else Path(s.path).suffix.lower()
        labels.append((f"{rel(Path(s.path))}  ({kind_text})", on))
    picked = ui.checkbox("Documents found (Space toggles, Enter confirms):", labels)

    last_role: Optional[str] = None
    for i in picked:
        s = candidates[i][0]
        if s.role == "readme":
            _add_evidence(draft, ui, s.path, "readme")
        else:
            # A .pdf/.docx could be a report, a paper, slides...: ask, don't guess.
            last_role = _ask_role(ui, s.path, last_role)
            _add_evidence(draft, ui, s.path, last_role)


def _suggest_step(draft: mf.Manifest, ui: Prompter, folder: Optional[str]) -> None:
    if folder is None:
        folder = ui.path("Folder to scan for suggestions (Enter to skip):", directory=True)
    folder = clean_path(folder or "")
    if not folder:
        return

    res = discover.suggest_from_folder(folder, project_name=draft.project)
    if res.note:
        ui.say(res.note, "dim")
    if not res.suggestions:
        ui.say("Nothing recognised there. Add folders and files from the menu below.", "dim")
        return
    if res.truncated:
        ui.say(f"{res.truncated} more not shown; add them from the menu.", "dim")
    if res.skipped_symlinks:
        ui.say(f"{res.skipped_symlinks} symlink(s) skipped.", "dim")

    inputs = [s for s in res.suggestions if s.kind == "input"]
    docs = [s for s in res.suggestions if s.kind == "evidence"]
    roots = _choose_inputs(draft, ui, folder, inputs)
    _choose_evidence(draft, ui, folder, docs, roots)


# ---------------------------------------------------------------------------
# Step 2: the ROLES-driven action menu (C10)
# ---------------------------------------------------------------------------
def _summary(draft: mf.Manifest) -> str:
    lines = [
        f"\n[{draft.project}] Collected so far: {len(draft.inputs)} input(s), {len(draft.evidence)} evidence file(s)"
    ]
    for inp in draft.inputs:
        lines.append(f"  {inp.id}  {inp.label}  [{inp.kind}]  ({inp.path})")
    for ev in draft.evidence:
        scope = ", ".join(ev.scope) or "whole project"
        lines.append(f"  {ev.id}  {Path(ev.path).name}  [{ev.role}] · scope: {scope}")
    return "\n".join(lines)


def _add_by_role(draft: mf.Manifest, ui: Prompter, role: str) -> None:
    spec = mf.ROLES[role]
    path = ui.path(f"Path to {spec.label} (Enter to cancel):", directory=False)
    if not path:
        return
    subtype = None
    if spec.subtypes:
        subtype = spec.subtypes[ui.select(f"{spec.label} type:", list(spec.subtypes))]
    _add_evidence(draft, ui, path, role, subtype=subtype)


def _add_document(draft: mf.Manifest, ui: Prompter) -> None:
    """Second-level menu, generated from ROLES (C10), so the main menu stays short."""
    roles = list(mf.ROLES)
    labels = [f"{mf.ROLES[r].label}  ({mf.ROLES[r].hint})" for r in roles] + ["Back"]
    pick = ui.select("What kind of document?", labels)
    if pick < len(roles):
        _add_by_role(draft, ui, roles[pick])


def _review_and_remove(draft: mf.Manifest, ui: Prompter) -> None:
    items = [(i.id, f"{i.id}  {i.label}  ({i.path})") for i in draft.inputs]
    items += [(e.id, f"{e.id}  {Path(e.path).name}  [{e.role}]") for e in draft.evidence]
    if not items:
        ui.say("Nothing collected yet.", "dim")
        return

    idx = ui.select("Remove which item?", [label for _, label in items] + ["Back"])
    if idx == len(items):
        return
    entry_id = items[idx][0]
    res = mf.remove_entry(draft, entry_id)
    if not res.ok and res.problems[0].code == "input_has_scoped_evidence":
        ui.say(f"✗ {res.problems[0].message}", "yellow")
        if ui.confirm("Remove it together with that evidence?", default=False):
            res = mf.remove_entry(draft, entry_id, cascade=True)
    if res.ok:
        ui.say(f"✓ removed: {_describe(res.entry)}", "green")


def _menu_loop(draft: mf.Manifest, ui: Prompter) -> Optional[mf.Manifest]:
    while True:
        ui.say(_summary(draft))
        actions: List[Tuple[str, str]] = [
            ("save", "Save & finish"),
            ("input", "+ Add a codebase / project folder"),
            ("document", "+ Add a document  (report, paper, slides, notes, diagram, ...)"),
            ("scan", "+ Auto-detect codebases and READMEs inside a folder"),
            ("review", "Review or remove collected items"),
            ("discard", "Discard & quit"),
        ]

        action = actions[ui.select("What next?", [label for _, label in actions])][0]
        if action == "save":
            if not draft.inputs and not draft.evidence:
                if not ui.confirm("Nothing collected yet. Save an empty project?", default=False):
                    continue
            return draft
        if action == "discard":
            if ui.confirm("Discard changes?", default=False):
                return None
        elif action == "scan":
            _suggest_step(draft, ui, folder=None)
        elif action == "input":
            path = ui.path("Codebase / project folder (Enter to cancel):", directory=True)
            if path:
                _add_input(draft, ui, path, kind=None)
        elif action == "document":
            _add_document(draft, ui)
        elif action == "review":
            _review_and_remove(draft, ui)


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------
def run_wizard(
    name: str,
    storage_root: str,
    ui: Prompter,
    folder: Optional[str] = None,
    existing: Optional[mf.Manifest] = None,
) -> Optional[mf.Manifest]:
    """Run the guided collection flow.

    `folder`: None = ask for a folder to scan; "" = skip scanning; a path = scan it.
    `existing`: when continuing an existing project, clones it into a draft and
    jumps straight to the menu unless `folder` is explicitly provided.
    Returns the draft manifest to save, or None if the user discarded it.
    """
    if existing is not None:
        draft = existing.model_copy(deep=True)
        initial_folder = "" if folder is None else folder
    else:
        draft = mf.init_manifest(name, storage_root, save=False)
        initial_folder = folder

    try:
        _suggest_step(draft, ui, initial_folder)
        return _menu_loop(draft, ui)
    except KeyboardInterrupt:
        ui.say("")
        if ui.confirm("Interrupted. Save what you have collected so far?", default=True):
            return draft
        return None
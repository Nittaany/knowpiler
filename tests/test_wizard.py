"""Step 3b-2 tests: the guided wizard flow, driven by scripted answers (no terminal)."""
from pathlib import Path
import pytest

from knowpiler.core import manifest as mf
from knowpiler.cli.wizard import run_wizard

class FakePrompter:
    """Answers prompts from a script. select/checkbox answers are label substrings."""

    def __init__(self, answers):
        self.answers = list(answers)
        self.said = []
        self.asked = []

    def _next(self, message):
        assert self.answers, f"script ran out at prompt: {message!r}"
        a = self.answers.pop(0)
        self.asked.append(message)
        if isinstance(a, type) and issubclass(a, BaseException):
            raise a()
        return a

    def say(self, text, style=None):
        self.said.append(text)

    def select(self, message, choices):
        a = self._next(message)
        for i, label in enumerate(choices):
            if a in label:
                return i
        raise AssertionError(f"{a!r} not among {list(choices)}")

    def checkbox(self, message, choices):
        a = self._next(message)
        if a is None:  # accept the pre-checked defaults
            return [i for i, (_, on) in enumerate(choices) if on]
        return [i for i, (label, _) in enumerate(choices) if any(x in label for x in a)]

    def path(self, message, *, directory):
        return self._next(message)

    def confirm(self, message, default=False):
        return self._next(message)

    def exhausted(self):
        return not self.answers
    
    def text(self, message): 
        return self._next(message)


def _repo(parent: Path, name: str) -> Path:
    d = parent / name
    d.mkdir(parents=True)
    (d / "package.json").write_text("{}", encoding="utf-8")
    (d / "README.md").write_text(f"# {name}\n", encoding="utf-8")
    return d


def test_two_matching_codebases_prechecked_with_scoped_readmes(tmp_path: Path) -> None:
    ws = tmp_path / "ws"
    _repo(ws, "lms-frontend")
    _repo(ws, "lms-backend")
    ui = FakePrompter(["Pick from", None, None, "Save & finish"])

    draft = run_wizard("lms", str(tmp_path / "store"), ui, folder=str(ws))

    assert draft is not None and ui.exhausted()
    assert sorted(i.label for i in draft.inputs) == ["lms-backend", "lms-frontend"]
    assert len(draft.evidence) == 2
    for ev in draft.evidence:
        assert ev.role == "readme" and len(ev.scope) == 1
        owner = next(i for i in draft.inputs if i.id == ev.scope[0])
        assert Path(ev.path).parent == Path(owner.path)


def test_readme_of_unselected_input_is_not_offered(tmp_path: Path) -> None:
    ws = tmp_path / "ws"
    _repo(ws, "lms-frontend")
    _repo(ws, "lms-backend")
    ui = FakePrompter(["Pick from", ["lms-frontend"], None, "Save & finish"])

    draft = run_wizard("lms", str(tmp_path / "store"), ui, folder=str(ws))

    assert [i.label for i in draft.inputs] == ["lms-frontend"]
    assert len(draft.evidence) == 1
    assert "lms-frontend" in draft.evidence[0].path


def test_single_candidate_skips_split_prompt_and_prechecks_even_with_generic_name(tmp_path: Path) -> None:
    repo = _repo(tmp_path, "gesture-interface")
    ui = FakePrompter([None, None, "Save & finish"])

    draft = run_wizard("project-1", str(tmp_path / "store"), ui, folder=str(repo))

    assert [i.label for i in draft.inputs] == ["gesture-interface"]
    assert not any("Found" in m for m in ui.asked)  # no split prompt
    assert len(draft.evidence) == 1


def test_container_can_be_kept_as_one_codebase(tmp_path: Path) -> None:
    ws = tmp_path / "LMS-pankaj"
    _repo(ws, "frontend")
    _repo(ws, "backend")
    ui = FakePrompter(["dropped folder itself", "Save & finish"])

    draft = run_wizard("x", str(tmp_path / "store"), ui, folder=str(ws))

    assert draft is not None and ui.exhausted()
    assert [i.label for i in draft.inputs] == ["LMS-pankaj"]


def test_wrong_file_type_can_be_saved_as_other(tmp_path: Path) -> None:
    deck = tmp_path / "deck.pptx"
    deck.write_bytes(b"pptx")
    ui = FakePrompter(
        ["Add a document", "Report", str(deck), "final_report", "role 'other'", "Save & finish"]
    )

    draft = run_wizard("p", str(tmp_path / "store"), ui, folder="")

    assert [e.role for e in draft.evidence] == ["other"]
    assert ui.exhausted()


def test_wrong_file_type_retry_then_success(tmp_path: Path) -> None:
    deck = tmp_path / "deck.pptx"
    deck.write_bytes(b"pptx")
    pdf = tmp_path / "report.pdf"
    pdf.write_bytes(b"%PDF-1.4")
    ui = FakePrompter(
        ["Add a document", "Report", str(deck), "final_report", "Try another", str(pdf), "Save & finish"]
    )

    draft = run_wizard("p", str(tmp_path / "store"), ui, folder="")

    assert [(Path(e.path).name, e.role) for e in draft.evidence] == [("report.pdf", "report")]


def test_parent_then_child_offers_replace(tmp_path: Path) -> None:
    parent = tmp_path / "LMS-pankaj"
    child = parent / "frontend"
    child.mkdir(parents=True)
    ui = FakePrompter(
        [
            "Add a codebase", str(parent), "code",
            "Add a codebase", str(child), "code", "Replace",
            "Save & finish",
        ]
    )

    draft = run_wizard("p", str(tmp_path / "store"), ui, folder="")

    assert [i.label for i in draft.inputs] == ["frontend"]


def test_removing_input_with_scoped_evidence_asks_then_cascades(tmp_path: Path) -> None:
    fe = _repo(tmp_path, "frontend")
    ui = FakePrompter(
        [
            "Add a codebase", str(fe),
            "Add a document", "README", str(fe / "README.md"),
            "Review", "in-1", True,
            "Save & finish", True,  # empty project: confirm saving it
        ]
    )

    draft = run_wizard("p", str(tmp_path / "store"), ui, folder="")

    assert draft.inputs == [] and draft.evidence == []
    assert ui.exhausted()


def test_discard_and_empty_save_gates(tmp_path: Path) -> None:
    ui = FakePrompter(["Save & finish", False, "Discard", True])
    assert run_wizard("p", str(tmp_path / "store"), ui, folder="") is None
    assert ui.exhausted()


def test_ctrl_c_offers_to_keep_or_drop_the_draft(tmp_path: Path) -> None:
    keep = FakePrompter([KeyboardInterrupt, True])
    assert run_wizard("p", str(tmp_path / "store"), keep, folder="") is not None

    drop = FakePrompter([KeyboardInterrupt, False])
    assert run_wizard("p", str(tmp_path / "store"), drop, folder="") is None


def test_wizard_never_writes_to_disk(tmp_path: Path) -> None:
    store = tmp_path / "store"
    ui = FakePrompter(["Save & finish", True])
    draft = run_wizard("p", str(store), ui, folder="")
    assert draft is not None
    assert not store.exists()  # saving is the caller's job (C9)
def test_wizard_edits_existing_manifest_and_discard_leaves_original_intact(tmp_path: Path) -> None:
    fe = _repo(tmp_path, "frontend")
    be = _repo(tmp_path, "backend")
    m = mf.init_manifest("lms", str(tmp_path / "store"))
    mf.add_input(m, fe)

    # Discarding edits on an existing manifest must not mutate the original
    discard_ui = FakePrompter(["Add a codebase", str(be), "Discard", True])
    assert run_wizard("lms", str(tmp_path / "store"), discard_ui, existing=m) is None
    assert [i.label for i in m.inputs] == ["frontend"]

    # Saving edits on an existing manifest returns updated draft
    save_ui = FakePrompter(["Add a codebase", str(be), "Save & finish"])
    updated = run_wizard("lms", str(tmp_path / "store"), save_ui, existing=m)
    assert updated is not None
    assert [i.label for i in updated.inputs] == ["frontend", "backend"]


def test_menu_scan_folder_works_mid_session(tmp_path: Path) -> None:
    repo = _repo(tmp_path, "solo-app")
    ui = FakePrompter(["Auto-detect", str(repo), None, None, "Save & finish"])
    draft = run_wizard("solo", str(tmp_path / "store"), ui, folder="")
    assert draft is not None
    assert [i.label for i in draft.inputs] == ["solo-app"]
    assert len(draft.evidence) == 1


# ---- fixes from the first real-terminal run -------------------------------
def test_unmarked_folder_offers_subfolders_then_asks_what_each_holds(tmp_path: Path) -> None:
    docs = tmp_path / "Documents"
    for d in ("Cline", "Personal"):
        (docs / d).mkdir(parents=True)
    ui = FakePrompter([["Cline"], "hardware", "Save & finish"])

    draft = run_wizard("p", str(tmp_path / "store"), ui, folder=str(docs))

    assert [(i.label, i.kind) for i in draft.inputs] == [("Cline", "hardware")]
    assert ui.exhausted()


def test_manual_folder_without_markers_asks_kind_but_marked_folder_does_not(tmp_path: Path) -> None:
    plain = tmp_path / "pcb-design"
    plain.mkdir()
    app = _repo(tmp_path, "my-app")
    ui = FakePrompter(
        ["Add a codebase", str(plain), "hardware", "Add a codebase", str(app), "Save & finish"]
    )

    draft = run_wizard("p", str(tmp_path / "store"), ui, folder="")

    assert {i.label: i.kind for i in draft.inputs} == {"pcb-design": "hardware", "my-app": "code"}
    assert sum("no codebase markers" in m for m in ui.asked) == 1  # asked once, for pcb-design only


def test_discovered_pdf_asks_role_but_pptx_is_a_presentation_without_asking(tmp_path: Path) -> None:
    repo = _repo(tmp_path, "my-app")
    (repo / "docs").mkdir()
    (repo / "docs" / "spec.pdf").write_bytes(b"%PDF")
    (repo / "docs" / "deck.pptx").write_bytes(b"pptx")
    ui = FakePrompter([None, ["README", "spec.pdf", "deck.pptx"], "Research", "Save & finish"])

    draft = run_wizard("my-app", str(tmp_path / "store"), ui, folder=str(repo))

    roles = {Path(e.path).name: e.role for e in draft.evidence}
    assert roles == {"README.md": "readme", "spec.pdf": "research", "deck.pptx": "presentation"}
    assert sum("What is" in m for m in ui.asked) == 1  # only the pdf was ambiguous
    assert ui.exhausted()


def test_external_file_asks_scope_only_when_several_inputs(tmp_path: Path) -> None:
    fe = _repo(tmp_path, "frontend")
    be = _repo(tmp_path, "backend")
    ext = tmp_path / "report.pdf"
    ext.write_bytes(b"%PDF")
    ui = FakePrompter(
        [
            "Add a codebase", str(fe),
            "Add a codebase", str(be),
            "Add a document", "Report", str(ext), "final_report", "Only frontend",
            "Save & finish",
        ]
    )

    draft = run_wizard("p", str(tmp_path / "store"), ui, folder="")

    assert [(Path(e.path).name, e.scope) for e in draft.evidence] == [("report.pdf", ["in-1"])]


def test_external_file_can_apply_to_whole_project_and_single_input_never_asks(tmp_path: Path) -> None:
    fe = _repo(tmp_path, "frontend")
    ext = tmp_path / "report.pdf"
    ext.write_bytes(b"%PDF")
    one_input = FakePrompter(
        ["Add a codebase", str(fe), "Add a document", "Report", str(ext), "final_report", "Save & finish"]
    )
    draft = run_wizard("p", str(tmp_path / "store1"), one_input, folder="")
    assert draft.evidence[0].scope == []
    assert not any("Which part" in m for m in one_input.asked)

    be = _repo(tmp_path, "backend")
    two_inputs = FakePrompter(
        [
            "Add a codebase", str(fe), "Add a codebase", str(be),
            "Add a document", "Report", str(ext), "final_report", "Whole project",
            "Save & finish",
        ]
    )
    draft = run_wizard("p", str(tmp_path / "store2"), two_inputs, folder="")
    assert draft.evidence[0].scope == []


def test_readme_inside_an_input_never_asks_scope(tmp_path: Path) -> None:
    fe = _repo(tmp_path, "frontend")
    be = _repo(tmp_path, "backend")
    ui = FakePrompter(
        [
            "Add a codebase", str(fe), "Add a codebase", str(be),
            "Add a document", "README", str(be / "README.md"),
            "Save & finish",
        ]
    )
    draft = run_wizard("p", str(tmp_path / "store"), ui, folder="")
    assert draft.evidence[0].scope == ["in-2"]
    assert not any("Which part" in m for m in ui.asked)


def test_main_menu_stays_short_and_documents_live_in_a_submenu(tmp_path: Path) -> None:
    captured = {}

    class Spy(FakePrompter):
        def select(self, message, choices):
            captured.setdefault(message, list(choices))
            return super().select(message, choices)

    ui = Spy(["Add a document", "Back", "Save & finish", True])
    run_wizard("p", str(tmp_path / "store"), ui, folder="")

    assert len(captured["What next?"]) <= 6
    assert any("README" in c for c in captured["What kind of document?"])

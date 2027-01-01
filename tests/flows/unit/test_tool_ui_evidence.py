"""A decision needs matching evidence for both outcomes of one action."""

from pathlib import Path

from PIL import Image

from scripts.gates.flows.tool_ui import reviewed_together, valid_capture


def test_decision_cannot_borrow_another_turn_or_tool() -> None:
    frames = {"decision-reject-edit-test_case-3", "decision-accept-edit-test_case-3", "decision-declined-test_case-2"}
    assert reviewed_together("edit", "test_case", frames)
    assert not reviewed_together("delete", "test_case", frames)
    assert not reviewed_together("edit", "test_other", frames)
    frames.remove("decision-declined-test_case-2")
    frames.add("decision-declined-test_case-1")
    assert not reviewed_together("edit", "test_case", frames)


def test_screenshot_must_be_a_decodable_nonempty_png(tmp_path: Path) -> None:
    path = tmp_path / "capture.png"
    assert not valid_capture(path)
    _ = path.write_bytes(b"not an image")
    assert not valid_capture(path)
    frame = Image.new("RGB", (320, 480), "white")
    frame.save(path)
    assert not valid_capture(path)
    frame.paste("black", (20, 20, 70, 40))
    frame.save(path)
    assert valid_capture(path)
    _ = path.write_bytes(path.read_bytes()[:64])
    assert not valid_capture(path)

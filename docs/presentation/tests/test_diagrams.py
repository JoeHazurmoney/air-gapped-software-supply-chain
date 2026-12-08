"""Tests for the native diagrams."""
import pytest
from pptx.enum.dml import MSO_FILL, MSO_LINE
from pptx.enum.shapes import MSO_SHAPE_TYPE
from pptx.util import Emu

from deck import diagrams
from deck.primitives import add_slide, new_presentation
from deck.theme import COLORS, FULL_BOX, TEXT_PAIRS, VISUAL_BOX, Box, contrast_ratio

# From the spec's "eight steps" table: (plain name, feature ID, win).
SAMPLE_STEPS = [
    ("Write down what we run", "P1-F1",
     "One reviewed list of versions, with dependencies checked"),
    ("Fetch it automatically", "P1-F2", "No more hand downloads or forgotten items"),
    ("Send it through one door", "P1-F3", "Nothing enters except whole, sealed drops"),
    ("Check it again inside", "P1-F4",
     "Signatures, malware, vulnerabilities and secrets, not just antivirus"),
    ("Approve and promote", "P1-F5", "People decide on the risky items; the rest flows"),
    ("Pack a bundle per target", "P1-F6", "Each target gets only what it runs, complete"),
    ("Import and serve", "P1-F7", "One checked, all-or-nothing load per target"),
    ("Patch and prove it", "P1-F8",
     "Patch with dnf or bootc, and trace any file to its vendor"),
]
SAMPLE_LINKS = [
    "Package", "Bundle", "Lock file", "Approval",
    "Vetting", "Seal", "Drop", "Signature",
]
SAMPLE_TILES = [
    ("80", "pull requests merged"),
    ("50", "Phase 1 stories done"),
    ("8", "lab VMs on one PC"),
    ("279", "files in the bundle"),
    ("7 s", "from merge to vetting"),
]
LAB_VMS = ["acquire01", "dmz-git01", "vet-git01", "vet-store01",
           "tgta-import01", "tgta-pilot01", "tgta-pilot02", "bootc-lab-pxe"]

# (case id, function name, keyword arguments).
CASES = [
    ("whole_path", "whole_path", {}),
    ("whole_path_steps", "whole_path", {"steps": True}),
    ("manual_today", "manual_today", {}),
    ("fan_out_solid", "fan_out", {"future_dashed": False}),
    ("fan_out_dashed", "fan_out", {"future_dashed": True}),
    ("phases", "phases", {}),
    ("phases_here_2", "phases", {"here": 2}),
    ("phases_gate_here", "phases", {"here": 1, "gate_here": 1}),
    ("zones", "zones", {}),
    ("gates", "gates", {}),
    ("journey", "journey", {}),
    ("staircase", "staircase", {"steps": SAMPLE_STEPS}),
    ("staircase_start_0", "staircase", {"steps": SAMPLE_STEPS, "start_with": 0}),
    ("trace_chain", "trace_chain", {"links": SAMPLE_LINKS}),
    ("trace_chain_three", "trace_chain", {"links": ["Package", "Bundle", "Vendor seal"]}),
    ("roles", "roles", {}),
    ("cadence", "cadence", {}),
    ("pqc_dates", "pqc_dates", {}),
    ("lab_architecture", "lab_architecture", {}),
    ("stat_tiles", "stat_tiles", {"tiles": SAMPLE_TILES}),
    ("stat_tiles_three", "stat_tiles", {"tiles": SAMPLE_TILES[:3]}),
]
BOXES = [("visual", VISUAL_BOX), ("full", FULL_BOX)]
TOLERANCE_IN = 0.01
MIN_PT = 14


def inches(emu):
    return Emu(emu).inches


def draw(func_name, kwargs, box):
    prs = new_presentation()
    slide = add_slide(prs, headline="A headline", notes="Notes.")
    before = len(slide.shapes)
    result = getattr(diagrams, func_name)(slide, box, **kwargs)
    return slide, before, result


def drawn_group(func_name, kwargs, box):
    slide, before, _ = draw(func_name, kwargs, box)
    groups = [s for s in slide.shapes if s.shape_type == MSO_SHAPE_TYPE.GROUP]
    assert len(groups) == 1
    return groups[0]


def named(group, name):
    found = [s for s in group.shapes if s.name == name]
    assert len(found) == 1, f"expected one shape named {name!r}, got {len(found)}"
    return found[0]


def runs_of(group):
    for shape in group.shapes:
        if shape.has_text_frame:
            for para in shape.text_frame.paragraphs:
                for run in para.runs:
                    if run.text.strip():
                        yield shape, run


def fill_hex(shape):
    """The solid fill of a shape, or the white slide background when it has none."""
    if shape.fill.type == MSO_FILL.SOLID:
        return str(shape.fill.fore_color.rgb)
    return COLORS["bg"]


@pytest.mark.parametrize("box_id,box", BOXES)
@pytest.mark.parametrize("case_id,func_name,kwargs", CASES)
def test_diagram_is_one_named_group(case_id, func_name, kwargs, box_id, box):
    slide, before, result = draw(func_name, kwargs, box)
    assert result is None
    assert len(slide.shapes) == before + 1
    group = slide.shapes[-1]
    assert group.shape_type == MSO_SHAPE_TYPE.GROUP
    assert group.name == f"visual:{func_name}"
    assert len(group.shapes) > 0


@pytest.mark.parametrize("box_id,box", BOXES)
@pytest.mark.parametrize("case_id,func_name,kwargs", CASES)
def test_diagram_stays_in_box(case_id, func_name, kwargs, box_id, box):
    group = drawn_group(func_name, kwargs, box)
    for shape in group.shapes:
        left, top = inches(shape.left), inches(shape.top)
        right, bottom = left + inches(shape.width), top + inches(shape.height)
        where = f"{shape.name} ({left:.2f},{top:.2f})-({right:.2f},{bottom:.2f})"
        assert left >= box.left - TOLERANCE_IN, where
        assert top >= box.top - TOLERANCE_IN, where
        assert right <= box.left + box.width + TOLERANCE_IN, where
        assert bottom <= box.top + box.height + TOLERANCE_IN, where


@pytest.mark.parametrize("box_id,box", BOXES)
@pytest.mark.parametrize("case_id,func_name,kwargs", CASES)
def test_diagram_text_size(case_id, func_name, kwargs, box_id, box):
    group = drawn_group(func_name, kwargs, box)
    seen = 0
    for shape, run in runs_of(group):
        seen += 1
        assert run.font.size is not None, f"{shape.name}: run {run.text!r} has no size"
        assert run.font.size.pt >= MIN_PT, f"{shape.name}: {run.text!r} is {run.font.size.pt} pt"
    assert seen > 0


@pytest.mark.parametrize("box_id,box", BOXES)
@pytest.mark.parametrize("case_id,func_name,kwargs", CASES)
def test_diagram_text_contrast(case_id, func_name, kwargs, box_id, box):
    """Every text color on its fill is a listed pair and passes 4.5 to 1 (ruling R4)."""
    listed = {(fg, bg) for _, fg, bg in TEXT_PAIRS}
    group = drawn_group(func_name, kwargs, box)
    for shape, run in runs_of(group):
        fg, bg = str(run.font.color.rgb), fill_hex(shape)
        assert (fg, bg) in listed, f"{shape.name}: {fg} on {bg} is not in TEXT_PAIRS"
        assert contrast_ratio(fg, bg) >= 4.5, f"{shape.name}: {fg} on {bg}"


@pytest.mark.parametrize("case_id,func_name,kwargs", CASES)
def test_diagram_words_fit_their_shape(case_id, func_name, kwargs):
    """The longest word, at a generous 0.6 em a character, fits the shape's width."""
    group = drawn_group(func_name, kwargs, VISUAL_BOX)
    for shape, run in runs_of(group):
        frame = shape.text_frame
        usable = inches(shape.width) - inches(frame.margin_left) - inches(frame.margin_right)
        word = max(run.text.split(), key=len)
        need = len(word) * run.font.size.pt * 0.6 / 72
        assert need <= usable + TOLERANCE_IN, (
            f"{shape.name}: {word!r} needs {need:.2f} in, shape has {usable:.2f} in"
        )


def targets_and_labs(group):
    targets = {s.name: s for s in group.shapes if s.name.startswith("target:")}
    labs = {s.name: s for s in group.shapes if s.name.startswith("lab:")}
    return targets, labs


@pytest.mark.parametrize("box", [VISUAL_BOX, FULL_BOX])
def test_fan_out_dashes_the_future(box):
    group = drawn_group("fan_out", {"future_dashed": True}, box)
    targets, labs = targets_and_labs(group)
    assert sorted(targets) == [f"target:{c}" for c in "ABCDEF"]
    assert sorted(labs) == ["lab:1", "lab:2", "lab:3"]
    solid = [n for n, s in {**targets, **labs}.items() if s.line.dash_style is None]
    assert solid == ["target:A"]
    for name, shape in {**targets, **labs}.items():
        if name != "target:A":
            assert shape.line.dash_style == MSO_LINE.DASH, name


def test_fan_out_all_solid_when_not_future():
    group = drawn_group("fan_out", {"future_dashed": False}, VISUAL_BOX)
    targets, labs = targets_and_labs(group)
    assert len(targets) == 6 and len(labs) == 3
    for name, shape in {**targets, **labs}.items():
        assert shape.line.dash_style is None, name


def test_fan_out_labels_proven_and_next():
    group = drawn_group("fan_out", {"future_dashed": True}, VISUAL_BOX)
    targets, labs = targets_and_labs(group)
    assert "Target A" in targets["target:A"].text_frame.text
    assert "proven" in targets["target:A"].text_frame.text
    for name, shape in {**targets, **labs}.items():
        if name != "target:A":
            assert "next" in shape.text_frame.text, name
    plain = drawn_group("fan_out", {"future_dashed": False}, VISUAL_BOX)
    for shape in plain.shapes:
        if shape.has_text_frame:
            assert "proven" not in shape.text_frame.text
            assert "next" not in shape.text_frame.text


def test_fan_out_default_names():
    group = drawn_group("fan_out", {"future_dashed": False}, VISUAL_BOX)
    targets, labs = targets_and_labs(group)
    for letter in "ABCDEF":
        assert targets[f"target:{letter}"].text_frame.text.startswith(f"Target {letter}")
    for n in "123":
        assert labs[f"lab:{n}"].text_frame.text.startswith("Lab")


def test_zone_colors():
    from lxml import etree

    group = drawn_group("zones", {}, VISUAL_BOX)
    xml = etree.tostring(group._element).decode()
    for key in ("dmz", "vet", "target", "danger"):
        assert COLORS[key] in xml, key


def test_whole_path_has_four_zones_and_two_crossings():
    group = drawn_group("whole_path", {}, VISUAL_BOX)
    for name in ("zone:vendors", "zone:dmz", "zone:vet", "zone:targets",
                 "crossing:1", "crossing:2"):
        named(group, name)
    assert not [s for s in group.shapes if s.name.startswith("step:")]


def test_whole_path_steps_marks_one_to_eight_in_order():
    group = drawn_group("whole_path", {"steps": True}, VISUAL_BOX)
    markers = [named(group, f"step:{i}") for i in range(1, 9)]
    assert [m.text_frame.text for m in markers] == [str(i) for i in range(1, 9)]
    lefts = [m.left for m in markers]
    assert lefts == sorted(lefts)
    def mid(i):
        return inches(markers[i - 1].left) + inches(markers[i - 1].width) / 2

    def inside(i, zone):
        return inches(zone.left) <= mid(i) <= inches(zone.left) + inches(zone.width)

    # The catalog (1) and acquire (2) happen in the DMZ.
    dmz = named(group, "zone:dmz")
    assert inside(1, dmz) and inside(2, dmz)
    assert markers[0].left + markers[0].width < markers[1].left, "markers 1 and 2 touch"
    # Marker 3 is the first crossing: it sits on the Crossing 1 line.
    line = named(group, "boundary:1")
    assert abs(mid(3) - inches(line.left)) < 0.05
    # Vetting (4 to 6) happens in the vetting enclave.
    vet = named(group, "zone:vet")
    assert all(inside(i, vet) for i in (4, 5, 6))
    # Import (7) and patch (8) happen at the target, so they sit under Targets.
    targets = named(group, "zone:targets")
    assert inside(7, targets) and inside(8, targets)


def test_phases_marks_the_current_phase():
    for here in (1, 2, 3):
        group = drawn_group("phases", {"here": here}, VISUAL_BOX)
        marker = named(group, "here")
        phase = named(group, f"phase:{here}")
        assert marker.text_frame.text == "We are here"
        marker_mid = inches(marker.left) + inches(marker.width) / 2
        assert inches(phase.left) <= marker_mid <= inches(phase.left) + inches(phase.width)
    named(group, "gate:1")
    named(group, "gate:2")
    named(group, "gate:3")


def test_phases_rejects_bad_here():
    with pytest.raises(ValueError):
        draw("phases", {"here": 4}, VISUAL_BOX)


def test_phases_gate_here_has_one_marker_over_phase_and_gate():
    group = drawn_group("phases", {"here": 1, "gate_here": 1}, VISUAL_BOX)
    gate, other = named(group, "gate:1"), named(group, "gate:2")
    phase = named(group, "phase:1")
    markers = [s for s in group.shapes if s.has_text_frame and s.text_frame.text == "We are here"]
    assert len(markers) == 1, "one marker, not two"
    marker = markers[0]
    marker_mid = inches(marker.left) + inches(marker.width) / 2
    span = named(group, "here:span")
    span_l, span_r = inches(span.left), inches(span.left) + inches(span.width)
    assert span_l <= inches(phase.left) + 0.05
    assert span_r >= inches(gate.left) + inches(gate.width) / 2 - 0.05  # reaches the gate
    assert span_l <= marker_mid <= span_r
    assert fill_hex(gate) == COLORS["navy"]
    assert fill_hex(other) != COLORS["navy"]


def test_phases_gate_three_follows_phase_three_inside_the_box():
    group = drawn_group("phases", {"here": 3, "gate_here": 3}, VISUAL_BOX)
    phase, gate = named(group, "phase:3"), named(group, "gate:3")
    assert inches(gate.left) >= inches(phase.left) + inches(phase.width)
    assert inches(gate.left) + inches(gate.width) <= VISUAL_BOX.left + VISUAL_BOX.width + 0.01
    assert fill_hex(gate) == COLORS["navy"]
    assert fill_hex(named(group, "gate:2")) != COLORS["navy"]


def test_phases_without_gate_here_has_no_gate_marker():
    group = drawn_group("phases", {"here": 1}, VISUAL_BOX)
    assert not [s for s in group.shapes if s.name == "here:span"]
    assert fill_hex(named(group, "gate:1")) != COLORS["navy"]


def test_phases_rejects_bad_gate_here():
    with pytest.raises(ValueError):
        draw("phases", {"here": 1, "gate_here": 4}, VISUAL_BOX)


def test_gates_has_five_with_words():
    group = drawn_group("gates", {}, VISUAL_BOX)
    words = [named(group, f"gate:{i}").text_frame.text for i in range(1, 6)]
    assert words == ["Signature", "Seal", "Re-check", "Read-back", "Import"]
    for i in range(1, 6):
        named(group, f"check:{i}")


def test_journey_has_eight_numbered_stops():
    group = drawn_group("journey", {}, VISUAL_BOX)
    for i in range(1, 9):
        assert named(group, f"num:{i}").text_frame.text == str(i)
        named(group, f"stop:{i}")


def test_manual_today_has_six_targets_each_with_an_arrow():
    group = drawn_group("manual_today", {}, VISUAL_BOX)
    for letter in "ABCDEF":
        named(group, f"target:{letter}")
        named(group, f"carry:{letter}")
    for name in ("internet", "person:head", "usb:body"):
        named(group, name)


def test_staircase_rises_and_carries_the_tuples():
    group = drawn_group("staircase", {"steps": SAMPLE_STEPS}, VISUAL_BOX)
    tops = []
    for i, (name, feature, win) in enumerate(SAMPLE_STEPS, start=1):
        step = named(group, f"step:{i}")
        text = step.text_frame.text
        assert name in text and feature in text
        assert win in named(group, f"win:{i}").text_frame.text
        tops.append(step.top)
    assert tops == sorted(tops, reverse=True), "each step sits higher than the one before"
    lefts = [named(group, f"step:{i}").left for i in range(1, 9)]
    assert lefts == sorted(lefts), "and further right"


def test_staircase_start_with_highlights_first_steps():
    group = drawn_group("staircase", {"steps": SAMPLE_STEPS, "start_with": 2}, VISUAL_BOX)
    fills = [fill_hex(named(group, f"step:{i}")) for i in range(1, 9)]
    assert fills[0] == fills[1] == COLORS["vet"]
    assert len(set(fills[2:])) == 1 and fills[2] != COLORS["vet"]


def test_staircase_rejects_empty():
    with pytest.raises(ValueError):
        draw("staircase", {"steps": []}, VISUAL_BOX)


def test_trace_chain_one_box_per_link_between_file_and_vendor():
    group = drawn_group("trace_chain", {"links": SAMPLE_LINKS}, VISUAL_BOX)
    file_box, vendor = named(group, "file"), named(group, "vendor")
    assert file_box.left < vendor.left
    for i, label in enumerate(SAMPLE_LINKS, start=1):
        link = named(group, f"link:{i}")
        assert link.text_frame.text == label
        assert file_box.left + file_box.width <= link.left
        assert link.left + link.width <= vendor.left
    assert len([s for s in group.shapes if s.name.startswith("link:")]) == len(SAMPLE_LINKS)


def test_trace_chain_links_read_in_order():
    """Within a row the links go left to right; a second row starts below the first."""
    group = drawn_group("trace_chain", {"links": SAMPLE_LINKS}, VISUAL_BOX)
    links = [named(group, f"link:{i}") for i in range(1, 9)]
    order = [(l.top, l.left) for l in links]
    assert order == sorted(order)


def test_trace_chain_rejects_no_links():
    with pytest.raises(ValueError):
        draw("trace_chain", {"links": []}, VISUAL_BOX)


def test_roles_has_three_people():
    group = drawn_group("roles", {}, VISUAL_BOX)
    text = [named(group, f"role:{i}").text_frame.text for i in (1, 2, 3)]
    assert "Catalog owner" in text[0]
    assert "Approver" in text[1]
    assert "Target owner" in text[2]


def test_cadence_repeats_weekly_and_releases_once():
    group = drawn_group("cadence", {}, VISUAL_BOX)
    weekly = [s for s in group.shapes if s.name.startswith("fetch:")]
    assert len(weekly) >= 3
    release = named(group, "release")
    assert "Release" in release.text_frame.text
    assert any("when the team is ready" in s.text_frame.text
               for s in group.shapes if s.has_text_frame)


def test_lab_architecture_has_eight_vms_in_zones():
    group = drawn_group("lab_architecture", {}, VISUAL_BOX)
    for name in LAB_VMS:
        named(group, f"vm:{name}")
    assert len([s for s in group.shapes if s.name.startswith("vm:")]) == 8
    for key in ("dmz", "vet", "target", "mgmt"):
        named(group, f"zone:{key}")


def test_lab_architecture_vms_sit_in_their_zone():
    group = drawn_group("lab_architecture", {}, FULL_BOX)
    home = {"acquire01": "dmz", "dmz-git01": "dmz", "vet-git01": "vet",
            "vet-store01": "vet", "tgta-import01": "target", "tgta-pilot01": "target",
            "tgta-pilot02": "target", "bootc-lab-pxe": "mgmt"}
    for vm_name, zone_key in home.items():
        vm, zone = named(group, f"vm:{vm_name}"), named(group, f"zone:{zone_key}")
        assert zone.left <= vm.left and vm.left + vm.width <= zone.left + zone.width, vm_name
        assert zone.top <= vm.top and vm.top + vm.height <= zone.top + zone.height, vm_name


def test_lab_architecture_marks_the_two_crossings():
    group = drawn_group("lab_architecture", {}, VISUAL_BOX)
    assert "Firewall" in named(group, "crossing:1").text_frame.text
    assert "media" in named(group, "crossing:2").text_frame.text


def test_stat_tiles_carry_each_number_and_label():
    group = drawn_group("stat_tiles", {"tiles": SAMPLE_TILES}, FULL_BOX)
    for i, (number, label) in enumerate(SAMPLE_TILES, start=1):
        text = named(group, f"tile:{i}").text_frame.text
        assert number in text and label in text


def test_stat_tiles_one_row_when_wide_two_rows_when_narrow():
    wide = drawn_group("stat_tiles", {"tiles": SAMPLE_TILES}, FULL_BOX)
    tops = {round(inches(named(wide, f"tile:{i}").top), 2) for i in range(1, 6)}
    assert len(tops) == 1
    narrow = drawn_group("stat_tiles", {"tiles": SAMPLE_TILES}, VISUAL_BOX)
    tops = {round(inches(named(narrow, f"tile:{i}").top), 2) for i in range(1, 6)}
    assert len(tops) == 2


def test_stat_tiles_rejects_empty():
    with pytest.raises(ValueError):
        draw("stat_tiles", {"tiles": []}, VISUAL_BOX)


def test_no_banned_words_in_diagram_text():
    for case_id, func_name, kwargs in CASES:
        group = drawn_group(func_name, kwargs, VISUAL_BOX)
        for shape in group.shapes:
            if shape.has_text_frame:
                lowered = shape.text_frame.text.lower()
                assert "government" not in lowered and "military" not in lowered


def test_trace_chain_stays_inside_a_short_box():
    short = Box(VISUAL_BOX.left, VISUAL_BOX.top, VISUAL_BOX.width, 2.65)
    group = drawn_group("trace_chain", {"links": SAMPLE_LINKS}, short)
    for shape in group.shapes:
        assert inches(shape.top) >= short.top - 0.01, shape.name
        assert inches(shape.top) + inches(shape.height) <= short.top + short.height + 0.01, shape.name

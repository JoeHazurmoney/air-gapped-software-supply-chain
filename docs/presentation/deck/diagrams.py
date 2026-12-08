"""Native-shape diagrams. Each draws into `box` as one group named `visual:<function>`.

Rules every diagram follows:
- Text is 14 pt or larger, in Segoe UI.
- Zone colors fill and outline shapes. Text sits on a soft tint (navy or ink) or on a
  solid zone color that passes 4.5:1 with white (ruling R4). Every pair is in
  `theme.TEXT_PAIRS`.
- Text lives inside a filled shape, or on the white slide with no fill. Never on a
  tinted shape through a separate text box, so the contrast test sees the real fill.
- Child shapes have meaningful names (`target:A`, `step:3`), so tests can find them.
"""
import math

from lxml import etree
from pptx.enum.dml import MSO_LINE
from pptx.enum.shapes import MSO_CONNECTOR, MSO_SHAPE
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.oxml.ns import qn
from pptx.util import Inches, Pt

from deck.primitives import _rgb, _style_run
from deck.theme import (
    COLORS,
    DANGER_TINT,
    DMZ_DARK,
    DMZ_TINT,
    FONT,
    FONT_SEMIBOLD,
    TARGET_TINT,
    VET_TINT,
    Box,
)

WHITE = "FFFFFF"
NAVY = COLORS["navy"]
INK = COLORS["ink"]
MUTED = COLORS["muted"]
PANEL = COLORS["panel"]
VET = COLORS["vet"]
TARGET = COLORS["target"]
DMZ = COLORS["dmz"]
DANGER = COLORS["danger"]
LINE_W = 2.0
ARROW_W = 2.5

# A text run: (text, size in pt, color hex, semibold).
Para = tuple[str, float, str, bool]


# ---------------------------------------------------------------- helpers


def _inset(box: Box, d: float = 0.04) -> Box:
    """Shrink a box so thick outlines stay inside the caller's box."""
    return Box(box.left + d, box.top + d, box.width - 2 * d, box.height - 2 * d)


def _scale(box: Box) -> float:
    """1.0 for a visual beside bullets, up to 1.4 for a full-width box."""
    return max(1.0, min(1.4, box.width / 7.3))


def _group(slide, function_name: str):
    group = slide.shapes.add_group_shape()
    group.name = f"visual:{function_name}"
    return group


def _shape(group, kind, name, x, y, w, h, *, fill=None, line=None, line_w=LINE_W,
           dash=False, radius=0.14):
    """An autoshape with a name, no shadow, and an optional fill and outline."""
    shape = group.shapes.add_shape(kind, Inches(x), Inches(y), Inches(w), Inches(h))
    shape.name = name
    shape.shadow.inherit = False
    if fill is None:
        shape.fill.background()
    else:
        shape.fill.solid()
        shape.fill.fore_color.rgb = _rgb(fill)
    if line is None:
        shape.line.fill.background()
    else:
        shape.line.color.rgb = _rgb(line)
        shape.line.width = Pt(line_w)
        if dash:
            shape.line.dash_style = MSO_LINE.DASH
    if kind == MSO_SHAPE.ROUNDED_RECTANGLE:
        shape.adjustments[0] = min(0.5, radius / min(w, h))
    return shape


def _write(shape, paras: list[Para], *, align=PP_ALIGN.CENTER, anchor=MSO_ANCHOR.MIDDLE,
           margin: float = 0.06, space: float = 0.0) -> None:
    """Fill a shape's text frame, one run per paragraph."""
    frame = shape.text_frame
    frame.word_wrap = True
    frame.vertical_anchor = anchor
    frame.margin_left = frame.margin_right = Inches(margin)
    frame.margin_top = frame.margin_bottom = Inches(min(margin, 0.05))
    for i, (text, size, color, bold) in enumerate(paras):
        para = frame.paragraphs[0] if i == 0 else frame.add_paragraph()
        para.alignment = align
        if i and space:
            para.space_before = Pt(space)
        run = para.add_run()
        run.text = text
        _style_run(run, size, color, FONT_SEMIBOLD if bold else FONT)


def _label(group, name, x, y, w, h, paras: list[Para], *, align=PP_ALIGN.CENTER,
           anchor=MSO_ANCHOR.MIDDLE, margin: float = 0.03) -> None:
    """Text straight on the white slide: a text box with no fill."""
    shape = group.shapes.add_textbox(Inches(x), Inches(y), Inches(w), Inches(h))
    shape.name = name
    _write(shape, paras, align=align, anchor=anchor, margin=margin)


def _arrow(group, name, x1, y1, x2, y2, *, color=INK, width=ARROW_W, dash=False,
           head=True) -> None:
    connector = group.shapes.add_connector(
        MSO_CONNECTOR.STRAIGHT, Inches(x1), Inches(y1), Inches(x2), Inches(y2)
    )
    connector.name = name
    connector.line.color.rgb = _rgb(color)
    connector.line.width = Pt(width)
    if dash:
        connector.line.dash_style = MSO_LINE.DASH
    if head:
        _add_arrowhead(connector.line)


def _add_arrowhead(line) -> None:
    """Put a triangle head at the end of a line. It must follow dash and join settings."""
    ln = line._get_or_add_ln()
    etree.SubElement(ln, qn("a:tailEnd"), {"type": "triangle", "w": "med", "len": "med"})


def _polyline(group, name, points, *, color, width=ARROW_W, head=False) -> None:
    """An open line through points (inches), as a freeform shape."""
    emu = [(int(Inches(x)), int(Inches(y))) for x, y in points]
    builder = group.shapes.build_freeform(emu[0][0], emu[0][1], scale=1.0)
    builder.add_line_segments(emu[1:], close=False)
    shape = builder.convert_to_shape()
    shape.name = name
    shape.shadow.inherit = False
    shape.fill.background()
    shape.line.color.rgb = _rgb(color)
    shape.line.width = Pt(width)
    if head:
        _add_arrowhead(shape.line)


def _check(group, name, cx, cy, d, color=WHITE) -> None:
    """A check mark drawn as a line, so no font has to supply the glyph."""
    pts = [(cx - 0.27 * d, cy + 0.02 * d), (cx - 0.08 * d, cy + 0.22 * d),
           (cx + 0.28 * d, cy - 0.2 * d)]
    _polyline(group, name, pts, color=color, width=4)


def _pill(group, name, x, y, w, h, text, fill, color, size=14, bold=True) -> None:
    shape = _shape(group, MSO_SHAPE.ROUNDED_RECTANGLE, name, x, y, w, h,
                   fill=fill, radius=h / 2)
    _write(shape, [(text, size, color, bold)], margin=0.04)


def _person(group, name, cx, top, size, color) -> float:
    """A head and shoulders icon. Returns the icon's bottom edge."""
    head_d = 0.5 * size
    _shape(group, MSO_SHAPE.OVAL, f"{name}:head", cx - head_d / 2, top, head_d, head_d,
           fill=color)
    body_h = 0.6 * size
    body_top = top + head_d + 0.05
    body = _shape(group, MSO_SHAPE.ROUND_2_SAME_RECTANGLE, f"{name}:body",
                  cx - size / 2, body_top, size, body_h, fill=color)
    body.adjustments[0] = 0.5
    return body_top + body_h


def _usb(group, name, x, cy, w, h) -> None:
    """A USB drive: a dark body with a lighter plug on its left end."""
    plug_w = 0.3 * w
    _shape(group, MSO_SHAPE.RECTANGLE, f"{name}:plug", x, cy - 0.3 * h, plug_w, 0.6 * h,
           fill=MUTED)
    _shape(group, MSO_SHAPE.ROUNDED_RECTANGLE, f"{name}:body", x + plug_w - 0.02,
           cy - h / 2, w - plug_w + 0.02, h, fill=NAVY, radius=0.08)


def _vcenter(box: Box, height: float) -> float:
    return box.top + (box.height - height) / 2


# ---------------------------------------------------------------- diagrams


def whole_path(slide, box: Box, steps: bool = False) -> None:
    """Vendors, DMZ, vetting enclave, targets, left to right, with the two crossings.

    With steps=True, numbered markers 1 to 8 sit along the path (slide 20). Markers 1 (the
    catalog) and 2 (acquire) sit under the DMZ, 3 on Crossing 1, 4 to 6 under the vetting
    enclave. Markers 7 and 8 (import, patch) sit under Targets, because both happen at the target.
    """
    g = _group(slide, "whole_path")
    b, s = _inset(box), _scale(box)
    gap = 0.075 * b.width
    bw = (b.width - 3 * gap) / 4
    pill_h, mk, pad = 0.42 * s, 0.42 * s, 0.22
    marker_room = (pad + mk) if steps else 0
    block_h = min(2.2 * s, b.height - pill_h - pad - marker_room)
    top = _vcenter(b, pill_h + pad + block_h + marker_room)
    by = top + pill_h + pad
    mid = by + block_h / 2
    bx = [b.left + i * (bw + gap) for i in range(4)]
    cross = [bx[2] - gap / 2, bx[3] - gap / 2]

    # Boundary lines go first, so blocks and arrows draw over them.
    for n, (cx, color) in enumerate(zip(cross, (DANGER, NAVY)), start=1):
        _arrow(g, f"boundary:{n}", cx, top + pill_h, cx, by + block_h,
               color=color, width=2, dash=True, head=False)

    zones = [
        ("vendors", "Vendors", "the source", PANEL, MUTED),
        ("dmz", "DMZ", "fetch once", DMZ_TINT, DMZ),
        ("vet", "Vetting enclave", "vet once", VET_TINT, VET),
        ("targets", "Targets", "deliver to each", TARGET_TINT, TARGET),
    ]
    for x, (key, title, sub, fill, outline) in zip(bx, zones):
        block = _shape(g, MSO_SHAPE.ROUNDED_RECTANGLE, f"zone:{key}", x, by, bw, block_h,
                       fill=fill, line=outline)
        _write(block, [(title, 18 * s, NAVY, True), (sub, 14 * s, INK, False)],
               space=4, margin=0.08)
    for i in range(3):
        _arrow(g, f"arrow:{i + 1}", bx[i] + bw + 0.05, mid, bx[i + 1] - 0.05, mid)

    pill_w = 1.5 * s
    for n, (cx, color) in enumerate(zip(cross, (DANGER, NAVY)), start=1):
        _pill(g, f"crossing:{n}", cx - pill_w / 2, top, pill_w, pill_h,
              f"Crossing {n}", color, WHITE, size=round(14 * s))

    if steps:
        my = by + block_h + pad
        spots = {1: bx[1] + 0.3 * bw, 2: bx[1] + 0.7 * bw, 3: cross[0],
                 4: bx[2] + 0.15 * bw, 5: bx[2] + 0.5 * bw, 6: bx[2] + 0.85 * bw,
                 7: bx[3] + 0.3 * bw, 8: bx[3] + 0.7 * bw}
        for n, cx in spots.items():
            marker = _shape(g, MSO_SHAPE.OVAL, f"step:{n}", cx - mk / 2, my, mk, mk,
                            fill=NAVY)
            _write(marker, [(str(n), 14, WHITE, True)], margin=0)


def manual_today(slide, box: Box) -> None:
    """The internet, a person, a USB drive, then six targets, each walked to by hand."""
    g = _group(slide, "manual_today")
    b, s = _inset(box), _scale(box)
    cy = b.top + b.height / 2

    cloud_w, cloud_h = 1.45 * s, 1.0 * s
    person_w = 0.8 * s
    usb_w, usb_h = 0.85 * s, 0.45 * s
    tgt_w = 1.3 * s
    left_over = b.width - (cloud_w + person_w + usb_w + tgt_w)
    gap = 0.14 * left_over
    fan = left_over - 2 * gap

    cloud_x = b.left
    person_cx = cloud_x + cloud_w + gap + person_w / 2
    usb_x = person_cx + person_w / 2 + gap
    tgt_x = b.left + b.width - tgt_w
    fan_x = usb_x + usb_w

    cloud = _shape(g, MSO_SHAPE.CLOUD, "internet", cloud_x, cy - cloud_h / 2, cloud_w,
                   cloud_h, fill=PANEL, line=MUTED)
    _write(cloud, [("Internet", 14 * s, INK, False)], margin=0)
    _arrow(g, "arrow:internet", cloud_x + cloud_w + 0.04, cy, person_cx - person_w / 2 - 0.06,
           cy)

    icon_top = cy - 0.55 * s
    bottom = _person(g, "person", person_cx, icon_top, person_w, NAVY)
    _label(g, "person:label", person_cx - 0.7 * s, bottom + 0.06, 1.4 * s, 0.34,
           [("By hand", 14 * s, INK, False)])
    _arrow(g, "arrow:person", person_cx + person_w / 2 + 0.06, cy, usb_x - 0.04, cy)

    _usb(g, "usb", usb_x, cy, usb_w, usb_h)
    _label(g, "usb:label", usb_x - 0.15, cy + usb_h / 2 + 0.08, usb_w + 0.3, 0.34,
           [("USB drive", 14 * s, INK, False)])

    th = min(0.56, b.height / 6 - 0.14)
    pitch = (b.height - th) / 5
    for i, letter in enumerate("ABCDEF"):
        ty = b.top + i * pitch
        target = _shape(g, MSO_SHAPE.ROUNDED_RECTANGLE, f"target:{letter}", tgt_x, ty,
                        tgt_w, th, fill=TARGET_TINT, line=TARGET)
        _write(target, [(f"Target {letter}", 14 * s, NAVY, True)], margin=0.04)
        _arrow(g, f"carry:{letter}", fan_x + 0.06, cy + (i - 2.5) * 0.07, tgt_x - 0.06,
               ty + th / 2,
               color=MUTED, width=2.25, dash=True)


def fan_out(slide, box: Box, future_dashed: bool) -> None:
    """One pipeline, an approved store, then targets and lab builds.

    With future_dashed, Target A is solid ("proven") and the rest are dashed ("next").
    """
    g = _group(slide, "fan_out")
    b = _inset(box)
    s = min(_scale(box), 1.1)  # the cells hold two lines and must fit the height

    pipe_w, store_w = 0.17 * b.width, 0.19 * b.width
    gap1, gap2 = 0.06 * b.width, 0.07 * b.width
    panel_w = b.width - pipe_w - store_w - gap1 - gap2
    pad, head_h, cell_gap, between = 0.12, 0.4 * s, 0.1, 0.3
    # Three target rows and one lab row share the height; shrink the cells to fit.
    fixed = 2 * head_h + 4 * pad + 2 * cell_gap + between
    cell_h = min(0.64 * s, (b.height - fixed) / 4)

    tgt_panel_h = head_h + 3 * cell_h + 2 * cell_gap + 2 * pad
    lab_panel_h = head_h + cell_h + 2 * pad
    stack_h = min(b.height, tgt_panel_h + between + lab_panel_h)
    top = _vcenter(b, stack_h)
    tgt_y, lab_y = top, top + tgt_panel_h + between

    pipe_x = b.left
    store_x = pipe_x + pipe_w + gap1
    panel_x = store_x + store_w + gap2

    pipe_h = 1.3 * s
    pipe = _shape(g, MSO_SHAPE.ROUNDED_RECTANGLE, "pipeline", pipe_x,
                  top + stack_h / 2 - pipe_h / 2, pipe_w, pipe_h, fill=VET)
    _write(pipe, [("One pipeline", 16 * s, WHITE, True), ("fetch, vet", 14 * s, WHITE, False)],
           margin=0.05, space=2)
    store = _shape(g, MSO_SHAPE.ROUNDED_RECTANGLE, "store", store_x, top, store_w, stack_h,
                   fill=VET_TINT, line=VET)
    _write(store, [("Approved store", 16 * s, NAVY, True), ("one copy", 14 * s, INK, False)],
           margin=0.05, space=2)
    _arrow(g, "arrow:pipeline", pipe_x + pipe_w + 0.04, top + stack_h / 2,
           store_x - 0.04, top + stack_h / 2)

    def cell(name, x, y, w, label, tag, solid_proven=False):
        """One target or lab build. `tag` is 'proven', 'next' or None."""
        future = tag == "next"
        if solid_proven:
            fill, line, text_color, tag_color = TARGET, TARGET, WHITE, WHITE
        elif future:
            fill, line, text_color, tag_color = WHITE, TARGET, NAVY, MUTED
        else:
            fill, line, text_color, tag_color = TARGET_TINT, TARGET, NAVY, NAVY
        shape = _shape(g, MSO_SHAPE.ROUNDED_RECTANGLE, name, x, y, w, cell_h, fill=fill,
                       line=line, dash=future)
        paras = [(label, 14 * s, text_color, True)]
        if tag:
            paras.append((tag, 14 * s, tag_color, False))
        _write(shape, paras, margin=0.04)

    def panel(name, y, h, title):
        shape = _shape(g, MSO_SHAPE.ROUNDED_RECTANGLE, name, panel_x, y, panel_w, h,
                       fill=PANEL)
        _write(shape, [(title, 16 * s, NAVY, True)], anchor=MSO_ANCHOR.TOP, margin=0.1)

    panel("panel:targets", tgt_y, tgt_panel_h, "Targets")
    panel("panel:labs", lab_y, lab_panel_h, "Lab builds")

    col_w = (panel_w - 2 * pad - cell_gap) / 2
    for i, letter in enumerate("ABCDEF"):
        row, col = divmod(i, 2)
        x = panel_x + pad + col * (col_w + cell_gap)
        y = tgt_y + pad + head_h + row * (cell_h + cell_gap)
        if future_dashed:
            tag = "proven" if letter == "A" else "next"
        else:
            tag = None
        cell(f"target:{letter}", x, y, col_w, f"Target {letter}", tag,
             solid_proven=future_dashed and letter == "A")

    lab_w = (panel_w - 2 * pad - 2 * cell_gap) / 3
    for i in range(3):
        x = panel_x + pad + i * (lab_w + cell_gap)
        cell(f"lab:{i + 1}", x, lab_y + pad + head_h, lab_w, f"Lab {i + 1}",
             "next" if future_dashed else None)

    for name, y, h in (("arrow:targets", tgt_y, tgt_panel_h), ("arrow:labs", lab_y, lab_panel_h)):
        _arrow(g, name, store_x + store_w + 0.04, y + h / 2, panel_x - 0.04, y + h / 2)


def phases(slide, box: Box, here: int = 1, gate_here: int | None = None) -> None:
    """Phase 1, Gate 1, Phase 2, Gate 2, Phase 3, Gate 3, with a marker on phase `here`.

    With gate_here (1, 2 or 3), that gate is filled navy and the one "We are here" marker
    covers both the phase and the gate: a bracket (`here:span`) joins them.
    """
    if here not in (1, 2, 3):
        raise ValueError("here must be 1, 2 or 3")
    if gate_here not in (None, 1, 2, 3):
        raise ValueError("gate_here must be 1, 2, 3 or None")
    g = _group(slide, "phases")
    b, s = _inset(box), _scale(box)
    phase_w, gate_w = 0.18 * b.width, 0.11 * b.width
    gap = (b.width - 3 * phase_w - 3 * gate_w) / 5
    block_h = 1.3 * s
    marker_h, tri_h, tri_gap = 0.42 * s, 0.2, 0.06
    bracket_gap = 0.16  # room for the bracket between the marker and the row
    stack = marker_h + tri_h + 2 * tri_gap + block_h
    if gate_here is not None:
        stack += bracket_gap
    top = _vcenter(b, stack)
    by = top + marker_h + tri_h + 2 * tri_gap
    if gate_here is not None:
        by += bracket_gap
    mid = by + block_h / 2

    names = [("Phase 1", "Foundation"), ("Phase 2", "Trust"), ("Phase 3", "Automate")]
    x = b.left
    phase_x = {}
    parts = []  # left to right: phase, gate, phase, gate, phase, gate
    gate_x = {}
    for i in range(1, 4):
        parts.append(("phase", i, x, phase_w))
        phase_x[i] = x
        x += phase_w
        x += gap
        parts.append(("gate", i, x, gate_w))
        gate_x[i] = x
        x += gate_w + gap
    for kind, i, px, pw in parts:
        if kind == "phase":
            current = i == here
            title, sub = names[i - 1]
            fill, color = (VET, WHITE) if current else (VET_TINT, NAVY)
            block = _shape(g, MSO_SHAPE.ROUNDED_RECTANGLE, f"phase:{i}", px, by, pw, block_h,
                           fill=fill, line=VET)
            _write(block, [(title, 18 * s, color, True), (sub, 14 * s, color, False)],
                   space=4, margin=0.06)
        else:
            gate_h = 0.5 * s
            here_gate = i == gate_here
            gate = _shape(g, MSO_SHAPE.ROUNDED_RECTANGLE, f"gate:{i}", px, mid - gate_h / 2,
                          pw, gate_h, fill=NAVY if here_gate else WHITE, line=NAVY,
                          radius=gate_h / 2)
            _write(gate, [(f"Gate {i}", 14 * s, WHITE if here_gate else NAVY, True)],
                   margin=0.02)
    for a, b_part in zip(parts, parts[1:]):
        _arrow(g, f"arrow:{a[0]}{a[1]}", a[2] + a[3] + 0.03, mid, b_part[2] - 0.03, mid,
               width=2)

    marker_w = 1.45 * s
    if gate_here is None:
        cx = phase_x[here] + phase_w / 2
    else:
        # One marker over the phase and its gate, joined by a bracket.
        span_l = min(phase_x[here], gate_x[gate_here])
        gcx = gate_x[gate_here] + gate_w / 2
        span_r = max(phase_x[here] + phase_w, gcx)  # the bracket ends over the gate
        cx = (span_l + span_r) / 2
        yb = by - bracket_gap / 2
        gate_top = mid - 0.25 * s
        _arrow(g, "here:span", span_l + 0.02, yb, span_r - 0.02, yb,
               color=NAVY, width=ARROW_W, head=False)
        _arrow(g, "here:span:left", span_l + 0.02, yb, span_l + 0.02, by,
               color=NAVY, width=ARROW_W, head=False)
        _arrow(g, "here:span:right", gcx, yb, gcx, gate_top, color=NAVY, width=ARROW_W,
               head=False)
    marker = _shape(g, MSO_SHAPE.ROUNDED_RECTANGLE, "here", max(cx - marker_w / 2, b.left), top, marker_w,
                    marker_h, fill=NAVY, radius=marker_h / 2)
    _write(marker, [("We are here", 14 * s, WHITE, True)], margin=0.04)
    _shape(g, MSO_SHAPE.FLOWCHART_MERGE, "here:pointer", cx - 0.17, top + marker_h + tri_gap,
           0.34, tri_h, fill=NAVY)


def zones(slide, box: Box) -> None:
    """Three zones, the firewall between DMZ and vetting, one-way media between vetting and target."""
    g = _group(slide, "zones")
    b, s = _inset(box), _scale(box)

    net_w, zone_w, link_w = 0.14 * b.width, 0.2 * b.width, 0.11 * b.width
    arrow_gap = b.width - net_w - 3 * zone_w - 2 * link_w

    label_h = 0.46 * s
    zone_h = min(2.5, b.height - label_h - 0.15)
    top = _vcenter(b, zone_h + 0.15 + label_h)
    cy = top + zone_h / 2

    net_h = 1.0 * s
    net = _shape(g, MSO_SHAPE.ROUNDED_RECTANGLE, "internet", b.left, cy - net_h / 2, net_w,
                 net_h, fill=PANEL, line=MUTED)
    _write(net, [("Internet", 14 * s, INK, False)], margin=0.03)

    x_dmz = b.left + net_w + arrow_gap
    x_vet = x_dmz + zone_w + link_w
    x_tgt = x_vet + zone_w + link_w
    specs = [
        ("dmz", x_dmz, "DMZ", "fetches, no signing keys", DMZ_TINT, DMZ),
        ("vet", x_vet, "Vetting enclave", "no internet", VET_TINT, VET),
        ("target", x_tgt, "Target", "isolated", TARGET_TINT, TARGET),
    ]
    for key, x, title, fact, fill, outline in specs:
        zone = _shape(g, MSO_SHAPE.ROUNDED_RECTANGLE, f"zone:{key}", x, top, zone_w, zone_h,
                      fill=fill, line=outline, line_w=2.5)
        _write(zone, [(title, 18 * s, NAVY, True), (fact, 14 * s, INK, False)],
               anchor=MSO_ANCHOR.TOP, margin=0.1, space=6)

    _arrow(g, "arrow:internet", b.left + net_w + 0.05, cy, x_dmz - 0.05, cy)

    # Crossing 1: a red firewall wall with one narrow door, and an arrow through it.
    wall_x = x_dmz + zone_w + link_w / 2 - 0.1
    door_h = 0.5
    _shape(g, MSO_SHAPE.RECTANGLE, "firewall:top", wall_x, top, 0.2, zone_h / 2 - door_h / 2,
           fill=DANGER)
    _shape(g, MSO_SHAPE.RECTANGLE, "firewall:bottom", wall_x, cy + door_h / 2, 0.2,
           zone_h / 2 - door_h / 2, fill=DANGER)
    _arrow(g, "arrow:crossing1", x_dmz + zone_w + 0.05, cy, x_vet - 0.05, cy)

    # Crossing 2: a drive carries content one way.
    c2_x = x_vet + zone_w
    _arrow(g, "arrow:crossing2", c2_x + 0.05, cy, x_tgt - 0.05, cy)
    _usb(g, "media", c2_x + link_w / 2 - 0.25, cy - 0.4, 0.5, 0.28)

    pill_w = 1.75 * s
    for key, cx, text, color in (
        ("firewall", wall_x + 0.1, "Firewall", DANGER),
        ("one-way", c2_x + link_w / 2, "One-way media", NAVY),
    ):
        x = min(max(cx - pill_w / 2, b.left), b.left + b.width - pill_w)
        _pill(g, f"label:{key}", x, top + zone_h + 0.15, pill_w, label_h, text, color, WHITE,
              size=round(14 * s))


def gates(slide, box: Box) -> None:
    """Five gates in a row, each a check mark and one word."""
    g = _group(slide, "gates")
    b, s = _inset(box), _scale(box)
    gap = 0.045 * b.width
    card_w = (b.width - 4 * gap) / 5
    card_h = min(2.3 * s, b.height)
    top = _vcenter(b, card_h)
    d = min(0.8 * s, card_w * 0.7)
    words = [
        ("Signature", DMZ_TINT, DMZ),
        ("Seal", VET_TINT, VET),
        ("Re-check", VET_TINT, VET),
        ("Read-back", VET_TINT, VET),
        ("Import", TARGET_TINT, TARGET),
    ]
    for i, (word, fill, outline) in enumerate(words, start=1):
        x = b.left + (i - 1) * (card_w + gap)
        card = _shape(g, MSO_SHAPE.ROUNDED_RECTANGLE, f"gate:{i}", x, top, card_w, card_h,
                      fill=fill, line=outline, line_w=2.5)
        _write(card, [(word, 15 * s, NAVY, True)], anchor=MSO_ANCHOR.BOTTOM, margin=0.03)
        card.text_frame.margin_bottom = Inches(0.25 * s)
        cx = x + card_w / 2
        cy = top + 0.3 * s + d / 2
        _shape(g, MSO_SHAPE.OVAL, f"badge:{i}", cx - d / 2, cy - d / 2, d, d, fill=outline)
        _check(g, f"check:{i}", cx, cy, d)
        if i < 5:
            _arrow(g, f"arrow:{i}", x + card_w + 0.04, top + card_h / 2,
                   x + card_w + gap - 0.04, top + card_h / 2, width=2)


def journey(slide, box: Box) -> None:
    """The eight stops of the worked example, large and numbered, in two rows of four."""
    g = _group(slide, "journey")
    b, s = _inset(box), _scale(box)
    labels = ["Catalog", "Acquire", "Intake", "Vetting",
              "Promote", "Target lock", "Bundle", "Patch"]
    cols = 4
    gap = 0.08 * b.width
    card_w = (b.width - (cols - 1) * gap) / cols
    row_gap = 0.5
    card_h = min(1.6 * s, (b.height - row_gap) / 2)
    top = _vcenter(b, 2 * card_h + row_gap)
    d = 0.6 * s
    pos = {}
    for i, label in enumerate(labels, start=1):
        row, col = divmod(i - 1, cols)
        x = b.left + col * (card_w + gap)
        y = top + row * (card_h + row_gap)
        pos[i] = (x, y)
        card = _shape(g, MSO_SHAPE.ROUNDED_RECTANGLE, f"stop:{i}", x, y, card_w, card_h,
                      fill=PANEL, line=MUTED, line_w=1.5)
        _write(card, [(label, 16 * s, NAVY, True)], anchor=MSO_ANCHOR.BOTTOM, margin=0.04)
        card.text_frame.margin_bottom = Inches(0.2 * s)
        num = _shape(g, MSO_SHAPE.OVAL, f"num:{i}", x + card_w / 2 - d / 2, y + 0.18 * s,
                     d, d, fill=NAVY)
        _write(num, [(str(i), 20 * s, WHITE, True)], margin=0)
        if col < cols - 1:
            _arrow(g, f"arrow:{i}", x + card_w + 0.05, y + card_h / 2,
                   x + card_w + gap - 0.05, y + card_h / 2)
    # From the end of the first row, down and back to the start of the second.
    x4, y4 = pos[4]
    x5, y5 = pos[5]
    mid_y = y4 + card_h + row_gap / 2
    _polyline(g, "arrow:4", [(x4 + card_w / 2, y4 + card_h + 0.04), (x4 + card_w / 2, mid_y),
                             (x5 + card_w / 2, mid_y), (x5 + card_w / 2, y5 - 0.04)],
              color=INK, head=True)


def staircase(slide, box: Box, steps: list[tuple[str, str, str]], start_with: int = 2) -> None:
    """Rising steps. Each tuple is (plain name, feature ID, win).

    Step 1 is at the bottom left. The first `start_with` steps are solid blue ("start
    here"); pass 0 for no highlight. The win text sits right of its step, so keep wins to
    about 60 characters.
    """
    if not steps:
        raise ValueError("staircase needs at least one step")
    g = _group(slide, "staircase")
    b, s = _inset(box), _scale(box)
    n = len(steps)
    row_h = b.height / max(n, 8)
    step_h = row_h - 0.05
    dx = 0.012 * b.width
    step_w = min(0.4 * b.width, 3.3)
    # A staircase of fewer steps sits at the bottom.
    for i, (name, feature, win) in enumerate(steps, start=1):
        x = b.left + (i - 1) * dx
        y = b.top + b.height - i * row_h + 0.025
        highlight = i <= start_with
        fill, outline = (VET, VET) if highlight else (VET_TINT, VET)
        color = WHITE if highlight else NAVY
        step = _shape(g, MSO_SHAPE.ROUNDED_RECTANGLE, f"step:{i}", x, y, step_w, step_h,
                      fill=fill, line=outline, line_w=1.5, radius=0.1)
        _write(step, [(f"{i}  {name}", 14, color, True), (feature, 14, color, False)],
               align=PP_ALIGN.LEFT, margin=0.1)
        step.text_frame.margin_top = step.text_frame.margin_bottom = Inches(0.01)
        win_x = x + step_w + 0.12
        _label(g, f"win:{i}", win_x, y, b.left + b.width - win_x, step_h,
               [(win, 14, INK, False)], align=PP_ALIGN.LEFT, margin=0.02)


def trace_chain(slide, box: Box, links: list[str]) -> None:
    """An installed file on the left, the vendor on the right, one box per link between."""
    if not links:
        raise ValueError("trace_chain needs at least one link")
    g = _group(slide, "trace_chain")
    b, s = _inset(box), _scale(box)
    n = len(links)
    rows = 1 if n <= 4 else 2 if n <= 6 else 3
    cols = math.ceil(n / rows)
    end_w, arrow_gap, box_gap = 1.3 * s, 0.32, 0.22
    mid_w = b.width - 2 * end_w - 2 * arrow_gap
    link_w = min(2.0, (mid_w - (cols - 1) * box_gap) / cols)
    row_h, row_gap = (0.9 if rows < 3 else 0.75) * s, 0.7 if rows < 3 else 0.5
    total_h = rows * row_h + (rows - 1) * row_gap
    if total_h > b.height:  # a short box: squeeze the rows so the chain stays inside it
        squeeze = b.height / total_h
        row_h, row_gap, total_h = row_h * squeeze, row_gap * squeeze, b.height
    top = _vcenter(b, total_h)
    end_h = min(total_h, b.height)
    chain_w = cols * link_w + (cols - 1) * box_gap
    start_x = b.left + end_w + arrow_gap + (mid_w - chain_w) / 2

    file_box = _shape(g, MSO_SHAPE.ROUNDED_RECTANGLE, "file", b.left, _vcenter(b, end_h),
                      end_w, end_h, fill=TARGET_TINT, line=TARGET, line_w=2.5)
    _write(file_box, [("Installed file", 15 * s, NAVY, True)], margin=0.06)
    vendor_x = b.left + b.width - end_w
    vendor = _shape(g, MSO_SHAPE.ROUNDED_RECTANGLE, "vendor", vendor_x, _vcenter(b, end_h),
                    end_w, end_h, fill=DMZ_TINT, line=DMZ, line_w=2.5)
    _write(vendor, [("Vendor", 15 * s, NAVY, True)], margin=0.06)

    # Narrow link boxes (a long chain on one slide) shrink the label so no word breaks mid-word.
    longest = max(len(word) for label in links for word in label.split())
    link_pt = max(14, min(14 * s, (link_w - 0.1) * 72 / (0.62 * longest)))
    centers = {}
    for i, label in enumerate(links, start=1):
        row, col = divmod(i - 1, cols)
        x = start_x + col * (link_w + box_gap)
        y = top + row * (row_h + row_gap)
        centers[i] = (x, y)
        link = _shape(g, MSO_SHAPE.ROUNDED_RECTANGLE, f"link:{i}", x, y, link_w, row_h,
                      fill=VET_TINT, line=VET)
        _write(link, [(label, link_pt, NAVY, True)], margin=0.04)
        if col < cols - 1 and i < n:
            _arrow(g, f"arrow:{i}", x + link_w + 0.03, y + row_h / 2,
                   x + link_w + box_gap - 0.03, y + row_h / 2, width=2)

    first_x, first_y = centers[1]
    _arrow(g, "arrow:file", b.left + end_w + 0.04, first_y + row_h / 2, first_x - 0.04,
           first_y + row_h / 2)
    last_x, last_y = centers[n]
    _arrow(g, "arrow:vendor", last_x + link_w + 0.04, last_y + row_h / 2, vendor_x - 0.04,
           last_y + row_h / 2)
    for r in range(1, rows):
        # Wrap from the end of one row to the start of the next, like text.
        end_x, end_y = centers[r * cols]
        next_x, next_y = centers[r * cols + 1]
        mid_y = end_y + row_h + row_gap / 2
        _polyline(g, f"arrow:wrap{r}",
                  [(end_x + link_w / 2, end_y + row_h + 0.03), (end_x + link_w / 2, mid_y),
                   (next_x + link_w / 2, mid_y), (next_x + link_w / 2, next_y - 0.03)],
                  color=INK, head=True)


def roles(slide, box: Box) -> None:
    """Three people, each with what they decide."""
    g = _group(slide, "roles")
    b, s = _inset(box), _scale(box)
    gap = 0.05 * b.width
    card_w = (b.width - 2 * gap) / 3
    card_h = min(3.1 * s, b.height)
    top = _vcenter(b, card_h)
    people = [
        ("Catalog owner", "Decides what we run", VET),
        ("Approver", "Decides the risky items", VET),
        ("Target owner", "Decides what ships to their target", TARGET),
    ]
    icon = 0.8 * s
    for i, (role, decides, color) in enumerate(people, start=1):
        x = b.left + (i - 1) * (card_w + gap)
        card = _shape(g, MSO_SHAPE.ROUNDED_RECTANGLE, f"role:{i}", x, top, card_w, card_h,
                      fill=PANEL, line=COLORS["rule"], line_w=1.5)
        bottom = _person(g, f"person:{i}", x + card_w / 2, top + 0.3 * s, icon, color)
        text_top = bottom + 0.2
        _write(card, [(role, 18 * s, NAVY, True), (decides, 16 * s, INK, False)],
               anchor=MSO_ANCHOR.TOP, margin=0.12, space=6)
        card.text_frame.margin_top = Inches(text_top - top)


def cadence(slide, box: Box) -> None:
    """A weekly timeline: fetch and vet every week, release when the team is ready."""
    g = _group(slide, "cadence")
    b, s = _inset(box), _scale(box)
    weeks = 4
    lane_w = 1.35 * s
    col_w = (b.width - lane_w) / weeks
    head_h, chip_h = 0.4 * s, 0.75 * s
    lane_gap = 1.0
    total = head_h + 0.1 + chip_h + lane_gap + chip_h
    top = _vcenter(b, total)
    lane1_y = top + head_h + 0.1
    lane2_y = lane1_y + chip_h + lane_gap

    for w in range(weeks):
        x = b.left + lane_w + w * col_w
        _label(g, f"week:{w + 1}", x, top, col_w, head_h,
               [(f"Week {w + 1}", 14 * s, MUTED, True)])
    _arrow(g, "axis", b.left + lane_w, top + head_h + 0.05, b.left + b.width,
           top + head_h + 0.05, color=MUTED, width=2)

    _label(g, "lane:weekly", b.left, lane1_y, lane_w - 0.1, chip_h,
           [("Every week", 15 * s, NAVY, True)], align=PP_ALIGN.LEFT)
    _label(g, "lane:ready", b.left, lane2_y, lane_w - 0.1, chip_h,
           [("When ready", 15 * s, NAVY, True)], align=PP_ALIGN.LEFT)

    chip_w = col_w - 0.2
    for w in range(weeks):
        x = b.left + lane_w + w * col_w + 0.1
        chip = _shape(g, MSO_SHAPE.ROUNDED_RECTANGLE, f"fetch:{w + 1}", x, lane1_y, chip_w,
                      chip_h, fill=VET)
        _write(chip, [("Fetch and vet", 14 * s, WHITE, True)], margin=0.04)

    release_col = 2  # the third week
    rx = b.left + lane_w + release_col * col_w + 0.1
    release = _shape(g, MSO_SHAPE.ROUNDED_RECTANGLE, "release", rx, lane2_y, chip_w, chip_h,
                     fill=TARGET)
    _write(release, [("Release", 14 * s, WHITE, True)], margin=0.04)
    _arrow(g, "arrow:release", rx + chip_w / 2, lane1_y + chip_h + 0.04, rx + chip_w / 2,
           lane2_y - 0.04, color=MUTED)
    note_x = rx + chip_w + 0.1
    _label(g, "note:ready", note_x, lane2_y, b.left + b.width - note_x, chip_h,
           [("when the team is ready", 14 * s, INK, False)], align=PP_ALIGN.LEFT)


def pqc_dates(slide, box: Box) -> None:
    """The CNSA 2.0 signing dates as four rows, top to bottom: a date pill and what it means."""
    g = _group(slide, "pqc_dates")
    b, s = _inset(box), _scale(box)
    rows = [
        ("2025", "Prefer CNSA 2.0 for signing", VET),
        ("1 Jan 2027", "New acquisitions should meet CNSA 2.0", VET),
        ("2030", "Signing: CNSA 2.0 algorithms only", DMZ_DARK),
        ("2035", "The whole move is complete", TARGET),
    ]
    pitch = b.height / len(rows)
    chip_h = pitch * 0.74
    pill_w = 1.9 * s
    gap = 0.3
    label_w = b.width - pill_w - gap
    cx = b.left + pill_w / 2
    first_y = b.top + (pitch - chip_h) / 2
    # A thin spine behind the pills, so the rows read as one timeline.
    _arrow(g, "spine", cx, first_y + chip_h / 2, cx, first_y + (len(rows) - 1) * pitch + chip_h / 2,
           color=MUTED, width=2, head=False)
    for i, (when, what, color) in enumerate(rows):
        y = first_y + i * pitch
        pill = _shape(g, MSO_SHAPE.ROUNDED_RECTANGLE, f"date:{i + 1}", b.left, y, pill_w,
                      chip_h, fill=color, radius=chip_h / 2)
        _write(pill, [(when, 16 * s, WHITE, True)], margin=0.04)
        tint, ink = (DMZ_TINT, INK) if color == DMZ_DARK else (VET_TINT, NAVY)
        label = _shape(g, MSO_SHAPE.ROUNDED_RECTANGLE, f"what:{i + 1}", b.left + pill_w + gap,
                       y, label_w, chip_h, fill=tint, line=color)
        _write(label, [(what, 16 * s, ink, color == DMZ_DARK)], align=PP_ALIGN.LEFT,
               margin=0.15)


def lab_architecture(slide, box: Box) -> None:
    """The lab's eight VMs in their zones, with the two crossings and the management strip."""
    g = _group(slide, "lab_architecture")
    b = _inset(box)
    link_w = 0.5
    zone_w = (b.width - 2 * link_w) / 3
    card_h, card_gap, title_h = 0.62, 0.08, 0.5
    zone_h = title_h + 3 * card_h + 2 * card_gap + 0.12
    pill_h, mgmt_h = 0.44, 0.9
    total = zone_h + 0.15 + pill_h + 0.2 + mgmt_h
    top = _vcenter(b, total)
    cy = top + zone_h / 2

    zones = [
        ("dmz", "DMZ", DMZ_TINT, DMZ,
         [("acquire01", "runner"), ("dmz-git01", "catalog, acquire")]),
        ("vet", "Vetting enclave", VET_TINT, VET,
         [("vet-git01", "GitLab, vetting"), ("vet-store01", "Nexus store")]),
        ("target", "Target A", TARGET_TINT, TARGET,
         [("tgta-import01", "import station"), ("tgta-pilot01", "dnf pilot"),
          ("tgta-pilot02", "bootc pilot")]),
    ]
    xs = []
    for i, (key, title, fill, outline, vms) in enumerate(zones):
        x = b.left + i * (zone_w + link_w)
        xs.append(x)
        zone = _shape(g, MSO_SHAPE.ROUNDED_RECTANGLE, f"zone:{key}", x, top, zone_w, zone_h,
                      fill=fill, line=outline, line_w=2.5)
        _write(zone, [(title, 18, NAVY, True)], anchor=MSO_ANCHOR.TOP, margin=0.1)
        for j, (vm, role) in enumerate(vms):
            card = _shape(g, MSO_SHAPE.ROUNDED_RECTANGLE, f"vm:{vm}", x + 0.1,
                          top + title_h + j * (card_h + card_gap), zone_w - 0.2, card_h,
                          fill=WHITE, line=outline, line_w=1.5, radius=0.1)
            _write(card, [(vm, 14, NAVY, True), (role, 14, INK, False)], margin=0.06)

    for i in range(2):
        _arrow(g, f"arrow:{i + 1}", xs[i] + zone_w + 0.05, cy, xs[i + 1] - 0.05, cy)

    pill_w = 1.75
    pill_y = top + zone_h + 0.15
    for n, (gap_i, text, color) in enumerate(
            ((0, "Firewall", DANGER), (1, "One-way media", NAVY)), start=1):
        cx = xs[gap_i] + zone_w + link_w / 2
        x = min(max(cx - pill_w / 2, b.left), b.left + b.width - pill_w)
        _pill(g, f"crossing:{n}", x, pill_y, pill_w, pill_h, text, color, WHITE)

    mgmt_y = pill_y + pill_h + 0.2
    mgmt = _shape(g, MSO_SHAPE.ROUNDED_RECTANGLE, "zone:mgmt", b.left, mgmt_y, b.width,
                  mgmt_h, fill=PANEL, line=MUTED, line_w=1.5)
    _write(mgmt, [("Management", 18, NAVY, True), ("installs every VM", 14, INK, False)],
           align=PP_ALIGN.LEFT, margin=0.15)
    card_w = min(2.4, zone_w)
    card = _shape(g, MSO_SHAPE.ROUNDED_RECTANGLE, "vm:bootc-lab-pxe",
                  b.left + b.width - card_w - 0.15, mgmt_y + (mgmt_h - card_h) / 2, card_w,
                  card_h, fill=WHITE, line=MUTED, line_w=1.5, radius=0.1)
    _write(card, [("bootc-lab-pxe", 14, NAVY, True), ("PXE, registry", 14, INK, False)],
           margin=0.06)


def stat_tiles(slide, box: Box, tiles: list[tuple[str, str]]) -> None:
    """Big numbers on light tiles. Each tile is (number, label).

    A wide box puts up to five tiles in one row; a narrow one uses rows of three.
    """
    if not tiles:
        raise ValueError("stat_tiles needs at least one tile")
    g = _group(slide, "stat_tiles")
    b = _inset(box)
    wide = b.width >= 10
    cols = min(5 if wide else 3, len(tiles))
    rows = math.ceil(len(tiles) / cols)
    gap = 0.2
    tile_w = (b.width - (cols - 1) * gap) / cols
    tile_h = min(2.4 if wide else 2.1, (b.height - (rows - 1) * gap) / rows)
    top = _vcenter(b, rows * tile_h + (rows - 1) * gap)
    num_pt = 44 if wide else 36
    for i, (number, label) in enumerate(tiles, start=1):
        row, col = divmod(i - 1, cols)
        x = b.left + col * (tile_w + gap)
        y = top + row * (tile_h + gap)
        tile = _shape(g, MSO_SHAPE.ROUNDED_RECTANGLE, f"tile:{i}", x, y, tile_w, tile_h,
                      fill=PANEL, line=COLORS["rule"], line_w=1.5, radius=0.12)
        # Anchor to the top so every number sits on the same line, whatever the label length.
        _write(tile, [(number, num_pt, NAVY, True), (label, 16, INK, False)], margin=0.1,
               space=4, anchor=MSO_ANCHOR.TOP)
        tile.text_frame.margin_top = Inches(0.3 * tile_h)
        _shape(g, MSO_SHAPE.RECTANGLE, f"tile-bar:{i}", x + 0.12, y + 0.02, tile_w - 0.24,
               0.07, fill=VET)

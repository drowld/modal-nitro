"""Builds dist/MODAL.bwdevice: the native Bitwig device, from our own Nitro (src/) and this
file's description of the device graph and panel.

Steps (each checked):
  1. tools/gen_modal_nitro.py        → build/modal.nitro (the tables from the Rust crate)
  2. NitroBridge text-to-binary       → the binary Nitro AST (raw DEFLATE)
  3. 0x00 + AST                       → build/modal.code_storage, what the device stores;
     Bitwig's own binary loader must compile it (NitroCheck), or the build stops
  4. the device graph below           → build/modal.device.json (the codec's JSON)
  5. bwmodule-parser from-json        → dist/MODAL.bwdevice; read back and checked

The document format (classes, field ids, value encodings) was learned from published
devices' decoded documents; nothing of theirs is copied. Format notes: DECISIONS.md N5.

usage: python3 tools/build_device.py
"""
from __future__ import annotations

import hashlib
import json
import subprocess
import sys
import uuid
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
APP = Path('/Applications/Bitwig Studio.app')
JARS = f'{APP}/Contents/Java/bitwig.jar:{APP}/Contents/Java/libs.jar'
JAVA = APP / 'Contents/PlugIns/JavaVM-arm64.bundle/Contents/Home/bin/java'
CODEC = ROOT / 'local/bin/bwmodule-parser'

NAME = 'MODAL'
CREATOR = 'Softsystems'
DESCRIPTION = 'Modal resonator: 17 modes of six struck objects, morphable'
TAGS = 'resonator modal physical modelling'
# Fixed, so every build is the same device to Bitwig (presets, projects).
DEVICE_UUID = str(uuid.uuid5(uuid.NAMESPACE_URL, 'softsystems:bitwig-device:modal'))

# Units (Bitwig's own codes, decimal_value_type unit#296; DECISIONS.md N5).
UNIT_NONE, UNIT_PERCENT, UNIT_DECIBEL, UNIT_HERTZ, UNIT_SEMITONES = 0, 1, 2, 4, 5
# Domains (domain#294, engine_domain#295): linear passes the value as it is; pitch keeps a
# MIDI note number and shows it in Hz (N8).
DOMAIN_LINEAR, DOMAIN_DECIBEL, DOMAIN_PITCH = 0, 1, 2
# value_origin#3014: where a modulation's pie starts.
ORIGIN_MIN, ORIGIN_CENTER, ORIGIN_DEFAULT = 0, 2, 3


# ---------------------------------------------------------------------------
# The document model: objects with ordered, typed fields; references are resolved
# when the document is written.
# ---------------------------------------------------------------------------

@dataclass(eq=False)
class Obj:
    class_id: int
    class_name: str
    fields: list = field(default_factory=list)  # (key, type, value)

    def add(self, key: str, type_: str, value=None) -> 'Obj':
        self.fields.append((key, type_, value))
        return self

    def get(self, key: str):
        return next(value for k, _, value in self.fields if k == key)


def emit(root: Obj) -> dict:
    """The codec's JSON for `root`'s section. Objects are numbered depth-first from 1, as
    Bitwig's reader numbers them; an object is written in full where it is first met and
    as a reference to its number everywhere after."""
    ids: dict[int, int] = {}

    def obj(o: Obj) -> dict:
        ids[id(o)] = len(ids) + 1
        out = {}
        for key, type_, value in o.fields:
            if type_ in ('Object', 'ObjectRef'):
                if value is None:
                    out[key] = {'type': 'NullObject'}
                elif id(value) in ids:
                    out[key] = {'type': 'ObjectRef', 'value': ids[id(value)]}
                else:
                    out[key] = {'type': 'Object', 'value': obj(value)}
            elif type_ == 'ObjectList':
                items = []
                for item in value:
                    items.append({'ObjectRef': ids[id(item)]} if id(item) in ids else {'Object': obj(item)})
                out[key] = {'type': 'ObjectList', 'value': items}
            elif type_ == 'NullObject':
                out[key] = {'type': 'NullObject'}
            else:
                out[key] = {'type': type_, 'value': value}
        return {'class_id': o.class_id, 'class_name': o.class_name, 'fields': out}

    return obj(root)


# ---------------------------------------------------------------------------
# Building blocks
# ---------------------------------------------------------------------------

GREY = [0.5, 0.5, 0.5, 1.0]


def component_settings(connections=(), x=0, y=0) -> Obj:
    desktop = Obj(17, 'desktop_settings').add('x#17', 'Int16', x).add('y#18', 'Int16', y).add('color#19', 'Color', GREY)
    return (Obj(236, 'component_settings')
            .add('desktop_settings#612', 'Object', desktop)
            .add('inport_connections#614', 'ObjectList', list(connections))
            .add('is_polyphonic#615', 'Bool', False))


def connection(source: Obj | None, outport: int = 0) -> Obj:
    return (Obj(105, 'inport_connection')
            .add('source_component#248', 'ObjectRef', source)
            .add('outport_index#249', 'Byte', outport)
            .add('unconnected_value#6443', 'Double', 0.0))


def audio_port(decorated: str, is_inport: bool) -> Obj:
    return (Obj(242, 'audio_port')
            .add('name#498', 'String', '').add('description#4741', 'String', '')
            .add('decorated_name#499', 'String', decorated)
            .add('is_inport#500', 'Bool', is_inport).add('is_optional#1384', 'Bool', False)
            .add('exclude_from_graph#7174', 'Bool', False)
            .add('channel_count#372', 'Byte', 3).add('oversampling#13324', 'Byte', 0))


def note_port() -> Obj:
    return (Obj(61, 'note_port')
            .add('name#498', 'String', '').add('description#4741', 'String', '')
            .add('decorated_name#499', 'String', ' Note out')
            .add('is_inport#500', 'Bool', False).add('is_optional#1384', 'Bool', False)
            .add('exclude_from_graph#7174', 'Bool', False).add('oversampling#13326', 'Byte', 0))


def proxy_in(port: Obj) -> Obj:
    return Obj(154, 'proxy_in_port_component').add('settings#6194', 'Object', component_settings()).add('port#301', 'Object', port)


@dataclass
class Param:
    ident: str          # preset identifier: stable across versions
    name: str
    lo: float
    hi: float
    default: float
    unit: int
    decimals: int
    origin: int = ORIGIN_MIN
    domain: int = DOMAIN_LINEAR  # used for both the knob and the engine: the value passes as it is


def decimal_atom(p: Param) -> Obj:
    value_type = (Obj(123, 'decimal_value_type')
                  .add('min#292', 'Double', p.lo).add('max#293', 'Double', p.hi)
                  .add('default_value#891', 'Double', p.default)
                  .add('domain#294', 'Byte', p.domain).add('engine_domain#295', 'Byte', p.domain)  # N5, N8
                  .add('value_origin#3014', 'Byte', p.origin)
                  .add('pixel_step_size#1988', 'Double', -1.0)
                  .add('unit#296', 'Byte', p.unit)
                  .add('parameter_smoothing#4433', 'Bool', False)
                  .add('allow_automation_curves#4434', 'Bool', True)
                  .add('#297', 'Byte', p.decimals))
    return (Obj(289, 'decimal_value_atom')
            .add('settings#6194', 'Object', component_settings())
            .add('channel_count#607', 'Byte', 0).add('oversampling#608', 'Byte', 0)
            .add('name#374', 'String', p.name).add('short_name#821', 'String', p.name)
            .add('preset_identifier#701', 'String', p.ident)
            .add('modulations_to_ignore#3826', 'String', '')
            .add('value_type#702', 'Object', value_type)
            .add('value#712', 'Double', p.default)
            .add('allow_automation#7489', 'Bool', True).add('allow_modulation#7490', 'Bool', True))


def port_info(name: str, index: int, channels: int, is_input: bool) -> Obj:
    # kind 1: audio (decimal parameters reach Nitro as audio-rate inputs)
    return (Obj(2428, 'nitro_port_info')
            .add('name#8557', 'String', name).add('desc#8558', 'String', '')
            .add('channel_count#8559', 'Byte', channels).add('index#8560', 'Byte', index)
            .add('kind#8561', 'Byte', 1).add('is_input#8562', 'Bool', is_input)
            .add('is_double_precision#10071', 'Bool', False)
            .add('is_compressed_mask#8563', 'Int32', 0xFFFFFF)
            .add('is_compressable#8564', 'Bool', False)
            .add('event_size#8565', 'Byte', 0).add('event_type#8566', 'String', ''))


def layout(x, y, w, h) -> Obj:
    return (Obj(1694, 'grid_panel_item_layout_settings')
            .add('x#6215', 'Int16', x).add('y#6216', 'Int16', y)
            .add('width#6217', 'Int16', w).add('height#6218', 'Int16', h))


# Knob cells: a knob without a title, its name in a label under it (as Orbit). Bitwig draws
# the knob at the top of its cell (measured in Bitwig: a size-2 ring is 11 units across,
# its centre 5.4 under the cell's top; size 3, 15 across, 8.3 under). Bitwig's own devices
# put the name just under the ring, in its open bottom (Freq Shifter+: 6.2 under a small
# knob's centre), so the label sits over the cell's empty bottom rows.
KNOB_LARGE = (3, 25, 18, 15)   # knob_size, cell width, cell height, label's y in the cell
KNOB_SMALL = (2, 17, 12, 10)
LABEL_H = 4


def knob(atom: Obj, tooltip: str, x: int, y: int, size: tuple, pie_color: int) -> Obj:
    code, w, h, _ = size
    return (Obj(1687, 'knob_panel_item')
            .add('layout_settings#6226', 'Object', layout(x, y, w, h))
            .add('is_visible#6309', 'Bool', True).add('is_enabled#6310', 'Bool', True)
            .add('tooltip_text#6867', 'String', tooltip)
            .add('data_model#6220', 'ObjectRef', atom)
            .add('title#6241', 'String', '')
            .add('knob_size#6223', 'Byte', code)
            .add('show_value_popup#10569', 'Bool', True)
            .add('attribute_id#11012', 'Int16', 712)  # the atom's value#712
            # no knob_style: the default draws Bitwig's own knob (style 3 is a black body)
            .add('pie_color#7057', 'Int16', pie_color))


def label(text: str, x: int, y: int, w: int, h: int = LABEL_H, color: int = 6) -> Obj:
    return (Obj(1683, 'label_panel_item')
            .add('layout_settings#6226', 'Object', layout(x, y, w, h))
            .add('text#6219', 'String', text).add('color#6520', 'Int16', color)
            .add('horizontal_alignment#6400', 'Byte', 1).add('vertical_alignment#6401', 'Byte', 1)
            .add('is_visible#6309', 'Bool', True))


def number_field(atom: Obj, tooltip: str, x: int, y: int, w: int, color: int) -> Obj:
    """A value shown as text, dragged or typed (as OTT's)."""
    return (Obj(1713, 'number_field_panel_item')
            .add('layout_settings#6226', 'Object', layout(x, y, w, LABEL_H))
            .add('is_visible#6309', 'Bool', True).add('is_enabled#6310', 'Bool', True)
            .add('tooltip_text#6867', 'String', tooltip)
            .add('data_model#6220', 'ObjectRef', atom)
            .add('style#6540', 'Byte', 1)
            .add('show_value_bar#6581', 'Bool', False)
            .add('color#7526', 'Int16', color)
            .add('text_alignment#10029', 'Byte', 1)
            .add('value_text#10034', 'String', ''))


def drawing(source: str, ident: str) -> Obj:
    """A panel drawing component: SkSL `source` with Bitwig's entry point
    `half4 main(float2 fragCoord)`; its nine inputs are left unconnected."""
    return (Obj(5512, '')
            .add('settings#6194', 'Object', component_settings([connection(None) for _ in range(9)]))
            .add('channel_count#607', 'Byte', 0)
            .add('name#374', 'String', '')
            .add('prevent_parent_from_sleeping#11002', 'Bool', False)
            .add('preset_identifier#701', 'String', ident)
            .add('#16316', 'WideString', source))


def drawing_item(component: Obj, w: int, h: int) -> Obj:
    """The drawing, under the whole panel: first in the root's items, so it paints first."""
    return (Obj(5517, '')
            .add('layout_settings#6226', 'Object', layout(0, 0, w, h))
            .add('is_visible#6309', 'Bool', True).add('is_enabled#6310', 'Bool', True)
            .add('tooltip_text#6867', 'String', '')
            .add('help_id#10543', 'String', '').add('help_location#10546', 'Byte', 0)
            .add('data_model#6220', 'ObjectRef', component))


def stacked() -> Obj:
    """A display layer's layout: it fills the display."""
    return Obj(1803, 'stack_panel_item_layout_settings').add('width#6217', 'Byte', 1).add('height#6218', 'Byte', 1)


def spectrum_analyser(source: Obj, name: str) -> Obj:
    return (Obj(1851, 'spectrum_analyser_component')
            .add('settings#6194', 'Object', component_settings([connection(source)]))
            .add('channel_count#607', 'Byte', 0)
            .add('name#374', 'String', name)
            .add('prevent_parent_from_sleeping#11002', 'Bool', False)
            .add('oversampling#13595', 'Byte', 0)
            .add('overlap#6571', 'Double', 0.5)
            .add('window_function#6573', 'Byte', 12))


def spectrum_layer(analyser: Obj, color: int) -> Obj:
    return (Obj(1852, 'display_spectrum_panel_item')
            .add('layout_settings#6226', 'Object', stacked())
            .add('is_visible#6309', 'Bool', True).add('is_enabled#6310', 'Bool', True)
            .add('analyzer_component#6574', 'ObjectRef', analyser)
            .add('graph_style#6575', 'Byte', 1)
            .add('color#6577', 'Byte', color)
            .add('tilt_spectrum#11093', 'Double', 4.5))


def axes_layer() -> Obj:
    return (Obj(1805, 'display_axes_panel_item')
            .add('layout_settings#6226', 'Object', stacked())
            .add('is_visible#6309', 'Bool', True).add('is_enabled#6310', 'Bool', True)
            .add('show_x_axis#6888', 'Bool', True).add('show_y_axis#6889', 'Bool', True)
            .add('clip_x_axis_lines#6890', 'Bool', False).add('clip_y_axis_lines#6891', 'Bool', False)
            .add('show_x_axis_label#6516', 'Bool', True).add('show_y_axis_label#6517', 'Bool', False)
            .add('show_info_on_hover#6714', 'Bool', True))


def handle_line(atom: Obj, tooltip: str, offset: float, color: int) -> Obj:
    """A vertical line bound to a parameter: dragging it sets the parameter."""
    return (Obj(1807, 'display_line_panel_item')
            .add('layout_settings#6226', 'Object', stacked())
            .add('is_visible#6309', 'Bool', True).add('is_enabled#6310', 'Bool', True)
            .add('tooltip_text#6867', 'String', tooltip)
            .add('is_interactive#6499', 'Bool', True)
            .add('limit_to_display_range#11117', 'Bool', True)
            .add('color#6518', 'Byte', color)
            .add('offset#6497', 'Double', offset)
            .add('component#6503', 'ObjectRef', atom)
            .add('is_horizontal#6498', 'Bool', True)  # Bitwig's name: a line placed along x
            .add('line_thickness#13800', 'Double', 1.5)
            .add('paint_outline#13801', 'Bool', False))


def point(x: float, y: float) -> Obj:
    return (Obj(1806, 'display_point_panel_item')
            .add('offset_x#6500', 'Double', x).add('offset_y#6501', 'Double', y)
            .add('is_interactive#6499', 'Bool', False)
            .add('show_modulated_value#6730', 'Bool', False))


def painted_line(a: Obj, b: Obj, color: int, width: float) -> Obj:
    return (Obj(1817, 'display_line_painting_container')
            .add('items#6221', 'ObjectList', [a, b])
            .add('color#6537', 'Int16', color)
            .add('line_width#7243', 'Double', width)
            .add('show_modulated_value#6731', 'Bool', False)
            .add('filled#11000', 'Bool', False))


def expression(text: str, item: Obj, attribute_id: int) -> Obj:
    """Bitwig's panel expressions: `text`, over parameters' preset identifiers, sets one
    attribute (a field id) of `item`, live."""
    return (Obj(1728, 'panel_expression')
            .add('expression#6274', 'String', text)
            .add('panel_item#6275', 'ObjectRef', item)
            .add('attribute_id#6316', 'Int32', attribute_id))


ATTR_VISIBLE, ATTR_POINT_X, ATTR_LINE_OFFSET = 6309, 6500, 6497


# ---------------------------------------------------------------------------
# MODAL
# ---------------------------------------------------------------------------

def note(hz: float) -> float:
    import math
    return 69.0 + 12.0 * math.log2(hz / 440.0)


# The controls, in the order of the Nitro component's audio inputs 1… (src/modal.nitro.in).
# Laws and defaults: DECISIONS.md N2–N4 (the Rust MODAL's, in the panel's units).
NOTE_LO, NOTE_HI = round(note(10.0), 4), round(note(10_000.0), 4)  # PITCH's range: 10 Hz…10 kHz
PARAMS = [
    Param('OBJECT', 'Object', 0.0, 10.0, 6.0, UNIT_NONE, 2),
    Param('PITCH', 'Pitch', NOTE_LO, NOTE_HI, 57.0, UNIT_HERTZ, 1, domain=DOMAIN_PITCH),
    Param('DECAY', 'Decay', 0.0, 1.0, 0.6153846, UNIT_PERCENT, 1),
    Param('MATERIAL', 'Material', -3.0, 1.0, -1.0, UNIT_NONE, 2, ORIGIN_DEFAULT),
    Param('POSITION', 'Position', 0.05, 0.5, 0.2, UNIT_PERCENT, 1),
    Param('DRIVE', 'Drive', -24.0, 24.0, 0.0, UNIT_DECIBEL, 1, ORIGIN_CENTER),
    Param('LEVEL', 'Level', -24.0, 24.0, 0.0, UNIT_DECIBEL, 1, ORIGIN_CENTER),
    Param('MIX', 'Mix', 0.0, 1.0, 1.0, UNIT_PERCENT, 1),
    Param('TRANSPOSE', 'Transpose', -24.0, 24.0, 0.0, UNIT_SEMITONES, 0, ORIGIN_CENTER),
]
NITRO_INPUTS = ['in'] + [p.ident.lower() for p in PARAMS]
N_MODES = 17

# Bitwig's palette, as rendered in published devices (FILAR, Rivet, Orbit): 0 red,
# 1 orange (#db8542), 6 white, 8 gray (#b8b8b8, the gray of Bitwig's own knob names),
# 11 teal (#66ccc2).
RED, ORANGE, WHITE, GRAY, TEAL = 0, 1, 6, 8, 11
COLOR_TEXT = GRAY

# The panel, in grid units (a device panel is 53 high), laid out as Bitwig's own devices
# are (Freq Shifter+, Polymer; N10, N11): dark tiles on the panel's gray, one per group of
# controls; the display in a near-black tile with the object's name over it, then a tile
# of two large knobs and two tiles of three small ones. One color per group: tuning
# orange, the body teal, the output red.
PANEL_W, PANEL_H = 122, 53
DISPLAY = (1, 5, 58, 47)
HEADER_Y = 1
X_HI = round(note(20_000.0), 4)             # modes ring up to 20 kHz: the display shows them
DB_LO, DB_HI = -96.0, 6.0                   # the display's level axis
LARGE_COLUMN = (60, [('PITCH', 6), ('DECAY', 29)], ORANGE)
SMALL_COLUMNS = [(86, ['OBJECT', 'MATERIAL', 'POSITION'], TEAL),
                 (104, ['DRIVE', 'LEVEL', 'MIX'], RED)]
SMALL_TOP, SMALL_STEP = 4, 17               # knob centres 9.4, 26.4, 43.4: Freq Shifter+'s rows
COLOR_SPECTRUM, COLOR_MODES, COLOR_PITCH_LINE = GRAY, ORANGE, WHITE

# The tiles, measured on Freq Shifter+ in Bitwig: tiles #171717 (the display's #0a0a0a) on
# the panel's #282828, 0.7 unit apart and from the edges, corners about 0.3 unit. Each tile
# is the cells it holds (x0, y0, x1, y1) and 0.15 unit more on every side.
PANEL_GRAY, TILE_GRAY, WELL_GRAY = 0x28, 0x17, 0x0a
TILES = [((1, 1, 59, 52), WELL_GRAY),       # display
         ((60, 1, 85, 52), TILE_GRAY),      # Pitch, Decay
         ((86, 1, 103, 52), TILE_GRAY),     # Object, Material, Position
         ((104, 1, 121, 52), TILE_GRAY)]    # Drive, Level, Mix
TILE_PAD, TILE_RADIUS = 0.15, 0.3
OBJECT_TITLES = ['Membrane', 'Drum', 'Plate', 'String', 'Bar', 'Marimba']


def ratios() -> list[list[float]]:
    """The six objects' 17 mode ratios, read from the Rust crate's tables (as the DSP's)."""
    sys.path.insert(0, str(ROOT / 'tools'))
    import gen_modal_nitro as gen
    text = gen.DEFAULT_TABLES.read_text()
    flat = [float(v) for v in gen.numbers(gen.static_block(text, 'RATIOS'))]
    return [flat[k * gen.N_TABLE_MODES:k * gen.N_TABLE_MODES + N_MODES] for k in range(gen.N_OBJECTS)]


def num(v: float) -> str:
    return f'{v:.6f}'


def mode_note_expression(table: list[list[float]], n: int) -> str:
    """Where mode n plays, as a MIDI note, from the controls: the DSP's morph (map::morph,
    w² between STRING and BAR) and played pitch (TRANSPOSE rounded half away from zero,
    held inside PITCH's range), in Bitwig's panel expression language."""
    i = '(OBJECT * 0.5).floor'
    w = '(OBJECT * 0.5 - (OBJECT * 0.5).floor)'
    r = [row[n] for row in table]
    segment = []
    for k in range(5):
        weight = f'{w} * {w}' if k == 3 else w
        step = r[k + 1] - r[k]
        sign = '+' if step >= 0 else '-'
        segment.append(f'({num(r[k])} {sign} {num(abs(step))} * {weight})')
    ratio = num(r[5])
    for k in reversed(range(5)):
        ratio = f'({i} == {k} ? {segment[k]} : {ratio})'
    st = '(TRANSPOSE < 0.0 ? (0.0 - (0.5 - TRANSPOSE).floor) : (TRANSPOSE + 0.5).floor)'
    q = f'(PITCH + {st})'
    played = f'({q} < {num(NOTE_LO)} ? {num(NOTE_LO)} : ({q} > {num(NOTE_HI)} ? {num(NOTE_HI)} : {q}))'
    return f'{played} + 12.0 * {ratio}.log2'


def mode_note(table: list[list[float]], n: int, obj: float, pitch: float, transpose: float) -> float:
    """The same as mode_note_expression, in Python: the build checks one against the other."""
    import math
    t = min(max(obj * 0.5, 0.0), 5.0)
    i = min(int(t), 5)
    w = t - i
    if i == 3:
        w *= w
    j = i if 1.0 - w == 1.0 else min(i + 1, 5)
    ratio = (1.0 - w) * table[i][n] + w * table[j][n]
    st = math.floor(transpose + 0.5) if transpose >= 0 else -math.floor(0.5 - transpose)
    played = min(max(pitch + st, NOTE_LO), NOTE_HI)
    return played + 12.0 * math.log2(ratio)


def check_expressions(main_panel: Obj) -> int:
    """Every panel expression must parse; each mode line's must give mode_note's note,
    over OBJECT (every segment and its ends), PITCH (both clamps) and TRANSPOSE (the
    half-semitone rounding edges, both signs). Returns how many values were compared."""
    sys.path.insert(0, str(ROOT / 'tools'))
    from panel_expr import evaluate
    defaults = {p.ident: p.default for p in PARAMS}
    for e in main_panel.get('expressions#6277'):
        evaluate(e.get('expression#6274'), defaults)
    table = ratios()
    objects = [k * 0.25 for k in range(41)] + [6.999, 7.001, 9.999]
    pitches = [NOTE_LO, 20.0, 57.0, 100.0, NOTE_HI]
    transposes = [-24.0, -12.5, -0.5, -0.49, 0.0, 0.49, 0.5, 7.5, 24.0]
    compared = 0
    for n in range(N_MODES):
        text = mode_note_expression(table, n)
        for obj in objects:
            for pitch in pitches:
                for tr in transposes:
                    want = mode_note(table, n, obj, pitch, tr)
                    got = evaluate(text, {'OBJECT': obj, 'PITCH': pitch, 'TRANSPOSE': tr})
                    if abs(got - want) > 1e-4:  # notes; the literals carry 6 decimals
                        raise SystemExit(f'mode {n} at OBJECT {obj} PITCH {pitch} TRANSPOSE {tr}: '
                                         f'expression {got}, model {want}')
                    compared += 1
    return compared


def backdrop_source() -> str:
    """The SkSL that paints the panel's gray and its tiles, in grid units."""
    def f(v: float) -> str:
        return f'{v:.4f}'
    def gray(level: int) -> str:
        v = f(level / 255)
        return f'float3({v}, {v}, {v})'
    lines = [
        "// MODAL's backdrop: Bitwig's tiles (Freq Shifter+'s, N11) under the native widgets.",
        f'// In the panel\'s grid units, {PANEL_W} x {PANEL_H}.',
        '// Declared as published devices declare them; unused here.',
        'uniform float4 audioLow;',
        'uniform float4 audioMedium;',
        '',
        'float box(float2 p, float4 r, float radius) {',
        '    float2 c = (r.xy + r.zw) * .5;',
        '    float2 q = abs(p - c) - (r.zw - r.xy) * .5 + radius;',
        '    return length(max(q, 0.)) + min(max(q.x, q.y), 0.) - radius;',
        '}',
        '',
        'float coverage(float distance, float pixel) {',
        '    return 1. - smoothstep(-pixel * .5, pixel * .5, distance);',
        '}',
        '',
        'half4 main(float2 fragCoord) {',
        f'    float2 p = fragCoord / iResolution.xy * float2({f(PANEL_W)}, {f(PANEL_H)});',
        f'    float pixel = max({f(PANEL_W)} / iResolution.x, {f(PANEL_H)} / iResolution.y);',
        f'    float3 col = {gray(PANEL_GRAY)};',
    ]
    for (x0, y0, x1, y1), level in TILES:
        r = ', '.join(f(v) for v in (x0 - TILE_PAD, y0 - TILE_PAD, x1 + TILE_PAD, y1 + TILE_PAD))
        lines.append(f'    col = mix(col, {gray(level)}, coverage(box(p, float4({r}), {f(TILE_RADIUS)}), pixel));')
    lines += ['    return half4(col, 1.);', '}', '']
    return '\n'.join(lines)


def display(layers: list) -> Obj:
    x, y, w, h = DISPLAY
    return (Obj(1804, 'display_panel_item')
            .add('layout_settings#6226', 'Object', layout(x, y, w, h))
            .add('is_visible#6309', 'Bool', True).add('is_enabled#6310', 'Bool', True)
            .add('items#6221', 'ObjectList', layers)
            .add('brightness#6245', 'Byte', 3)
            # x: PITCH's domain (notes, shown in Hz), so the PITCH line and the knob agree (N8)
            .add('x_min#6504', 'Double', NOTE_LO).add('x_max#6505', 'Double', X_HI)
            .add('x_domain#6506', 'Byte', DOMAIN_PITCH).add('x_unit#6507', 'Byte', UNIT_HERTZ)
            .add('y_min#6508', 'Double', DB_LO).add('y_max#6509', 'Double', DB_HI)
            .add('y_domain#6510', 'Byte', DOMAIN_DECIBEL).add('y_unit#6511', 'Byte', UNIT_DECIBEL)
            .add('left_margin_visible#10289', 'Bool', False)
            .add('right_margin_visible#10290', 'Bool', False)
            .add('top_margin_visible#10291', 'Bool', False)
            .add('bottom_margin_visible#10292', 'Bool', True))


def panel(atoms: dict, analyser: Obj, backdrop: Obj) -> Obj:
    table = ratios()
    expressions = []

    # the display: the output's live spectrum, axes, a line where each mode is tuned, and
    # PITCH as a line to drag
    layers = [spectrum_layer(analyser, COLOR_SPECTRUM), axes_layer()]
    for n in range(N_MODES):
        a, b = point(NOTE_LO, DB_LO), point(NOTE_LO, 0.0)
        line = painted_line(a, b, COLOR_MODES, 1.0)
        layers.append(line)
        where = mode_note_expression(table, n)
        expressions += [expression(where, a, ATTR_POINT_X), expression(where, b, ATTR_POINT_X),
                        # modes above the display (BAR's and MARIMBA's top ones) are not drawn
                        expression(f'{where} < {num(X_HI)}', line, ATTR_VISIBLE)]
    pitch_line = handle_line(atoms['PITCH'], 'Pitch: drag to tune', 57.0, COLOR_PITCH_LINE)
    layers.append(pitch_line)
    expressions.append(expression('PITCH', pitch_line, ATTR_LINE_OFFSET))
    items = [drawing_item(backdrop, PANEL_W, PANEL_H), display(layers)]

    # over the display: the nearest object's name (one label each, shown by OBJECT, as
    # Stutter shows its labels) and TRANSPOSE as a number, as Polymer's "0.00 st"
    dx, _, dw, _ = DISPLAY
    for k, name in enumerate(OBJECT_TITLES):
        title = label(name, dx, HEADER_Y, dw - 16, color=ORANGE)
        items.append(title)
        expressions.append(expression(f'(OBJECT * 0.5 + 0.5).floor == {k}', title, ATTR_VISIBLE))
    items.append(number_field(atoms['TRANSPOSE'], 'Transpose (semitones)', dx + dw - 14, HEADER_Y, 14,
                              ORANGE))

    by_ident = {p.ident: p for p in PARAMS}
    x, column, color = LARGE_COLUMN
    _, w, _, under = KNOB_LARGE
    for ident, y in column:
        p = by_ident[ident]
        items += [knob(atoms[ident], p.name, x, y, KNOB_LARGE, color), label(p.name, x, y + under, w, color=COLOR_TEXT)]
    _, w, _, under = KNOB_SMALL
    for x, column, color in SMALL_COLUMNS:
        for k, ident in enumerate(column):
            p = by_ident[ident]
            y = SMALL_TOP + k * SMALL_STEP
            items += [knob(atoms[ident], p.name, x, y, KNOB_SMALL, color), label(p.name, x, y + under, w, color=COLOR_TEXT)]

    grid = (Obj(1681, 'grid_panel_item')
            .add('layout_settings#6226', 'NullObject')
            .add('items#6221', 'ObjectList', items)
            .add('border_style#6228', 'Byte', 0).add('title#6242', 'String', '')
            .add('show_title#6243', 'Bool', False).add('title_color#6522', 'Byte', 6)
            .add('brightness#6245', 'Byte', 0))
    return (Obj(1680, 'panel')
            .add('name#6211', 'String', 'Main').add('root_item#6212', 'Object', grid)
            .add('width#6232', 'Int16', PANEL_W).add('height#6233', 'Byte', PANEL_H)
            .add('expressions#6277', 'ObjectList', expressions))


def device(code_storage: bytes) -> tuple[Obj, Obj]:
    audio_in = proxy_in(audio_port(' Audio out (PARENT)', False))
    source = (Obj(2000, 'audio_source_atom')
              .add('settings#6194', 'Object', component_settings([connection(audio_in)]))
              .add('channel_count#607', 'Byte', 0).add('oversampling#608', 'Byte', 0)
              .add('port_color#10378', 'Int16', 999)
              .add('name#3639', 'String', 'In').add('preset_identifier#3640', 'String', 'IN'))
    delay = (Obj(1371, 'delay_compensation_atom')
             .add('settings#6194', 'Object', component_settings([connection(audio_in)]))
             .add('channel_count#607', 'Byte', 0).add('oversampling#608', 'Byte', 0))
    atoms = {p.ident: decimal_atom(p) for p in PARAMS}

    nitro = (Obj(1721, 'nitro_atom')
             .add('settings#6194', 'Object', component_settings(
                 [connection(delay)] + [connection(atoms[p.ident]) for p in PARAMS], x=392, y=80))
             .add('channel_count#607', 'Byte', 0).add('oversampling#608', 'Byte', 0)
             .add('fft_order#6567', 'Byte', 0)
             .add('nitro_inputs#15756', 'ObjectList',
                  [port_info(n, i, 2 if i == 0 else 1, True) for i, n in enumerate(NITRO_INPUTS)])
             .add('nitro_outputs#15757', 'ObjectList', [port_info('out', 0, 2, False)])
             .add('code_storage#10421', 'ByteArray', list(code_storage))
             .add('is_code_storage_binary_ast#14616', 'Bool', True)
             .add('use_code_path#11360', 'Bool', False)
             .add('code_path#11357', 'String', ''))

    # the output's spectrum, for the display (the analyser only listens)
    analyser = spectrum_analyser(nitro, 'Out')
    backdrop = drawing(backdrop_source(), 'MODAL_BACKDROP')
    main_panel = panel(atoms, analyser, backdrop)

    out = (Obj(50, 'proxy_out_port_component')
           .add('settings#6194', 'Object', component_settings([connection(nitro)], x=640, y=80))
           .add('port#301', 'Object', audio_port(' Audio in (PARENT)', True)))

    body = (Obj(151, 'device_contents')
            .add('child_components#173', 'ObjectList', [source, delay, *atoms.values(), nitro, analyser, backdrop])
            .add('panels#6213', 'ObjectList', [main_panel])
            # the audio proxy first, then the note proxy (Bitwig expects both)
            .add('proxy_in_ports#177', 'ObjectList', [audio_in, proxy_in(note_port())])
            .add('proxy_out_ports#178', 'ObjectList', [out])
            .add('device_UUID#385', 'Uuid', DEVICE_UUID)
            .add('device_name#386', 'String', NAME)
            .add('description#2057', 'String', DESCRIPTION)
            .add('creator#387', 'String', CREATOR)
            .add('category#390', 'String', 'Audio FX')
            .add('suggest_for_note_input#4846', 'Bool', False)
            .add('suggest_for_audio_input#4847', 'Bool', True)
            .add('settings#6194', 'NullObject')
            .add('fft_order#6566', 'Byte', 0)
            .add('analysis_fft_order#11047', 'Byte', 11)
            .add('analysis_fft_fall_speed#11110', 'Byte', 1)
            .add('context_menu_panel#6834', 'NullObject')
            .add('inspector_panel#9820', 'NullObject')
            .add('device_revision#13647', 'Byte', 1)
            .add('sleep_level_threshold#1977', 'Double', -96.0)
            .add('sleep_level_timeout#1978', 'Double', 0.05)
            # ∞ DECAY rings on in silence: never let the engine put the device to sleep
            .add('prevent_sleep#14608', 'Bool', True)
            .add('comment#388', 'String', '')
            .add('keywords#389', 'String', TAGS)
            .add('device_type#391', 'Byte', 0)
            .add('has_been_modified#392', 'Bool', True)
            .add('color_tint#13354', 'Color', [0.0, 0.0, 0.0, 0.0])
            .add('header_area_panel#6417', 'NullObject')
            .add('maximized_panel#7549', 'NullObject')
            .add('synth_display_panel#10713', 'NullObject')
            .add('synth_overview_panel#10727', 'NullObject')
            .add('mixer_eq_panel#10992', 'NullObject')
            .add('is_allowed_to_show_maximized_panel#10663', 'Bool', True))

    revision = hashlib.sha1(code_storage).hexdigest()
    meta_fields = [
        ('application_version_name', 'String', '6.1.3'),  # the format we write: N5
        ('branch', 'String', ''), ('comment', 'String', ''),
        ('creator', 'String', CREATOR), ('device_category', 'String', 'Audio FX'),
        ('device_creator', 'String', CREATOR), ('device_description', 'String', DESCRIPTION),
        ('device_id', 'String', DEVICE_UUID), ('device_name', 'String', NAME),
        ('device_type', 'String', 'audio_to_audio'), ('device_uuid', 'Uuid', DEVICE_UUID),
        ('has_audio_input', 'Bool', True), ('has_audio_output', 'Bool', True),
        ('has_note_input', 'Bool', False), ('has_note_output', 'Bool', False),
        ('preset_name', 'String', NAME), ('revision_id', 'String', revision),
        ('revision_no', 'Int32', 1), ('suggest_for_audio_input', 'Bool', True),
        ('suggest_for_note_input', 'Bool', False), ('tags', 'String', TAGS),
        ('type', 'String', 'application/bitwig-device'),
    ]
    meta = Obj(4, 'meta')
    for key, type_, value in meta_fields:
        meta.add(key, type_, value)
    return meta, body


# ---------------------------------------------------------------------------
# Build
# ---------------------------------------------------------------------------

def run(cmd: list, **kw) -> subprocess.CompletedProcess:
    r = subprocess.run([str(c) for c in cmd], capture_output=True, text=True, **kw)
    if r.returncode != 0:
        raise SystemExit(f'failed: {cmd[0]}\n{r.stdout}\n{r.stderr}')
    return r


def main() -> None:
    build, dist = ROOT / 'build', ROOT / 'dist'
    build.mkdir(exist_ok=True)
    dist.mkdir(exist_ok=True)

    run([sys.executable, ROOT / 'tools/gen_modal_nitro.py'])
    ast = build / 'modal.nitrobin'
    run([JAVA, f'-DinstallationRoot={APP}', '-cp', f'{ROOT}/local/bridge:{JARS}',
         'NitroBridge', 'text-to-binary', build / 'modal.nitro', ast])
    code_storage = b'\x00' + ast.read_bytes()   # the stored form: a 0 byte, then the AST
    blob = build / 'modal.code_storage'
    blob.write_bytes(code_storage)
    # the bytes the device will carry must compile in Bitwig's own loader
    check = run([JAVA, f'-DinstallationRoot={APP}', '-cp', f'{ROOT}/local/hostscan:{JARS}',
                 'NitroCheck', f'{APP}/Contents/Java/bitwig.jar', blob])
    if not any(line.startswith('OK') for line in check.stdout.splitlines()):
        raise SystemExit(f'the stored Nitro does not compile:\n{check.stdout}')

    meta, body = device(code_storage)
    main_panel = body.get('panels#6213')[0]
    compared = check_expressions(main_panel)
    document = {
        'header': {'format_version': 3, 'serialization_format': 2, 'document_version': 207,
                   'object_offset': 0, 'resources_offset': 0, 'flags': 0},
        'metadata': {**emit(meta), 'wide_names': [False] * len(meta.fields)},
        'body': emit(body),
        'meta_nonce': '0' * 32, 'body_nonce': '0' * 32,
    }
    doc_json = build / 'modal.device.json'
    doc_json.write_text(json.dumps(document, indent=1))
    out = dist / f'{NAME}.bwdevice'
    run([CODEC, 'from-json', doc_json, out])

    # read it back: the codec must decode it to the same document
    back = json.loads(run([CODEC, 'to-json', out]).stdout)
    for section in ('metadata', 'body'):
        if back[section] != document[section]:
            raise SystemExit(f'{out.name}: the {section} does not read back as written')
    run([CODEC, 'roundtrip', out])
    print(f'{out.relative_to(ROOT)}: {out.stat().st_size} bytes, Nitro {len(code_storage)} bytes, '
          f'uuid {DEVICE_UUID}')
    print(f'panel: {len(main_panel.get("expressions#6277"))} expressions parse; '
          f'mode lines match the model at {compared} points')


if __name__ == '__main__':
    main()

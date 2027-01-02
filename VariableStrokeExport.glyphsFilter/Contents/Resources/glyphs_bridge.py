"""Glyphs 3 adapters shared by the editing tool and the export filter."""
import collections
import contextlib
import hashlib
import json
import math
import threading
import time
import uuid
from GlyphsApp import GSPath, GSNode, LINE, CURVE, OFFCURVE
from variable_stroke_core import (outline_curves, joined_outline, contour_crossings,
                                  crossing_loops, ellipse_nib_edges, sub, add, mul,
                                  _area, _flat_piece, _reverse, _piece_tangent, _piece_point,
                                  move_outline_vertices, shear_outline_vertices, settle_ribbon,
                                  aim_cap_handles, limit_cap_handles, offset_cap_handles,
                                  ease_round_joint,
                                  cap_side_handle, length,
                                  cubic, cubic_derivative, nib_edges, _Modulation, _ribbon_hit,
                                  _RIBBON_SAMPLE_STEPS,
                                  outline_direction_at_vertex, DEFAULT_CAP_CURVE)
import width_profile

PATH_KEY = 'com.codex.VariableStroke.enabled'
# Legacy absolute node width; converted to STROKE_WIDTH_KEY x SCALE_KEY on edit.
WIDTH_KEY = 'com.codex.VariableStroke.width'
STROKE_WIDTH_KEY = 'com.codex.VariableStroke.strokeWidth'  # per path, font units
SCALE_KEY = 'com.codex.VariableStroke.scale'  # per node, percent of the path width
HEIGHT_SCALE_KEY = 'com.codex.VariableStroke.heightScale'  # per node, percent of path height
STROKE_HEIGHT_KEY = 'com.codex.VariableStroke.strokeHeight'  # per path, font units
OFFSET_KEY = 'com.codex.VariableStroke.offset'  # per node; values beyond +/-100 move the stroke off the centerline
CORNER_OFFSET_LEFT_KEY = 'com.codex.VariableStroke.cornerOffsetLeft'
CORNER_OFFSET_RIGHT_KEY = 'com.codex.VariableStroke.cornerOffsetRight'
CORNER_HANDLE_KEYS = (
    'com.codex.VariableStroke.cornerHandleLeftIn',
    'com.codex.VariableStroke.cornerHandleLeftOut',
    'com.codex.VariableStroke.cornerHandleRightIn',
    'com.codex.VariableStroke.cornerHandleRightOut')
VIRTUAL_KEY = 'com.codex.VariableStroke.virtualNodes'  # per path, ordered virtual sections
VIRTUAL_ANCHOR_KEY = 'com.codex.VariableStroke.virtualAnchor'  # stable on-curve identity
VIRTUAL_STORE_KEY = 'com.codex.VariableStroke.virtualSections'  # per layer (see virtual_nodes)
VIRTUAL_OWNER_KEY = 'com.codex.VariableStroke.virtualOwner'  # per path id
# Virtual node modes. 'whole' is a step whose before/after percentages scale
# every width up to the path's start/end; 'section' scales the stretch up to
# its endSegment/endT.
VIRTUAL_MODES = ('continuous', 'step', 'whole', 'section')
ROTATION_KEY = 'com.codex.VariableStroke.rotation'  # per node, nib axes angle in page degrees
# Live corners, per node. The radius key alone (older files) also means ON.
CORNER_ON_KEY = 'com.codex.VariableStroke.corner'  # bool
CORNER_KEY = 'com.codex.VariableStroke.cornerRadius'  # outer radius, font units
CORNER_INNER_KEY = 'com.codex.VariableStroke.cornerInner'  # inner radius; absent = outer
CORNER_TENSION_KEY = 'com.codex.VariableStroke.cornerTension'  # %, 100 = circular arc
CORNER_RATIO_KEY = 'com.codex.VariableStroke.cornerRatio'  # %, 100 = symmetric
CORNER_INNER_TENSION_KEY = 'com.codex.VariableStroke.cornerInnerTension'
CORNER_INNER_RATIO_KEY = 'com.codex.VariableStroke.cornerInnerRatio'
DEFAULT_CORNER_RADIUS = 20.0
# Written by interpolate_layer on interpolated (instance) layers, whose glyph copy
# does not carry the ON/OFF state or the master's italic angle.
LAYER_STATE_KEY = 'com.codex.VariableStroke.layerGlyphEnabled'
LAYER_ITALIC_KEY = 'com.codex.VariableStroke.layerItalicAngle'
LAYER_NIB_ANGLE_KEY = 'com.codex.VariableStroke.layerNibAngle'
ZERO_CORNER = {'outer': 0.0, 'inner': 0.0, 'tension': 100.0,
               'inner_tension': 100.0, 'ratio': 100.0, 'inner_ratio': 100.0}
_CORNER_PARTS = ('outer', 'inner', 'tension', 'inner_tension', 'ratio', 'inner_ratio')
_CORNER_PAIRS = {'radius': (CORNER_KEY, CORNER_INNER_KEY),
                 'tension': (CORNER_TENSION_KEY, CORNER_INNER_TENSION_KEY),
                 'ratio': (CORNER_RATIO_KEY, CORNER_INNER_RATIO_KEY)}

MASTER_WIDTH_KEY = 'com.codex.VariableStroke.defaultWidth'  # per master, font units
MASTER_HEIGHT_KEY = 'com.codex.VariableStroke.defaultHeight'  # per master; unset = width
MASTER_ANGLE_KEY = 'com.codex.VariableStroke.defaultAngle'  # ellipse axes on page
# Per master, for lowercase glyphs; unset = the master's own width / height.
MASTER_LC_WIDTH_KEY = 'com.codex.VariableStroke.lowercaseWidth'
MASTER_LC_HEIGHT_KEY = 'com.codex.VariableStroke.lowercaseHeight'
CAP_START_KEY = 'com.codex.VariableStroke.capStart'
CAP_END_KEY = 'com.codex.VariableStroke.capEnd'
CAP_START_ANGLE_KEY = 'com.codex.VariableStroke.capStartAngle'  # degrees, 'angle' caps
CAP_END_ANGLE_KEY = 'com.codex.VariableStroke.capEndAngle'
CAP_START_CURVE_KEY = 'com.codex.VariableStroke.capStartCurve'
CAP_END_CURVE_KEY = 'com.codex.VariableStroke.capEndCurve'
CAP_START_CURVE_ON_KEY = 'com.codex.VariableStroke.capStartCurveOn'
CAP_END_CURVE_ON_KEY = 'com.codex.VariableStroke.capEndCurveOn'
# Degrees on the page (0 horizontal, 90 vertical) of the line along which the
# outline leaves a cap corner, per end and side (left of the path's
# direction); absent: as the stroke makes it.
CAP_TANGENT_KEYS = {
    (False, 'left'): 'com.codex.VariableStroke.capStartLeftTangent',
    (False, 'right'): 'com.codex.VariableStroke.capStartRightTangent',
    (True, 'left'): 'com.codex.VariableStroke.capEndLeftTangent',
    (True, 'right'): 'com.codex.VariableStroke.capEndRightTangent'}
# Extra shift of the control that leaves a cap corner, on the node at that
# end, per side. On top of the tangent angle: the handle can sit anywhere.
CAP_HANDLE_KEYS = {
    'left': 'com.codex.VariableStroke.capHandleLeft',
    'right': 'com.codex.VariableStroke.capHandleRight'}
# Width profiles (see width_profile): the font's library {id: profile} and, per
# path, the id of the profile it uses. Interpolated layers cannot reach their
# font, so they carry the profile itself.
FONT_PROFILES_KEY = 'com.codex.VariableStroke.profiles'
PROFILE_KEY = 'com.codex.VariableStroke.profile'
PROFILE_DATA_KEY = 'com.codex.VariableStroke.profileData'
DEFAULT_CUT_ANGLE = 45.0
EXPORT_FILTER = 'VariableStrokeExport'
DEFAULT_WIDTH = 40.0
GLYPH_KEY = 'com.codex.VariableStroke.glyphEnabled'
# Set on a glyph once any of its nodes has a live corner, so glyphs without
# corners skip looking at their other masters (see corner_specs).
GLYPH_CORNERS_KEY = 'com.codex.VariableStroke.glyphHasCorners'
JOIN_KEY = 'com.codex.VariableStroke.join'  # per node: 'bevel'; absent means miter
BEVEL_ANGLE_KEY = 'com.codex.VariableStroke.bevelAngle'  # page degrees; absent: automatic
# Per mitered node: how far out the miter may reach, in half stroke widths from
# the node; beyond, it is cut off (as Affinity Designer's miter limit). Absent:
# the miter is held near the node in one point, as before.
MITER_LIMIT_KEY = 'com.codex.VariableStroke.miterLimit'
# Inside a smooth node where the bend is tighter than the stroke is wide: how
# much the outline rounds off the corner the fold leaves, in % (100: the core's
# FOLD_ROUNDING; 0: the corner itself).
FOLD_ROUND_KEY = 'com.codex.VariableStroke.foldRound'
# Per node: how far the cross-section of the stroke leans there, in degrees,
# clockwise on the page (see shear_outline_vertices); absent: square to the
# centerline.
SHEAR_KEY = 'com.codex.VariableStroke.shear'
# Per corner node: the width and height percent after the corner (the segment
# leaving the node); absent, the stroke goes on as thick as before it. They
# count only where the stroke turns (see takes_after).
AFTER_SCALE_KEY = 'com.codex.VariableStroke.scaleAfter'
AFTER_HEIGHT_SCALE_KEY = 'com.codex.VariableStroke.heightScaleAfter'
GLYPH_BEVELS_KEY = 'com.codex.VariableStroke.glyphHasBevels'
# Per path: the holes a stroke makes by crossing itself that are joined and
# rounded, [{'corners': [crossing indices in contour order], 'before': length
# along the edge arriving at the corner, 'after': along the edge leaving it,
# 'tension': %}] (see crossing_loops, joined_outline); an older entry has a
# 'radius' instead. The joining is shared by the masters, the values each
# master's own.
CROSSING_HOLES_KEY = 'com.codex.VariableStroke.crossingHoles'
# How the curves of a stroke's edges are made: 'pen', the edge the nib sweeps, or
# 'arc', with the tension the centerline was drawn with (see _arc_side in the
# core). A path without the key follows its master.
CURVE_KEY = 'com.codex.VariableStroke.curve'
MASTER_CURVE_KEY = 'com.codex.VariableStroke.defaultCurve'
# How full arcs are outside and inside a bend, in % (100: as the centerline; more:
# flatter at the nodes, rounder shoulders). Round letters of text faces are
# fuller than ellipses, their counters more so than their outsides; the
# defaults keep that order, held back so that slanted ovals do not get corners.
ARC_KEYS = ('com.codex.VariableStroke.arcOuter', 'com.codex.VariableStroke.arcInner')
MASTER_ARC_KEYS = ('com.codex.VariableStroke.defaultArcOuter',
                   'com.codex.VariableStroke.defaultArcInner')
DEFAULT_FULLNESS = (110.0, 140.0)
FULLNESS_RANGE = (50.0, 400.0)
GLYPH_CROSSINGS_KEY = 'com.codex.VariableStroke.glyphHasCrossings'
GENERATED_KEY = 'com.codex.VariableStroke.generated'  # legacy in-layer outlines
# Marks outlines this plugin produced, so they are never taken for centerlines
# again (a layer prepared twice, an interpolated or exported copy).
OUTLINE_KEY = 'com.codex.VariableStroke.outline'
BLEND_KEY = 'com.codex.VariableStroke.blend'  # instance path: its blended outline in _BLENDS
ORIGINAL_FILL_KEY = 'com.codex.VariableStroke.originalFill'
# This path is drawn filled, as authored, while the rest of the glyph is stroked.
PLAIN_FILL_KEY = 'com.codex.VariableStroke.plainFill'
# Keys written by an earlier build that stored outlines in the layer itself.
LEGACY_KEYS = ('com.codex.VariableStroke.id', 'com.codex.VariableStroke.signature')
LEGACY_HAIRLINE_KEY = 'com.codex.VariableStroke.hairline'


# Path attributes that define the stroke (copied onto interpolated layers).
STROKE_COMPONENTS_KEY = 'com.codex.VariableStroke.components'
STROKE_COMPONENT_ANCHOR_KEY = 'com.codex.VariableStroke.componentAnchor'
_STROKE_ATTRIBUTES = (STROKE_COMPONENTS_KEY, PATH_KEY, PLAIN_FILL_KEY, CAP_START_KEY, CAP_END_KEY, CAP_START_ANGLE_KEY,
                      CAP_END_ANGLE_KEY, CAP_START_CURVE_KEY, CAP_END_CURVE_KEY,
                      CAP_START_CURVE_ON_KEY, CAP_END_CURVE_ON_KEY, PROFILE_KEY,
                      CROSSING_HOLES_KEY, CURVE_KEY) + ARC_KEYS + tuple(CAP_TANGENT_KEYS.values())

# Outline geometry is recomputed constantly (Glyphs' preview, handle drawing,
# hit tests) for unchanged input, so results are kept by their exact input.
# Layers are also prepared off the main thread, hence the lock.
_CACHE = collections.OrderedDict()
_CACHE_SIZE = 512
_CACHE_LOCK = threading.Lock()


class Profile(object):
    """Opt-in timings of the work done while editing, summed per section (the
    tool turns it on, see PROFILE_KEY in its plugin). Thread safe: Glyphs also
    prepares layers off the main thread."""

    def __init__(self):
        self.enabled = False
        self._lock = threading.Lock()
        self.reset()

    def reset(self):
        with self._lock:
            self._stats = {}
            self._start = time.perf_counter()

    def add(self, name, seconds):
        with self._lock:
            count, total = self._stats.get(name, (0, 0.0))
            self._stats[name] = (count + 1, total + seconds)

    @contextlib.contextmanager
    def section(self, name):
        if not self.enabled:
            yield
            return
        start = time.perf_counter()
        try:
            yield
        finally:
            self.add(name, time.perf_counter() - start)

    def report(self):
        with self._lock:
            stats, elapsed = self._stats, time.perf_counter() - self._start
        self.reset()
        lines = ['Variable Stroke profile: %.0f ms' % (elapsed * 1000)]
        for name, (count, total) in sorted(stats.items(), key=lambda item: -item[1][1]):
            lines.append('  %-34s %6d x %9.1f ms  (%.2f ms each)'
                         % (name, count, total * 1000, total * 1000 / count))
        return '\n'.join(lines)


PROFILE = Profile()


def _cached(key, compute):
    with _CACHE_LOCK:
        if key in _CACHE:
            _CACHE.move_to_end(key)
            return _CACHE[key]
    with PROFILE.section('outline geometry (cache miss)'):
        value = compute()
    with _CACHE_LOCK:
        _CACHE[key] = value
        while len(_CACHE) > _CACHE_SIZE:
            _CACHE.popitem(last=False)
    return value


def node_data(node):
    """A node's userData as a plain dict, read from Glyphs in one call.

    Every stroke value lives in node userData. Reading it key by key through the
    GlyphsApp proxy costs a bridge round trip per key, and paths are read again
    for every redraw while editing, so hot paths read each node once."""
    try:
        raw = node.pyobjc_instanceMethods.userData()
    except AttributeError:
        return node.userData  # a plain mapping already (detached data, tests)
    return dict(raw) if raw is not None else {}


def corner_offset_of(data, side):
    value = data.get(CORNER_OFFSET_LEFT_KEY if side == 'left' else CORNER_OFFSET_RIGHT_KEY, (0, 0))
    try:
        x, y = float(value[0]), float(value[1])
        return (x, y) if math.isfinite(x) and math.isfinite(y) else (0.0, 0.0)
    except (TypeError, ValueError, IndexError, KeyError):
        return (0.0, 0.0)


def corner_handle_of(data, side, incoming):
    key = CORNER_HANDLE_KEYS[(0 if side == 'left' else 2) + (0 if incoming else 1)]
    value = data.get(key, (0, 0))
    try:
        x, y = float(value[0]), float(value[1])
        return (x, y) if math.isfinite(x) and math.isfinite(y) else (0.0, 0.0)
    except (TypeError, ValueError, IndexError, KeyError):
        return (0.0, 0.0)


def corner_handle_mode_of(data, side, incoming):
    """How a handle move was made: 'along' the tangent of a smooth node,
    'free', or None (older moves: see move_outline_vertices)."""
    key = CORNER_HANDLE_KEYS[(0 if side == 'left' else 2) + (0 if incoming else 1)]
    value = data.get(key)
    try:
        if value is not None and len(value) > 2:
            return 'along' if float(value[2]) else 'free'
    except (TypeError, ValueError):
        pass
    return None


def path_nodes(path):
    """[(node, type, (x, y), data)] for every node of a path, read once; `data`
    (see node_data) only for on-curve nodes, None for handles."""
    result = []
    for node in path.nodes:
        kind = node.type
        result.append((node, kind, xy(node), node_data(node) if kind != OFFCURVE else None))
    return result


def _on_curve(items, closed):
    """On-curve entries of path_nodes in segment order (segment i starts at i)."""
    first = next((i for i, item in enumerate(items) if item[1] != OFFCURVE), None)
    if first is None:
        return []
    ordered = items[first:] + (items[:first] if closed else [])
    return [item for item in ordered if item[1] != OFFCURVE]


def has_live_corners(items):
    return any(data is not None and corner_on_of(data) for _, _, _, data in items)


def enabled(path):
    return flag(path.attributes.get(PATH_KEY))


def plain_fill(path):
    """True when this path is drawn filled, and not as a stroke."""
    try:
        return flag(path.attributes.get(PLAIN_FILL_KEY))
    except AttributeError:
        return False


def set_plain_fill(path, plain):
    """Draw `path` as a fill, or as a stroke again.

    Widths and caps stay, so switching back restores the stroke. A path that
    is not a centreline cannot become a stroke. Returns True when it changed.
    """
    try:
        attributes = path.attributes
    except AttributeError:
        return False
    plain = bool(plain)
    if not plain and not _is_centerline(path):
        return False
    if plain:
        unchanged = (plain_fill(path) and not enabled(path) and
                     flag(attributes.get('fill', False)))
    else:
        unchanged = (not plain_fill(path) and enabled(path) and
                     not flag(attributes.get('fill', True)))
    if unchanged:
        return False
    if plain:
        attributes[PLAIN_FILL_KEY] = True
        attributes[PATH_KEY] = False
        attributes['fill'] = True
    else:
        _pop(attributes, PLAIN_FILL_KEY)
        attributes[PATH_KEY] = True
        attributes['fill'] = False
    return True


def _curve_of(store, key):
    """'pen', 'arc' or None from a path's attributes or a master's userData."""
    try:
        value = store.get(key)
    except AttributeError:
        return None
    return str(value) if value is not None and str(value) in ('pen', 'arc') else None


def _fullness_of(store, keys, defaults):
    low, high = FULLNESS_RANGE
    result = []
    for key, default in zip(keys, defaults):
        try:
            value = _number(store.get(key), default)
        except AttributeError:
            value = default
        result.append(min(high, max(low, value)))
    return tuple(result)


def curve_override(path):
    """The path's own curve type, or None when it follows its master."""
    return _curve_of(path.attributes, CURVE_KEY)


def set_curve(path, kind):
    """Give a path its own curve type (None: the master's). True when it changed."""
    if curve_override(path) == kind:
        return False
    if kind is None:
        _pop(path.attributes, CURVE_KEY)
    else:
        path.attributes[CURVE_KEY] = kind
    return True


def arc_of(path, defaults=None):
    """(outside, inside) fullness in % of a path drawn with arcs, or None for the pen."""
    defaults = _resolve(defaults, path)
    if (curve_override(path) or defaults.curve) != 'arc':
        return None
    return _fullness_of(path.attributes, ARC_KEYS, defaults.fullness)


def generated(path):
    return flag(path.attributes.get(GENERATED_KEY))


def flag(value):
    """A stored on/off value: Glyphs may hand numbers and booleans back as
    strings (after copy and paste, or from the file), and "0" is off, which
    bool() would read as on."""
    if isinstance(value, str):
        return value.strip().lower() not in ('', '0', 'false', 'no', 'off', 'none')
    try:
        return bool(value)
    except Exception:
        return False


def _number(value, default):
    try:
        value = float(value)
    except (ValueError, TypeError):
        return default
    return value if value > 0 else default


def _blend_angles(values):
    """Interpolate ellipse axes by the shortest turn (angles repeat at 180°)."""
    reference = values[0][0]
    return (reference + sum(factor * ((angle - reference + 90.0) % 180.0 - 90.0)
                            for angle, factor in values)) % 180.0


class StrokeDefaults(object):
    """What a master contributes to its strokes."""

    def __init__(self, width=DEFAULT_WIDTH, height=None, italic_angle=0.0, nib_angle=0.0,
                 curve='pen', fullness=DEFAULT_FULLNESS):
        self.width = width
        self.height = height  # None: same as the width
        self.italic_angle = italic_angle
        self.nib_angle = nib_angle
        self.curve = curve
        self.fullness = fullness

    def key(self):
        """Everything outlines take from the master, for caches."""
        return (self.width, self.height, self.italic_angle, self.nib_angle, self.curve,
                self.fullness)


def master_default_width(master):
    """Default stroke width of a master (Variable Stroke settings window)."""
    try:
        return _number(master.userData.get(MASTER_WIDTH_KEY), DEFAULT_WIDTH)
    except AttributeError:
        return DEFAULT_WIDTH


def master_default_height(master):
    """Default stroke height of a master, or None to follow the width."""
    try:
        return _number(master.userData.get(MASTER_HEIGHT_KEY), None)
    except AttributeError:
        return None


def master_default_angle(master):
    """Page angle of a master's elliptical pen; zero preserves old fonts."""
    try:
        return float(master.userData.get(MASTER_ANGLE_KEY, 0.0)) % 180.0
    except (AttributeError, TypeError, ValueError):
        return 0.0


def master_curve(master):
    """How a master's strokes draw their curves: 'pen' (older fonts) or 'arc'."""
    return _curve_of(getattr(master, 'userData', None), MASTER_CURVE_KEY) or 'pen'


def master_fullness(master):
    """(outside, inside) fullness of a master's arcs in % (see ARC_KEYS)."""
    return _fullness_of(getattr(master, 'userData', None), MASTER_ARC_KEYS, DEFAULT_FULLNESS)


def master_lowercase_width(master):
    """Default stroke width of a master's lowercase glyphs, or None to follow
    the master's default width."""
    try:
        return _number(master.userData.get(MASTER_LC_WIDTH_KEY), None)
    except AttributeError:
        return None


def master_lowercase_height(master):
    """Default stroke height of a master's lowercase glyphs, or None to follow
    the master's default height."""
    try:
        return _number(master.userData.get(MASTER_LC_HEIGHT_KEY), None)
    except AttributeError:
        return None


GS_LOWERCASE = 2  # GSGlyph.case


def is_lowercase(glyph):
    """Whether a glyph takes its master's lowercase defaults."""
    if glyph is None:
        return False
    try:
        if glyph.case == GS_LOWERCASE:
            return True
    except Exception:
        pass
    try:
        return glyph.subCategory == 'Lowercase'
    except Exception:
        return False


def master_defaults(master, lowercase=False):
    if master is None:
        return StrokeDefaults()
    try:
        angle = float(master.italicAngle or 0.0)
    except (AttributeError, TypeError, ValueError):
        angle = 0.0
    width, height = master_default_width(master), master_default_height(master)
    if lowercase:
        lc_width, lc_height = master_lowercase_width(master), master_lowercase_height(master)
        width = width if lc_width is None else lc_width
        height = height if lc_height is None else lc_height
    return StrokeDefaults(width, height, angle, master_default_angle(master),
                          master_curve(master), master_fullness(master))


def layer_master(layer):
    master = None
    try:
        master = layer.master
    except Exception:
        pass
    if master is None:
        try:
            master = layer.parent.parent.masters[layer.associatedMasterId]
        except Exception:
            master = None
    return master


def layer_is_lowercase(layer):
    return is_lowercase(getattr(layer, 'parent', None))


def layer_defaults(layer):
    defaults = master_defaults(layer_master(layer), layer_is_lowercase(layer)) \
        if layer is not None else StrokeDefaults()
    if layer is not None:
        try:
            value = layer.userData.get(LAYER_NIB_ANGLE_KEY)
            if value is not None:
                defaults.nib_angle = float(value) % 180.0
        except (AttributeError, TypeError, ValueError):
            pass
    return defaults


def layer_default_width(layer):
    """Default stroke width for a layer, from its (associated) master."""
    return layer_defaults(layer).width


def _resolve(defaults, path):
    if defaults is None:
        return layer_defaults(getattr(path, 'parent', None))
    if isinstance(defaults, StrokeDefaults):
        return defaults
    return StrokeDefaults(width=_number(defaults, DEFAULT_WIDTH))  # a plain width


def has_width_override(path):
    return STROKE_WIDTH_KEY in path.attributes


def has_height_override(path):
    return STROKE_HEIGHT_KEY in path.attributes


def stroke_width(path, defaults=None):
    """The path's base width in font units: its own value, else the master default."""
    if has_width_override(path):
        return _number(path.attributes.get(STROKE_WIDTH_KEY), DEFAULT_WIDTH)
    return _resolve(defaults, path).width


def stroke_height(path, defaults=None):
    """The path's independent height: its own value, else the master's default."""
    if has_height_override(path):
        return _number(path.attributes.get(STROKE_HEIGHT_KEY), DEFAULT_WIDTH)
    defaults = _resolve(defaults, path)
    return defaults.height if defaults.height is not None else DEFAULT_WIDTH


# Node values come in pairs: `name(node)` for single reads and `name_of(data)`
# working on node_data, for code that reads whole paths.

def scale_of(data):
    return _number(data.get(SCALE_KEY, data.get(HEIGHT_SCALE_KEY)), 100.0)


def height_scale_of(data):
    return _number(data.get(HEIGHT_SCALE_KEY, data.get(SCALE_KEY)), 100.0)


def scale(node):
    """Width percent; an unset width shares the height percent."""
    return scale_of(node_data(node))


def height_scale(node):
    """Height percent; an unset height shares the width percent."""
    return height_scale_of(node_data(node))


def set_node_nib_size(node, axis, size, base_width, base_height):
    """Edit one nib axis without changing the other axis's effective size."""
    if axis == 'width':
        if HEIGHT_SCALE_KEY not in node.userData:
            node.userData[HEIGHT_SCALE_KEY] = height_scale(node)
        node.userData[SCALE_KEY] = max(1.0, round(size / base_width * 100.0, 1))
    elif axis == 'height':
        if SCALE_KEY not in node.userData:
            node.userData[SCALE_KEY] = scale(node)
        node.userData[HEIGHT_SCALE_KEY] = max(1.0, round(size / base_height * 100.0, 1))
    else:
        raise ValueError('Unknown nib axis: ' + str(axis))


def offset_of(data):
    try:
        value = float(data.get(OFFSET_KEY, 0.0))
    except (TypeError, ValueError):
        return 0.0
    return value if math.isfinite(value) else 0.0


def offset(node):
    """Where the centerline sits in the stroke at this node: -100 right .. 100 left."""
    return offset_of(node_data(node))


def rotation_of(data, default=0.0):
    try:
        return float(data.get(ROTATION_KEY, default)) % 180.0
    except (TypeError, ValueError):
        return default


def rotation(node, default=0.0):
    """Page angle of this node's ellipse axes, or its master's default."""
    return rotation_of(node_data(node), default)


def corner_on_of(data):
    return flag(data.get(CORNER_ON_KEY, CORNER_KEY in data))


def corner_on(node):
    return corner_on_of(node_data(node))


def _corner_value(data, key, default):
    try:
        value = data.get(key)
        return default if value is None else float(value)
    except (TypeError, ValueError):
        return default


def corner_radius(node):
    """Outer live-corner radius at a node, or None when its corners stay sharp."""
    data = node_data(node)
    if not corner_on_of(data):
        return None
    return max(0.0, _corner_value(data, CORNER_KEY, DEFAULT_CORNER_RADIUS))


def corner_spec_of(data):
    if not corner_on_of(data):
        return None
    outer = max(0.0, _corner_value(data, CORNER_KEY, DEFAULT_CORNER_RADIUS))
    tension = _corner_value(data, CORNER_TENSION_KEY, 100.0)
    ratio = _corner_value(data, CORNER_RATIO_KEY, 100.0)
    return {'outer': outer, 'inner': max(0.0, _corner_value(data, CORNER_INNER_KEY, outer)),
            'tension': tension,
            'inner_tension': _corner_value(data, CORNER_INNER_TENSION_KEY, tension),
            'ratio': ratio,
            'inner_ratio': _corner_value(data, CORNER_INNER_RATIO_KEY, ratio)}


def corner_spec(node):
    """The node's live corner for the outline code, or None when it is off."""
    return corner_spec_of(node_data(node))


def corner_linked(node, kind):
    """An absent second value follows the first, including in legacy files."""
    return _CORNER_PAIRS[kind][1] not in node.userData


def set_corner_linked(node, kind, linked):
    first, second = _CORNER_PAIRS[kind]
    if linked:
        if second in node.userData:
            del node.userData[second]
    elif second not in node.userData:
        spec = corner_spec(node)
        default = {'radius': DEFAULT_CORNER_RADIUS,
                   'tension': 100.0, 'ratio': 100.0}[kind]
        node.userData[second] = (spec or {}).get(
            {'radius': 'inner', 'tension': 'inner_tension', 'ratio': 'inner_ratio'}[kind],
            _corner_value(node_data(node), first, default))


def corner_side_key(node, kind, which):
    """Write the shared value while linked, or one side while independent."""
    first, second = _CORNER_PAIRS[kind]
    return second if which == 'inner' and not corner_linked(node, kind) else first


def _legacy_width(data):
    return WIDTH_KEY in data and SCALE_KEY not in data and HEIGHT_SCALE_KEY not in data


def _width_of(data, base):
    if _legacy_width(data):
        return max(1.0, _number(data.get(WIDTH_KEY), DEFAULT_WIDTH))
    return max(1.0, base * scale_of(data) / 100.0)


def width(node, path=None, base=None):
    """Effective stroke width at an on-curve node."""
    if base is None:
        base = stroke_width(path) if path is not None else DEFAULT_WIDTH
    return _width_of(node_data(node), base)


def after_data(data):
    """A node's values for the segment after its corner (see AFTER_SCALE_KEY),
    or None where the stroke goes on as before it. Whether the node has a
    corner to change at is for takes_after to say."""
    if data is None:
        return None
    width, height = data.get(AFTER_SCALE_KEY), data.get(AFTER_HEIGHT_SCALE_KEY)
    if width is None and height is None:
        return None
    after = dict(data)
    for key, value in ((SCALE_KEY, width), (HEIGHT_SCALE_KEY, height)):
        if value is not None:
            after[key] = value
        else:
            after.pop(key, None)  # shares the other percent, as a node's does
    return after


# The least turn of the centerline (cosine) that makes a plain node a corner:
# 10 degrees, where the core stops fading a corner to a smooth node.
_CORNER_TURN = math.cos(math.radians(10))


def takes_after(items, index, closed):
    """Whether the stroke can change its size at items[index] (see path_nodes):
    a bevel, a limited miter or a plain corner. Not at the ends of an open
    path, nor where a plain node goes straight or smoothly on: the edges
    would have to jump there."""
    count = len(items)
    if not closed and not (any(item[1] != OFFCURVE for item in items[:index]) and
                           any(item[1] != OFFCURVE for item in items[index+1:])):
        return False
    if join_of(items[index][3]):
        return True
    x, y = items[index][2]
    ways = []
    for step in (-1, 1):
        # Past a handle that lies on its node, to the next point that does not.
        for k in range(1, count):
            other = index + step * k
            if not closed and not 0 <= other < count:
                break
            point = items[other % count][2]
            way = (step * (point[0] - x), step * (point[1] - y))
            size = math.hypot(*way)
            if size > 1e-6:
                ways.append((way[0] / size, way[1] / size))
                break
    return len(ways) == 2 and \
        ways[0][0] * ways[1][0] + ways[0][1] * ways[1][1] < _CORNER_TURN


def nib_of(data, base_width, base_height, default_angle):
    w = _width_of(data, base_width)
    h = w * base_height / base_width if _legacy_width(data) else \
        base_height * height_scale_of(data) / 100.0
    return (w, max(1.0, h), offset_of(data) / 100.0, rotation_of(data, default_angle))


def node_nib(node, path, base_width, base_height, default_angle=None):
    """(width, height, offset fraction, rotation) at an on-curve node."""
    if default_angle is None:
        default_angle = layer_defaults(getattr(path, 'parent', None)).nib_angle
    return nib_of(node_data(node), base_width, base_height, default_angle)


def migrate_path(path):
    """Turn legacy absolute node widths into path width + node percentages."""
    legacy = [(node, data) for node, _, _, data in path_nodes(path)
              if data is not None and _legacy_width(data)]
    if not legacy:
        return False
    widths = [_number(data.get(WIDTH_KEY), DEFAULT_WIDTH) for _, data in legacy]
    legacy = [node for node, _ in legacy]
    if STROKE_WIDTH_KEY not in path.attributes:
        path.attributes[STROKE_WIDTH_KEY] = max(widths)
    base = stroke_width(path)
    for node, value in zip(legacy, widths):
        node.userData[SCALE_KEY] = round(value / base * 100.0, 2)
    for node in path.nodes:
        if WIDTH_KEY in node.userData:
            del node.userData[WIDTH_KEY]
    return True


def xy(node):
    position = node.position
    return (float(position.x), float(position.y))


def segments_for_path(path, defaults=None, items=None):
    """Centerline segments with a (width, height, offset) nib at each end.
    `items` is the path's path_nodes, when the caller has read them already."""
    items = path_nodes(path) if items is None else items
    first = next((i for i, item in enumerate(items) if item[1] != OFFCURVE), None)
    if first is None:
        return []
    defaults = _resolve(defaults, path)
    base_width = stroke_width(path, defaults)
    base_height = stroke_height(path, defaults)
    # (type, point, nib, nib after): every on-curve nib once, though it ends
    # one segment and starts the next; a corner may start the next thicker or
    # thinner (see after_data).
    entries = []
    for index, (_, kind, point, data) in enumerate(items):
        nib = None if data is None else nib_of(data, base_width, base_height,
                                               defaults.nib_angle)
        after = after_data(data)
        if after is not None and not takes_after(items, index, bool(path.closed)):
            after = None
        entries.append((kind, point, nib, nib if after is None else
                        nib_of(after, base_width, base_height, defaults.nib_angle)))
    if path.closed:
        entries = entries[first:] + entries[:first]
        run = entries[1:] + [entries[0]]
    else:
        entries = entries[first:]
        run = entries[1:]
    start = entries[0]
    controls = []
    result = []
    for entry in run:
        if entry[0] == OFFCURVE:
            controls.append(entry[1])
            continue
        if len(controls) == 0:
            result.append(('line', (start[1], entry[1]), start[3], entry[2]))
        elif len(controls) == 2 and entry[0] == CURVE:
            result.append(('cubic', (start[1], controls[0], controls[1], entry[1]),
                           start[3], entry[2]))
        else:
            raise ValueError('Only line and cubic path segments are supported')
        start = entry
        controls = []
    if controls:
        raise ValueError('Path ends with loose off-curve handles')
    return result


_OUTSIDE = object()  # beyond the ends of an open path (see _find_section)


def _find_section(data, anchor_ids, count, closed):
    """(segment, reversed) of a saved section among the path's anchors, or None.

    A reversed path finds the section with its two anchors swapped. Joining two
    strokes keeps one node where their ends met, so a section next to that end
    may have lost the anchor there; the anchor on its other side, saved with
    it, then tells which neighbour of the remaining anchor it now runs to."""
    total = len(anchor_ids)

    def at(index):
        if closed:
            return anchor_ids[index % total]
        return anchor_ids[index] if 0 <= index < total else _OUTSIDE
    start_id, end_id = data.get('anchorStart'), data.get('anchorEnd')
    for index in range(count):
        if (at(index), at(index+1)) == (start_id, end_id):
            return index, False
        if (at(index), at(index+1)) == (end_id, start_id):
            return index, True
    for found, lost, sign, open_key, outer_key in (
            (start_id, end_id, 1, 'endOpen', 'anchorBefore'),
            (end_id, start_id, -1, 'startOpen', 'anchorAfter')):
        if not data.get(open_key) or lost in anchor_ids or found not in anchor_ids:
            continue
        index = anchor_ids.index(found)
        outer = data.get(outer_key) or _OUTSIDE
        for step in (1, -1):
            if at(index-step) != outer or at(index+step) is _OUTSIDE:
                continue
            segment = (index if step == 1 else index-1) % total
            if 0 <= segment < count:
                return segment, step != sign
    return None


def _flip_sides(values):
    return {'left': values['right'], 'right': values['left']}


def _layer_of(path):
    try:
        return path.parent
    except AttributeError:
        return None


_BOOKKEEPING = [0]  # writes made under _without_undo (see virtual_nodes)


@contextlib.contextmanager
def _without_undo(layer):
    """Bookkeeping written while drawing (anchor ids, the layer's copies of the
    sections) must not become undo steps: undoing one would only have it
    written again by the next redraw, and undo would never get past it."""
    try:
        manager = layer.parent.undoManager()
    except Exception:
        manager = None
    if manager is not None:
        manager.disableUndoRegistration()
    _BOOKKEEPING[0] += 1
    try:
        yield
    finally:
        if manager is not None:
            manager.enableUndoRegistration()


@contextlib.contextmanager
def undo_disabled(*owners):
    """No undo steps while working on copies: Glyphs records an edit of a
    copied layer or font in the undo history of the font the copy came from
    (or nowhere), and the history does not keep the copy alive. Undoing
    such a step once the copy is gone makes Glyphs crash. `owners` are the
    glyphs (or anything with undoManager()) whose undo managers to hold."""
    managers = []
    for owner in owners:
        try:
            manager = owner.undoManager() if owner is not None else None
        except Exception:
            manager = None
        if manager is not None and all(manager is not other for other in managers):
            managers.append(manager)
    # Unwind previously acquired managers even if a later one raises.
    with contextlib.ExitStack() as stack:
        for manager in managers:
            manager.disableUndoRegistration()
            stack.callback(manager.enableUndoRegistration)
        yield


def _kept_store(layer):
    """The layer's own object holding the kept sections (see _kept_sections)."""
    try:
        return layer.userData.get(VIRTUAL_STORE_KEY) if layer is not None else None
    except (AttributeError, TypeError):
        return None


def _kept_sections(layer, store=None):
    """{path id: JSON of its sections} kept on a layer (see virtual_nodes)."""
    if store is None:
        store = _kept_store(layer)
    try:
        return {str(key): str(value) for key, value in dict(store or {}).items()}
    except (AttributeError, TypeError, ValueError):
        return None


_PARSED_SECTIONS = collections.OrderedDict()  # kept JSON -> [(entry, start, end)]


def _parsed_sections(text):
    """Entries of one path's kept JSON, parsed once: every redraw of every path
    looks through the copies of all the layer's other paths."""
    parsed = _PARSED_SECTIONS.get(text)
    if parsed is None:
        try:
            parsed = [(dict(entry), entry.get('anchorStart'), entry.get('anchorEnd'))
                      for entry in json.loads(text)]
        except (TypeError, ValueError, AttributeError):
            parsed = []
        with _CACHE_LOCK:
            _PARSED_SECTIONS[text] = parsed
            while len(_PARSED_SECTIONS) > _CACHE_SIZE:
                _PARSED_SECTIONS.popitem(last=False)
    return parsed


def _joined_sections(path, layer, kept, owner, anchor_ids):
    """Sections kept for strokes joined into this path: those of a path id no
    path on the layer has any more, on a segment with one of this path's anchors."""
    anchors = set(anchor_id for anchor_id in anchor_ids if anchor_id)
    found = {}
    for key, text in kept.items():
        if key == owner:
            continue
        entries = [dict(entry) for entry, start, end in _parsed_sections(text)
                   if start in anchors or end in anchors]
        if entries:
            found[key] = entries
    if found:
        try:
            alive = set(str(other.attributes.get(VIRTUAL_OWNER_KEY))
                        for other in layer.paths if other is not path)
        except (AttributeError, TypeError):
            return {}
        found = {key: entries for key, entries in found.items() if key not in alive}
    return found


# Results of virtual_nodes by what they were read from: every redraw asks
# for each stroke's sections, also on the copies Glyphs prepares for every
# preview, and turning the stored values into Python (the path's attributes,
# the layer's kept copies) and normalizing them costs more than the outline
# it then finds cached. Their description, built by Foundation in one call,
# tells whether they changed.
_VIRTUAL_RESULTS = collections.OrderedDict()


def virtual_nodes(path, segment_count=None, items=None):
    """Normalized sections, following their original segment across node edits.

    The path's attributes hold the sections. When Glyphs joins two strokes only
    one path keeps its attributes, so the layer also keeps each path's sections
    by path id; a path takes over those of a path id gone from the layer whose
    anchor nodes it now has. (Not on the nodes: Glyphs writes node userData into
    a fixed-size buffer.)"""
    try:
        raw = path.attributes.get(VIRTUAL_KEY) or []
        owner = path.attributes.get(VIRTUAL_OWNER_KEY)
    except (AttributeError, TypeError):
        return []
    owner = str(owner) if owner else None
    if not raw and items is None:
        return []
    items = path_nodes(path) if items is None else items
    closed = bool(path.closed)
    on_curve_items = _on_curve(items, closed)
    anchor_ids = [item[3].get(VIRTUAL_ANCHOR_KEY) for item in on_curve_items]
    layer = _layer_of(path)
    if not raw and not any(anchor_ids):
        return []
    store = _kept_store(layer)
    key = (_described(raw), _described(store), owner, tuple(anchor_ids), segment_count,
           closed)
    cached = _VIRTUAL_RESULTS.get(key)
    if cached is not None:
        if PROFILE.enabled:
            PROFILE.add('    virtual nodes: reused', 0.0)
        return [dict(spec) for spec in cached]
    writes = _BOOKKEEPING[0]
    result = _virtual_nodes(path, raw, owner, items, closed, on_curve_items, anchor_ids,
                            layer, _kept_sections(layer, store), segment_count)
    if _BOOKKEEPING[0] != writes:
        # It bound anchors or kept a copy: the same values on another path
        # (a duplicate) need that too, so only a quiet read is reused.
        return result
    with _CACHE_LOCK:
        _VIRTUAL_RESULTS[key] = [dict(spec) for spec in result]
        while len(_VIRTUAL_RESULTS) > _CACHE_SIZE:
            _VIRTUAL_RESULTS.popitem(last=False)
    return result


def _described(value):
    """Text that changes with a stored value's contents (see _VIRTUAL_RESULTS)."""
    if value is None:
        return None
    try:
        return str(value.description())
    except AttributeError:  # a Python value (tests, values set in this session)
        return repr(value)


def _virtual_nodes(path, raw, owner, items, closed, on_curve_items, anchor_ids, layer, kept,
                   segment_count):
    saved = list(raw)
    changed = False
    adopted = set()
    joined = _joined_sections(path, layer, kept, owner, anchor_ids) if kept else {}
    if joined:
        known = set()
        for item in raw:
            try:
                known.add(str(dict(item).get('id', '')))
            except (TypeError, ValueError):
                continue
        for entries in joined.values():
            for entry in entries:
                if str(entry.get('id', '')) not in known:
                    known.add(str(entry.get('id', '')))
                    adopted.add(len(saved))
                    saved.append(entry)
                    changed = True
    if not saved:
        if kept and owner in kept:  # every section was deleted
            _keep_sections(path, layer, kept, owner, [], joined)
        return []
    if not owner:
        owner = uuid.uuid4().hex
        with _without_undo(layer):
            path.attributes[VIRTUAL_OWNER_KEY] = owner
    count = len(segments_for_path(path)) if segment_count is None else segment_count
    on_curve = [item[0] for item in on_curve_items]
    pairs = [(on_curve[i], on_curve[(i+1) % len(on_curve)]) for i in range(count)] \
        if len(on_curve) >= count + (0 if closed else 1) and on_curve else []
    result = []
    for raw_index, item in enumerate(saved):
        try:
            data = dict(item)
            segment, t = int(data['segment']), float(data['t'])
            if not (0.005 <= t <= 0.995 and math.isfinite(t)):
                continue
            reverse = False
            start_id, end_id = data.get('anchorStart'), data.get('anchorEnd')
            if start_id and end_id:
                match = _find_section(data, anchor_ids, count, closed) if pairs else None
                if match:
                    segment, reverse = match
                elif (raw_index in adopted or start_id in anchor_ids or
                      end_id in anchor_ids or data.get('anchorCount') != count):
                    # Its original segment was removed or split. Keep the saved
                    # entry so undo can restore the virtual node with the path.
                    continue
            elif raw_index in adopted:
                continue
            if not 0 <= segment < count:
                continue
            mode = data.get('mode', 'continuous')
            side = data.get('side', 'both')
            direction = data.get('direction', 'normal')
            if mode not in VIRTUAL_MODES or side not in ('left', 'right', 'both') \
                    or direction not in ('normal', 'horizontal', 'vertical', 'angle'):
                continue
            end_segment = end_t = None
            if mode == 'section':
                end_t = float(data['endT'])
                if not (0.005 <= end_t <= 0.995 and math.isfinite(end_t)):
                    continue
                span = int(data.get('endSegment', data['segment'])) - int(data['segment'])
                found = _find_section({'anchorStart': data.get('endAnchorStart'),
                                       'anchorEnd': data.get('endAnchorEnd')},
                                      anchor_ids, count, closed) \
                    if pairs and data.get('endAnchorStart') and data.get('endAnchorEnd') \
                    else None
                if found:
                    end_segment = found[0]
                    if found[1] != reverse:  # one end reversed, the other not
                        continue
                elif pairs and data.get('endAnchorEnd') and (
                        data.get('endAnchorStart') in anchor_ids or
                        data['endAnchorEnd'] in anchor_ids or
                        data.get('anchorCount') != count):
                    continue  # its end's segment was removed (kept for undo)
                else:
                    end_segment = segment - span if reverse else segment + span
                    end_segment = end_segment % count if closed else \
                        max(0, min(count-1, end_segment))
            before = dict(data.get('before') or {})
            after = dict(data.get('after') or before)
            for values in (before, after):
                for key in ('left', 'right'):
                    value = float(values.get(key, 100.0))
                    if not (0 < value < 10000 and math.isfinite(value)):
                        raise ValueError('Invalid virtual width')
                    values[key] = value
            angle = float(data.get('angle', 0.0))
            if not math.isfinite(angle):
                continue
            if reverse:  # the path now runs the other way along this segment
                t = 1.0-t
                side = {'left': 'right', 'right': 'left'}.get(side, side)
                before, after = (_flip_sides(after), _flip_sides(before)) \
                    if mode in ('step', 'whole') \
                    else (_flip_sides(before), _flip_sides(after))
                if mode == 'section':  # its end comes first now
                    segment, t, end_segment, end_t = end_segment, 1.0-end_t, segment, t
            if mode == 'section':
                if not closed and (end_segment, end_t) < (segment, t):
                    segment, t, end_segment, end_t = end_segment, end_t, segment, t
                if end_segment == segment and abs(end_t-t) < 0.002:
                    continue
                after = dict(before)
            spec = {'id': str(data.get('id', '')), 'segment': segment, 't': t,
                    'mode': mode, 'side': side, 'direction': direction,
                    'angle': angle, 'linked': flag(data.get('linked', True)),
                    'before': before, 'after': after,
                    'anchorStart': start_id, 'anchorEnd': end_id, 'anchorCount': count}
            if mode == 'section':
                spec.update(endSegment=end_segment, endT=end_t,
                            endAnchorStart=data.get('endAnchorStart'),
                            endAnchorEnd=data.get('endAnchorEnd'))
            if pairs:
                last = len(on_curve)-1
                neighbours = (segment-1, segment, segment+1, segment+2)
                if mode == 'section':
                    neighbours += (end_segment, end_segment+1)
                if not closed:
                    neighbours = tuple(i for i in neighbours if 0 <= i <= last)
                for index in neighbours:
                    index %= len(on_curve)
                    if not anchor_ids[index]:
                        anchor_ids[index] = uuid.uuid4().hex
                        with _without_undo(layer):
                            on_curve[index].userData[VIRTUAL_ANCHOR_KEY] = anchor_ids[index]
                first, second = segment, (segment+1) % len(on_curve)
                spec.update(anchorStart=anchor_ids[first], anchorEnd=anchor_ids[second],
                            startOpen=not closed and first == 0,
                            endOpen=not closed and second == last,
                            anchorBefore=anchor_ids[(first-1) % len(on_curve)]
                            if closed or first > 0 else None,
                            anchorAfter=anchor_ids[(second+1) % len(on_curve)]
                            if closed or second < last else None)
                if mode == 'section':
                    spec.update(endAnchorStart=anchor_ids[end_segment],
                                endAnchorEnd=anchor_ids[(end_segment+1) % len(on_curve)])
                if reverse or raw_index in adopted or any(
                        data.get(key) != spec.get(key) for key in (
                            'segment', 'anchorStart', 'anchorEnd', 'anchorCount',
                            'startOpen', 'endOpen', 'anchorBefore', 'anchorAfter',
                            'endSegment', 'endT', 'endAnchorStart', 'endAnchorEnd')):
                    saved[raw_index] = dict(spec)
                    changed = True
            result.append(spec)
        except (TypeError, ValueError, KeyError):
            continue
    if changed:
        with _without_undo(layer):
            path.attributes[VIRTUAL_KEY] = saved
    if pairs and layer is not None:
        _keep_sections(path, layer, kept, owner, result, joined)
    return sorted(result, key=lambda spec: (spec['segment'], spec['t'], spec['id']))


def _keep_sections(path, layer, kept, owner, specs, joined):
    """Save a path's sections on its layer, dropping those of joined paths."""
    kept = dict((_kept_sections(layer) if kept is None else kept) or {})
    updated = dict(kept)
    for key in joined:
        updated.pop(key, None)
    text = json.dumps(sorted(specs, key=lambda spec: spec['id']),
                      sort_keys=True) if specs else None
    if text is not None and kept.get(owner) not in (None, text):
        # A pasted or duplicated stroke carries the id of the one it was copied
        # from; sharing it, the two would overwrite each other's copy forever.
        try:
            shared = any(other is not path and
                         str(other.attributes.get(VIRTUAL_OWNER_KEY)) == owner
                         for other in layer.paths)
        except (AttributeError, TypeError):
            shared = False
        if shared:
            owner = uuid.uuid4().hex
            with _without_undo(layer):
                path.attributes[VIRTUAL_OWNER_KEY] = owner
    if text is not None:
        updated[owner] = text
    else:
        updated.pop(owner, None)
    if updated == kept:
        return
    try:
        with _without_undo(layer):
            if updated:
                layer.userData[VIRTUAL_STORE_KEY] = updated
            else:
                _pop(layer.userData, VIRTUAL_STORE_KEY)
    except (AttributeError, TypeError):
        pass


def virtual_point(segment, t):
    kind, pts = segment[:2]
    if kind == 'line':
        return (pts[0][0]*(1-t)+pts[1][0]*t, pts[0][1]*(1-t)+pts[1][1]*t)
    from variable_stroke_core import cubic
    return cubic(*pts, t)


def _split_segment(kind, pts, t):
    if kind == 'line':
        middle = virtual_point((kind, pts), t)
        return (pts[0], middle), (middle, pts[1])
    from variable_stroke_core import add, mul
    a, b, c = (add(mul(pts[i], 1-t), mul(pts[i+1], t)) for i in range(3))
    d, e = add(mul(a, 1-t), mul(b, t)), add(mul(b, 1-t), mul(c, t))
    middle = add(mul(d, 1-t), mul(e, t))
    return (pts[0], a, d, middle), (middle, e, c, pts[3])


def _virtual_section_angle(spec, tangent):
    direction = spec['direction']
    if direction == 'normal':
        return 0.0
    target = 0.0 if direction == 'horizontal' else 90.0 if direction == 'vertical' \
        else spec['angle']
    normal_angle = math.degrees(math.atan2(tangent[0], -tangent[1]))
    delta = (target-normal_angle+90.0) % 180.0-90.0
    return delta if abs(math.cos(math.radians(delta))) >= 0.25 else None


def _virtual_nib(base, percentages, section_angle):
    w, h, o, angle = base[:4]
    left = (1+o)*percentages['left']/100.0
    right = (1-o)*percentages['right']/100.0
    total = left+right
    if total <= 0.0001:
        raise ValueError('Virtual section reverses the outline')
    return (w*total/2.0, h*total/2.0, (left-right)/total, angle, section_angle)


_FULL = {'left': 100.0, 'right': 100.0}


def _side_factors(spec, values):
    """(left, right) factors of a spec's percentages, 1 on a side it leaves alone."""
    return tuple(values[side]/100.0 if spec['side'] in (side, 'both') else 1.0
                 for side in ('left', 'right'))


def _virtual_scale(specs, closed):
    """Factor (left, right) at a position (segment, t) from the nodes that scale
    everything after or before them, or a section of the stroke."""
    reach = []
    for spec in specs:
        start = (spec['segment'], spec['t'])
        if spec['mode'] == 'whole' and not closed:
            reach.append((lambda at, start=start: at > start,
                          _side_factors(spec, spec['after'])))
            reach.append((lambda at, start=start: at < start,
                          _side_factors(spec, spec['before'])))
        elif spec['mode'] == 'section':
            end = (spec['endSegment'], spec['endT'])
            if start < end:
                inside = (lambda at, start=start, end=end: start < at < end)
            else:  # around the start node of a closed path
                inside = (lambda at, start=start, end=end: at > start or at < end)
            reach.append((inside, _side_factors(spec, spec['before'])))

    def scale(segment, t):
        left = right = 1.0
        for inside, (l, r) in reach:
            if inside((segment, t)):
                left, right = left*l, right*r
        return left, right
    return scale


def _virtual_events(segments, specs, closed=False):
    """The cuts virtual nodes make in a stroke, in path order, with the nibs on
    both sides of each. A section makes two cuts (roles 'start' and 'end');
    the others one, with their mode as role ('step' for a whole step on a closed
    path, which has no ends to scale up to)."""
    from variable_stroke_core import _nib, _derivative, unit
    scale = _virtual_scale(specs, closed)
    events = []
    for spec in specs:
        role = spec['mode']
        if closed and role == 'whole':
            role = 'step'
        if role == 'section':
            events.append((spec['segment'], spec['t'], spec, 'start'))
            events.append((spec['endSegment'], spec['endT'], spec, 'end'))
        else:
            events.append((spec['segment'], spec['t'], spec, role))
    result = []
    for segment, t, spec, role in sorted(events, key=lambda item: item[:2]):
        kind, pts, e0, e1 = segments[segment][:4]
        base0, base1 = _nib(e0), _nib(e1)
        values = [base0[j]*(1-t)+base1[j]*t for j in range(3)]
        turn = (base1[3]-base0[3]+90.0) % 180.0-90.0
        base = tuple(values + [base0[3]+turn*t])
        tangent = unit(_derivative(kind, pts, t))
        axis = _virtual_section_angle(spec, tangent)
        if axis is None:
            axis = 0.0  # defensive fallback for an invalid saved direction
        local = spec.get('endScale' if role == 'end' else 'scale', 1.0)
        before_scale, after_scale = scale(segment, t-1e-9), scale(segment, t+1e-9)

        def nib(values, factors):
            return _virtual_nib(base, {side: values[side]*factor*local for side, factor
                                       in zip(('left', 'right'), factors)}, axis)
        before = nib(_FULL if role in ('whole', 'start', 'end') else spec['before'],
                     before_scale)
        after = nib(spec['after'] if role == 'step' else
                    spec['before'] if role == 'continuous' else _FULL, after_scale)
        result.append({'segment': segment, 't': t, 'spec': spec, 'role': role,
                       'base': nib(_FULL, before_scale), 'axis': axis,
                       'tangent': tangent, 'before': before, 'after': after})
    return result, scale


def _scaled_nib(nib, factors):
    if factors == (1.0, 1.0):
        return nib
    from variable_stroke_core import _nib
    base = _nib(nib)
    return _virtual_nib(base, {'left': 100.0*factors[0], 'right': 100.0*factors[1]},
                        base[4])


def expanded_virtual_segments(segments, specs, corners=None, closed=False):
    """Split source segments without changing the Glyphs path; return pieces,
    step breaks, expanded corner list, and original-node index for each vertex."""
    events, scale = _virtual_events(segments, specs, closed)
    by_segment = collections.defaultdict(list)
    for event in events:
        by_segment[event['segment']].append(event)
    result = []
    breaks = {'left': set(), 'right': set()}
    smooths, expanded_corners, node_map = set(), [], []
    for index, segment in enumerate(segments):
        kind, pts, e0, e1 = segment[:4]
        modulation = segment[4] if len(segment) > 4 else None
        if modulation is not None:
            table = _stroke_length_tables([segment])[0][0]

            def progress_at(t, table=table, modulation=modulation):
                share = _length_at(table, t)/table[-1] if table[-1] > 1e-9 else t
                return modulation[1] + (modulation[2]-modulation[1])*share

        def piece(points, nib0, nib1, t0, t1):
            if modulation is None:
                return (kind, points, nib0, nib1)
            return (kind, points, nib0, nib1,
                    (modulation[0], progress_at(t0), progress_at(t1)))
        current_pts, start_t = pts, 0.0
        current_nib = _scaled_nib(e0, scale(index, 0.0))
        for event in by_segment[index]:
            t = event['t']
            if t <= start_t + 0.001:
                continue
            first, current_pts = _split_segment(kind, current_pts,
                                                 (t-start_t)/(1-start_t))
            result.append(piece(first, current_nib, event['before'], start_t, t))
            expanded_corners.append(corners[index] if corners and start_t == 0 else None)
            node_map.append(index if start_t == 0 else None)
            if event['role'] != 'continuous':
                for side in ('left', 'right'):
                    if event['spec']['side'] in (side, 'both'):
                        breaks[side].add(len(result)-1)
            else:
                smooths.add(len(result)-1)
            current_nib, start_t = event['after'], t
        result.append(piece(current_pts, current_nib, _scaled_nib(e1, scale(index, 1.0)),
                            start_t, 1.0))
        expanded_corners.append(corners[index] if corners and start_t == 0 else None)
        node_map.append(index if start_t == 0 else None)
    if not closed:
        expanded_corners.append(corners[-1] if corners else None)
        node_map.append(len(segments))
    return result, breaks, smooths, expanded_corners, node_map


# Width profiles ------------------------------------------------------------
# A font's profiles are read from its userData once and kept here by font, as
# outlines are computed for every redraw. set_profiles() writes and refreshes.
_PROFILE_LIBRARIES = {}
# Every profile seen, by id (uuids, unique across fonts): instances and other
# interpolated layers belong to glyph copies that cannot reach their font.
_PROFILES_BY_ID = {}
_PROFILE_SEARCHED = set()  # ids looked for in every open font without success


def _font_key(font):
    try:
        import objc
        return objc.pyobjc_id(font)
    except Exception:
        return id(font)


def font_of(item):
    """The font a path, layer or glyph belongs to, or None."""
    for _ in range(4):
        if item is None:
            return None
        if hasattr(item, 'glyphs') and hasattr(item, 'masters'):
            return item
        item = getattr(item, 'parent', None)
    return None


def _plain(value):
    """Plist data from Glyphs (NSDictionary, NSArray, NSNumber) as plain Python."""
    if isinstance(value, str):
        return str(value)
    if hasattr(value, 'keys'):
        return {str(key): _plain(value[key]) for key in value.keys()}
    if isinstance(value, (list, tuple)) or hasattr(value, 'count') and \
            hasattr(value, 'objectAtIndex_'):
        return [_plain(item) for item in value]
    return value


def profiles(font):
    """{id: profile} of the font's width profiles (see width_profile)."""
    if font is None:
        return {}
    key = _font_key(font)
    library = _PROFILE_LIBRARIES.get(key)
    if library is None:
        library = {}
        try:
            raw = font.userData.get(FONT_PROFILES_KEY)
        except Exception:
            raw = None
        for profile_id, data in (_plain(raw) or {}).items():
            profile = width_profile.normalize(data)
            if profile is not None:
                library[str(profile_id)] = profile
        _PROFILE_LIBRARIES[key] = library
        _PROFILES_BY_ID.update(library)
    return library


def _saved_profile(profile):
    data = {'name': profile['name'], 'points': [list(point) for point in profile['points']]}
    if profile.get('divisions') is not None:
        data['divisions'] = profile['divisions']
    return data


def set_profiles(font, library):
    """Save the font's width profiles {id: profile}."""
    library = {str(key): width_profile.normalize(value) for key, value in library.items()}
    for removed in set(profiles(font)) - set(library):
        _PROFILES_BY_ID.pop(removed, None)
    font.userData[FONT_PROFILES_KEY] = {key: _saved_profile(value)
                                        for key, value in library.items()}
    _PROFILE_LIBRARIES[_font_key(font)] = library
    _PROFILES_BY_ID.update(library)
    _PROFILE_SEARCHED.clear()


def preview_profile(font, pid, profile):
    """Draw strokes with `profile` as `pid` until set_profiles or forget_profiles,
    without saving it (an editor drag in progress)."""
    library = dict(profiles(font))
    library[str(pid)] = width_profile.normalize(profile)
    _PROFILE_LIBRARIES[_font_key(font)] = library
    _PROFILES_BY_ID[str(pid)] = library[str(pid)]


def forget_profiles(font=None):
    if font is None:
        _PROFILE_LIBRARIES.clear()
        _PROFILES_BY_ID.clear()
    else:
        _PROFILE_LIBRARIES.pop(_font_key(font), None)
    _PROFILE_SEARCHED.clear()


def _profile_anywhere(pid):
    """A profile by id when the path's own font is out of reach."""
    profile = _PROFILES_BY_ID.get(pid)
    if profile is not None or pid in _PROFILE_SEARCHED:
        return profile
    try:
        from GlyphsApp import Glyphs
        fonts = list(Glyphs.fonts)
    except Exception:
        fonts = []
    for font in fonts:
        profiles(font)
    profile = _PROFILES_BY_ID.get(pid)
    if profile is None:
        _PROFILE_SEARCHED.add(pid)
    return profile


def profile_id(path):
    try:
        value = path.attributes.get(PROFILE_KEY)
    except (AttributeError, TypeError):
        return None
    return str(value) if value else None


def path_profile(path):
    """The width profile a stroke uses, or None. A profile id the font does not
    know (deleted) means none; the id stays so undo can bring it back."""
    pid = profile_id(path)
    if pid is None:
        return None
    try:
        data = path.attributes.get(PROFILE_DATA_KEY)
    except (AttributeError, TypeError):
        data = None
    if data:
        return width_profile.normalize(_plain(data))
    # Instances belong to glyph copies or interpolated fonts that may not reach
    # (or carry) the font's profiles: look the id up among all of them.
    font = font_of(path)
    profile = profiles(font).get(pid) if font is not None else None
    return profile if profile is not None else _profile_anywhere(pid)


def profile_name(path):
    profile = path_profile(path)
    return None if profile is None else (profile['name'] or '?')


def profile_users(font, pid):
    """Layers of the font with a stroke using profile `pid`."""
    result = []
    for glyph in list(font.glyphs):
        if not glyph_enabled(glyph):
            continue
        for layer in list(glyph.layers):
            if any(profile_id(path) == pid for path in list(layer.paths)):
                result.append(layer)
    return result


def profile_node_factors(path, items=None):
    """{index in path_nodes: thickness factor} of a stroke's on-curve nodes from
    its width profile (1.0 everywhere without one)."""
    items = path_nodes(path) if items is None else items
    on_curve = [index for index, item in enumerate(items) if item[1] != OFFCURVE]
    profile = path_profile(path)
    if profile is None:
        return {index: 1.0 for index in on_curve}
    segments = segments_for_path(path, items=items)
    if not segments:
        return {index: 1.0 for index in on_curve}
    _, totals = _stroke_length_tables(segments)
    closed = bool(path.closed)
    first = on_curve[0]
    ordered = on_curve[on_curve.index(first):]  # segments_for_path starts here
    result = {}
    for position, index in enumerate(ordered):
        progress = totals[position]/totals[-1] if totals[-1] > 1e-9 else \
            position/float(max(1, len(segments)))
        result[index] = width_profile.evaluate(profile, progress*100.0) / 100.0
    if closed and ordered:
        result[ordered[0]] = width_profile.evaluate(profile, 0.0) / 100.0
    return result


def apply_profile(segments, specs, profile, closed=False):
    """Bake a width profile into centerline segments and virtual specs.

    The profile is a factor over the stroke's length. Each node's nib is scaled
    by its value there, and every segment gets the same number of smooth
    sections (width_profile.divisions), placed evenly along its length, that
    carry the profile between nodes. The count depends on the profile alone, so
    masters keep compatible outlines whatever their segment lengths. Virtual
    nodes' percentages are relative to the straight blend of their segment's end
    nibs, so theirs and the new sections' are corrected for that blend.
    """
    if profile is None or not segments:
        return segments, specs
    tables, totals = _stroke_length_tables(segments)
    total = totals[-1]
    count = len(segments)

    def progress(index, distance):
        if total < 1e-9:
            return (index + (distance/tables[index][-1] if tables[index][-1] > 1e-9 else 0.0)) \
                / float(count)
        return (totals[index] + distance) / total

    def factor(value):
        return width_profile.evaluate(profile, value*100.0) / 100.0

    ends = [(factor(progress(index, 0.0)), factor(progress(index, tables[index][-1])))
            for index in range(count)]

    def scaled(nib, value):
        nib = tuple(nib) if isinstance(nib, (tuple, list)) else (nib,)
        width = nib[0] * value
        height = (nib[1] if len(nib) > 1 and nib[1] is not None else nib[0]) * value
        return (width, height) + nib[2:]

    flat = width_profile.is_flat(profile)
    key = tuple(tuple(point) for point in profile['points'])
    result = []
    for index, (kind, pts, e0, e1) in enumerate(segments):
        if kind == 'line' and not flat:
            # The profile bends a straight stroke's edges: fit them as curves.
            kind, pts = 'cubic', (pts[0], add(mul(pts[0], 2/3.0), mul(pts[1], 1/3.0)),
                                  add(mul(pts[0], 1/3.0), mul(pts[1], 2/3.0)), pts[1])
        segment = (kind, pts, scaled(e0, ends[index][0]), scaled(e1, ends[index][1]))
        if not flat:
            segment += ((key, progress(index, 0.0), progress(index, tables[index][-1])),)
        result.append(segment)

    def ratio(index, t):
        f0, f1 = ends[index]
        base = f0*(1-t) + f1*t
        return factor(progress(index, _length_at(tables[index], t))) / max(base, 1e-9)

    corrected = []
    for spec in specs:
        # A node that scales the stroke beyond itself keeps its percentages.
        spec = dict(spec, scale=spec.get('scale', 1.0)*ratio(spec['segment'], spec['t']))
        if spec['mode'] == 'section':
            spec['endScale'] = spec.get('endScale', 1.0)*ratio(spec['endSegment'],
                                                               spec['endT'])
        corrected.append(spec)
    sections = width_profile.divisions(profile)
    taken = collections.defaultdict(list)
    for spec in specs:
        taken[spec['segment']].append(spec['t'])
        if spec['mode'] == 'section':
            taken[spec['endSegment']].append(spec['endT'])
    for index in range(count):
        length = tables[index][-1]
        for j in range(1, sections+1):
            t = _t_at_length(tables[index], length*j/float(sections+1)) if length > 1e-9 \
                else j/float(sections+1)
            t = max(0.006, min(0.994, t))
            for other in taken[index]:  # a virtual node there would swallow it
                if abs(other - t) < 0.003:
                    t = other + (0.003 if t >= other else -0.003)
            percent = 100.0 * ratio(index, t)
            corrected.append({
                'id': '~profile-%d-%d' % (index, j), 'segment': index, 't': t,
                'mode': 'continuous', 'side': 'both', 'direction': 'normal',
                'angle': 0.0, 'linked': True,
                'before': {'left': percent, 'right': percent},
                'after': {'left': percent, 'right': percent}})
    corrected.sort(key=lambda spec: (spec['segment'], spec['t'], spec['id']))
    return result, corrected


def virtual_widgets(path, defaults=None, items=None):
    """Canvas positions for virtual sections, using the same nibs as expansion.

    A section has two widgets, at its start and end; their 'before' and 'after'
    edges are both those of the stretch it scales."""
    from variable_stroke_core import nib_edges, normal
    try:
        if not path.attributes.get(VIRTUAL_KEY):
            return []  # (sections of a joined stroke are taken over by the outline)
    except (AttributeError, TypeError):
        return []
    items = path_nodes(path) if items is None else items
    segments = segments_for_path(path, defaults, items)
    specs = virtual_nodes(path, len(segments), items)
    if not specs:
        return []
    # A width profile scales the stroke around each virtual node: its 100 % is
    # the profiled width there (see apply_profile).
    segments, profiled = apply_profile(segments, specs, path_profile(path), bool(path.closed))
    originals = {spec['id']: spec for spec in specs}
    events, _ = _virtual_events(segments, profiled, bool(path.closed))
    widgets = []
    for event in events:
        spec = originals.get(event['spec']['id'])
        if spec is None:  # a profile's own section
            continue
        kind, pts = segments[event['segment']][:2]
        center = virtual_point((kind, pts), event['t'])
        tangent, angle = event['tangent'], event['axis']
        before, after = event['before'], event['after']
        if event['role'] == 'start':
            before = after
        elif event['role'] == 'end':
            after = before
        baseline = nib_edges(center, tangent, event['base'])
        before_edges = nib_edges(center, tangent, before)
        after_edges = nib_edges(center, tangent, after)
        if spec['side'] == 'left':
            before_edges = (before_edges[0], baseline[1])
            after_edges = (after_edges[0], baseline[1])
        elif spec['side'] == 'right':
            before_edges = (baseline[0], before_edges[1])
            after_edges = (baseline[0], after_edges[1])
        axis = normal(tangent)
        radians = math.radians(angle)
        axis = (axis[0]*math.cos(radians)-axis[1]*math.sin(radians),
                axis[0]*math.sin(radians)+axis[1]*math.cos(radians))
        widgets.append({'spec': spec, 'role': event['role'], 'center': center,
                        'tangent': tangent, 'axis': axis, 'before': before_edges,
                        'after': after_edges, 'base': event['base']})
    return widgets


def _on_curve_nodes(path):
    """On-curve nodes in segment order (segment i starts at node i)."""
    return [item[0] for item in _on_curve(path_nodes(path), bool(path.closed))]


def selected_nib_nodes(path, selected, items=None):
    """On-curve nodes whose own point or attached Bézier handle is selected."""
    items = path_nodes(path) if items is None else items
    nodes = [item[0] for item in items]
    types = [item[1] for item in items]
    count = len(nodes)
    owners = set()
    for index, node in enumerate(nodes):
        if node not in selected:
            continue
        if types[index] != OFFCURVE:
            owners.add(index)
            continue
        for distance in range(1, count):
            before = index - distance
            after = index + distance
            candidates = (before, after)
            for candidate in candidates:
                if not path.closed and not 0 <= candidate < count:
                    continue
                candidate %= count
                if types[candidate] != OFFCURVE:
                    owners.add(candidate)
                    break
            else:
                continue
            break
    return [node for index, node in enumerate(nodes) if index in owners]


def ellipse_cap_nodes(path, items=None):
    """Open-path end nodes whose cap is the oriented nib ellipse."""
    if path.closed:
        return []
    start = path.attributes.get(CAP_START_KEY) == 'ellipse'
    end = path.attributes.get(CAP_END_KEY) == 'ellipse'
    if not (start or end):
        return []
    on_curve = [item[0] for item in _on_curve(path_nodes(path) if items is None else items,
                                              False)]
    if not on_curve:
        return []
    result = []
    if start:
        result.append(on_curve[0])
    if end and on_curve[-1] not in result:
        result.append(on_curve[-1])
    return result


def after_handles(path, defaults=None, items=None, selected=()):
    """Width handles for the stroke after each corner that is cut (a bevel or a
    limited miter) or has a size of its own after it (see after_data), and
    after the plain corners among the `selected` nodes: [{'node', 'center', 'left', 'right' (where the
    stroke after the corner starts, on both sides), 'tangent' (the way it
    goes on), 'scale', 'height_scale' (its percents now)}]."""
    from variable_stroke_core import nib_edges
    defaults = _resolve(defaults, path)
    items = path_nodes(path) if items is None else items
    closed = bool(path.closed)
    on_curve = [i for i, item in enumerate(items) if item[1] != OFFCURVE]
    segments = segments_for_path(path, defaults, items)
    result = []
    for index, segment in zip(on_curve, segments):
        node, _, _, data = items[index]
        if not (join_of(data) or after_data(data) is not None or node in selected) or \
                not takes_after(items, index, closed):
            continue
        kind, points, nib = segment[0], segment[1], segment[2]
        tangent = sub(points[1], points[0])
        if kind == 'cubic' and math.hypot(*tangent) < 1e-9:
            tangent = sub(points[2], points[0])
        if math.hypot(*tangent) < 1e-9:
            continue
        left, right = nib_edges(points[0], tangent, nib, defaults.italic_angle)
        width_percent = _number(data.get(AFTER_SCALE_KEY), None)
        height_percent = _number(data.get(AFTER_HEIGHT_SCALE_KEY), None)
        if width_percent is None and height_percent is None:
            width_percent, height_percent = scale_of(data), height_scale_of(data)
        result.append({'node': node, 'center': points[0], 'left': left, 'right': right,
                       'tangent': tangent,
                       'scale': width_percent if width_percent is not None else height_percent,
                       'height_scale': height_percent if height_percent is not None
                       else width_percent})
    return result


def set_after_size(node, key, value, current):
    """Set the width (AFTER_SCALE_KEY) or height percent after a corner;
    the other one, when unset, keeps its size now (`current`, the handle's
    percents) instead of following this one."""
    other, other_value = ((AFTER_HEIGHT_SCALE_KEY, current['height_scale'])
                          if key == AFTER_SCALE_KEY else
                          (AFTER_SCALE_KEY, current['scale']))
    if node.userData.get(other) is None:
        node.userData[other] = other_value
    node.userData[key] = value


def edges_for_path(path, defaults=None, items=None):
    """[(node, (left, right))] for each on-curve node: where the outline really
    passes on both sides of it (miter/crossing points at corners). They come
    from the same (cached) computation as the outline Glyphs shows."""
    defaults = _resolve(defaults, path)
    items = path_nodes(path) if items is None else items
    closed = bool(path.closed)
    on_curve = [item[0] for item in _on_curve(items, closed)]
    if not on_curve:
        return []
    segments, cached, node_map = _outline(path, defaults, items)
    edges = cached[2]
    if node_map is not None:
        original_edges = {}
        for expanded_index, original_index in enumerate(node_map):
            if original_index is not None and expanded_index in edges:
                original_edges[original_index] = edges[expanded_index]
        edges = original_edges
    if segments and not closed:
        first_cap = path.attributes.get(CAP_START_KEY, 'flat')
        last_cap = path.attributes.get(CAP_END_KEY, 'flat')
        if first_cap == 'ellipse' or last_cap == 'ellipse':
            edges = dict(edges)  # keep the cached result intact
            if first_cap == 'ellipse':
                _, points, nib, _ = segments[0]
                edges[0] = ellipse_nib_edges(points[0], sub(points[1], points[0]), nib)
            if last_cap == 'ellipse':
                _, points, _, nib = segments[-1]
                edges[len(on_curve)-1] = ellipse_nib_edges(
                    points[-1], sub(points[-1], points[-2]), nib)
    return [(on_curve[i], pair) for i, pair in sorted(edges.items()) if i < len(on_curve)]


def corner_slide_direction(path, node, side, defaults=None, items=None):
    """Direction of the straight edge or Bézier tangent entering this corner."""
    defaults = _resolve(defaults, path)
    items = path_nodes(path) if items is None else items
    pair = next((pair for owner, pair in edges_for_path(path, defaults, items)
                 if owner == node), None)
    if pair is None:
        return None
    _, cached, _ = _outline(path, defaults, items)
    return outline_direction_at_vertex(cached[0], pair[0 if side == 'left' else 1],
                                       prefer_incoming=(side == 'left'))


def corner_bezier_controls(path, defaults=None, items=None):
    """Editable cubic controls adjacent to each generated outline corner."""
    defaults = _resolve(defaults, path)
    items = path_nodes(path) if items is None else items
    _, cached, _ = _outline(path, defaults, items)
    contours = cached[0]
    result = []
    for node, pair in edges_for_path(path, defaults, items):
        for side, corner in zip(('left', 'right'), pair):
            for contour in contours:
                for kind, points in contour:
                    if kind != 'cubic':
                        continue
                    for incoming, endpoint, handle in ((False, 0, 1), (True, -1, -2)):
                        if abs(points[endpoint][0]-corner[0]) < 1e-5 and \
                                abs(points[endpoint][1]-corner[1]) < 1e-5:
                            result.append({'node': node, 'side': side, 'incoming': incoming,
                                           'corner': corner, 'control': points[handle]})
    return result


def cap_handle_of(data, side):
    """Extra shift of the control leaving a cap corner, or (0, 0)."""
    value = data.get(CAP_HANDLE_KEYS[side], (0, 0)) if data else (0, 0)
    try:
        x, y = float(value[0]), float(value[1])
        return (x, y) if math.isfinite(x) and math.isfinite(y) else (0.0, 0.0)
    except (TypeError, ValueError, IndexError, KeyError):
        return (0.0, 0.0)


# Page-space shifts stored per side. A reflection swaps the sides, because the
# path keeps its node order while its left and right trade places.
_PAGE_VECTOR_PAIRS = (
    (CORNER_HANDLE_KEYS[0], CORNER_HANDLE_KEYS[2]),
    (CORNER_HANDLE_KEYS[1], CORNER_HANDLE_KEYS[3]),
    (CORNER_OFFSET_LEFT_KEY, CORNER_OFFSET_RIGHT_KEY),
    (CAP_HANDLE_KEYS['left'], CAP_HANDLE_KEYS['right']))


def _linear_apply(matrix, x, y):
    """(x, y) through the linear part (m11, m12, m21, m22) of an affine transform."""
    m11, m12, m21, m22 = matrix
    return (m11*x + m21*y, m12*x + m22*y)


def _reflected(matrix):
    m11, m12, m21, m22 = matrix
    return m11*m22 - m21*m12 < 0


def _axis_angle(matrix, degrees):
    """Where a page direction points after `matrix`, in degrees from 0 to 180."""
    radians = math.radians(degrees)
    x, y = _linear_apply(matrix, math.cos(radians), math.sin(radians))
    if abs(x) < 1e-9 and abs(y) < 1e-9:
        return degrees % 180.0
    return math.degrees(math.atan2(y, x)) % 180.0


def _page_direction(direction, angle, matrix):
    """A virtual section's page axis after `matrix`: ('horizontal'|'vertical'|'angle', degrees)."""
    if direction == 'horizontal':
        vector = (1.0, 0.0)
    elif direction == 'vertical':
        vector = (0.0, 1.0)
    elif direction == 'angle':
        radians = math.radians(angle or 0.0)
        vector = (math.cos(radians), math.sin(radians))
    else:
        return direction, angle
    x, y = _linear_apply(matrix, *vector)
    if abs(x) < 1e-9 and abs(y) < 1e-9:
        return direction, angle
    if abs(y) <= abs(x)*1e-6:
        return 'horizontal', 0.0
    if abs(x) <= abs(y)*1e-6:
        return 'vertical', 0.0
    return 'angle', round(math.degrees(math.atan2(y, x)) % 180.0, 2)


def _stored_vector(value):
    try:
        x, y = float(value[0]), float(value[1])
    except (TypeError, ValueError, IndexError):
        return None
    if not (math.isfinite(x) and math.isfinite(y)):
        return None
    return (x, y, list(value[2:]) if len(value) > 2 else [])


def _put_vector(data, key, item, matrix):
    if item is None:
        _pop(data, key)
        return
    x, y = _linear_apply(matrix, item[0], item[1])
    stored = [round(x, 2), round(y, 2)]
    stored.extend(item[2])
    data[key] = stored


def _transform_vector_pair(data, left_key, right_key, matrix, reflected):
    left = _stored_vector(data.get(left_key)) if left_key in data else None
    right = _stored_vector(data.get(right_key)) if right_key in data else None
    if reflected:
        _put_vector(data, left_key, right, matrix)
        _put_vector(data, right_key, left, matrix)
    else:
        _put_vector(data, left_key, left, matrix)
        _put_vector(data, right_key, right, matrix)


def _negate_stored(data, key):
    if key not in data:
        return
    try:
        value = float(data[key])
    except (TypeError, ValueError):
        return
    if math.isfinite(value):
        data[key] = round(-value, 4)


def _transform_stored_angle(data, key, matrix):
    if key not in data:
        return
    try:
        angle = float(data[key])
    except (TypeError, ValueError):
        return
    if math.isfinite(angle):
        data[key] = round(_axis_angle(matrix, angle), 2)


def _transform_cap_style(style, angle, matrix):
    """A page-aligned cap follows the axis it was cut along."""
    if style not in ('horizontal', 'vertical', 'angle'):
        return style, angle
    direction, turned = _page_direction(style, angle, matrix)
    if direction == 'horizontal':
        return 'horizontal', angle
    if direction == 'vertical':
        return 'vertical', angle
    return 'angle', turned


def _swapped_sides(values):
    values = dict(values or {})
    values['left'], values['right'] = values.get('right', 100.0), values.get('left', 100.0)
    return values


def _transform_sections(raw, matrix, reflected):
    result = []
    for item in raw:
        try:
            data = dict(item)
        except (TypeError, ValueError):
            continue
        if reflected:
            data['side'] = {'left': 'right', 'right': 'left'}.get(data.get('side', 'both'),
                                                                  data.get('side', 'both'))
            data['before'] = _swapped_sides(data.get('before'))
            data['after'] = _swapped_sides(data.get('after'))
        direction, angle = _page_direction(data.get('direction', 'normal'),
                                           data.get('angle', 0.0), matrix)
        data['direction'] = direction
        data['angle'] = angle
        result.append(data)
    return result


def transform_stroke_data(path, matrix, nodes=None):
    """Turn stored stroke values with the linear part of a transform.

    Glyphs transforms node positions and leaves userData where it was. Shifts of
    outline handles are page vectors, so they take the same matrix. The centre
    of the thickness and a virtual section's left and right are measured from
    the path direction: a reflection (flip horizontal, or flip vertical) swaps
    them, and flipping both ways, a half turn, swaps them back. `nodes` limits
    which nodes change; path-level values change only with the whole path.
    `matrix` is (m11, m12, m21, m22).
    """
    try:
        m11, m12, m21, m22 = (float(value) for value in matrix)
    except (TypeError, ValueError):
        return
    if not all(math.isfinite(value) for value in (m11, m12, m21, m22)):
        return
    matrix = (m11, m12, m21, m22)
    if abs(m11-1.0) < 1e-9 and abs(m12) < 1e-9 and abs(m21) < 1e-9 and abs(m22-1.0) < 1e-9:
        return
    reflected = _reflected(matrix)
    chosen = None if nodes is None else set(nodes)
    try:
        on_curve = [node for node in path.nodes if node.type != OFFCURVE]
    except (AttributeError, TypeError):
        return
    whole = chosen is None or all(node in chosen for node in on_curve)
    for node in on_curve:
        if chosen is not None and node not in chosen:
            continue
        try:
            data = node.userData
        except AttributeError:
            continue
        if not data:
            continue
        # A reflection reverses the outline against a pointwise mirror, so the
        # handle that arrives at a corner leaves it afterwards. Offsets and cap
        # handles stay on their own side.
        if reflected:
            handle_pairs = (
                (CORNER_HANDLE_KEYS[0], CORNER_HANDLE_KEYS[3]),
                (CORNER_HANDLE_KEYS[1], CORNER_HANDLE_KEYS[2]))
        else:
            handle_pairs = (
                (CORNER_HANDLE_KEYS[0], CORNER_HANDLE_KEYS[2]),
                (CORNER_HANDLE_KEYS[1], CORNER_HANDLE_KEYS[3]))
        for left_key, right_key in handle_pairs:
            _transform_vector_pair(data, left_key, right_key, matrix, reflected)
        for left_key, right_key in _PAGE_VECTOR_PAIRS[2:]:
            _transform_vector_pair(data, left_key, right_key, matrix, reflected)
        if reflected:
            _negate_stored(data, OFFSET_KEY)
            _negate_stored(data, SHEAR_KEY)
        _transform_stored_angle(data, ROTATION_KEY, matrix)
        _transform_stored_angle(data, BEVEL_ANGLE_KEY, matrix)
    if not whole:
        return
    try:
        attributes = path.attributes
    except AttributeError:
        return
    tangents = {}
    for at_end in (False, True):
        for side in ('left', 'right'):
            key = CAP_TANGENT_KEYS[(at_end, side)]
            if key not in attributes:
                continue
            try:
                angle = float(attributes.get(key))
            except (TypeError, ValueError):
                continue
            if not math.isfinite(angle):
                continue
            dest = CAP_TANGENT_KEYS[(at_end, 'right' if side == 'left' else 'left')] \
                if reflected else key
            tangents[dest] = round(_axis_angle(matrix, angle), 2)
    for key in CAP_TANGENT_KEYS.values():
        if key in attributes and key not in tangents:
            _pop(attributes, key)
    for key, angle in tangents.items():
        attributes[key] = angle
    for style_key, angle_key in ((CAP_START_KEY, CAP_START_ANGLE_KEY),
                                 (CAP_END_KEY, CAP_END_ANGLE_KEY)):
        style = attributes.get(style_key)
        try:
            angle = float(attributes.get(angle_key, 0.0))
        except (TypeError, ValueError):
            angle = 0.0
        turned_style, turned_angle = _transform_cap_style(style, angle, matrix)
        if turned_style != style and turned_style is not None:
            attributes[style_key] = turned_style
        if turned_style == 'angle' and (style == 'angle' or turned_style != style):
            attributes[angle_key] = turned_angle
    raw = attributes.get(VIRTUAL_KEY)
    if raw:
        transformed = _transform_sections(raw, matrix, reflected)
        try:
            unchanged = transformed == [dict(item) for item in raw]
        except (TypeError, ValueError):
            unchanged = False
        if not unchanged:
            attributes[VIRTUAL_KEY] = transformed


def _swap_mapping(mapping, pairs):
    """Exchange each pair of keys. A missing side is cleared on the other."""
    found = {}
    for left_key, right_key in pairs:
        if left_key in mapping or right_key in mapping:
            found[(left_key, right_key)] = (mapping.get(left_key), mapping.get(right_key))
    for left_key, right_key in pairs:
        if (left_key, right_key) not in found:
            continue
        _pop(mapping, left_key)
        _pop(mapping, right_key)
    for (left_key, right_key), (left_value, right_value) in found.items():
        if right_value is not None:
            mapping[left_key] = right_value
        if left_value is not None:
            mapping[right_key] = left_value


def _swap_after_size(data):
    """Exchange a corner's size before and after it, for a reversed path."""
    after = after_data(data)
    if after is None:
        return
    before = scale_of(data), height_scale_of(data)
    data[SCALE_KEY], data[HEIGHT_SCALE_KEY] = scale_of(after), height_scale_of(after)
    data[AFTER_SCALE_KEY], data[AFTER_HEIGHT_SCALE_KEY] = before


def reverse_stroke_data(path):
    """Keep the stroke looking the same after the path is reversed.

    Glyphs' flip buttons mirror the positions and then reverse a path whose
    direction changed, so the centre of the thickness and the left and right
    handles would otherwise stay on the old side. Page vectors are left as
    they are: the mirror itself moves them.
    """
    try:
        on_curve = [node for node in path.nodes if node.type != OFFCURVE]
    except (AttributeError, TypeError):
        return
    handle_pairs = (
        (CORNER_HANDLE_KEYS[0], CORNER_HANDLE_KEYS[2]),
        (CORNER_HANDLE_KEYS[1], CORNER_HANDLE_KEYS[3]),
        (CORNER_OFFSET_LEFT_KEY, CORNER_OFFSET_RIGHT_KEY),
        (CAP_HANDLE_KEYS['left'], CAP_HANDLE_KEYS['right']))
    items = None
    for node in on_curve:
        try:
            data = node.userData
        except AttributeError:
            continue
        if not data:
            continue
        if after_data(data) is not None and not _legacy_width(data):
            items = path_nodes(path) if items is None else items
            if takes_after(items, _index_of([item[0] for item in items], node),
                           bool(path.closed)):
                _swap_after_size(data)
        _swap_mapping(data, handle_pairs)
        _negate_stored(data, OFFSET_KEY)
    try:
        attributes = path.attributes
    except AttributeError:
        return
    _swap_mapping(attributes, (
        (CAP_START_KEY, CAP_END_KEY),
        (CAP_START_ANGLE_KEY, CAP_END_ANGLE_KEY),
        (CAP_START_CURVE_KEY, CAP_END_CURVE_KEY),
        (CAP_START_CURVE_ON_KEY, CAP_END_CURVE_ON_KEY),
        (CAP_TANGENT_KEYS[(False, 'left')], CAP_TANGENT_KEYS[(True, 'right')]),
        (CAP_TANGENT_KEYS[(False, 'right')], CAP_TANGENT_KEYS[(True, 'left')])))


def cap_tangent_of(path, at_end, side):
    """Page angle (degrees, 0 to 180) the outline leaves a cap corner along,
    or None where the stroke decides."""
    value = path.attributes.get(CAP_TANGENT_KEYS[(at_end, side)])
    try:
        angle = float(value)
    except (TypeError, ValueError):
        return None
    return angle % 180.0 if math.isfinite(angle) else None


def _cap_tangent_targets(path, caps, segments, corners, tangents):
    """[(at_end, side, corner, inward, degrees or None)] for the cap corners of
    an open stroke whose caps have corners (not round or ellipse). `corners`
    is {'start'/'end': (left, right)}, where the sides meet the caps."""
    if path.closed or not segments or not corners:
        return []
    frames = _node_frames(segments, False)
    result = []
    for at_end, (_, tangent) in ((False, frames[0]), (True, frames[-1])):
        pair = corners.get('end' if at_end else 'start')
        if pair is None or caps[at_end] in ('round', 'ellipse'):
            continue
        size = length(tangent)
        if size < 1e-9:
            continue
        inward = mul(tangent, (-1.0 if at_end else 1.0) / size)
        for side, corner in zip(('left', 'right'), pair):
            result.append((at_end, side, corner, inward, tangents[(at_end, side)]))
    return result


def _moved_cap_corners(corners, before, after):
    """Cap corners after move_outline_vertices: a corner on a node's edge
    moved with it (`before` and `after` are the edges around the move)."""
    moved = {}
    for name, pair in corners.items():
        result = []
        for k, corner in enumerate(pair):
            for index, points in before.items():
                if length(sub(points[k], corner)) < 1e-5 and index in after:
                    corner = after[index][k]
                    break
            result.append(corner)
        moved[name] = tuple(result)
    return moved


def cap_tangent_controls(path, defaults=None, items=None):
    """The control points by which the outline leaves the cap corners:
    [{'node', 'at_end', 'side', 'corner', 'control', 'angle'}], where the side
    is a curve (a straight side has none). `angle` is the stored one or None."""
    defaults = _resolve(defaults, path)
    items = path_nodes(path) if items is None else items
    on_curve = _on_curve(items, bool(path.closed))
    if path.closed or not on_curve:
        return []
    segments, cached, _ = _outline(path, defaults, items)
    contours, corners = cached[0], cached[4].get('corners')
    attributes = path.attributes
    caps = (attributes.get(CAP_START_KEY, 'flat'), attributes.get(CAP_END_KEY, 'flat'))
    tangents = {key: cap_tangent_of(path, *key) for key in CAP_TANGENT_KEYS}
    result = []
    for at_end, side, corner, inward, angle in _cap_tangent_targets(
            path, caps, segments, corners, tangents):
        found = cap_side_handle(contours, corner, inward)
        if found is None:
            continue
        c, s, handle = found
        result.append({'node': on_curve[-1 if at_end else 0][0], 'at_end': at_end,
                       'side': side, 'corner': corner,
                       'control': contours[c][s][1][handle], 'angle': angle})
    return result


def cut_angle(path, key):
    try:
        return float(path.attributes.get(key, DEFAULT_CUT_ANGLE))
    except (TypeError, ValueError):
        return DEFAULT_CUT_ANGLE


def cap_curve_of(path, at_end):
    """Two editable cap controls in the cap's width-relative frame."""
    key = CAP_END_CURVE_KEY if at_end else CAP_START_CURVE_KEY
    raw = path.attributes.get(key)
    try:
        values = tuple(tuple(float(value) for value in point) for point in raw)
        if len(values) == 2 and all(len(point) == 2 and
                                    all(math.isfinite(value) for value in point)
                                    for point in values):
            return values
    except (TypeError, ValueError):
        pass
    return DEFAULT_CAP_CURVE


def cap_curve_enabled(path, at_end):
    style = path.attributes.get(CAP_END_KEY if at_end else CAP_START_KEY, 'flat')
    if style == 'curve':  # paths made by the earlier standalone curve style
        return True
    return style not in ('round', 'ellipse') and flag(path.attributes.get(
        CAP_END_CURVE_ON_KEY if at_end else CAP_START_CURVE_ON_KEY, False))


def cap_curve_widget(path, at_end, defaults=None, items=None):
    """Visible cap controls at the actual outline endpoints."""
    from variable_stroke_core import _derivative, unit
    if path.closed or not cap_curve_enabled(path, at_end):
        return None
    items = path_nodes(path) if items is None else items
    segments = segments_for_path(path, defaults, items)
    nodes = _on_curve(items, False)
    if not segments or not nodes:
        return None
    kind, points, _, _ = segments[-1 if at_end else 0]
    tangent = unit(_derivative(kind, points, 1.0 if at_end else 0.0))
    node = nodes[-1 if at_end else 0][0]
    _, cached, _ = _outline(path, _resolve(defaults, path), items)
    controls = cached[4].get('end' if at_end else 'start')
    if controls is None:
        return None
    left, right = (controls[0], controls[-1]) if at_end else \
        (controls[-1], controls[0])
    return {'node': node, 'left': left, 'right': right,
            'tangent': tangent, 'points': controls, 'at_end': at_end}


def _stroke_length_tables(segments):
    """Cumulative centerline lengths, with samples for Bézier distance mapping."""
    from variable_stroke_core import cubic, length
    tables, totals = [], [0.0]
    for segment in segments:
        kind, points = segment[:2]
        samples = [points[0]] + [
            (points[0][0]*(1-i/32.0)+points[1][0]*i/32.0,
             points[0][1]*(1-i/32.0)+points[1][1]*i/32.0)
            if kind == 'line' else cubic(*points, i/32.0)
            for i in range(1, 33)]
        distances = [0.0]
        for before, after in zip(samples, samples[1:]):
            distances.append(distances[-1] + length(sub(after, before)))
        tables.append(distances)
        totals.append(totals[-1] + distances[-1])
    return tables, totals


def _length_at(table, t):
    position = max(0.0, min(32.0, t*32.0))
    index = min(31, int(position))
    fraction = position-index
    return table[index]*(1-fraction)+table[index+1]*fraction


def _t_at_length(table, distance):
    for index in range(32):
        if distance <= table[index+1] or index == 31:
            span = table[index+1]-table[index]
            return (index + (distance-table[index])/span)/32.0 if span > 1e-9 \
                else index/32.0
    return 1.0


def _node_progresses(totals, closed):
    count = len(totals)-1
    if totals[-1] < 1e-9:
        return [i/float(max(1, count)) for i in range(count if closed else count+1)]
    return [distance/totals[-1] for distance in totals[:count if closed else count+1]]


def _numeric_at_progress(samples, positions, progress, closed):
    if len(samples) == 1:
        return samples[0]
    if closed:
        positions = positions + [1.0]
        samples = samples + [samples[0]]
        progress %= 1.0
    for index in range(len(positions)-1):
        if progress <= positions[index+1] or index == len(positions)-2:
            span = positions[index+1]-positions[index]
            fraction = max(0.0, min(1.0, (progress-positions[index])/span)) \
                if span > 1e-9 else 0.0
            before, after = samples[index], samples[index+1]
            angle = _blend_angles(((before[3], 1-fraction), (after[3], fraction)))
            return tuple(before[i]*(1-fraction)+after[i]*fraction for i in range(3)) + (angle,)
    return samples[-1]


def _nearest_progress_index(positions, progress, closed):
    return min(range(len(positions)), key=lambda index: min(
        abs(positions[index]-progress), 1-abs(positions[index]-progress))
        if closed else abs(positions[index]-progress))


def _map_virtual_progress(progress, tables, totals):
    if totals[-1] < 1e-9:
        index = min(len(tables)-1, int(progress*len(tables)))
        return index, max(0.005, min(0.995, progress*len(tables)-index))
    distance = progress*totals[-1]
    index = next((i for i in range(len(tables)) if distance <= totals[i+1]),
                 len(tables)-1)
    t = _t_at_length(tables[index], distance-totals[index])
    return index, max(0.005, min(0.995, t))


def copy_stroke_settings(source, target):
    """Copy a stroke's appearance onto another centerline without changing its nodes."""
    import uuid
    source_items, target_items = path_nodes(source), path_nodes(target)
    source_segments = segments_for_path(source, items=source_items)
    target_segments = segments_for_path(target, items=target_items)
    source_nodes = _on_curve(source_items, bool(source.closed))
    target_nodes = _on_curve(target_items, bool(target.closed))
    if not source_segments or not target_segments or not source_nodes or not target_nodes:
        return False
    source_width, source_height = stroke_width(source), stroke_height(source)
    source_angle = layer_defaults(getattr(source, 'parent', None)).nib_angle
    source_tables, source_totals = _stroke_length_tables(source_segments)
    target_tables, target_totals = _stroke_length_tables(target_segments)
    source_positions = _node_progresses(source_totals, bool(source.closed))
    target_positions = _node_progresses(target_totals, bool(target.closed))
    matching_nodes = (len(source_nodes) == len(target_nodes) and
                      bool(source.closed) == bool(target.closed))
    matching_segments = (bool(source.closed) == bool(target.closed) and
                         [(kind, len(points)) for kind, points, _, _ in source_segments] ==
                         [(kind, len(points)) for kind, points, _, _ in target_segments])
    samples = [nib_of(item[3], source_width, source_height, source_angle)
               for item in source_nodes]
    source_specs = virtual_nodes(source, len(source_segments), source_items)
    virtuals = []

    def mapped(segment, t):
        if matching_segments:
            return segment, t
        distance = source_totals[segment] + _length_at(source_tables[segment], t)
        progress = distance/source_totals[-1] if source_totals[-1] > 1e-9 else \
            (segment+t)/len(source_segments)
        return _map_virtual_progress(progress, target_tables, target_totals)
    for spec in source_specs:
        segment, t = mapped(spec['segment'], spec['t'])
        copied = {key: value for key, value in spec.items()
                  if not key.startswith(('anchor', 'endAnchor'))}
        copied.update(id=uuid.uuid4().hex, segment=segment, t=round(t, 6),
                      before=dict(spec['before']), after=dict(spec['after']))
        if spec['mode'] == 'section':
            end_segment, end_t = mapped(spec['endSegment'], spec['endT'])
            copied.update(endSegment=end_segment, endT=round(end_t, 6))
        virtuals.append(copied)
    attributes = target.attributes
    attributes[STROKE_WIDTH_KEY] = source_width
    attributes[STROKE_HEIGHT_KEY] = source_height
    for key in (CAP_START_KEY, CAP_END_KEY, CAP_START_ANGLE_KEY, CAP_END_ANGLE_KEY,
                CAP_START_CURVE_ON_KEY, CAP_END_CURVE_ON_KEY,
                CROSSING_HOLES_KEY, CURVE_KEY) + ARC_KEYS + tuple(CAP_TANGENT_KEYS.values()):
        if key in source.attributes:
            attributes[key] = source.attributes[key]
        else:
            _pop(attributes, key)
    if hole_settings(source):
        note_corner(target, GLYPH_CROSSINGS_KEY)
    for at_end, key in ((False, CAP_START_CURVE_KEY), (True, CAP_END_CURVE_KEY)):
        if key in source.attributes:
            attributes[key] = [list(point) for point in cap_curve_of(source, at_end)]
        else:
            _pop(attributes, key)
    attributes[VIRTUAL_KEY] = virtuals
    if profile_id(source):
        attributes[PROFILE_KEY] = profile_id(source)
    else:
        _pop(attributes, PROFILE_KEY)
    corner_keys = (CORNER_ON_KEY, CORNER_KEY, CORNER_INNER_KEY,
                   CORNER_TENSION_KEY, CORNER_INNER_TENSION_KEY,
                   CORNER_RATIO_KEY, CORNER_INNER_RATIO_KEY, JOIN_KEY, BEVEL_ANGLE_KEY,
                   AFTER_SCALE_KEY, AFTER_HEIGHT_SCALE_KEY, MITER_LIMIT_KEY, FOLD_ROUND_KEY,
                   SHEAR_KEY)
    for index, (position, item) in enumerate(zip(target_positions, target_nodes)):
        node = item[0]
        width, height, offset_value, rotation_value = samples[index] if matching_nodes else \
            _numeric_at_progress(samples, source_positions, position, bool(source.closed))
        data = node.userData
        _pop(data, WIDTH_KEY)
        data[SCALE_KEY] = round(width/source_width*100.0, 4)
        data[HEIGHT_SCALE_KEY] = round(height/source_height*100.0, 4)
        data[OFFSET_KEY] = round(offset_value*100.0, 4)
        data[ROTATION_KEY] = round(rotation_value, 4)
        for key in corner_keys:
            _pop(data, key)
        source_index = index if matching_nodes else _nearest_progress_index(
            source_positions, position, bool(source.closed))
        source_data = source_nodes[source_index][3]
        for side, key in (('left', CORNER_OFFSET_LEFT_KEY), ('right', CORNER_OFFSET_RIGHT_KEY)):
            if key in source_data:
                data[key] = list(corner_offset_of(source_data, side))
            else:
                _pop(data, key)
        for side in ('left', 'right'):
            for incoming in (True, False):
                key = CORNER_HANDLE_KEYS[(0 if side == 'left' else 2) + (0 if incoming else 1)]
                if key in source_data:
                    data[key] = list(corner_handle_of(source_data, side, incoming))
                else:
                    _pop(data, key)
        for side, key in CAP_HANDLE_KEYS.items():
            if key in source_data:
                data[key] = list(cap_handle_of(source_data, side))
            else:
                _pop(data, key)
        for key in corner_keys:
            if key in source_data:
                data[key] = source_data[key]
    if any(corner_on_of(item[3]) for item in source_nodes):
        note_corner(target)
    if any(join_of(item[3]) for item in source_nodes):
        note_corner(target, GLYPH_BEVELS_KEY)
    if virtuals:
        virtual_nodes(target, len(target_segments), target_items)
    return True


def _index_of(items, item):
    """Position of `item` in `items`, by identity first: == on Glyphs objects
    sends isEqual:, which compares whole paths and layers."""
    for i, other in enumerate(items):
        if other is item:
            return i
    for i, other in enumerate(items):
        if other == item:
            return i
    raise StopIteration


def _sibling_paths(path, count):
    """On-curve path_nodes of the same path in the glyph's other layers (masters,
    brace layers) with `count` on-curve nodes: needed so every layer rounds the
    same corners. Only layers with the same paths (node counts) take part:
    alternate (bracket) layers with another design are interpolated apart."""
    layer = getattr(path, 'parent', None)
    glyph = getattr(layer, 'parent', None) if layer is not None else None
    if glyph is None:
        return []
    try:
        paths = list(layer.paths)
        index = _index_of(paths, path)
        layers = list(glyph.layers)
    except Exception:
        return []
    layer_id = getattr(layer, 'layerId', None)
    shape = [len(other.nodes) for other in paths]
    result = []
    for other_layer in layers:
        if other_layer is layer or (layer_id is not None and
                                    getattr(other_layer, 'layerId', None) == layer_id):
            continue
        other_paths = list(other_layer.paths)
        if [len(other.nodes) for other in other_paths] != shape:
            continue
        if index < len(other_paths):
            other = other_paths[index]
            on_curve = _on_curve(path_nodes(other), bool(other.closed))
            if len(on_curve) == count:
                result.append(on_curve)
    return result


def _glyph_of(item):
    """The glyph a path or node belongs to, or None."""
    while item is not None and not hasattr(item, 'layers'):
        item = getattr(item, 'parent', None)
    return item


def _glyph_has_corners(path, key=GLYPH_CORNERS_KEY):
    # A path's glyph is its layer's parent: walking up with hasattr() (see
    # _glyph_of) asks the Objective-C runtime for a missing method each step.
    layer = getattr(path, 'parent', None)
    glyph = getattr(layer, 'parent', None) if layer is not None else None
    if glyph is None:
        return False
    return _glyph_flag(glyph, key)


def _glyph_flag(glyph, key):
    try:
        data = glyph.pyobjc_instanceMethods.userData()
        return data is not None and flag(data.objectForKey_(key))
    except AttributeError:
        pass  # plain objects (tests)
    except Exception:
        return False
    try:
        return flag(glyph.userData.get(key))
    except Exception:
        return False


def note_corner(node, key=GLYPH_CORNERS_KEY):
    """Remember that this node's glyph uses live corners (see corner_specs), or
    with GLYPH_BEVELS_KEY bevel joins (see bevel_specs)."""
    glyph = _glyph_of(node)
    try:
        if glyph is not None and not flag(glyph.userData.get(key)):
            glyph.userData[key] = True
    except Exception:
        pass


def join_of(data):
    """'bevel' for a node whose outer corner is cut, 'clip' for a miter with a
    limit (cut off beyond it, see MITER_LIMIT_KEY), else None (a plain miter)."""
    try:
        if data is None:
            return None
        if data.get(JOIN_KEY) == 'bevel':
            return 'bevel'
        return 'clip' if miter_limit_of(data) is not None else None
    except (AttributeError, TypeError):
        return None


def miter_limit_of(data):
    """A node's miter limit in half stroke widths, or None."""
    try:
        value = data.get(MITER_LIMIT_KEY) if data is not None else None
        value = float(value) if value is not None else None
        return max(value, 0.0) if value is not None and math.isfinite(value) else None
    except (AttributeError, TypeError, ValueError):
        return None


def fold_round_of(data):
    """A node's rounding inside a fold, in % (see FOLD_ROUND_KEY), or None."""
    try:
        value = data.get(FOLD_ROUND_KEY) if data is not None else None
        value = float(value) if value is not None else None
        return max(value, 0.0) if value is not None and math.isfinite(value) else None
    except (AttributeError, TypeError, ValueError):
        return None


def shear_of(data):
    """A node's shear in degrees (see SHEAR_KEY), or None."""
    try:
        value = data.get(SHEAR_KEY) if data is not None else None
        value = float(value) if value is not None else None
        return value if value is not None and math.isfinite(value) and value != 0 else None
    except (AttributeError, TypeError, ValueError):
        return None


def _node_frames(segments, closed):
    """(centerline point, tangent) at each node of `segments`."""
    def tangent(kind, points, t):
        if kind != 'cubic':
            return sub(points[-1], points[0])
        direction = cubic_derivative(*points, t)
        if direction == (0.0, 0.0):
            direction = sub(points[2], points[0]) if t == 0 else sub(points[3], points[1])
        return direction
    frames = [(points[0], tangent(kind, points, 0.0)) for kind, points, _, _ in segments]
    if not closed and segments:
        kind, points, _, _ = segments[-1]
        frames.append((points[-1], tangent(kind, points, 1.0)))
    return frames


def fold_round_specs(path, items=None):
    """{on-curve node index: rounding factor} for outline_curves' `fold_rounds`,
    or None where no node sets one."""
    items = path_nodes(path) if items is None else items
    rounds = {}
    for k, (_, _, _, data) in enumerate(_on_curve(items, bool(path.closed))):
        value = fold_round_of(data)
        if value is not None:
            rounds[k] = value / 100.0
    return rounds or None


def bevel_angle_of(data):
    """The page angle of a node's bevel cut, or None for the automatic cut."""
    try:
        value = data.get(BEVEL_ANGLE_KEY) if data is not None else None
        value = float(value) if value is not None else None
        return value % 180.0 if value is not None and math.isfinite(value) else None
    except (AttributeError, TypeError, ValueError):
        return None


# On-curve indices with a live corner in another layer, by (glyph, last
# change, layer, path index, count): reading every master's nodes again for
# each stroke of each redraw was most of preparing a master with live corners.
_ROUNDED_ELSEWHERE = collections.OrderedDict()
_ROUNDED_ELSEWHERE_SIZE = 4096


def _rounded_elsewhere(path, count, cache=None, marked=None):
    """On-curve indices of `path` marked (by `marked(data)`, a live corner by
    default) in another layer of the glyph with the same paths."""
    cache = _ROUNDED_ELSEWHERE if cache is None else cache
    marked = corner_on_of if marked is None else marked
    key = None
    with PROFILE.section('    corners: parents'):
        layer = getattr(path, 'parent', None)
        glyph = getattr(layer, 'parent', None) if layer is not None else None
    try:
        with PROFILE.section('    corners: lastChange'):
            change = glyph.lastChange
        if change is not None:
            with PROFILE.section('    corners: path index'):
                index = _index_of(list(layer.paths), path)
            with PROFILE.section('    corners: key'):
                key = (str(glyph.name), str(change), str(layer.layerId), index, count)
    except Exception:
        key = None  # plain objects (tests), detached copies: read every time
    if key is not None:
        with _CACHE_LOCK:
            if key in cache:
                cache.move_to_end(key)
                return cache[key]
    with PROFILE.section('corners in other masters'):
        result = frozenset(k for sibling in _sibling_paths(path, count)
                           for k, (_, _, _, data) in enumerate(sibling)
                           if marked(data))
    if key is not None:
        _remember(cache, _ROUNDED_ELSEWHERE_SIZE, key, result)
    return result


_BEVELLED_ELSEWHERE = collections.OrderedDict()  # as _ROUNDED_ELSEWHERE


def bevel_specs(path, items=None):
    """Join per on-curve node for outline_curves' `bevels`: 'bevel', 'zero' where
    another master of the glyph bevels it (a cut of no length keeps the masters
    compatible), None (miter); None for the whole path without bevels."""
    items = path_nodes(path) if items is None else items
    specs = []
    for _, _, _, data in _on_curve(items, bool(path.closed)):
        join = join_of(data)
        if join == 'clip':
            specs.append(('clip', miter_limit_of(data)))
        else:
            angle = bevel_angle_of(data) if join else None
            specs.append(('bevel', angle) if angle is not None else join)
    if all(spec is not None for spec in specs):
        return specs
    if not _glyph_has_corners(path, GLYPH_BEVELS_KEY):
        return specs if any(specs) else None
    elsewhere = _rounded_elsewhere(path, len(specs), _BEVELLED_ELSEWHERE, join_of)
    specs = [spec or ('zero' if k in elsewhere else None) for k, spec in enumerate(specs)]
    return specs if any(specs) else None


HOLE_DEFAULTS = {'before': 20.0, 'after': 20.0, 'tension': 100.0}


def hole_settings(path, switched_off=False):
    """{corners (tuple of crossing indices): {'before', 'after', 'tension'}, or
    {'radius'} for an older entry} of the holes a path joins and rounds (see
    CROSSING_HOLES_KEY). A hole switched off keeps its values to come back
    with; with `switched_off` those are included, marked 'off'."""
    try:
        value = path.attributes.get(CROSSING_HOLES_KEY)
    except AttributeError:
        return {}
    result = {}
    try:
        for entry in value or ():
            corners = tuple(sorted(int(x) for x in entry['corners']))
            if not corners:
                continue
            keys = ('before', 'after', 'tension') if entry.get('before') is not None or \
                entry.get('radius') is None else ('radius',)
            if entry.get('off') and not switched_off:
                continue
            spec = {}
            for key in keys:
                number = float(entry.get(key, HOLE_DEFAULTS.get(key, 0.0)))
                spec[key] = max(number, 0.0) if math.isfinite(number) else 0.0
            if entry.get('off'):
                spec['off'] = True
            result[corners] = spec
    except (AttributeError, KeyError, TypeError, ValueError):
        return {}
    return result


def _set_hole_settings(path, holes):
    if holes:
        path.attributes[CROSSING_HOLES_KEY] = [
            dict(spec, corners=list(corners)) for corners, spec in sorted(holes.items())]
    else:
        _pop(path.attributes, CROSSING_HOLES_KEY)


class _Attributes(object):
    """A recorded attributes dict standing in for its path (see hole_settings)."""
    def __init__(self, attributes):
        self.attributes = attributes


def _sibling_path_objects(path):
    """The same path in the glyph's other layers with the same paths (node
    counts), as _sibling_paths takes part in matching them."""
    layer = getattr(path, 'parent', None)
    glyph = getattr(layer, 'parent', None) if layer is not None else None
    if glyph is None:
        return []
    try:
        paths = list(layer.paths)
        index = _index_of(paths, path)
        layers = list(glyph.layers)
    except Exception:
        return []
    layer_id = getattr(layer, 'layerId', None)
    shape = [len(other.nodes) for other in paths]
    result = []
    for other_layer in layers:
        if other_layer is layer or (layer_id is not None and
                                    getattr(other_layer, 'layerId', None) == layer_id):
            continue
        other_paths = list(other_layer.paths)
        if [len(other.nodes) for other in other_paths] == shape and index < len(other_paths):
            result.append(other_paths[index])
    return result


def crossing_spec(path):
    """((corners, ((key, value), ...)), ...) of the holes the outline is joined
    at (see hole_settings), or None. A hole joined in another master is joined
    here too, rounded by no length when this master has no values for it: the
    masters keep one structure."""
    own = hole_settings(path)
    if not own and not _glyph_has_corners(path, GLYPH_CROSSINGS_KEY):
        return None
    holes = set(own)
    if _glyph_has_corners(path, GLYPH_CROSSINGS_KEY):
        for other in _sibling_path_objects(path):
            holes.update(hole_settings(other))
    if not holes:
        return None
    unset = {'before': 0.0, 'after': 0.0, 'tension': 100.0}
    return tuple((corners, tuple(sorted(own.get(corners, unset).items())))
                 for corners in sorted(holes))


def corner_specs(path, items=None):
    """Live corner per on-curve node. A corner that is on in any other master of
    the glyph gets a zero-size arc here, so masters keep compatible outlines while
    each master switches its corners on or off on its own."""
    items = path_nodes(path) if items is None else items
    with PROFILE.section('    corners: own nodes'):
        specs = [corner_spec_of(data) for _, _, _, data in _on_curve(items, bool(path.closed))]
    if all(spec is not None for spec in specs):
        return specs
    with PROFILE.section('    corners: glyph flag'):
        has_corners = _glyph_has_corners(path)
    if not has_corners:
        return specs
    rounded_elsewhere = _rounded_elsewhere(path, len(specs))
    return [spec if spec is not None or k not in rounded_elsewhere else dict(ZERO_CORNER)
            for k, spec in enumerate(specs)]


def corner_widgets(path, defaults=None, items=None):
    """One dict per rounded outline corner (see outline_curves' report), with
    'node' set to the GSNode it belongs to."""
    items = path_nodes(path) if items is None else items
    report = []
    try:
        curves_for_path(path, defaults, report, items=items)
    except ValueError:
        return []
    on_curve = [item[0] for item in _on_curve(items, bool(path.closed))]
    if not on_curve:
        return []
    _, _, node_map = _outline(path, _resolve(defaults, path), items)
    for widget in report:
        original = (node_map[widget['node'] % len(node_map)]
                    if node_map is not None else widget['node'])
        if original is not None:
            widget['node'] = on_curve[original % len(on_curve)]
    report = [widget for widget in report if not isinstance(widget['node'], int)]
    return report


# _outline results by everything they are read from (see _outline_fingerprint):
# each redraw asks for every stroke's outline several times over (Glyphs'
# preview copies, StemThickness, the tool's handles), and gathering its inputs
# from Glyphs costs more than finding its geometry in _CACHE.
_OUTLINES = collections.OrderedDict()


def _outline_fingerprint(path, defaults, items, hint=()):
    """What a stroke's outline is made from, as one hashable value, or None.

    Nodes (positions, types, userData), the path's attributes, the layer's kept
    virtual sections, the master defaults, the width profile and the live
    corners (which also depend on the other masters)."""
    try:
        attributes = _described(path.attributes)
        closed = bool(path.closed)
    except (AttributeError, TypeError):
        return None
    nodes = tuple((kind, position, None if data is None else repr(sorted(data.items())))
                  for _, kind, position, data in items)
    store = None
    if VIRTUAL_KEY in attributes or any(data and VIRTUAL_ANCHOR_KEY in data
                                        for _, _, _, data in items):
        store = _described(_kept_store(_layer_of(path)))
    profile = path_profile(path)
    return (nodes, attributes, store, closed,
            defaults.key(),
            None if profile is None else repr((profile['points'], profile.get('divisions'))),
            repr(corner_specs(path, items)), repr(bevel_specs(path, items)),
            crossing_spec(path), hint)


def _outline(path, defaults, items):
    """(segments, cached geometry, original-node map) of a path."""
    with PROFILE.section('outline inputs (segments, corners)'):
        hint = _sibling_crossings(path)
        with PROFILE.section('  inputs: fingerprint'):
            fingerprint = _outline_fingerprint(path, defaults, items, hint)
        found = _OUTLINES.get(fingerprint) if fingerprint is not None else None
    if found is not None:
        if PROFILE.enabled:
            PROFILE.add('    outline inputs: reused', 0.0)
        return found
    writes = _BOOKKEEPING[0]
    result = _gathered_outline(path, defaults, items, hint)
    if fingerprint is not None and _BOOKKEEPING[0] == writes:
        # (A run that bound virtual anchors read the path before them.)
        with _CACHE_LOCK:
            _OUTLINES[fingerprint] = result
            while len(_OUTLINES) > _CACHE_SIZE:
                _OUTLINES.popitem(last=False)
    return result


def _sibling_crossings(path):
    """Per other master of the glyph, (crossing layout, where its roundings
    end): () without crossing rounding. Where a crossing lands on another
    outline piece in some master, every master lays those pieces out alike
    (see _crossing_runs' ranges); where a rounding ends in another piece,
    every master refits the edge up to it alike (see joined_outline)."""
    if crossing_spec(path) is None:
        return ()
    bases = []
    for other in [path] + _sibling_path_objects(path):
        try:
            if other is not path and not enabled(other):
                continue
            items = path_nodes(other)
            bases.append((other, _gathered_outline(other, _resolve(None, other), items,
                                                   base_only=True)))
        except Exception:
            continue
    if not bases or bases[0][0] is not path:
        return ()
    layouts = [base[5] for _, base in bases]
    result = []
    for k, (other, base) in enumerate(bases[1:], 1):
        ranges = _crossing_ranges(base[5], layouts[:k] + layouts[k+1:])
        result.append((base[5], _rounding_slots(other, base, ranges)))
    return tuple(result)


_SLOTS = collections.OrderedDict()  # (id(base outline), spec, ranges): (base, slots)


def _rounding_slots(path, base, ranges):
    """Where the roundings of `path` (with its base outline) end, as
    joined_outline's `slots`, frozen."""
    spec = crossing_spec(path)
    if spec is None:
        return ()
    frozen_ranges = None if ranges is None else tuple(tuple(map(tuple, item)) for item in ranges)
    key = (id(base), spec, frozen_ranges)
    with _CACHE_LOCK:
        found = _SLOTS.get(key)
    if found is not None and found[0] is base:
        return found[1]
    contours, crossings = base[0], base[4]
    part, fillets = _joining(contours, crossings, spec)
    slots = {}
    if part:
        joined_outline(contours, crossings, part, fillets, ranges=ranges, slots=slots)
    result = tuple(sorted(slots.items()))
    _remember(_SLOTS, 256, key, (base, result))
    return result


def _joining(contours, crossings, spec):
    """(crossings to join at, {crossing: rounding}) of a crossing spec."""
    loops = {tuple(corners): part for _, corners, part in crossing_loops(contours, crossings)}
    part, fillets = set(), {}
    for corners, values in spec:
        if corners in loops:
            part.update(loops[corners])
            values = dict(values)
            rounding = values['radius'] if 'radius' in values else values
            fillets.update((x, rounding) for x in corners)
    return part, fillets


def _crossing_ranges(own, others):
    """Per crossing and strand, the (first, last) piece it lands on in this
    master and the others with the same crossings on the same contours."""
    shape = tuple((first[0], second[0]) for first, second in own)
    layouts = [own] + [layout for layout in others
                       if tuple((first[0], second[0]) for first, second in layout) == shape]
    if len(layouts) < 2:
        return None
    return [tuple((min(layout[x][strand][1] for layout in layouts),
                   max(layout[x][strand][1] for layout in layouts)) for strand in (0, 1))
            for x in range(len(own))]


class _PlainPoint(object):
    def __init__(self, x, y):
        self.x, self.y = x, y


class _PlainNode(object):
    def __init__(self, x, y, kind, data, smooth):
        self.position = _PlainPoint(x, y)
        self.type = kind
        self.userData = data
        self.smooth = smooth


class _PlainPath(object):
    def __init__(self, nodes, closed, attributes):
        self.nodes = nodes
        self.closed = closed
        self.attributes = attributes
        self.locked = False


def _path_area(path, items=None):
    """Signed area of the on-curve polygon. Positive runs counter-clockwise.
    An open path is closed for the sum, so a straight stem is zero."""
    if items is None:
        points = [xy(node) for node in path.nodes if node.type != OFFCURVE]
    else:
        points = [point for _, kind, point, _ in items if kind != OFFCURVE]
    if len(points) < 3:
        return 0.0
    return _area(points)


def _copied_data(node):
    if node.type == OFFCURVE:
        return {}
    raw = node_data(node)
    copied = {}
    for key, value in raw.items():
        copied[key] = list(value) if isinstance(value, (list, tuple)) else value
    return copied


def _reversed_stroke(path):
    """The same stroke walked the other way, without touching `path`.

    A counter-clockwise path is built from this. The curve fit follows the
    path's order, so the two directions would otherwise bow differently; the
    clockwise one is what an unreversed stroke already uses.
    """
    try:
        nodes = list(path.nodes)
        attributes = dict(path.attributes)
        closed = bool(path.closed)
    except (AttributeError, TypeError):
        return None
    on_curve = [index for index, node in enumerate(nodes) if node.type != OFFCURVE]
    if len(on_curve) < 2:
        return None
    following = {}
    pairs = zip(on_curve, on_curve[1:] + ([on_curve[0]] if closed else []))
    for start, end in pairs:
        following[start] = nodes[end].type
    cloned = []
    for index in range(len(nodes) - 1, -1, -1):
        node = nodes[index]
        if node.type == OFFCURVE:
            kind = OFFCURVE
        elif not closed and index == on_curve[-1]:
            kind = LINE  # the new start of an open path has no segment arriving
        else:
            kind = following.get(index, LINE)
        cloned.append(_PlainNode(xy(node)[0], xy(node)[1], kind, _copied_data(node),
                                 bool(getattr(node, 'smooth', False))))
    clone = _PlainPath(cloned, closed, attributes)
    clone._from_reverse = True
    reverse_stroke_data(clone)
    return clone


def _aligned_curves(contours, replacement):
    """`replacement` rotated onto `contours` when it is the same corners.

    The clockwise walk can start on another piece. It is the same outline when
    every corner coincides and the pieces around it are the same kind; only
    the handles differ. Anything else is left as built."""
    if len(contours) != len(replacement):
        return None
    used = set()
    aligned = []
    for contour in contours:
        kinds = [kind for kind, _ in contour]
        start = contour[0][1][0]
        found = None
        for index, other in enumerate(replacement):
            if index in used or len(other) != len(contour):
                continue
            for shift in range(len(other)):
                rotated = other[shift:] + other[:shift]
                if [kind for kind, _ in rotated] != kinds:
                    continue
                origin = rotated[0][1][0]
                if abs(origin[0] - start[0]) > 0.5 or abs(origin[1] - start[1]) > 0.5:
                    continue
                ends = [piece[1][-1] for piece in contour]
                other_ends = [piece[1][-1] for piece in rotated]
                if any(min(abs(a[0]-b[0]) + abs(a[1]-b[1]) for b in other_ends) > 0.5
                       for a in ends):
                    continue
                found = list(rotated)
                used.add(index)
                break
            if found is not None:
                break
        if found is None:
            return None
        aligned.append(found)
    return aligned


def _gathered_outline(path, defaults, items, hint=(), base_only=False, detect=False):
    """(segments, cached geometry, original-node map) of a path; with
    `base_only` its outline before any crossing rounding: (contours, report,
    edges, cap points, crossings, crossing layout), the crossings found also
    without crossing rounding when `detect` is set."""
    with PROFILE.section('outline inputs (segments, corners)'):
        with PROFILE.section('  inputs: segments'):
            source_segments = segments_for_path(path, defaults, items)
        with PROFILE.section('  inputs: path attributes'):
            closed = bool(path.closed)
            attributes = path.attributes
            caps = (attributes.get(CAP_START_KEY, 'flat'), attributes.get(CAP_END_KEY, 'flat'))
            angles = (cut_angle(path, CAP_START_ANGLE_KEY), cut_angle(path, CAP_END_ANGLE_KEY))
            cap_curves = (cap_curve_of(path, False) if cap_curve_enabled(path, False) else None,
                          cap_curve_of(path, True) if cap_curve_enabled(path, True) else None)
            tangents = {key: cap_tangent_of(path, *key) for key in CAP_TANGENT_KEYS}
            on_curve = _on_curve(items, closed)
            cap_handles = {}
            if on_curve and not closed:
                for at_end, entry in ((False, on_curve[0]), (True, on_curve[-1])):
                    cap_handles[at_end] = tuple(cap_handle_of(entry[3], side)
                                                for side in ('left', 'right'))
        with PROFILE.section('  inputs: virtual nodes'):
            specs = virtual_nodes(path, len(source_segments), items)
        with PROFILE.section('  inputs: width profile'):
            source_segments, specs = apply_profile(source_segments, specs,
                                                   path_profile(path), bool(path.closed))
        with PROFILE.section('  inputs: corners'):
            source_corners = corner_specs(path, items)
            source_bevels = bevel_specs(path, items)
            source_rounds = fold_round_specs(path, items)
            crossing = crossing_spec(path)
        source_offsets = [(corner_offset_of(data, 'left'), corner_offset_of(data, 'right'))
                          for _, _, _, data in _on_curve(items, closed)]
        source_handles = [tuple(corner_handle_of(data, side, incoming) +
                                (corner_handle_mode_of(data, side, incoming),)
                                for side in ('left', 'right') for incoming in (True, False))
                          for _, _, _, data in _on_curve(items, closed)]
        source_shears = tuple(shear_of(data) for _, _, _, data in _on_curve(items, closed))
        independent = any(spec['side'] != 'both' for spec in specs)
        if independent:
            left_specs = [spec for spec in specs if spec['side'] in ('left', 'both')]
            right_specs = [spec for spec in specs if spec['side'] in ('right', 'both')]
            segments, left_breaks, left_smooths, corners, left_map = \
                expanded_virtual_segments(source_segments, left_specs, source_corners, closed)
            right_segments, right_breaks, right_smooths, _, right_map = \
                expanded_virtual_segments(source_segments, right_specs, source_corners, closed)
            breaks = {'left': left_breaks['left'], 'right': right_breaks['right']}
            smooths = left_smooths
            node_map = None
            right_segments = tuple(right_segments)
        else:
            segments, breaks, smooths, corners, node_map = expanded_virtual_segments(
                source_segments, specs, source_corners, closed)
            right_segments = right_smooths = right_map = left_map = None
        if source_bevels is None:
            bevels = None
        elif independent:
            bevels = tuple(source_bevels)
        else:
            bevels = tuple(source_bevels[index] if index is not None and
                           index < len(source_bevels) else None for index in node_map)
        if source_rounds is None or independent:
            fold_rounds = None
        else:
            fold_rounds = tuple(sorted(
                (k, source_rounds[index]) for k, index in enumerate(node_map)
                if index is not None and index in source_rounds)) or None
        if not any(source_shears):
            shears = None
        elif independent:
            shears = tuple((k, value) for k, value in enumerate(source_shears)
                           if value is not None)
        else:
            shears = tuple((k, source_shears[index]) for k, index in enumerate(node_map)
                           if index is not None and index < len(source_shears) and
                           source_shears[index] is not None) or None
        arc = arc_of(path, defaults)
        segments = tuple(segments)
        key = ('curves', arc, segments, right_segments, closed, caps, angles, cap_curves,
               defaults.italic_angle, tuple(sorted(breaks['left'])),
               tuple(sorted(breaks['right'])), tuple(sorted(smooths)),
               tuple(sorted(right_smooths)) if independent else (),
               tuple(left_map) if independent else (),
               tuple(right_map) if independent else (),
               tuple(None if c is None else tuple(sorted(c.items())) for c in corners),
               tuple(source_offsets), tuple(source_handles), bevels, crossing, fold_rounds,
               shears, tuple(sorted(tangents.items())),
               tuple(sorted((end, pair) for end, pair in cap_handles.items())))

    def compute():
        collected, edges, cap_points = [], {}, {}
        contours = outline_curves(list(segments), closed, caps[0], caps[1],
                                  italic_angle=defaults.italic_angle,
                                  start_angle=angles[0], end_angle=angles[1],
                                  corner_radii=corners, report=collected, edges=edges,
                                  breaks=breaks, smooth_virtuals=smooths,
                                  right_segments=right_segments,
                                  right_corner_radii=source_corners if independent else None,
                                  left_map=left_map, right_map=right_map,
                                  right_smooth_virtuals=right_smooths if independent else (),
                                  cap_start_curve=cap_curves[0],
                                  cap_end_curve=cap_curves[1], cap_out=cap_points,
                                  bevels=None if independent else bevels,
                                  right_bevels=bevels if independent else None,
                                  fold_rounds=dict(fold_rounds) if fold_rounds else None,
                                  arc=arc)
        if shears:
            frames = _node_frames(source_segments if independent else segments, closed)
            contours = shear_outline_vertices(
                contours, edges, {k: (angle,) + frames[k] for k, angle in shears
                                  if k < len(frames)})
        if any(delta != (0.0, 0.0) for pair in source_offsets for delta in pair) or \
                any(delta[:2] != (0.0, 0.0) for handles in source_handles for delta in handles):
            if independent:
                # Independent sides report their edges by original node index.
                offsets = dict(enumerate(source_offsets))
                handles = dict(enumerate(source_handles))
            else:
                offsets = {expanded_index: source_offsets[original_index]
                           for expanded_index, original_index in enumerate(node_map)
                           if original_index is not None and original_index < len(source_offsets)}
                handles = {expanded_index: source_handles[original_index]
                           for expanded_index, original_index in enumerate(node_map)
                           if original_index is not None and original_index < len(source_handles)}
            before = dict(edges)
            contours = move_outline_vertices(contours, edges, offsets, handles)
            if 'corners' in cap_points:
                cap_points['corners'] = _moved_cap_corners(cap_points['corners'],
                                                           before, edges)
        if any(value is not None for value in tangents.values()):
            aimed = [(at_end, corner, inward, angle)
                     for at_end, _, corner, inward, angle in
                     _cap_tangent_targets(path, caps, segments,
                                          cap_points.get('corners'), tangents)
                     if angle is not None]
            before_aim = contours
            contours = aim_cap_handles(contours, [(corner, inward, angle)
                                                  for _, corner, inward, angle in aimed])
            # A page angle tuned on a wide master swings a long thin edge off
            # its nib. Keep the turn only as far as a quarter of the half-nib.
            limits = []
            for at_end, corner, inward, _ in aimed:
                nib = segments[-1][3] if at_end else segments[0][2]
                limits.append((corner, inward, 0.25 * min(abs(nib[0]), abs(nib[1])) / 2.0))
            contours = limit_cap_handles(contours, before_aim, limits)
        if any(abs(value) > 1e-12 for pair in cap_handles.values() for delta in pair
               for value in delta):
            shifts = [(corner, inward, cap_handles[at_end][0 if side == 'left' else 1])
                      for at_end, side, corner, inward, _ in _cap_tangent_targets(
                          path, caps, segments, cap_points.get('corners'), tangents)
                      if cap_handles[at_end][0 if side == 'left' else 1] != (0.0, 0.0)]
            contours = offset_cap_handles(contours, shifts)
        # The fit follows path order. A counter-clockwise path (a vertical flip
        # reverses this shoulder, a horizontal one does not, so both flips leave
        # it reversed) is built from its clockwise walk instead, which is the
        # mirror of the stroke it was copied from. Handles and reports stay on
        # this path's own nodes.
        aligned = None
        if _path_area(path, items) > 0 and not getattr(path, '_from_reverse', False):
            turned = _reversed_stroke(path)
            if turned is not None:
                other = _gathered_outline(turned, defaults, path_nodes(turned), (), True, False)
                aligned = _aligned_curves(contours, other[0])
                if aligned is not None:
                    contours = aligned
        # The canonical walk has already fitted its thickness. Fitting the
        # aligned result again makes the same bend run through the search twice.
        if not independent and aligned is None:
            # Nodes whose outline corners or cap controls were placed by hand
            # keep that placement. An inflected cubic with none of them is
            # brought back onto the nib (see settle_ribbon).
            placed = set()
            for index, (offsets, handles) in enumerate(zip(source_offsets, source_handles)):
                if any(abs(value) > 1e-6 for pair in offsets for value in pair) or \
                        any(abs(value) > 1e-6 for handle in handles for value in handle[:2]):
                    placed.add(index)
            if not closed and cap_handles:
                for at_end, pair in cap_handles.items():
                    if any(abs(value) > 1e-6 for delta in pair for value in delta):
                        placed.add(len(on_curve) - 1 if at_end else 0)
            # A sheared node has already been slid along its tangent. Settling
            # a segment that meets it would pull that slide back towards the nib.
            sheared = {index for index, shear in enumerate(source_shears) if shear}
            skip = {expanded for expanded, original in enumerate(node_map)
                    if original in placed or original in sheared}
            with PROFILE.section('  fit stroke thickness'):
                contours = settle_ribbon(contours, segments, edges, closed, skip)
        crossings = contour_crossings(contours, holes_only=False) if look else ()
        layout = tuple(((first[0], first[1]), (second[0], second[1]))
                       for _, first, second, _ in crossings)
        return contours, collected, edges, cap_points, crossings, layout

    look = detect or crossing is not None
    base = _cached(('base', look) + key, compute)
    if base_only:
        return base

    def rounded():
        contours, collected, edges, cap_points, crossings, layout = base
        rounding = {}
        if crossing is not None:
            part, fillets = _joining(contours, crossings, crossing)
            contours = joined_outline(
                contours, crossings, part, fillets,
                ranges=_crossing_ranges(layout, [other[0] for other in hint]),
                report=rounding, others=[dict(other[1]) for other in hint])
        # Slot 3 keeps the outline as GSPaths once built (see _outline_paths);
        # slot 5 where the crossings were (see crossing_layout), slot 6 the
        # rounded corners (see crossing_hole_widgets).
        return [contours, collected, edges, None, cap_points, layout, rounding]

    return segments, _cached(key + (crossing, hint), rounded), node_map


def curves_for_path(path, defaults=None, report=None, items=None):
    defaults = _resolve(defaults, path)
    items = path_nodes(path) if items is None else items
    _, cached, _ = _outline(path, defaults, items)
    contours, collected = cached[:2]
    if report is not None:
        report.extend(dict(widget) for widget in collected)  # callers annotate them
    return contours


def _outline_paths(path, defaults, items, upright=False):
    """GSPaths of a centerline's outline. Glyphs prepares the whole layer again
    for every mouse event while a node moves, so the outline of each unchanged
    stroke is built once and handed out as copies (one call instead of one
    GSNode per point). `upright` turns them counter-clockwise (see
    generated_paths), for conversion and export."""
    _, cached, _ = _outline(path, _resolve(defaults, path), items)
    if upright:
        return generated_paths(path, contours=cached[0], upright=True)
    templates = cached[3]
    if templates is None:
        with PROFILE.section('build outline GSPaths'):
            templates = cached[3] = generated_paths(path, contours=cached[0], upright=False)
    if not all(hasattr(template, 'copy') for template in templates):
        # plain Python paths (tests)
        return generated_paths(path, contours=cached[0], upright=False)
    with PROFILE.section('copy outline GSPaths'):
        copies = [template.copy() for template in templates]
        for copied in copies:
            if not is_outline(copied):
                copied.attributes[OUTLINE_KEY] = True
    return copies


def _ink_area(contours):
    return sum(_area([point for piece in contour for _, point in _flat_piece(piece, 8)[:-1]])
               for contour in contours if contour)


def _ink_clockwise(contours):
    """Use Glyphs' clockwise outer contours and counter-clockwise counters.

    Reversing self-crossing strokes to counter-clockwise makes Glyphs discard
    their enclosed white loops while preparing preview and export paths.
    Keep the entire stroke oriented together so its counters retain their
    opposite direction and separate strokes have consistent winding.
    """
    return [_reverse(contour) for contour in contours] if _ink_area(contours) > 0 else list(contours)


def _stable_unit(value):
    """A coordinate that is only rounding error away from a whole or half unit.

    Glyphs quantizes outline points to whole units. 790.5 and a join that
    landed at 790.4999996 are the same edge, but they round to 791 and 790,
    so a level stroke comes out slanted.
    """
    nearest = round(value * 2.0) / 2.0
    if abs(value - nearest) <= 1e-4:
        return nearest
    return value


def _stable_point(point):
    return (_stable_unit(point[0]), _stable_unit(point[1]))


def generated_paths(path, defaults=None, contours=None, upright=True):
    """GSPaths of an outline. `upright` turns them as Glyphs expects (see
    _ink_clockwise); the preview keeps them as built, as Glyphs draws
    the overlaps of counter-clockwise outlines merged, and while editing the
    stroke parts are easier to follow apart."""
    result = []
    contours = curves_for_path(path, defaults) if contours is None else contours
    for contour in (_ink_clockwise(contours) if upright else contours):
        if not contour:
            continue
        new_path = GSPath()
        new_path.attributes[OUTLINE_KEY] = True
        new_path.closed = True
        start = _stable_point(contour[0][1][0])
        new_path.nodes.append(GSNode(start, LINE))
        for kind, points in contour:
            if kind == 'cubic':
                new_path.nodes.append(GSNode(_stable_point(points[1]), OFFCURVE))
                new_path.nodes.append(GSNode(_stable_point(points[2]), OFFCURVE))
                new_path.nodes.append(GSNode(_stable_point(points[3]), CURVE))
            else:
                new_path.nodes.append(GSNode(_stable_point(points[1]), LINE))
        # Glyphs closes from its last node back to the first. No extra zero edge,
        # also where rounding left the contour's end a hair off its start (which
        # would give one master a node more than the others).
        last = xy(new_path.nodes[-1]) if len(new_path.nodes) > 1 else None
        if last is not None and abs(last[0] - start[0]) < 1e-6 and \
                abs(last[1] - start[1]) < 1e-6:
            if contour[-1][0] == 'cubic':
                new_path.nodes[0].type = CURVE
            new_path.nodes.pop()
        result.append(new_path)
    return result


def glyph_enabled(glyph):
    return bool(glyph) and flag(glyph.userData.get(GLYPH_KEY))


def active(path):
    try:
        glyph = path.parent.parent
    except AttributeError:
        glyph = None
    return enabled(path) and (glyph is None or glyph_enabled(glyph))


def set_glyph_enabled(glyph, state):
    """Toggle one glyph and prepare its centerlines across all layers."""
    glyph.userData[GLYPH_KEY] = bool(state)
    for layer in glyph.layers:
        cleanup_legacy_layer(layer)
        normalize_layer(layer, state)


def is_outline(path):
    return flag(path.attributes.get(OUTLINE_KEY))


def _valid_structure(path, types=None):
    """Only lines and cubics (two off-curves before a curve node): what
    segments_for_path accepts, checked without computing any widths."""
    if types is None:
        types = [node.type for node in path.nodes]
    if not any(kind != OFFCURVE for kind in types):
        return False
    if path.closed:
        first = next(i for i, kind in enumerate(types) if kind != OFFCURVE)
        types = types[first+1:] + types[:first+1]
    else:
        if types[0] == OFFCURVE:
            types = types[next(i for i, kind in enumerate(types) if kind != OFFCURVE):]
        types = types[1:]
    controls = 0
    for kind in types:
        if kind == OFFCURVE:
            controls += 1
            continue
        if controls not in (0, 2) or (controls == 2 and kind != CURVE):
            return False
        controls = 0
    return controls == 0


def _is_centerline(path):
    if generated(path) or is_outline(path) or not path.nodes:
        return False
    return _valid_structure(path)


def normalize_layer(layer, state):
    """Make every path's stroke flag follow the glyph's ON/OFF state.

    Paths drawn after switching ON get the stroke defaults; paths pasted into an
    OFF glyph lose the flag (their widths and caps are kept for later).
    Returns True when anything changed.
    """
    changed = False
    for path in layer.paths:
        # A path marked as a fill stays one, whichever way the glyph is switched.
        if plain_fill(path):
            if enabled(path) or not flag(path.attributes.get('fill', False)):
                path.attributes[PATH_KEY] = False
                path.attributes['fill'] = True
                changed = True
            continue
        if not state:
            if enabled(path):
                # Keep widths and caps so switching back ON restores the stroke.
                path.attributes[PATH_KEY] = False
                if ORIGINAL_FILL_KEY in path.attributes:
                    path.attributes['fill'] = path.attributes[ORIGINAL_FILL_KEY]
                changed = True
            continue
        if not _is_centerline(path):
            continue
        if not enabled(path):
            if ORIGINAL_FILL_KEY not in path.attributes:
                path.attributes[ORIGINAL_FILL_KEY] = flag(path.attributes.get('fill', True))
            path.attributes[PATH_KEY] = True
            path.attributes['fill'] = False
            changed = True
        for key in (CAP_START_KEY, CAP_END_KEY):
            if key not in path.attributes:
                path.attributes[key] = 'flat'
                changed = True
        changed = migrate_path(path) or changed
        changed = bind_stroke_component_anchors(path) or changed
    if state:
        # Corners can arrive by paste; make sure the glyph is known to use them.
        paths = list(layer.paths)
        if paths and not _glyph_has_corners(paths[0]):
            if any(has_live_corners(path_nodes(path)) for path in paths):
                note_corner(paths[0])
    return changed


def _pop(mapping, key):
    try:
        del mapping[key]
    except (KeyError, TypeError):
        pass


def cleanup_legacy_layer(layer):
    """Remove outline paths and hairline strokes left in the file by an earlier build."""
    changed = False
    for path in list(layer.paths):
        if generated(path):
            layer.shapes.remove(path)
            changed = True
        elif path.attributes.get(LEGACY_HAIRLINE_KEY):
            _pop(path.attributes, 'strokeWidth')
            _pop(path.attributes, LEGACY_HAIRLINE_KEY)
            changed = True
        for key in LEGACY_KEYS:
            if key in path.attributes:
                _pop(path.attributes, key)
                changed = True
    return changed


class _MovingOutlines:
    """Share expanded paths between frames of the same drag gesture."""

    def __init__(self, cache, exact=False):
        """`exact`: reuse only where the stroke stands, not moved."""
        self.cache, self.exact = cache, exact
        self.pending = {}
        self.reused = set()

    def copy_at(self, index, path, items, defaults):
        # These paths can depend on sibling geometry or persistent layer data.
        if crossing_spec(path) is not None or path.attributes.get(VIRTUAL_KEY):
            return None
        origin = items[0][2]
        relative_items = [(node, kind, tuple(round(value - base, 9)
                                            for value, base in zip(position, origin)), data)
                          for node, kind, position, data in items]
        key = _outline_fingerprint(path, _resolve(defaults, path), relative_items)
        if key is None:
            return None
        entry = self.cache.get(index)
        if entry is None or entry[0] != key or self.exact and entry[1] != origin:
            self.pending[id(path)] = (index, key, origin)
            return None
        _, old_origin, outlines = entry
        dx, dy = sub(origin, old_origin)
        copies = [outline.copy() for outline in outlines]
        for outline in copies:
            if not is_outline(outline):
                outline.attributes[OUTLINE_KEY] = True
            if dx or dy:
                outline.applyTransform((1, 0, 0, 1, dx, dy))
        self.reused.add(id(path))
        return copies

    def remember(self, plan):
        for path, outlines in plan:
            entry = self.pending.get(id(path))
            if entry is not None:
                index, key, origin = entry
                self.cache[index] = key, origin, [outline.copy() for outline in outlines]


_PART_OUTLINES = collections.OrderedDict()  # (glyph, layer id): (parts content, cache)
_PART_OUTLINES_SIZE = 8


def part_outline_cache(layer):
    """A cache for expand_layer(part_cache=...) that keeps the strokes with corner
    or cap parts of an edited layer finished, parts included, until the stroke
    or a part changes: Glyphs takes longer to attach a part than the stroke
    takes. None for a layer without parts."""
    try:
        content = _part_content([layer])
        if not content:
            return None
        key = (_font_key(layer.parent), str(layer.layerId))
        with _CACHE_LOCK:
            kept = _PART_OUTLINES.get(key)
        if kept is None or kept[0] != content:
            kept = (content, {})
            _remember(_PART_OUTLINES, _PART_OUTLINES_SIZE, key, kept)
        return kept[1]
    except Exception:
        return None  # plain objects (tests), detached layers


# Finished preview outlines by the stroke's place (glyph, layer, shape index),
# with what they were made from. Only one stroke changes in a frame of a drag,
# and each frame asks twice for all of them (Glyphs' preview and Stem
# Thickness): one call describing a path tells that its outline still holds,
# where reading its nodes takes several calls for each.
_KEPT_STROKES = collections.OrderedDict()
_KEPT_STROKES_SIZE = 2048


class _KeptStrokes(object):
    def __init__(self, layer, glyph_on, defaults):
        self.place = None
        try:
            from Foundation import NSArray
            self._array = NSArray
            glyph = layer.parent
            if glyph is None or _glyph_flag(glyph, GLYPH_CROSSINGS_KEY):
                return  # joined crossings follow every other master
            # Corners in other masters are read once per change too, see
            # _rounded_elsewhere.
            change = str(glyph.lastChange) if any(
                _glyph_flag(glyph, key) for key in (GLYPH_CORNERS_KEY, GLYPH_BEVELS_KEY)) else None
            self.context = (glyph_on, defaults.key(), repr(profiles(font_of(glyph))),
                            _described(_kept_store(layer)), str(glyph.name), change)
            self.place = (_font_key(glyph), str(layer.layerId))
        except Exception:
            self.place = None  # plain objects (tests), detached layers

    def find(self, index, path, moving):
        """(known, outlines): None for a path that is no stroke."""
        self.content = None
        if self.place is None:
            return False, None
        try:
            self.content = path.pyobjc_instanceMethods.propertyListValueFormat_(3)
        except Exception:
            return False, None
        self.writes = _BOOKKEEPING[0]
        with _CACHE_LOCK:
            entry = _KEPT_STROKES.get(self.place + (index,))
        if entry is None or entry[0] != self.context or entry[1] != self.content:
            return False, None
        if entry[3] and moving:
            return False, None  # _MovingOutlines keeps the attached parts as well
        return True, None if entry[2] is None else self._copies(entry[2])

    def _copies(self, outlines):
        return list(self._array.alloc().initWithArray_copyItems_(outlines, True))

    def keep(self, index, path, outlines):
        if self.content is None or _BOOKKEEPING[0] != self.writes:
            return  # reading it bound anchors: the path was another before
        _remember(_KEPT_STROKES, _KEPT_STROKES_SIZE, self.place + (index,),
                  (self.context, self.content,
                   None if outlines is None else self._copies(outlines),
                   bool(path.attributes.get(STROKE_COMPONENTS_KEY))))


def _expansion_plan(layer, glyph_on=None, defaults=None, blends=False, upright=False, moving=None):
    if defaults is None:
        defaults = layer_defaults(layer)
    if glyph_on is False:
        return []
    plan = []
    kept = None if blends or upright else _KeptStrokes(layer, glyph_on, defaults)
    for index, path in enumerate(list(layer.shapes)):
        if not isinstance(path, GSPath):
            continue
        if kept is not None:
            known, outlines = kept.find(index, path, moving is not None)
            if known:
                if outlines is not None:
                    plan.append((path, outlines))
                continue
        if generated(path) or is_outline(path) or plain_fill(path) or \
                not (glyph_on or enabled(path)):
            if kept is not None:
                kept.keep(index, path, None)
            continue
        with PROFILE.section('read nodes (prepare)'):
            items = path_nodes(path)  # read once for the check and the outline
        if not items or not _valid_structure(path, [item[1] for item in items]):
            continue
        if moving is not None:
            copies = moving.copy_at(index, path, items, defaults)
            if copies is not None:
                plan.append((path, copies))
                continue
        if blends and not path.attributes.get(STROKE_COMPONENTS_KEY):
            with PROFILE.section('look up blended outline'):
                contours = _blended_outline(path, items, defaults)
            if contours is not None:
                with PROFILE.section('build outline GSPaths'):
                    plan.append((path, generated_paths(path, contours=contours,
                                                       upright=upright)))
                continue
        try:
            outlines = _outline_paths(path, defaults, items, upright)
        except ValueError:
            continue
        if kept is not None:
            kept.keep(index, path, outlines)
        plan.append((path, outlines))
    if upright:
        # Match the dominant existing fill's outer contour, including fonts
        # whose paths use the opposite convention to Glyphs' default.
        areas = [_ink_area([node_contour(path)]) for path in layer.paths
                 if plain_fill(path) and path.closed]
        if areas and max(areas, key=abs) > 0:
            for _, outlines in plan:
                for outline in outlines:
                    outline.reverse()
    return plan


def stroke_component_targets(path, outlines, index, side, defaults=None):
    """Resolve a centerline position to unique generated on-curve nodes."""
    items = path_nodes(path)
    on_curve = _on_curve(items, bool(path.closed))
    if not 0 <= index < len(on_curve):
        return None
    if side == 'cap' and (path.closed or index not in (0, len(on_curve) - 1)):
        return None
    pair = next((points for node, points in edges_for_path(path, defaults, items)
                 if node == on_curve[index][0]), None)
    if pair is None:
        return None
    if not path.closed and index in (0, len(on_curve) - 1):
        _, cached, _ = _outline(path, _resolve(defaults, path), items)
        pair = cached[4].get('corners', {}).get('start' if index == 0 else 'end', pair)
    if side != 'cap':
        pair = (pair[0 if side == 'left' else 1],)
    matches = []
    for point in pair:
        found = [(outline, node) for outline in outlines for node in outline.nodes
                 if node.type != OFFCURVE and length(sub(xy(node), point)) < 1e-4]
        if len(found) != 1:
            return None
        matches.append(found[0])
    outline, first = matches[0]
    if len(matches) == 1:
        return outline, first, None
    other, second = matches[1]
    if other != outline or first == second:
        return None
    nodes = [node for node in outline.nodes if node.type != OFFCURVE]
    if nodes[(nodes.index(first) + 1) % len(nodes)] == second:
        return outline, first, second
    if nodes[(nodes.index(second) + 1) % len(nodes)] == first:
        return outline, second, first
    return None


def _component_anchor_indices(nodes):
    """{anchor: [on-curve indices that carry it]}."""
    indices = {}
    for index, node in enumerate(nodes):
        anchor = node.userData.get(STROKE_COMPONENT_ANCHOR_KEY)
        if anchor:
            indices.setdefault(str(anchor), []).append(index)
    return indices


def stroke_component_specs(path):
    """Resolve saved component anchors to the current on-curve indices."""
    raw = path.attributes.get(STROKE_COMPONENTS_KEY) or ()
    if not raw:
        return []
    specs = [dict(spec) for spec in raw]
    if not any(spec.get('anchor') for spec in specs):
        return specs
    indices = _component_anchor_indices(
        node for node in path.nodes if node.type != OFFCURVE)
    resolved = []
    for spec in specs:
        anchor = spec.get('anchor')
        if anchor:
            found = indices.get(str(anchor), ())
            # A copied node brings its anchor along: of several, the one still
            # at the saved index is meant.
            index = found[0] if len(found) == 1 else int(spec['node'])
            if index not in found:
                continue  # deleted or ambiguous; never jump to a different node
            spec['node'] = index
        resolved.append(spec)
    return resolved


def stroke_component_anchor(node):
    anchor = node.userData.get(STROKE_COMPONENT_ANCHOR_KEY)
    if not anchor:
        anchor = uuid.uuid4().hex[:16]
        node.userData[STROKE_COMPONENT_ANCHOR_KEY] = anchor
    return str(anchor)


def _separate_component_anchors(path, raw, nodes):
    """Nodes that share an anchor (one is a copy of the other): each that has
    parts, told by their saved index, gets an anchor of its own, and the rest
    lose theirs. Left alone where no part says which node it is on."""
    specs = [dict(spec) for spec in raw]
    changes = []
    for anchor, found in _component_anchor_indices(nodes).items():
        if len(found) < 2:
            continue
        sharing = [spec for spec in specs if str(spec.get('anchor')) == anchor]
        used = sorted({int(spec['node']) for spec in sharing}.intersection(found))
        if sharing and not used:
            continue
        changes.append((found, used, sharing))
    if not changes:
        return False
    with _without_undo(_layer_of(path)):
        for found, used, sharing in changes:
            for index in found:
                if used and index == used[0]:
                    continue  # keeps the anchor
                del nodes[index].userData[STROKE_COMPONENT_ANCHOR_KEY]
                if index in used:
                    anchor = stroke_component_anchor(nodes[index])
                    for spec in sharing:
                        if int(spec['node']) == index:
                            spec['anchor'] = anchor
        path.attributes[STROKE_COMPONENTS_KEY] = specs
    return True


def bind_stroke_component_anchors(path):
    """Migrate index-only entries on the editable layer before nodes move, and
    give copied nodes that share an anchor one each."""
    raw = path.attributes.get(STROKE_COMPONENTS_KEY) or ()
    if not raw:
        return False
    nodes = [node for node in path.nodes if node.type != OFFCURVE]
    separated = _separate_component_anchors(path, raw, nodes)
    raw = path.attributes.get(STROKE_COMPONENTS_KEY) or ()
    if all(spec.get('anchor') for spec in raw):
        return separated
    specs = [dict(spec) for spec in raw]
    legacy = [(spec, int(spec['node'])) for spec in specs if not spec.get('anchor')]
    legacy = [(spec, index) for spec, index in legacy if 0 <= index < len(nodes)]
    if not legacy:
        return separated
    with _without_undo(_layer_of(path)):
        for spec, index in legacy:
            spec['anchor'] = stroke_component_anchor(nodes[index])
        path.attributes[STROKE_COMPONENTS_KEY] = specs
    return True


def _component_attachments(path, outlines, defaults=None):
    attachments = []
    segments = None
    for spec in stroke_component_specs(path):
        index, side, name = int(spec['node']), str(spec['side']), str(spec['name'])
        if side not in ('left', 'right', 'cap'):
            continue
        target = stroke_component_targets(path, outlines, index, side, defaults)
        if target is None:
            count = sum(1 for node in path.nodes if node.type != OFFCURVE)
            if side == 'cap' and (path.closed or index not in (0, count - 1)):
                continue  # the stroke was drawn on from here: no end to cap
            print('Variable Stroke: cannot attach %s at node %d (%s)' % (name, index + 1, side))
            continue
        if flag(spec.get('smooth')):
            if segments is None:
                segments, _ = apply_profile(segments_for_path(path, defaults), [],
                                            path_profile(path), bool(path.closed))
            adjacent = (index - 1, index)
            spec['_splice_segments'] = tuple(
                segments[k % len(segments)] for k in adjacent
                if segments and (path.closed or 0 <= k < len(segments)))
        if (stroke_component_options(spec, side)[0] == CUT_ALIGNMENT
                and stroke_component_can_cut(path, index)):
            partner = _flat_apex_partner(path, index)
            if partner is None:
                cap = stroke_component_targets(path, outlines, index, 'cap', defaults)
                if cap is not None:
                    spec['_cut_end'] = xy(cap[2] if cap[1] == target[1] else cap[1])
            else:
                other = stroke_component_targets(path, outlines, partner, side, defaults)
                if other is not None and other[0] == target[0]:
                    spec['_cut_end'] = xy(other[1])
        attachments.append((spec, *target))
    return attachments


# Snap of a corner component that stands on the cut of a line end or on a flat
# apex. Glyphs has no such snap; builds without it read the value as 0, "left".
CUT_ALIGNMENT = 16


# The short line of a flat apex is at most this share of the strokes beside it.
_FLAT_APEX_SHARE = 1 / 3.0


def _flat_apex_partner(path, index):
    """The on-curve node at the other end of the flat apex that `index` belongs
    to, or None: a short line between two long strokes that turn the same way
    (the top of an A), whose edge ends them as a cut ends a line."""
    nodes = list(path.nodes)
    on_curve = [i for i, node in enumerate(nodes) if node.type != OFFCURVE]
    count, closed = len(on_curve), bool(path.closed)
    if count < 4 or not 0 <= index < count:
        return None

    def at(k):
        return xy(nodes[on_curve[k % count]])
    best = None
    for step in (-1, 1):
        first, last = sorted((index, index + step))
        if not closed and (first < 1 or last > count - 2):
            continue
        if (on_curve[last % count] - on_curve[first % count]) % len(nodes) != 1:
            continue  # a curve
        size = length(sub(at(last), at(first)))
        beside = min(length(sub(at(first), at(first - 1))), length(sub(at(last + 1), at(last))))
        if size < 1e-6 or size > beside * _FLAT_APEX_SHARE:
            continue
        # The ways the strokes arrive and go on, by their handles if any.
        flat = sub(at(last), at(first))
        arrive = sub(at(first), xy(nodes[on_curve[first % count] - 1]))
        leave = sub(xy(nodes[(on_curve[last % count] + 1) % len(nodes)]), at(last))
        turns = (arrive[0] * flat[1] - arrive[1] * flat[0]) * \
            (flat[0] * leave[1] - flat[1] * leave[0])
        if turns > 0 and (best is None or size < best[0]):
            best = size, (index + step) % count
    return None if best is None else best[1]


def stroke_component_can_cut(path, index):
    """Whether the on-curve node `index` has a cut for a part to stand on: a line
    end, or a corner of a flat apex."""
    count = sum(1 for node in path.nodes if node.type != OFFCURVE)
    return not path.closed and index in (0, count - 1) or \
        _flat_apex_partner(path, index) is not None


def stroke_component_options(spec, side):
    """Decode the snap and fit bits, including earlier combined values."""
    options = spec.get('alignment')
    if options is None:
        options = 10 if side == 'cap' else 0
    options = int(options)
    if options & CUT_ALIGNMENT and side != 'cap':
        return CUT_ALIGNMENT, flag(spec.get('fit'))
    return options & 7, flag(spec['fit']) if 'fit' in spec else bool(options & 8)


def _apply_stroke_components(layer, attachments):
    if not attachments:
        return
    for spec, outline, first, second in attachments:
        if first not in outline.nodes or (second is not None and second not in outline.nodes):
            continue
        # Native caps follow the edge from node1 to node2. With the clockwise
        # export outline the edge runs the other way and can fold the cap.
        reverse_cap = second is not None and _ink_area([node_contour(outline)]) < 0
        if reverse_cap:
            outline.reverse()
            first, second = second, first
        try:
            _decompose_stroke_component(layer, spec, outline, first, second)
        finally:
            if reverse_cap:
                outline.reverse()


def _splice_width(center, segments):
    """Width across the adjacent centerline nearest the component splice."""
    best = None
    for segment in segments:
        kind, points, start, end = segment[:4]
        if kind == 'line':
            tangent = sub(points[1], points[0])
            offset = sub(center, points[0])
            distance_squared = tangent[0] ** 2 + tangent[1] ** 2
            t = min(1.0, max(0.0, (offset[0] * tangent[0] + offset[1] * tangent[1]) /
                             distance_squared)) if distance_squared > 1e-12 else 0.0
            point = add(points[0], mul(tangent, t))
        else:
            # Search the nearby segment, then refine around its nearest sample.
            def distance(t):
                return length(sub(cubic(*points, t), center))

            t = min((k / 16 for k in range(17)), key=distance)
            lo, hi = max(0.0, t - 1 / 16), min(1.0, t + 1 / 16)
            for _ in range(8):
                a, z = (2 * lo + hi) / 3, (lo + 2 * hi) / 3
                if distance(a) < distance(z):
                    hi = z
                else:
                    lo = a
            t = min((t, (lo + hi) / 2), key=distance)
            point = cubic(*points, t)
            tangent = cubic_derivative(*points, t)
        if length(tangent) < 1e-6:
            tangent = sub(points[-1], points[0])
        span = length(sub(point, center))
        if best is None or span < best[0]:
            rotation = start[3] + ((end[3] - start[3] + 90) % 180 - 90) * t
            width, height, offset = (a + (z - a) * t for a, z in zip(start[:3], end[:3]))
            factor = _Modulation(kind, points, segment[4]).factor(t) if len(segment) > 4 else 1.0
            nib = (width * factor, height * factor, offset, rotation)
            left, right = nib_edges(point, tangent, nib)
            best = span, length(sub(left, right))
    return best[1] if best is not None else None


def _stroke_edges_before_component(nodes):
    """Original outline pieces pointing away from each surviving on-curve node."""
    on_curve = [i for i, node in enumerate(nodes) if node.type != OFFCURVE]
    edges = {}
    for start, end in zip(on_curve, on_curve[1:] + on_curve[:1]):
        stop = end if start < end else end + len(nodes)
        points = tuple(xy(nodes[i % len(nodes)]) for i in range(start, stop + 1))
        if len(points) in (2, 4):
            kind = 'cubic' if len(points) == 4 else 'line'
            edges[(nodes[start], 1)] = kind, points
            edges[(nodes[end], -1)] = kind, points[::-1]
    return edges


def _stroke_splice_parameter(stroke_edge, center):
    """Find the point of the original edge nearest the new join."""
    def distance(t):
        return length(sub(_piece_point(stroke_edge, t), center))

    closest = min((i / 32 for i in range(33)), key=distance)
    lo, hi = max(0.0, closest - 1 / 32), min(1.0, closest + 1 / 32)
    for _ in range(8):
        a, z = (2 * lo + hi) / 3, (lo + 2 * hi) / 3
        if distance(a) < distance(z):
            hi = z
        else:
            lo = a
    return min((closest, (lo + hi) / 2), key=distance)


def _stroke_splice_samples(stroke_edge, center, closest=None):
    if closest is None:
        closest = _stroke_splice_parameter(stroke_edge, center)
    return tuple((t, _piece_point(stroke_edge, closest * (1 - t)), t * t)
                 for t in (0.25, 0.5, 0.75, 0.875))


def _splice_width_error(points, sections, width):
    """Measure sideways drift from the undecorated edge, including its peak."""
    samples = [None] * (_RIBBON_SAMPLE_STEPS + 1)
    total = peak = 0.0
    for point, tangent, normal, weight in sections:
        distance = _ribbon_hit(points, point, tangent, normal, samples)
        if distance is None:
            return math.inf
        relative = abs(distance) * weight / width
        total += relative * relative
        peak = max(peak, relative)
    return peak * peak + total / len(sections)


def _splice_controls(center, near, far, end, tangent, reach, width, reference,
                     stroke_edge=None):
    """Reduce the curvature step while keeping the far endpoint's tangent."""
    far_vector = sub(far, end)
    far_length = length(far_vector)
    chord_length = length(sub(end, center))
    if width is None or width < 1e-6 or far_length < 1e-6 or reach < 1e-6:
        return add(center, mul(tangent, reach)), far

    cross = lambda a, b: a[0] * b[1] - a[1] * b[0]
    target = 0.0
    if reference is not None:
        ref_near, ref_far = reference
        ref_length = length(sub(ref_near, center))
        if ref_length < 1e-6:
            return add(center, mul(tangent, reach)), far
        # Both curves are read away from the join, so their curvature signs
        # must be opposite when they continue in the same contour direction.
        target = cross(tangent, sub(ref_far, center)) / (ref_length * ref_length)

    ray = mul(far_vector, 1 / far_length)
    arm = cross(tangent, ray)
    endpoint_arm = cross(tangent, sub(end, center))
    lo = max(far_length * 0.5, far_length - width)
    hi = min(far_length * 1.5, far_length + width)
    near_limit = min(0.75 * chord_length, max(reach, length(sub(near, center))))
    sections = ()
    if stroke_edge is not None:
        # The original stroke determines the tangent at the far end. Near the
        # component, the samples have less weight to allow the two edges to meet.
        direction = sub(stroke_edge[1][1], stroke_edge[1][0])
        if length(direction) > 1e-6:
            ray = mul(direction, 1 / length(direction))
            arm = cross(tangent, ray)
        closest = _stroke_splice_parameter(stroke_edge, center)
        samples = _stroke_splice_samples(stroke_edge, center, closest)
        probes = []
        for i in range(1, 9):
            t = i / 10
            u = closest * (1 - t)
            axis = _piece_tangent(stroke_edge, u)
            magnitude = length(axis)
            if magnitude > 1e-6:
                axis = mul(axis, 1 / magnitude)
                # Leave a little room to join at the component itself.
                probes.append((_piece_point(stroke_edge, u), axis, (-axis[1], axis[0]),
                               min(1.0, 4 * t)))
        sections = tuple(probes)
    else:
        samples = tuple((t, cubic(center, near, far, end, t), 1.0)
                        for t in (0.25, 0.5, 0.75))
    baseline_step = abs((cross(tangent, sub(far, center)) / (reach * reach) - target) * width)

    def edge_error(near_handle, far_handle):
        return sum(weight * length(sub(cubic(center, near_handle, far_handle, end, t), old)) ** 2
                   for t, old, weight in samples) / (len(samples) * width * width)

    if sections:
        near_minimum = reach * 0.5
        candidates = (reach,) + tuple(near_minimum + (near_limit - near_minimum) * i / 12
                                      for i in range(13))
        lo = max(far_length * 0.25, far_length - 1.5 * width)
        hi = min(far_length * 1.75, far_length + 1.5 * width)
    else:
        candidates = (reach,) if near_limit <= reach + 1e-6 else tuple(
            reach + (near_limit - reach) * i / 8 for i in range(9))
    best = None
    for candidate in candidates:
        near_handle = add(center, mul(tangent, candidate))
        reaches = [far_length]
        if stroke_edge is not None:
            # Fit the far handle along the original edge's tangent ray.
            numerator = denominator = 0.0
            for t, old, weight in samples:
                influence = 3 * (1 - t) * t * t
                residual = sub(old, cubic(center, near_handle, end, end, t))
                numerator += weight * influence * (residual[0] * ray[0] + residual[1] * ray[1])
                denominator += weight * influence * influence
            reaches.append(min(hi, max(lo, numerator / denominator)))
        if abs(arm) > 1e-6:
            ideal = (target * candidate * candidate - endpoint_arm) / arm
            corrected = min(hi, max(lo, ideal))
            reaches.extend(((far_length + corrected) * 0.5, corrected))
        for far_reach in reaches:
            far_handle = add(end, mul(ray, far_reach))
            curvature = cross(tangent, sub(far_handle, center)) / (candidate * candidate)
            step = (curvature - target) * width
            if stroke_edge is None and abs(step) > baseline_step + 1e-9:
                continue
            deviation = edge_error(near_handle, far_handle)
            if sections:
                width_error = _splice_width_error((center, near_handle, far_handle, end), sections, width)
                score = 8 * width_error + 0.25 * step * step + deviation
            else:
                score = step * step + deviation * (8 if stroke_edge is not None else 1)
            if best is None or score < best[0]:
                best = (score, near_handle, far_handle)
    result = best[1:] if best is not None else (add(center, mul(tangent, reach)), far)
    if stroke_edge is not None:
        baseline = _splice_controls(center, near, far, end, tangent, reach, width, reference)
        if sections:
            baseline_error = _splice_width_error((center, *baseline, end), sections, width)
            candidate_error = _splice_width_error((center, *result, end), sections, width)
            if not math.isfinite(candidate_error) or baseline_error < candidate_error:
                return baseline
        elif edge_error(*baseline) < edge_error(*result):
            return baseline
    return result


def _set_splice_handle(outline, handle, position):
    if hasattr(handle, 'setPositionFast_round_'):
        handle.setPositionFast_round_(position, 0.0)
        outline.elementDidChange_(handle)
    else:
        handle.position = position


def _smooth_component_connections(outline, original_nodes, segments=(), stroke_edges=None):
    """Align tangents at the two splices without changing the node topology."""
    nodes = list(outline.nodes)
    on_curve = [i for i, node in enumerate(nodes) if node.type != OFFCURVE]
    for ordinal, index in enumerate(on_curve):
        node = nodes[index]
        if node in original_nodes:
            continue
        previous = nodes[on_curve[ordinal - 1]]
        following = nodes[on_curve[(ordinal + 1) % len(on_curve)]]
        if (previous in original_nodes) == (following in original_nodes):
            continue
        direction = -1 if previous in original_nodes else 1
        stroke_neighbor, part_neighbor = (previous, following) if direction < 0 else (following, previous)
        stroke_handle = nodes[(index + direction) % len(nodes)]
        part_handle = nodes[(index - direction) % len(nodes)]
        if stroke_handle.type == OFFCURVE:
            handle, neighbor = stroke_handle, stroke_neighbor
            reference = part_handle if part_handle.type == OFFCURVE else part_neighbor
            far = nodes[(index + 2 * direction) % len(nodes)]
            ref_far = nodes[(index - 2 * direction) % len(nodes)]
            stroke_edge = (stroke_edges or {}).get((stroke_neighbor, -direction))
        elif part_handle.type == OFFCURVE:
            handle, neighbor, reference = part_handle, part_neighbor, stroke_neighbor
            far = nodes[(index - 2 * direction) % len(nodes)]
            ref_far = stroke_neighbor
            stroke_edge = None
        else:
            continue  # a straight-to-straight splice has no handle to align
        center = xy(node)
        tangent = sub(center, xy(reference))
        chord = sub(xy(neighbor), center)
        tangent_length = length(tangent)
        if tangent_length < 1e-6 or tangent[0] * chord[0] + tangent[1] * chord[1] <= 0:
            continue  # a backwards handle could create a loop
        old_direction = sub(xy(handle), center)
        old_length = length(old_direction)
        reach = min(old_length, 0.75 * length(chord))
        width = _splice_width(center, segments) if segments else None
        if width is not None and old_length > 1e-6:
            # Scale the turn to the local width. Nearly aligned handles can
            # keep their reach, while a large correction stays close to the join.
            turn = length(sub(mul(tangent, 1 / tangent_length),
                              mul(old_direction, 1 / old_length)))
            if turn > 1e-6:
                reach = min(reach, width / (3 * turn))
        direction = mul(tangent, 1 / tangent_length)
        if far.type == OFFCURVE:
            other = ((xy(reference), xy(ref_far)) if reference.type == OFFCURVE and
                     ref_far.type == OFFCURVE else None)
            position, far_position = _splice_controls(
                center, xy(handle), xy(far), xy(neighbor), direction, reach, width, other,
                stroke_edge)
            if length(sub(xy(far), far_position)) > 1e-6:
                _set_splice_handle(outline, far, far_position)
        else:
            position = add(center, mul(direction, reach))
        _set_splice_handle(outline, handle, position)


def _ease_cap_joints(outline, stroke_nodes, width):
    """Where a cap such as a ball carries on the bend of the stroke, run the
    stroke's edge into it evenly. The nodes stay the same in number and kind."""
    nodes = list(outline.nodes)
    on_curve = [i for i, node in enumerate(nodes) if node.type != OFFCURVE]
    joints = []
    for ordinal, index in enumerate(on_curve):
        if nodes[index] in stroke_nodes:
            continue
        beside = (on_curve[ordinal - 1], on_curve[(ordinal + 1) % len(on_curve)])
        sides = [nodes[i] in stroke_nodes for i in beside]
        if sides[0] != sides[1]:
            joints.append((index, -1 if sides[0] else 1))
    for index, step in joints:
        def piece(direction):
            found = [nodes[(index + direction * i) % len(nodes)] for i in range(4)]
            kinds = [node.type == OFFCURVE for node in found]
            return found if kinds == [False, True, True, False] else None
        edge, arc = piece(step), piece(-step)
        if edge is None or arc is None:
            continue
        edge = edge[::-1]
        eased = ease_round_joint(tuple(map(xy, edge)), tuple(map(xy, arc)), width)
        if eased is None:
            continue
        for node, point in list(zip(edge, eased[0]))[1:] + list(zip(arc, eased[1]))[1:3]:
            _set_splice_handle(outline, node, point)
        nodes[index].smooth = True


def _line_crossing(p, d, q, e):
    """How far along `d` from p and along `e` from q the two lines meet."""
    det = d[0] * e[1] - d[1] * e[0]
    if abs(det) < 1e-6 * length(d) * length(e) or not det:
        return None
    w = sub(q, p)
    return (w[0] * e[1] - w[1] * e[0]) / det, (w[0] * d[1] - w[1] * d[0]) / det


class _CutEdge(object):
    """The outline piece `edge` that leaves a corner of a line end, measured from
    the cut: (outward along the cut, depth into the ink)."""

    def __init__(self, corner, out, edge):
        self.corner, self.out = corner, out
        self.kind, points = edge
        far = [sub(p, corner) for p in points]
        inward = (-out[1], out[0])
        if sum(inward[0] * p[0] + inward[1] * p[1] for p in far[1:]) < 0:
            inward = mul(inward, -1)
        self.inward = inward
        self.curve = [(p[0] * out[0] + p[1] * out[1],
                       p[0] * inward[0] + p[1] * inward[1]) for p in far]

    def split(self, depth):
        """The edge cut in two where it first reaches `depth`, or None."""
        if depth <= 0:
            return _split_segment(self.kind, self.curve, 0.0)
        low, steps = 0.0, 64
        for step in range(1, steps + 1):
            high = step / steps
            if _split_segment(self.kind, self.curve, high)[0][-1][1] >= depth:
                break
            low = high
        else:
            return None
        for _ in range(40):
            middle = (low + high) / 2
            if _split_segment(self.kind, self.curve, middle)[0][-1][1] < depth:
                low = middle
            else:
                high = middle
        return _split_segment(self.kind, self.curve, high) if high < 1 - 1e-6 else None

    def lean(self, depth):
        """How far outside the corner the edge is at `depth`; 0 when inside."""
        pieces = self.split(max(0.0, depth))
        return None if pieces is None else max(0.0, pieces[0][-1][0])

    def join(self, drawn, count, shift):
        """Seat the first piece of a part, `drawn[:count + 1]`, on the edge; the
        part itself stands `shift` further out. Returns the piece's points and
        the rest of the edge, or None."""
        joining = add(drawn[count], (shift, 0))
        if drawn[0][1] < 1e-3:  # starts at the corner itself
            piece = [(0.0, 0.0)] + [add(p, (shift, 0)) for p in drawn[1:count + 1]]
            return piece, self.curve
        pieces = self.split(drawn[0][1])
        if pieces is None:
            return None
        first, rest = pieces[0][-1], pieces[1]
        if abs(first[0]) > 4 * first[1]:
            return None  # the edge runs along the cut; there is no corner to dress
        if count != 3:
            return [first] + [add(p, (shift, 0)) for p in drawn[1:count]] + [joining], rest
        leave, arrive = sub(drawn[1], drawn[0]), sub(drawn[2], drawn[3])
        slant = mul(_piece_tangent((self.kind, pieces[0]), 1.0), -1)
        square = _line_crossing(drawn[0], leave, drawn[3], arrive)
        now = _line_crossing(first, slant, joining, arrive)
        if (abs(leave[0]) < 0.2 * abs(leave[1]) and square and now
                and min(square) > 0 and min(now) > 0):
            # The same share of the way to where the two tangents meet.
            leave, arrive = mul(slant, now[0] / square[0]), mul(arrive, now[1] / square[1])
        return [first, add(first, leave), add(joining, arrive), joining], rest

    def to_font(self, p):
        return (self.corner[0] + p[0] * self.out[0] + p[1] * self.inward[0],
                self.corner[1] + p[0] * self.out[1] + p[1] * self.inward[1])


def fit_part_on_cut(part, corner, cut_end, edge):
    """Stand a corner component on the cut of a line end that is not square.

    `part` lists (point, kind) as drawn for a square corner: from the stroke's
    edge (x = 0, y into the ink) to the cut (y = 0, x into the ink). `edge` is the
    (kind, points) piece of the outline that leaves `corner`, and `cut_end` the
    other corner of the cut.

    The part keeps its shape on the cut; only the piece that joins the edge
    follows its slant. Where the edge leans outward, the part moves out with it,
    so that it stands out from the edge as far as it was drawn to. Returns the
    placed points and the rest of the edge, or None if the part does not fit.
    """
    solid = [i for i, (_, kind) in enumerate(part) if kind != OFFCURVE]
    if len(solid) < 2 or solid[0] != 0 or solid[-1] != len(part) - 1:
        return None
    local = [(-x, y) for (x, y), _ in part]  # x outward
    if abs(local[0][0]) > 1 or abs(local[-1][1]) > 1 or local[0][1] < 1e-3:
        return None
    cut = sub(cut_end, corner)
    span = length(cut)
    if span < 1e-6 or not 0 <= -local[-1][0] < span:
        return None
    side = _CutEdge(corner, mul(cut, -1 / span), edge)
    shift = side.lean(local[solid[1]][1])
    joint = None if shift is None else side.join(local, solid[1], shift)
    if joint is None:
        return None
    placed = [(x + shift, y) for x, y in local]
    placed[-1] = local[-1]
    placed[:solid[1] + 1] = joint[0]
    return [side.to_font(p) for p in placed], [side.to_font(p) for p in joint[1]]


def fit_cap_on_cut(part, start, end, start_edge, end_edge):
    """Stand a cap component on a line end whose edges are curved or slanted.

    `part` lists (point, kind) as set on a square end of the same width: from one
    edge (x = 0) to the other (x = width), y into the ink. The two edges leave the
    corners `start` and `end`. The cap keeps its shape; the pieces that join the
    edges follow them. A cap that runs straight along the cut also widens where
    an edge leans outward (see fit_part_on_cut). Returns the placed points and
    the rests of both edges, or None if the cap does not fit or needs nothing.
    """
    solid = [i for i, (_, kind) in enumerate(part) if kind != OFFCURVE]
    if len(solid) < 3 or solid[0] != 0 or solid[-1] != len(part) - 1:
        return None
    cut = sub(end, start)
    width = length(cut)
    points = [point for point, _ in part]
    if width < 1e-6 or abs(points[0][0]) > 1 or abs(points[-1][0] - width) > 1:
        return None
    if min(points[0][1], points[-1][1]) < -1 or max(points[0][1], points[-1][1]) < 1e-3:
        return None  # both ends sit on the corners: Glyphs already sets it right
    along = mul(cut, 1 / width)
    sides = (_CutEdge(start, mul(along, -1), start_edge), _CutEdge(end, along, end_edge))
    drawn = ([(-x, y) for x, y in points], [(x - width, y) for x, y in reversed(points)])
    counts = (solid[1], len(part) - 1 - solid[-2])
    # Only a straight run on the cut can take up a change of width.
    bridge = next((i for i, j in zip(solid[1:], solid[2:-1]) if j == i + 1
                   and max(abs(points[i][1]), abs(points[j][1])) < 0.5), None)
    shifts, joints = [], []
    for side, local, count in zip(sides, drawn, counts):
        shift = 0.0 if bridge is None else side.lean(local[count][1])
        joint = None if shift is None else side.join(local, count, shift)
        if joint is None:
            return None
        shifts.append(shift)
        joints.append(joint)
    placed = []
    for i, (x, y) in enumerate(points):
        if bridge is None:
            shift = 0.0
        else:
            shift = -shifts[0] if i <= bridge else shifts[1]
        # Depth is measured along the inward normal, the same for both corners.
        placed.append(sides[0].to_font((-(x + shift), y)))
    placed[:counts[0] + 1] = [sides[0].to_font(p) for p in joints[0][0]]
    placed[len(part) - 1 - counts[1]:] = [sides[1].to_font(p) for p in reversed(joints[1][0])]
    return (placed, [sides[0].to_font(p) for p in joints[0][1]],
            [sides[1].to_font(p) for p in joints[1][1]])


def _square_corner_part(layer, spec):
    """The corner component as Glyphs sets it on a square corner at the origin,
    from the vertical edge to the horizontal one: [(point, node)] or None."""
    from GlyphsApp import GSHint, CORNER
    size = 5000
    square = _scratch_path(((size, 0), (size, size), (0, size), (0, 0)))
    hint = GSHint()
    hint.type = CORNER
    hint.name = str(spec['name'])
    x, y = (abs(float(value)) / 100 for value in spec.get('scale', (100, 100)))
    hint.scale = (x, y)
    hint.originNode = square.nodes[3]
    return _decomposed_part(layer, hint, square, (0, size), (size, 0))


def _square_cap_part(layer, spec, width):
    """The cap component as Glyphs sets it on a square end `width` wide, from the
    edge at x = 0 to the one at x = width: [(point, node)] or None."""
    from GlyphsApp import GSHint, CAP
    size = 5000
    square = _scratch_path(((0, size), (0, 0), (width, 0), (width, size)))
    layer.shapes.append(square)
    try:
        hint = GSHint.doubleCornerOfType_firstNode_secondNode_layer_(
            CAP, square.nodes[1], square.nodes[2], layer)
    finally:
        layer.shapes.remove(square)
    if hint is None:
        return None
    alignment, fit = stroke_component_options(spec, 'cap')
    hint.name = str(spec['name'])
    hint.options = (hint.options & ~15) | alignment | (8 if fit else 0)
    hint.scale = tuple(float(value) / 100 for value in spec.get('scale', (100, 100)))
    return _decomposed_part(layer, hint, square, (0, size), (width, size))


def _scratch_path(points):
    path = GSPath()
    for point in points:
        path.nodes.append(GSNode(point, LINE))
    path.closed = True
    return path


def _decomposed_part(layer, hint, path, before, after):
    """Apply `hint` to `path` on `layer`, leaving the layer as it was: the nodes
    it put between the points `before` and `after`."""
    layer.shapes.append(path)
    try:
        layer.hints.append(hint)
        try:
            if not path.decomposeCorner_(hint):
                return None
        finally:
            if hint in layer.hints:
                layer.hints.remove(hint)
    finally:
        layer.shapes.remove(path)
    nodes = [(xy(node), node) for node in path.nodes]
    # Glyphs may round the far points to its grid.
    top = [i for i, (p, _) in enumerate(nodes) if length(sub(p, before)) < 1]
    if len(top) != 1:
        return None
    nodes = nodes[top[0] + 1:] + nodes[:top[0]]
    end = [i for i, (p, _) in enumerate(nodes) if length(sub(p, after)) < 1]
    return nodes[:end[0]] if len(end) == 1 and end[0] else None


def _edge_from(walk):
    """The nodes of the segment that leaves walk[0], or None."""
    count = 3 if len(walk) > 1 and walk[1].type == OFFCURVE else 1
    if len(walk) <= count + 1 or walk[count].type == OFFCURVE:
        return None
    return walk[:count + 1]


def _edge_points(edge):
    return 'cubic' if len(edge) == 4 else 'line', [xy(node) for node in edge]


def _trim_edge(outline, edge, rest):
    for node, point in zip(edge[1:-1], rest[1:-1]):
        _set_splice_handle(outline, node, point)


def _insert_part(outline, at, part, points, after_curve):
    """Insert copies of the part's nodes, already in the outline's order."""
    previous = after_curve
    for offset, ((_, node), point) in enumerate(zip(part, points)):
        new = GSNode(point, node.type)
        if node.type != OFFCURVE:
            new.type = CURVE if previous else LINE
        new.smooth = bool(node.smooth)
        previous = node.type == OFFCURVE
        outline.nodes.insert(at + offset, new)
        _set_splice_handle(outline, new, point)  # unrounded, as the rest


def _attach_cap_on_cut(layer, spec, outline, first, second):
    """Replace a straight line end by the cap, joined to curved or slanted edges.
    `second` follows `first` in the outline."""
    nodes = list(outline.nodes)
    at = nodes.index(first)
    walk = nodes[at:] + nodes[:at]
    if len(walk) < 4 or walk[1] != second:
        return False
    start_edge = _edge_from(walk[:1] + walk[:0:-1])
    end_edge = _edge_from(walk[1:] + walk[:1])
    if start_edge is None or end_edge is None:
        return False
    start, end = xy(first), xy(second)
    part = _square_cap_part(layer, spec, length(sub(end, start)))
    if not part:
        return False
    fitted = fit_cap_on_cut([(point, node.type) for point, node in part], start, end,
                            _edge_points(start_edge), _edge_points(end_edge))
    if fitted is None:
        return False
    placed, start_rest, end_rest = fitted
    _trim_edge(outline, start_edge, start_rest)
    _trim_edge(outline, end_edge, end_rest)
    _insert_part(outline, at, part, placed, len(start_edge) == 4)
    outline.nodes.remove(first)
    outline.nodes.remove(second)
    return True


def _attach_on_cut(layer, spec, outline, corner):
    """Replace the outline node `corner` by the component, standing on the cut."""
    if spec.get('_cut_end') is None:
        return False
    nodes = list(outline.nodes)
    at = nodes.index(corner)
    nodes = nodes[at:] + nodes[:at]
    origin, cut = xy(corner), sub(spec['_cut_end'], xy(corner))
    edge = None
    for forward in (True, False):
        # The corner first, then the outline away from it on the edge's side.
        walk = nodes if forward else nodes[:1] + nodes[:0:-1]
        beside = sub(xy(walk[-1]), origin)
        if (walk[-1].type != OFFCURVE and length(beside) > 1e-6 and
                # Another component's end may have been rounded off the cut.
                abs(beside[0] * cut[1] - beside[1] * cut[0]) < length(cut)
                and beside[0] * cut[0] + beside[1] * cut[1] > 0):
            edge = _edge_from(walk)
            if edge is not None:
                # The part of the cut that is left beside another component.
                limit = xy(walk[-1])
                break
    if edge is None:
        return False
    part = _square_corner_part(layer, spec)
    if not part:
        return False
    fitted = fit_part_on_cut([(point, node.type) for point, node in part], origin, limit,
                             _edge_points(edge))
    if fitted is None:
        return False
    placed, rest = fitted
    _trim_edge(outline, edge, rest)
    if forward:
        part, placed = part[::-1], placed[::-1]
    _insert_part(outline, at, part, placed, not forward and len(edge) == 4)
    outline.nodes.remove(corner)
    return True


def _decompose_stroke_component(layer, spec, outline, first, second):
    from GlyphsApp import GSHint, CORNER, CAP
    name = str(spec['name'])
    if second is None:
        hint = GSHint()
        hint.type = CORNER
        hint.originNode = first
    else:
        nodes = list(outline.nodes)
        if nodes.index(first) > nodes.index(second):
            # The constructor selects the non-wrapping interval.
            outline.makeNodeFirst_(second)
        hint = GSHint.doubleCornerOfType_firstNode_secondNode_layer_(
            CAP, first, second, layer)
        if hint is None:
            return
    hint.name = name
    alignment, fit = stroke_component_options(spec, str(spec['side']))
    if alignment == CUT_ALIGNMENT:
        if second is None and _attach_on_cut(layer, spec, outline, first):
            return
        alignment = 0  # no straight cut here; attach it the way Glyphs does
    if (second is not None and fit and alignment != 4 and not flag(spec.get('smooth'))
            and _attach_cap_on_cut(layer, spec, outline, first, second)):
        return
    hint.options = (hint.options & ~15) | alignment | (8 if fit else 0)
    x, y = (float(value) / 100 for value in spec.get('scale', (100, 100)))
    # Both corner slots use the same horizontal convention in the inspector.
    hint.scale = (-x, y) if second is None else (x, y)
    smooth = flag(spec.get('smooth'))
    ease = second is not None and not smooth and alignment != 4
    if ease:
        stroke_nodes = set(outline.nodes) - {first, second}
        width = length(sub(xy(second), xy(first)))
    original_nodes = list(outline.nodes) if smooth else ()
    stroke_edges = _stroke_edges_before_component(original_nodes) if smooth else None
    layer.hints.append(hint)
    try:
        if outline.decomposeCorner_(hint):
            if smooth:
                _smooth_component_connections(outline, set(original_nodes),
                                              spec.get('_splice_segments', ()), stroke_edges)
            elif ease:
                _ease_cap_joints(outline, stroke_nodes, width)
        else:
            print('Variable Stroke: could not apply %s' % name)
    finally:
        if hint in layer.hints:
            layer.hints.remove(hint)


def _apply_plan(layer, plan, defaults=None, reused=()):
    attachments = [attachment for path, outlines in plan if id(path) not in reused
                   for attachment in _component_attachments(path, outlines, defaults)]
    # Keep native hints attached to untouched paths even if their shape index changes.
    bindings = []
    for hint in (getattr(layer, 'hints', ()) if plan else ()):
        for field in ('originNode', 'targetNode', 'otherNode1', 'otherNode2'):
            node = getattr(hint, field, None)
            if node is not None and not any(node in source.nodes for source, _ in plan):
                bindings.append((hint, field, node))

    for path, replacements in plan:
        layer.shapes.remove(path)
        for replacement in replacements:
            layer.shapes.append(replacement)
    for hint, field, node in bindings:
        setattr(hint, field, node)
    _apply_stroke_components(layer, attachments)
    return len(plan)


def _part_content(layers):
    """All that the corner and cap parts attached to `layers` are drawn from, to
    compare (==): the glyphs they name, with whatever those are built of, and the
    grid Glyphs rounds to. () without parts; None where it cannot be told."""
    names = []
    for layer in layers:
        for path in layer.paths:
            for spec in path.attributes.get(STROKE_COMPONENTS_KEY) or ():
                names.append(str(spec['name']))
    if not names:
        return ()
    font = font_of(layers[0].parent)
    if font is None:
        return None
    content, seen = [float(font.grid), float(font.gridSubDivision)], set()
    while names:
        name = names.pop()
        if name in seen:
            continue
        seen.add(name)
        if len(seen) > _PART_GLYPHS:
            return None
        part = font.glyphs[name]
        if part is None:
            content.append((name, None))
            continue
        if glyph_enabled(part):
            return None  # a part made of strokes follows the masters' defaults too
        for layer in part.layers:
            names.extend(str(item.componentName) for item in layer.components)
            names.extend(str(hint.name) for hint in layer.hints or () if hint.name)
        content.append((name, [layer.pyobjc_instanceMethods.propertyListValueFormat_(3)
                               for layer in part.layers]))
    return content


_PART_GLYPHS = 12  # more part glyphs than this on one glyph: not compared
_CONTENT_LAYERS = 8  # more sibling layers than this cost as much as expanding


def outline_content(layer, defaults):
    """All that expand_layer reads for `layer`, to compare (==) with a later
    call, or None where that cannot be told cheaply.

    Glyphs describes a whole layer in one call, where reading its nodes takes
    several per node. Each of those lets go of Python's lock, and waits for it
    again while an instance is interpolated in the background."""
    try:
        glyph = layer.parent
        layers = [layer]
        if any(_glyph_flag(glyph, key) for key in
               (GLYPH_CORNERS_KEY, GLYPH_BEVELS_KEY, GLYPH_CROSSINGS_KEY)):
            # Corners also follow the other masters (see corner_specs).
            layers += [other for other in glyph.layers if other.layerId != layer.layerId]
            if len(layers) > _CONTENT_LAYERS + 1:
                return None
        # Corner and cap parts are drawn from other glyphs.
        parts = None if len(layer.hints) else _part_content([layer])
        if parts is None:
            return None
        return (defaults.key(), repr(profiles(font_of(glyph))), parts,
                [item.pyobjc_instanceMethods.propertyListValueFormat_(3) for item in layers])
    except Exception:
        return None  # plain objects (tests), detached layers


def _install_preview_outlines(layer, plan, defaults, upright, reused):
    # Decompose in font contour order, then restore the preview winding.
    flipped = []
    try:
        for path, outlines in plan:
            if id(path) not in reused and path.attributes.get(STROKE_COMPONENTS_KEY) and \
                    _ink_area(node_contour(outline) for outline in outlines) > 0:
                for outline in outlines:
                    outline.reverse()
                    flipped.append(outline)
        return _apply_plan(layer, plan, defaults, reused)
    finally:
        for outline in flipped:
            outline.reverse()


def expand_layer(layer, glyph_on=None, defaults=None, blends=False, upright=False,
                 merge_fills=False, move_cache=None, part_cache=None):
    """Replace every centerline in `layer` by its Bézier outline.

    Glyphs calls this on the throwaway copy it prepares for preview, inactive
    glyphs and metrics (GSPrepareLayerCallback), and the export filter calls it
    on the export copy. The editable layer keeps only the centerlines.

    `glyph_on` is the glyph's ON/OFF state when known; it wins over the per-path
    flag, so new paths count at once and pasted paths in an OFF glyph do not.
    A path marked as a plain fill stays in the layer either way.
    `defaults` (StrokeDefaults) carries the master's default width/height and
    italic angle; pass it when the layer is a detached copy that cannot find its
    master.

    `blends`: the layer is an interpolated instance (not a master, brace or
    bracket layer); strokes whose master outlines were blended when Glyphs
    interpolated it (see interpolate_layer) take that blend.

    `upright`: turn the outlines as fonts expect (conversion, export); the
    preview keeps them as built (see generated_paths).
    """
    moving = None
    if not (upright or blends):
        if move_cache is not None:
            moving = _MovingOutlines(move_cache)
        elif part_cache is not None:
            moving = _MovingOutlines(part_cache, exact=True)
    reused = moving.reused if moving is not None else ()
    with PROFILE.section('prepare stroke outlines'):
        plan = _expansion_plan(layer, glyph_on, defaults, blends, upright, moving)
    expected_shapes = None
    if moving is not None and moving.pending:
        expected_shapes = len(layer.shapes) - len(plan) + sum(len(paths) for _, paths in plan)
    with PROFILE.section('install outlines and attach components'):
        count = _install_preview_outlines(layer, plan, defaults, upright, reused)
    if expected_shapes is not None and len(layer.shapes) == expected_shapes:
        # Native decomposition may append shapes outside the per-stroke list.
        # Cache only complete replacements and do it before fill clipping.
        moving.remember(plan)
    if merge_fills and not upright and plan:
        fills = [path for path in layer.paths if plain_fill(path) and path.closed]
        if fills:
            # Glyphs will ordinarily expand these later. The preview subtraction
            # needs the actual decorated fill outlines now.
            for hint in list(getattr(layer, 'hints', ())):
                origin = getattr(hint, 'originNode', None)
                owner = getattr(origin, 'parent', None)
                if getattr(hint, 'isCorner', False) and owner in fills:
                    owner.decomposeCorner_(hint)
            from outline_union import union_preview_fills
            with PROFILE.section('clip overlapping preview fills'):
                union_preview_fills(layer, plan, applied=True)
    return count


class _RecordedNode(object):
    __slots__ = ('type', 'point', 'userData')

    def __init__(self, kind, point, data):
        self.type, self.point, self.userData = kind, point, data


class _RecordedPath(object):
    def __init__(self, path):
        self.attributes = dict(path.attributes or {})
        self.nodes = [_RecordedNode(kind, point, dict(data) if data is not None else {})
                      for _, kind, point, data in path_nodes(path)]


class _RecordedLayer(object):
    """Stands in for an interpolated layer while interpolate_layer works, so the
    result can be written in one pass and reused (see _INTERPOLATIONS)."""
    def __init__(self, layer):
        self.userData = {}
        self.paths = [_RecordedPath(path) for path in layer.paths]
        self._original = [(dict(path.attributes),
                           [dict(node.userData) for node in path.nodes])
                          for path in self.paths]

    def shape(self):
        return tuple(len(path.nodes) for path in self.paths)

    def changes(self):
        paths = []
        for path, (attributes, nodes) in zip(self.paths, self._original):
            set_attributes = {key: value for key, value in path.attributes.items()
                              if attributes.get(key, _MISSING) != value}
            # Settings a source does not have are taken off (see _interpolate_layer).
            set_attributes.update((key, _MISSING) for key in attributes
                                  if key not in path.attributes)
            node_changes = []
            for position, (node, before) in enumerate(zip(path.nodes, nodes)):
                updates = {key: value for key, value in node.userData.items()
                           if before.get(key, _MISSING) != value}
                removed = [key for key in before if key not in node.userData]
                if updates or removed:
                    node_changes.append((position, updates, removed, dict(node.userData)))
            paths.append((set_attributes, node_changes))
        return dict(self.userData), paths


_MISSING = object()
# Interpolations of unchanged glyphs at the same position come back on every
# redraw of instance previews (Variable Font Preview, the preview area); the
# writes they need are kept by the caller's key (glyph, last change, location).
_INTERPOLATIONS = collections.OrderedDict()
_INTERPOLATIONS_SIZE = 512


def _apply_interpolation(layer, recorded):
    layer_data, paths = recorded
    for key, value in layer_data.items():
        layer.userData[key] = value
    for path, (attributes, node_changes) in zip(list(layer.paths), paths):
        for key, value in attributes.items():
            if value is _MISSING:
                _pop(path.attributes, key)
            else:
                path.attributes[key] = value
        if node_changes:
            nodes = list(path.nodes)
            for position, updates, removed, final in node_changes:
                if _replace_user_data(nodes[position], final):
                    continue
                data = nodes[position].userData
                for key, value in updates.items():
                    data[key] = value
                for key in removed:
                    if key in data:
                        del data[key]


_SET_USER_DATA = []  # [NSMutableDictionary class] once GSNode accepts setUserData:


def _replace_user_data(node, data):
    """Write a node's whole userData in one call: an interpolated node gets some
    ten values, and Glyphs takes each key as a separate bridge call otherwise.
    False for plain objects (tests) and wherever the call is not available."""
    if _SET_USER_DATA == [None]:
        return False
    try:
        methods = node.pyobjc_instanceMethods
    except AttributeError:
        return False
    try:
        if not _SET_USER_DATA:
            from Foundation import NSMutableDictionary
            if not methods.respondsToSelector_('setUserData:'):
                _SET_USER_DATA.append(None)
                return False
            _SET_USER_DATA.append(NSMutableDictionary)
        methods.setUserData_(_SET_USER_DATA[0].dictionaryWithDictionary_(data))
        return True
    except Exception:
        if not _SET_USER_DATA:
            _SET_USER_DATA.append(None)
        return False


# Outlines of instances. The masters' outlines have a fixed structure, so an
# instance is drawn as their point-wise blend: what the exported fonts contain
# (PreInterpolationFilter expands the masters before interpolation), and no
# outline geometry per slider step of Variable Font Preview. _SOURCE_OUTLINES
# holds each master path's outline and values by (glyph, last change, layer,
# path index). interpolate_layer gives each blended path a token (BLEND_KEY)
# naming its entry in _BLENDS, together with the positions and values the blend
# was made for, so a layer that differs from them computes its own outline.
# While an export holds them (hold_export_caches), nothing leaves: Vertical Axis
# Reversal reads the masters of every CJK glyph with strokes in each static
# style (about 20 entries a glyph), and with any fixed size a font with more
# glyphs than fit would find none left by the next style.
_SOURCE_OUTLINES = collections.OrderedDict()
# Room for every stroke of a font: an instance reads two entries per stroke and
# master, and a table smaller than one pass over the font never finds any again
# (105 stroke glyphs with 8 masters take 9500, about 4 KB each).
_SOURCE_OUTLINES_SIZE = 32768
_EXPORT_HOLDS = {}  # token: time held (see hold_export_caches)
_EXPORT_HOLD_LIMIT = 3600.0  # seconds; a hold never released (failed export) lapses
_BLENDS = collections.OrderedDict()
_BLENDS_SIZE = 4096
# Interpolated values a blend is checked against (all plain numbers).
_BLEND_CHECKED = (SCALE_KEY, HEIGHT_SCALE_KEY, OFFSET_KEY, ROTATION_KEY, CORNER_KEY,
                  CORNER_INNER_KEY)
_BLEND_TOLERANCE = 0.51  # Glyphs may round interpolated coordinates


def _remember(table, size, key, value):
    with _CACHE_LOCK:
        table[key] = value
        table.move_to_end(key)
        if table is _SOURCE_OUTLINES and _EXPORT_HOLDS:
            return
        while len(table) > size:
            table.popitem(last=False)


def hold_export_caches(token):
    """Keep every master outline read until release_export_caches(token): an
    export reads the same masters again for each of its styles. Holds older
    than _EXPORT_HOLD_LIMIT lapse, so a style that never finished does not keep
    the cache unbounded."""
    with _CACHE_LOCK:
        now = time.time()
        for stale in [key for key, since in _EXPORT_HOLDS.items()
                      if now - since > _EXPORT_HOLD_LIMIT]:
            del _EXPORT_HOLDS[stale]
        _EXPORT_HOLDS[token] = now


def release_export_caches(token):
    """End the hold `token` took; with the last one gone the cache shrinks
    back to its size, keeping the latest entries."""
    with _CACHE_LOCK:
        _EXPORT_HOLDS.pop(token, None)
        if not _EXPORT_HOLDS:
            _trim_source_outlines()


def _trim_source_outlines():
    while len(_SOURCE_OUTLINES) > _SOURCE_OUTLINES_SIZE:
        _SOURCE_OUTLINES.popitem(last=False)


def _number_or_none(value):
    try:
        return None if value is None else float(value)
    except (TypeError, ValueError):
        return None


def _blend_check(nodes):
    """[(kind, (x, y), data)] -> what a layer must still have to use a blend:
    positions and the on-curve values interpolation wrote."""
    return [(point, None if kind == OFFCURVE else
             tuple(_number_or_none(data.get(key)) for key in _BLEND_CHECKED))
            for kind, point, data in nodes]


def _blend_mismatch(expected, actual):
    """None when a layer still has what its blend was made for, else the first
    difference ('node count', 'position', 'node type' or a userData key)."""
    if len(expected) != len(actual):
        return 'node count'
    for (point, values), (other_point, other_values) in zip(expected, actual):
        if abs(point[0] - other_point[0]) > _BLEND_TOLERANCE or \
                abs(point[1] - other_point[1]) > _BLEND_TOLERANCE:
            return 'position'
        if values == other_values:
            continue
        if values is None or other_values is None:
            return 'node type'
        for key, a, b in zip(_BLEND_CHECKED, values, other_values):
            # Glyphs keeps userData numbers at a lower precision than Python.
            if (a is None) != (b is None) or (a is not None and
                                              abs(a - b) > 1e-4 * max(1.0, abs(a), abs(b))):
                return key.rsplit('.', 1)[-1]
    return None


def _blended_outline(path, items, defaults=None):
    """The blended master outline made for this centerline, or None."""
    try:
        token = path.attributes.get(BLEND_KEY)
    except Exception:
        token = None
    if not token:
        if PROFILE.enabled:
            PROFILE.add('blend skipped: no token', 0.0)
        return None
    token = str(token)
    with _CACHE_LOCK:
        entry = _BLENDS.get(token)
        if entry is not None:
            _BLENDS.move_to_end(token)
    if entry is None:
        if PROFILE.enabled:
            PROFILE.add('blend skipped: token unknown', 0.0)
        return None
    expected, contours = entry
    mismatch = _blend_mismatch(expected, _blend_check(
        [(kind, point, data) for _, kind, point, data in items]))
    if mismatch is not None:
        if PROFILE.enabled:
            PROFILE.add('blend skipped: %s differs' % mismatch, 0.0)
        return None
    return contours


def _source_outline(path, defaults, key=None):
    """Outline contours of a master's path as its export expands it, or None."""
    if key is not None:
        with _CACHE_LOCK:
            if key in _SOURCE_OUTLINES:
                _SOURCE_OUTLINES.move_to_end(key)
                return _SOURCE_OUTLINES[key]
    contours = None
    if not generated(path) and not is_outline(path):
        items = path_nodes(path)
        if items and _valid_structure(path, [item[1] for item in items]):
            try:
                contours = curves_for_path(path, defaults, items=items)
            except ValueError:
                contours = None
    if key is not None:
        _remember(_SOURCE_OUTLINES, _SOURCE_OUTLINES_SIZE, key, contours)
    return contours


def _after_size(items, index, closed, base_width, base_height):
    """(width, height) after the corner at items[index] (see after_data), or None."""
    after = after_data(items[index][3])
    if after is None or not takes_after(items, index, closed):
        return None
    nib = nib_of(after, base_width, base_height, 0.0)
    return (nib[0], nib[1])


def _source_values(path, defaults, key=None):
    """A master path's stroke values as interpolation blends them, read from
    Glyphs once per edit of the glyph (by `key`) instead of once per instance:
    {'width', 'height', 'nodes': {position: (w, h, offset, rotation, corner
    spec or None, left offset, right offset, 4 corner handles, join, bevel angle,
    (width, height) after a corner or None, miter limit or None, fold rounding,
    shear, cap-handle shifts)}}."""
    if key is not None:
        key = ('values',) + tuple(key)
        with _CACHE_LOCK:
            if key in _SOURCE_OUTLINES:
                _SOURCE_OUTLINES.move_to_end(key)
                return _SOURCE_OUTLINES[key]
    base_w = stroke_width(path, defaults)
    base_h = stroke_height(path, defaults)
    nodes = {}
    items = path_nodes(path)
    for position, (_, kind, _, data) in enumerate(items):
        if kind == OFFCURVE:
            continue
        nib = nib_of(data, base_w, base_h, defaults.nib_angle)
        nodes[position] = (
            _width_of(data, base_w), nib[1], offset_of(data),
            rotation_of(data, defaults.nib_angle), corner_spec_of(data),
            corner_offset_of(data, 'left'), corner_offset_of(data, 'right'),
            corner_handle_of(data, 'left', True), corner_handle_of(data, 'left', False),
            corner_handle_of(data, 'right', True), corner_handle_of(data, 'right', False),
            join_of(data), bevel_angle_of(data),
            _after_size(items, position, bool(path.closed), base_w, base_h),
            miter_limit_of(data), fold_round_of(data), shear_of(data),
            cap_handle_of(data, 'left'), cap_handle_of(data, 'right'))
    # Reuse this decision at every slider position until a master changes.
    simple = {i for i, v in nodes.items()
              if v[4] is None and all(x == (0, 0) for x in v[5:11] + v[17:19])
              and all(x is None for x in v[11:17])}
    values = {'width': base_w, 'height': base_h, 'nodes': nodes, 'simple': simple}
    if key is not None:
        _remember(_SOURCE_OUTLINES, _SOURCE_OUTLINES_SIZE, key, values)
    return values


def _blend_contours(weighted):
    """Point-wise blend of [(contours, factor)], or None when the contours do
    not share one structure (contour count, segment kinds)."""
    first = weighted[0][0]
    if len(weighted) == 2:
        # The usual two-master slider. Check compatibility as we go.
        (_, a), (second, b) = weighted
        if len(first) != len(second):
            return None
        result = []
        for left, right in zip(first, second):
            if len(left) != len(right):
                return None
            blended = []
            for (kind, points), (other, targets) in zip(left, right):
                if kind != other or len(points) != len(targets):
                    return None
                blended.append((kind, tuple((a*x + b*u, a*y + b*v)
                                            for (x, y), (u, v) in zip(points, targets))))
            result.append(blended)
        return result
    for contours, _ in weighted[1:]:
        if len(contours) != len(first) or any(
                [kind for kind, _ in a] != [kind for kind, _ in b]
                for a, b in zip(contours, first)):
            return None
    result = []
    for index, contour in enumerate(first):
        blended = []
        for position, (kind, points) in enumerate(contour):
            sources = [(contours[index][position][1], factor) for contours, factor in weighted]
            blended.append((kind, tuple(
                (sum(factor * pts[k][0] for pts, factor in sources),
                 sum(factor * pts[k][1] for pts, factor in sources))
                for k in range(len(points)))))
        result.append(blended)
    return result


def forget_interpolations():
    """Master settings changed (default width, angle): recompute everything."""
    with _CACHE_LOCK:
        _INTERPOLATIONS.clear()
        _SOURCE_OUTLINES.clear()
        _BLENDS.clear()


def _is_own_layer(glyph, layer):
    """True when `layer` is one of the glyph's own layers (not a copy)."""
    try:
        layers = glyph.layers
        layers = list(layers.values()) if isinstance(layers, dict) else list(layers)
    except Exception:
        return False
    return any(other is layer for other in layers)


def interpolate_layer(layer, glyph, interpolation, cache_key=None, glyph_key=None):
    """Carry the strokes over to `layer` (see _interpolate_layer) and keep the
    blended master outlines for its strokes (see _BLENDS). With `cache_key`, a
    result computed for the same key and path structure is written again
    without reading the sources. `glyph_key` names the glyph's current state
    (identity, last change) so the masters' outlines are read once per edit."""
    if _is_own_layer(glyph, layer):
        # A master's own layer (Variable Font Preview hands those over at a
        # master): what it holds is the master's design, never to be written.
        return False
    if glyph is not None and not glyph_enabled(glyph):
        # Every glyph of a converted export copy (Preview Text makes one after
        # each edit), and glyphs without strokes: only the state is to be told.
        layer.userData[LAYER_STATE_KEY] = False
        return True
    if cache_key is not None:
        with _CACHE_LOCK:
            cached = _INTERPOLATIONS.get(cache_key)
            if cached is not None:
                _INTERPOLATIONS.move_to_end(cache_key)
        if cached is not None:
            shape, result, recorded, blends = cached
            if shape == tuple(len(path.nodes) for path in layer.paths):
                _apply_interpolation(layer, recorded)
                for key, contours in blends:
                    _remember(_BLENDS, _BLENDS_SIZE, key, contours)
                return result
    with PROFILE.section('interpolate layer: read layer'):
        recorder = _RecordedLayer(layer)
    recorder.blends = {}
    with PROFILE.section('interpolate layer: values'):
        result = _interpolate_layer(recorder, glyph, interpolation, glyph_key)
    with PROFILE.section('interpolate layer: write layer'):
        recorded = recorder.changes()
        _apply_interpolation(layer, recorded)
    blends = []
    if recorder.blends:
        # Attribute writes do not change geometry. Reuse the coordinates read
        # by the recorder rather than crossing the Objective-C bridge again.
        for index, (token, contours) in recorder.blends.items():
            source = recorder.paths[index]
            with PROFILE.section('interpolate layer: blend check'):
                check = _blend_check([(node.type, node.point, node.userData)
                                      for node in source.nodes])
            blends.append((token, (check, contours)))
            _remember(_BLENDS, _BLENDS_SIZE, token, (check, contours))
    if cache_key is not None:
        with _CACHE_LOCK:
            _INTERPOLATIONS[cache_key] = (recorder.shape(), result, recorded, blends)
            while len(_INTERPOLATIONS) > _INTERPOLATIONS_SIZE:
                _INTERPOLATIONS.popitem(last=False)
    return result


def _content_mark(layer):
    """Node count and first node of each path: tells the designs a layer can
    hold apart without reading it whole."""
    if layer is None:
        return None
    try:
        return tuple((len(path.nodes), xy(path.nodes[0]) if len(path.nodes) else None)
                     for path in layer.paths)
    except (AttributeError, IndexError, TypeError):
        return None


def _source_record(glyph, layer_id, glyph_key=None):
    """What interpolation reads from one source layer, read from Glyphs once per
    edit of the glyph (by `glyph_key`): its defaults and, per path, the node
    count, stroke flag, stroke attributes, cap curves and virtual nodes.

    The key also takes what the layer holds now: interpolation previews
    (Variable Font Preview) keep one glyph whose master layers hold the
    master's design or its alternate (bracket) one depending on where the
    preview is, with the same glyph, last change and layer ids."""
    try:
        source = glyph.layers[layer_id]
    except (KeyError, IndexError, TypeError):
        source = None
    content = _content_mark(source)
    key = None if glyph_key is None else ('source', glyph_key, str(layer_id), content)
    if key is not None:
        with _CACHE_LOCK:
            if key in _SOURCE_OUTLINES:
                _SOURCE_OUTLINES.move_to_end(key)
                return _SOURCE_OUTLINES[key]
    record = None
    if source is not None:
        paths, defaults = [], layer_defaults(source)
        for path in list(source.paths):
            attributes = {name: path.attributes[name] for name in _STROKE_ATTRIBUTES
                          if path.attributes.get(name) is not None}
            if STROKE_COMPONENTS_KEY in attributes:
                # A generated instance inherits node ordering, not a source's
                # per-node identity. Resolve before copying the settings.
                specs = stroke_component_specs(path)
                for spec in specs:
                    spec.pop('anchor', None)
                attributes[STROKE_COMPONENTS_KEY] = specs
            paths.append({
                'path': path, 'count': len(path.nodes), 'enabled': enabled(path),
                'plain_fill': plain_fill(path),
                'attributes': attributes,
                'cap_curves': (cap_curve_of(path, False), cap_curve_of(path, True)),
                'arc': arc_of(path, defaults),
                'virtual': virtual_nodes(path), 'profile': path_profile(path)})
        # (The id keys the outlines and values read from it: it marks the content too.)
        record = {'id': (str(layer_id), content), 'defaults': defaults,
                  'paths': paths}
    if key is not None:
        _remember(_SOURCE_OUTLINES, _SOURCE_OUTLINES_SIZE, key, record)
    return record


def _glyph_layers(glyph):
    layers = glyph.layers
    return list(layers.values()) if isinstance(layers, dict) else list(layers)


def _alternate_layer_id(glyph, master_id, shape, interpolation, glyph_key=None):
    """The id of the alternate (bracket) layer of a master whose paths have
    `shape` (node counts), or None. Among several, the one whose axis rules
    hold where `interpolation` ({master id: factor}) puts the layer."""
    candidates = []
    for other in _glyph_layers(glyph):
        try:
            if str(other.associatedMasterId) != str(master_id) or \
                    str(other.layerId) == str(master_id):
                continue
            rules = (other.attributes or {}).get('axisRules')
        except (AttributeError, TypeError):
            continue
        if rules is None:
            continue
        record = _source_record(glyph, other.layerId, glyph_key)
        if record is not None and tuple(item['count'] for item in record['paths']) == shape:
            candidates.append((other.layerId, rules))
    if len(candidates) > 1:
        location = _interpolated_location(glyph, interpolation)
        if location is not None:
            inside = [layer_id for layer_id, rules in candidates
                      if _within_rules(rules, location)]
            if inside:
                return inside[0]
    return candidates[0][0] if candidates else None


def _interpolated_location(glyph, interpolation):
    """Axis values where {master id: factor} puts a layer, or None."""
    try:
        masters = {str(master.id): [float(value) for value in master.axes]
                   for master in glyph.parent.masters}
        location = None
        for master_id, factor in interpolation.items():
            values = masters[str(master_id)]
            location = [0.0]*len(values) if location is None else location
            for axis, value in enumerate(values):
                location[axis] += float(factor) * value
        return location
    except (AttributeError, KeyError, TypeError, ValueError):
        return None


def _within_rules(rules, location):
    for axis, rule in enumerate(rules or ()):
        if axis >= len(location):
            break
        rule = rule or {}
        if rule.get('min') is not None and location[axis] < float(rule['min']) - 1e-6:
            return False
        if rule.get('max') is not None and location[axis] > float(rule['max']) + 1e-6:
            return False
    return True


# A previous preview can leave settings on the target. In that case use
# the complete interpolation below, including its resets and removals.
_COMPLEX_NODE_KEYS = frozenset((
    CORNER_OFFSET_LEFT_KEY, CORNER_OFFSET_RIGHT_KEY, *CORNER_HANDLE_KEYS,
    *CAP_HANDLE_KEYS.values(), JOIN_KEY, MITER_LIMIT_KEY, FOLD_ROUND_KEY,
    SHEAR_KEY, BEVEL_ANGLE_KEY, AFTER_SCALE_KEY, AFTER_HEIGHT_SCALE_KEY))


def _interpolate_layer(layer, glyph, interpolation, glyph_key=None):
    """Carry the strokes over to a layer Glyphs has just interpolated (instances in
    the preview, interpolation previews by other plugins, virtual masters).

    Glyphs interpolates node positions only, and the interpolated glyph does not
    know the ON/OFF state, so this writes the state and the blended italic angle
    onto the layer, the stroke attributes onto its paths, and blends width,
    height, node %, position and live corners (a corner off in a source counts as
    radius 0) from `interpolation` ({layerId: factor}). When `layer` has a
    `blends` dict, the blended master outline of each stroke goes there by
    path index.
    """
    sources = []
    interpolation = dict(interpolation or {})
    shape = tuple(len(path.nodes) for path in layer.paths)
    # Masters that take no part (factor 0) give nothing, not even their settings.
    interpolation = {layer_id: factor for layer_id, factor in interpolation.items()
                     if abs(float(factor)) > 1e-9} or interpolation
    for layer_id, factor in interpolation.items():
        record = _source_record(glyph, layer_id, glyph_key)
        if record is not None and tuple(item['count'] for item in record['paths']) != shape:
            # Glyphs names the masters also where it interpolates their
            # alternate (bracket) layers, which have other paths.
            alternate = _alternate_layer_id(glyph, layer_id, shape, interpolation, glyph_key)
            if alternate is not None:
                record = _source_record(glyph, alternate, glyph_key)
        if record is not None:
            sources.append((record, float(factor)))
    if not sources:
        return False
    state = glyph_enabled(glyph)
    layer.userData[LAYER_STATE_KEY] = state
    layer.userData[LAYER_ITALIC_KEY] = sum(factor * record['defaults'].italic_angle
                                           for record, factor in sources)
    layer.userData[LAYER_NIB_ANGLE_KEY] = _blend_angles([
        (record['defaults'].nib_angle, factor) for record, factor in sources])
    if not state:
        return True
    for index, path in enumerate(layer.paths):
        # (source record, its path record, factor) for this path index
        others = [(record, record['paths'][index], factor) for record, factor in sources
                  if index < len(record['paths']) and
                  record['paths'][index]['count'] == len(path.nodes)]
        if len(others) != len(sources):
            continue
        # A fill in the nearest master stays a fill here. The others are strokes.
        nearest = max(others, key=lambda item: item[2])[1]
        if nearest.get('plain_fill'):
            path.attributes[PLAIN_FILL_KEY] = True
            path.attributes[PATH_KEY] = False
            path.attributes['fill'] = True
            _pop(path.attributes, BLEND_KEY)
            continue
        # Settings that switch (cap shapes, a cap curve on or off) come from the
        # source the layer is nearest to.
        enabled_sources = [(factor, other) for _, other, factor in others if other['enabled']]
        if not enabled_sources:
            continue
        template = max(enabled_sources, key=lambda item: item[0])[1]
        if path.attributes.get(BLEND_KEY):
            path.attributes[BLEND_KEY] = ''  # copied from a source: not this blend
        # Recorded attributes are plain dicts. Most optional keys are
        # absent in both paths, so avoid raising a KeyError for each one.
        for key in _STROKE_ATTRIBUTES:
            if key in template['attributes']:
                path.attributes[key] = template['attributes'][key]
            elif key in path.attributes:
                del path.attributes[key]
        # A hole joined in one source is joined here, its values blended (no
        # length where unset, an older radius as both lengths).
        if any(CROSSING_HOLES_KEY in other['attributes'] for _, other, _ in others):
            hole_sources = [(hole_settings(_Attributes(other['attributes'])), factor)
                            for _, other, factor in others]
            holes = {}
            for corners in set().union(*[set(settings) for settings, _ in hole_sources]):
                blended = {}
                for key, unset in (('before', 0.0), ('after', 0.0), ('tension', 100.0)):
                    blended[key] = sum(factor * settings.get(corners, {}).get(
                        key, settings.get(corners, {}).get('radius', unset)
                        if key != 'tension' else unset) for settings, factor in hole_sources)
                holes[corners] = blended
            _set_hole_settings(path, holes)
        if template['profile'] is not None:  # the instance cannot reach the font
            path.attributes[PROFILE_DATA_KEY] = _saved_profile(template['profile'])
        else:
            _pop(path.attributes, PROFILE_KEY)
            _pop(path.attributes, PROFILE_DATA_KEY)
        for at_end, curve_key in ((False, CAP_START_CURVE_KEY),
                                  (True, CAP_END_CURVE_KEY)):
            if cap_curve_enabled(path, at_end):
                controls = [other['cap_curves'][at_end] for _, other, _ in others]
                path.attributes[curve_key] = [
                    [sum(factor * controls[j][point][axis]
                         for j, (_, _, factor) in enumerate(others))
                     for axis in (0, 1)] for point in (0, 1)]
        # Resolved here: the instance's own master may differ from its sources.
        arcs = [(other['arc'], factor) for _, other, factor in others]
        if any(arc is not None for arc, _ in arcs):
            path.attributes[CURVE_KEY] = 'arc'
            for which, key in enumerate(ARC_KEYS):
                path.attributes[key] = sum(
                    factor * (DEFAULT_FULLNESS if arc is None else arc)[which]
                    for arc, factor in arcs)
        virtual_sources = [(other['virtual'], factor) for _, other, factor in others]
        if virtual_sources and all(
                [(spec['id'], spec['segment'], spec['mode'], spec['side'],
                  spec.get('endSegment')) for spec in specs] ==
                [(spec['id'], spec['segment'], spec['mode'], spec['side'],
                  spec.get('endSegment')) for spec in virtual_sources[0][0]]
                for specs, _ in virtual_sources):
            blended = []
            for position, template_spec in enumerate(virtual_sources[0][0]):
                spec = dict(template_spec)
                spec['t'] = sum(factor * specs[position]['t']
                                for specs, factor in virtual_sources)
                spec['angle'] = sum(factor * specs[position]['angle']
                                    for specs, factor in virtual_sources)
                if spec['mode'] == 'section':
                    spec['endT'] = sum(factor * specs[position]['endT']
                                       for specs, factor in virtual_sources)
                for end in ('before', 'after'):
                    spec[end] = {side: sum(factor * specs[position][end][side]
                                           for specs, factor in virtual_sources)
                                 for side in ('left', 'right')}
                blended.append(spec)
            path.attributes[VIRTUAL_KEY] = blended
        path.attributes['fill'] = False
        values = [(_source_values(other['path'], record['defaults'],
                                  None if glyph_key is None else
                                  (glyph_key, record['id'], index)), factor)
                  for record, other, factor in others]
        base_w = sum(factor * entry['width'] for entry, factor in values)
        base_h = sum(factor * entry['height'] for entry, factor in values)
        if base_w <= 0 or base_h <= 0:
            continue
        path.attributes[STROKE_WIDTH_KEY] = base_w
        path.attributes[STROKE_HEIGHT_KEY] = base_h
        for position, node in enumerate(path.nodes):
            if node.type == OFFCURVE:
                continue
            nodes = [(entry['nodes'][position], factor) for entry, factor in values]
            # (w, h, offset, rotation, corner spec or None, 2 offsets, 4 handles, join,
            #  bevel angle, (w, h) after a bevel or None, miter limit or None,
            #  fold rounding or None, shear or None, 2 cap-handle shifts)
            node.userData[SCALE_KEY] = sum(f * v[0] for v, f in nodes) / base_w * 100.0
            node.userData[HEIGHT_SCALE_KEY] = sum(f * v[1] for v, f in nodes) / base_h * 100.0
            node.userData[OFFSET_KEY] = sum(f * v[2] for v, f in nodes)
            if (_COMPLEX_NODE_KEYS.isdisjoint(node.userData)
                    and all(position in entry['simple'] for entry, _ in values)):
                node.userData[ROTATION_KEY] = _blend_angles([(v[3], f) for v, f in nodes])
                node.userData[CORNER_ON_KEY] = False
                node.userData.pop(WIDTH_KEY, None)
                continue
            for slot, key in ((5, CORNER_OFFSET_LEFT_KEY), (6, CORNER_OFFSET_RIGHT_KEY),
                              (7, CORNER_HANDLE_KEYS[0]), (8, CORNER_HANDLE_KEYS[1]),
                              (9, CORNER_HANDLE_KEYS[2]), (10, CORNER_HANDLE_KEYS[3])):
                value = [sum(f * v[slot][0] for v, f in nodes),
                         sum(f * v[slot][1] for v, f in nodes)]
                # Absent means (0, 0): skip a write per node and key where no
                # master moves its outline corners (most strokes).
                if value != [0.0, 0.0] or key in node.userData:
                    node.userData[key] = value
            for slot, key in ((17, CAP_HANDLE_KEYS['left']), (18, CAP_HANDLE_KEYS['right'])):
                value = [sum(f * v[slot][0] for v, f in nodes),
                         sum(f * v[slot][1] for v, f in nodes)]
                if value != [0.0, 0.0] or key in node.userData:
                    node.userData[key] = value
            node.userData[ROTATION_KEY] = _blend_angles([(v[3], f) for v, f in nodes])
            any_corner = any(v[4] is not None for v, _ in nodes)
            node.userData[CORNER_ON_KEY] = any_corner
            if any_corner:
                corner = {key: sum(f * (v[4] or ZERO_CORNER)[key] for v, f in nodes)
                          for key in _CORNER_PARTS}
                node.userData[CORNER_KEY] = corner['outer']
                node.userData[CORNER_INNER_KEY] = corner['inner']
                node.userData[CORNER_TENSION_KEY] = corner['tension']
                node.userData[CORNER_INNER_TENSION_KEY] = corner['inner_tension']
                node.userData[CORNER_RATIO_KEY] = corner['ratio']
                node.userData[CORNER_INNER_RATIO_KEY] = corner['inner_ratio']
            # A bevel in any source: the blended master outlines have its cut
            # (see _blend_contours); expanding the values gives it in full. A
            # miter limit blends among the sources that have one.
            if any(v[11] == 'bevel' for v, _ in nodes):
                node.userData[JOIN_KEY] = 'bevel'
            elif JOIN_KEY in node.userData:
                del node.userData[JOIN_KEY]
            limits = [(v[14], f) for v, f in nodes if v[14] is not None]
            if limits and not any(v[11] == 'bevel' for v, _ in nodes):
                total = sum(f for _, f in limits)
                node.userData[MITER_LIMIT_KEY] = sum(l * f for l, f in limits) / total \
                    if total > 1e-9 else limits[0][0]
            elif MITER_LIMIT_KEY in node.userData:
                del node.userData[MITER_LIMIT_KEY]
            # A fold's rounding blends, a source without one at 100%.
            if any(v[15] is not None for v, _ in nodes):
                total = sum(f for _, f in nodes)
                node.userData[FOLD_ROUND_KEY] = sum(
                    f * (100.0 if v[15] is None else v[15]) for v, f in nodes) / total \
                    if total > 1e-9 else 100.0
            elif FOLD_ROUND_KEY in node.userData:
                del node.userData[FOLD_ROUND_KEY]
            # A shear blends, a source without one square (0°).
            if any(v[16] is not None for v, _ in nodes):
                node.userData[SHEAR_KEY] = sum(f * (v[16] or 0.0) for v, f in nodes)
            elif SHEAR_KEY in node.userData:
                del node.userData[SHEAR_KEY]
            # An angle set in every source blends; one automatic cut keeps it automatic.
            angles = [(v[12], f) for v, f in nodes]
            if any(v[11] for v, _ in nodes) and all(a is not None for a, _ in angles):
                node.userData[BEVEL_ANGLE_KEY] = _blend_angles(angles)
            elif BEVEL_ANGLE_KEY in node.userData:
                del node.userData[BEVEL_ANGLE_KEY]
            # Sizes after the corner blend with the sources' own sizes where unset.
            if any(v[13] is not None for v, _ in nodes):
                node.userData[AFTER_SCALE_KEY] = sum(
                    f * (v[13] or v[:2])[0] for v, f in nodes) / base_w * 100.0
                node.userData[AFTER_HEIGHT_SCALE_KEY] = sum(
                    f * (v[13] or v[:2])[1] for v, f in nodes) / base_h * 100.0
            else:
                for key in (AFTER_SCALE_KEY, AFTER_HEIGHT_SCALE_KEY):
                    if key in node.userData:
                        del node.userData[key]
            if WIDTH_KEY in node.userData:
                del node.userData[WIDTH_KEY]
        blends = getattr(layer, 'blends', None)
        if blends is not None:
            with PROFILE.section('interpolate layer: blend outlines'):
                weighted = []
                for record, other, factor in others:
                    key = None if glyph_key is None else (glyph_key, record['id'], index)
                    contours = _source_outline(other['path'], record['defaults'], key)
                    if contours is None:
                        break
                    weighted.append((contours, factor))
                else:
                    contours = _blend_contours(weighted)
                    if contours is not None:
                        token = uuid.uuid4().hex
                        path.attributes[BLEND_KEY] = token
                        blends[index] = (token, contours)
    return True


interpolate_widths = interpolate_layer  # earlier name


def _intermediate_widths(layer):
    """Blend the masters' default width and height at an intermediate layer."""
    try:
        coordinates = layer.attributes.get('coordinates')
        if not coordinates:
            return None
        glyph = layer.parent
        font = glyph.parent
        master = layer_master(layer)
        from GlyphsApp import GSInstance
        instance = GSInstance()
        instance.setFont_(font)
        instance.axes = [float(coordinates.get(axis.axisId, master.axes[i]))
                         for i, axis in enumerate(font.axes)]
        weights = dict(instance.instanceInterpolations)
        sources = [(master_defaults(font.masters[master_id], layer_is_lowercase(layer)),
                    float(weight)) for master_id, weight in weights.items()
                   if abs(float(weight)) > 1e-9]
        if not sources:
            return None
        return (sum(defaults.width * weight for defaults, weight in sources),
                sum((defaults.height if defaults.height is not None else DEFAULT_WIDTH) * weight
                    for defaults, weight in sources))
    except (ImportError, AttributeError, KeyError, IndexError, TypeError, ValueError):
        return None


def reset_width_overrides(layers, paths=None, include_disabled=False):
    """Reset widths to the master default or the intermediate interpolation."""
    count = 0
    for layer in layers:
        interpolated = _intermediate_widths(layer)
        selected = list(layer.paths) if paths is None else paths
        for index, path in enumerate(layer.paths):
            if not any(path == item for item in selected):
                continue
            if (include_disabled or enabled(path)) and (interpolated is not None or has_width_override(path) or has_height_override(path)):
                migrate_path(path)
                if interpolated is not None:
                    path.attributes[STROKE_WIDTH_KEY], path.attributes[STROKE_HEIGHT_KEY] = interpolated
                else:
                    for key in (STROKE_WIDTH_KEY, STROKE_HEIGHT_KEY):
                        if key in path.attributes:
                            del path.attributes[key]
                count += 1
    return count


def layer_state(layer):
    """ON/OFF for a layer's strokes, or None when unknown (then the per-path flags
    decide). Interpolated layers carry it themselves (see interpolate_layer); a
    glyph copy without our key, e.g. from an interpolated font, is unknown."""
    try:
        marked = layer.userData.get(LAYER_STATE_KEY)
        if marked is not None:
            return flag(marked)
    except Exception:
        pass
    try:
        glyph = layer.parent
        if glyph is not None and glyph.userData is not None and \
                glyph.userData.get(GLYPH_KEY) is not None:
            return glyph_enabled(glyph)
    except Exception:
        pass
    return None


def _unmark(layer):
    for path in layer.paths:
        if is_outline(path):
            del path.attributes[OUTLINE_KEY]


def convert_layer(layer, keep_marks=True):
    """Replace enabled centerlines with Bézier outlines in the target layer.

    Export copies keep the outline marks so no later step expands them again;
    a conversion the user asks for (keep_marks=False) leaves plain paths.

    On export only paths that are strokes themselves count: the strokes became
    outlines before (convert_glyph_cached), and by now Glyphs may have put the
    paths of components among them. Those belong to other glyphs, which need not
    be stroke glyphs, while the glyph Glyphs built for the style is still ON.
    """
    state = layer_state(layer)
    if state is False:
        return 0
    cleanup_legacy_layer(layer)
    count = expand_layer(layer, glyph_on=None if keep_marks else state, upright=True)
    if not keep_marks:
        _unmark(layer)
        layer.userData[LAYER_STATE_KEY] = False
    return count


def convert_glyph(glyph, keep_marks=True, own_strokes=False):
    """Convert every layer of a glyph. All outlines are computed before any layer
    changes, because each layer looks at the others to keep corners compatible.
    `own_strokes`: only paths that are strokes themselves (see convert_layer)."""
    if not glyph_enabled(glyph):
        return 0
    layers = list(glyph.layers)
    for layer in layers:
        cleanup_legacy_layer(layer)
    plans = [(layer, _expansion_plan(layer, None if own_strokes else True, upright=True))
             for layer in layers]
    count = sum(_install_preview_outlines(layer, plan, None, True, ()) for layer, plan in plans)
    if not keep_marks:
        for layer in layers:
            _unmark(layer)
        set_glyph_enabled(glyph, False)
        for layer in layers:
            layer.userData[LAYER_STATE_KEY] = False
    return count


# The export's PreInterpolationFilter converts every glyph of each style's copy
# of the font, and one glyph's copies are alike in every style (same masters,
# same strokes), so 54 static styles computed the same outlines 54 times, on
# threads that take turns at Python's lock. A conversion is kept by everything
# convert_glyph reads from the glyph; an alike glyph takes copies of its
# outlines (one call per path instead of one GSNode per point).
_CONVERSIONS = collections.OrderedDict()  # signature: per layer ((index, templates), ...)
_CONVERSIONS_SIZE = 20000
_CONVERSIONS_LOCK = threading.Lock()
# Glyphs interpolates the styles side by side, each going through the glyphs in
# the same order, so the styles meet at one glyph while it is being computed:
# signature -> Event set once that conversion is done (see convert_glyph_cached).
_CONVERTING = {}
_CONVERTING_WAIT = 300.0  # seconds; then a waiting style computes it itself
CONVERSION_STATS = collections.Counter()  # 'glyphs', 'reused', 'seconds'


def _stored(owner, name):
    """_described of a stored dictionary, read from Glyphs directly: the
    GlyphsApp proxies (glyph.userData, ...) do not describe their contents."""
    try:
        return _described(getattr(owner.pyobjc_instanceMethods, name)())
    except AttributeError:  # plain Python objects (tests)
        return _described(getattr(owner, name, None))


def _shape_signature(shape):
    if not isinstance(shape, GSPath):
        return None  # components and the like: only their place among the shapes
    profile = path_profile(shape)
    return (bool(shape.closed), _stored(shape, 'attributes'),
            tuple((kind, position, None if data is None else repr(sorted(data.items())))
                  for _, kind, position, data in path_nodes(shape)),
            None if profile is None else repr(profile))


def _plist_digest(value):
    """A digest of what Glyphs describes as a property list, None if it is none."""
    from Foundation import NSPropertyListSerialization
    data, _ = NSPropertyListSerialization.dataWithPropertyList_format_options_error_(
        value, 100, 0, None)  # XML: its keys are sorted
    return None if data is None else hashlib.blake2b(data, digest_size=20).digest()


def _described_signature(glyph, parts):
    """_glyph_signature from Glyphs' own description of each layer: one call,
    where reading the nodes takes several for each. None where that fails."""
    try:
        layers = []
        for layer in glyph.layers:
            digest = _plist_digest(layer.pyobjc_instanceMethods.propertyListValueFormat_(3))
            if digest is None:
                return None
            layers.append((str(layer.layerId), str(layer.associatedMasterId), str(layer.name),
                           digest, layer_defaults(layer).key()))
        described = []
        for part in parts:
            if isinstance(part, tuple) and part[1] is not None:
                part = (part[0], [_plist_digest(item) for item in part[1]])
                if None in part[1]:
                    return None
            described.append(part)
        # A profile id stands for the font's profile, which can change under it.
        profiles_used = [repr(path_profile(path)) for layer in glyph.layers
                         for path in layer.paths if profile_id(path) is not None]
    except Exception:
        return None  # plain objects (tests)
    contents = (str(glyph.name), _stored(glyph, 'userData'), layers, described, profiles_used)
    return hashlib.blake2b(repr(contents).encode('utf-8', 'surrogatepass'),
                           digest_size=20).digest()


def _glyph_signature(glyph, parts=()):
    """What convert_glyph reads from a glyph, as a digest of: per layer its
    identity, settings, master defaults and every path's nodes (positions,
    types, userData), attributes and width profile. (The contents themselves
    took more memory than the outlines they keep.) `parts`: see _part_content."""
    described = _described_signature(glyph, parts)
    if described is not None:
        return described
    layers = []
    for layer in glyph.layers:
        defaults = layer_defaults(layer)
        layers.append((getattr(layer, 'layerId', None), getattr(layer, 'associatedMasterId', None),
                       getattr(layer, 'name', None),
                       _stored(layer, 'attributes'), _stored(layer, 'userData'),
                       defaults.key(),
                       tuple(_shape_signature(shape) for shape in list(layer.shapes))))
    contents = (getattr(glyph, 'name', None), _stored(glyph, 'userData'), tuple(layers),
                repr(parts))
    return hashlib.blake2b(repr(contents).encode('utf-8', 'surrogatepass'),
                           digest_size=20).digest()


def _position_of(shapes, path):
    for index, shape in enumerate(shapes):
        if shape is path:
            return index
    return None


def convert_glyph_cached(glyph, before_computing=None):
    """convert_glyph(glyph) for export copies, taking the outlines of an alike
    glyph converted before. `before_computing(glyph)` runs only when the outlines
    are computed (reports that the first style already gave). (count, reused).

    The copy is switched OFF then: it holds outlines only, so nothing has to be
    carried over when Glyphs interpolates it (see interpolate_layer)."""
    if not glyph_enabled(glyph):
        return 0, False
    result = _convert_glyph_cached(glyph, before_computing)
    glyph.userData[GLYPH_KEY] = False
    return result


def _convert_glyph_cached(glyph, before_computing):
    started = time.perf_counter()
    layers = list(glyph.layers)
    for layer in layers:
        cleanup_legacy_layer(layer)
    # Part glyph edits can change the outline without editing this glyph.
    parts = None
    if not any(getattr(layer, 'hints', ()) for layer in layers):
        try:
            parts = _part_content(layers)
        except Exception:
            parts = None  # plain objects (tests)
    if parts is None:
        if before_computing is not None:
            before_computing(glyph)
        count = convert_glyph(glyph)
        _count_conversion(started, False)
        return count, False
    key = _glyph_signature(glyph, parts)
    found, done, mine = _kept_conversion(key)
    if found is None and not mine:
        done.wait(_CONVERTING_WAIT)  # lets go of Python's lock while it waits
        found, done, mine = _kept_conversion(key)  # not mine: still computing; compute too
    if found is not None:
        count = _reuse_conversion(layers, found)
        _count_conversion(started, True)
        return count, True
    try:
        return _compute_conversion(glyph, layers, key, before_computing, started)
    finally:
        if mine:
            with _CONVERSIONS_LOCK:
                _CONVERTING.pop(key, None)
            done.set()


def _kept_conversion(key):
    """(kept conversion, None, False); (None, Event to wait for, False) while
    another style computes it; or (None, Event, True) when this caller is to
    compute it and set the Event."""
    with _CONVERSIONS_LOCK:
        found = _CONVERSIONS.get(key)
        if found is not None:
            _CONVERSIONS.move_to_end(key)
            return found, None, False
        waiting = _CONVERTING.get(key)
        if waiting is not None:
            return None, waiting, False
        done = _CONVERTING[key] = threading.Event()
        return None, done, True


def _reuse_conversion(layers, found):
    count = 0
    for layer, steps in zip(layers, found):
        shapes = list(layer.shapes)
        for index, templates in steps:
            layer.shapes.remove(shapes[index])
            for template in templates:
                layer.shapes.append(template.copy())
            count += 1
    return count


def _conversion_steps(before, after, plan):
    """((shape index, the outlines added in its place), ...) that turn the shapes
    `before` into `after`, with copies of the outlines; None for a conversion
    that did more than take strokes out and add paths at the end. (Read once the
    corner and cap parts are on: those change the outlines and can add paths.)"""
    removed = [_position_of(before, path) for path, _ in plan]
    if None in removed:
        return None
    left = [shape for index, shape in enumerate(before) if index not in removed]
    added = after[len(left):]
    if len(after) < len(left) or any(a is not b and a != b for a, b in zip(after, left)) or \
            not all(isinstance(new, GSPath) and hasattr(new, 'copy') for new in added):
        return None
    if not removed:
        return () if not added else None
    return tuple((index, ()) for index in removed[:-1]) + (
        (removed[-1], tuple(new.copy() for new in added)),)


def _compute_conversion(glyph, layers, key, before_computing, started):
    if before_computing is not None:
        before_computing(glyph)
    writes = _BOOKKEEPING[0]
    plans = [(layer, _expansion_plan(layer, True, upright=True)) for layer in layers]
    # A run that bound virtual anchors wrote to the glyph after it was read.
    record = [] if _BOOKKEEPING[0] == writes else None
    count = 0
    for layer, plan in plans:
        before = list(layer.shapes)
        count += _install_preview_outlines(layer, plan, None, True, ())
        if record is not None:
            steps = _conversion_steps(before, list(layer.shapes), plan)
            record = None if steps is None else record + [steps]
    if record is not None:
        with _CONVERSIONS_LOCK:
            _CONVERSIONS[key] = tuple(record)
            while len(_CONVERSIONS) > _CONVERSIONS_SIZE:
                _CONVERSIONS.popitem(last=False)
    _count_conversion(started, False)
    return count, False


def _count_conversion(started, reused):
    with _CONVERSIONS_LOCK:
        CONVERSION_STATS['glyphs'] += 1
        CONVERSION_STATS['reused'] += int(reused)
        CONVERSION_STATS['seconds'] += time.perf_counter() - started


_HOLES = collections.OrderedDict()  # id(base outline): (base outline, holes)


def crossing_hole_widgets(path, defaults=None, items=None):
    """The holes a stroke makes by crossing itself, for the editor: [{'points':
    the hole's outline, 'corners': its crossings (the key in
    CROSSING_HOLES_KEY), 'on': joined and rounded, 'values': its settings,
    'rounded': per corner what joined_outline reports}]."""
    items = path_nodes(path) if items is None else items
    defaults = _resolve(defaults, path)
    base = _gathered_outline(path, defaults, items, base_only=True, detect=True)
    with _CACHE_LOCK:
        found = _HOLES.get(id(base))
    if found is None or found[0] is not base:
        found = (base, crossing_loops(base[0], base[4]))  # the base outline is cached
        _remember(_HOLES, 256, id(base), found)
    holes = hole_settings(path)
    report = _outline(path, defaults, items)[1][6] if holes else {}
    result = []
    for points, corners, _ in found[1]:
        key = tuple(corners)
        result.append({'points': points, 'corners': key, 'on': key in holes,
                       'values': holes.get(key),
                       'rounded': [report[x] for x in corners if x in report]})
    return result


def set_crossing_hole(path, corners, state, values=None):
    """Join and round the hole at `corners` (state True, with the values it had
    before it was switched off, else `values` or the defaults) or leave it,
    keeping its values."""
    holes = hole_settings(path, switched_off=True)
    corners = tuple(sorted(corners))
    if state:
        if corners in holes:
            holes[corners].pop('off', None)
        else:
            holes[corners] = dict(HOLE_DEFAULTS, **(values or {}))
    elif corners in holes:
        holes[corners]['off'] = True
    _set_hole_settings(path, holes)
    note_corner(path, GLYPH_CROSSINGS_KEY)


def set_hole_values(path, corners, rounded=None, **values):
    """Change 'before', 'after' or 'tension' of a joined hole in this master. An
    older entry with a radius takes its lengths from `rounded` (a corner as
    crossing_hole_widgets reports it) first."""
    holes = hole_settings(path, switched_off=True)
    corners = tuple(sorted(corners))
    if corners not in holes or holes[corners].get('off'):
        return
    spec = holes[corners]
    if 'radius' in spec:
        spec = {'before': round(rounded['before'], 1) if rounded else spec['radius'],
                'after': round(rounded['after'], 1) if rounded else spec['radius'],
                'tension': 100.0}
    for key, value in values.items():
        if key in HOLE_DEFAULTS and value is not None:
            spec[key] = max(float(value), 0.0)
    holes[corners] = spec
    _set_hole_settings(path, holes)


def crossing_layout(path, defaults=None, items=None):
    """The crossings a stroke's outline is joined at (see
    CROSSING_HOLES_KEY): per crossing, the (contour, piece) of both edges before the
    reconnection. Masters interpolate only where these are the same: a
    crossing passing over an outline node in one master lands on another piece."""
    items = path_nodes(path) if items is None else items
    return _outline(path, _resolve(defaults, path), items)[1][5]


def outline_signature(path, defaults=None, items=None):
    """Segment kinds of a centerline's outline, one string per contour ('l' line,
    'c' cubic): what has to match between masters for interpolation."""
    items = path_nodes(path) if items is None else items
    _, cached, _ = _outline(path, _resolve(defaults, path), items)
    return tuple(''.join('c' if kind == 'cubic' else 'l' for kind, _ in contour)
                 for contour in cached[0] if contour)


def compare_string_suffix(layer):
    """Text appended to Glyphs' compare string of a layer (its compatibility
    check): the outline structure of every stroke, so Glyphs itself reports masters
    whose outlines differ although their centerlines match. Empty for layers
    without strokes, which keeps every other glyph exactly as Glyphs sees it."""
    if not layer_state(layer):
        return ''
    defaults = None
    parts = []
    for path in list(layer.paths):
        if generated(path) or is_outline(path) or not enabled(path):
            parts.append('-')
            continue
        items = path_nodes(path)
        if not items or not _valid_structure(path, [item[1] for item in items]):
            parts.append('?')
            continue
        if defaults is None:
            defaults = layer_defaults(layer)
        try:
            parts.append(','.join(outline_signature(path, defaults, items)))
        except ValueError:
            parts.append('?')
    if all(part in ('-', '?') for part in parts):
        return ''
    return '|vs:' + ';'.join(parts)



def _interpolated_layers(glyph):
    """Master and brace/bracket layers: the layers Glyphs interpolates."""
    result = []
    for layer in list(glyph.layers):
        try:
            if not (layer.isMasterLayer or layer.isSpecialLayer):
                continue
        except AttributeError:
            pass  # plain layer objects (tests)
        result.append(layer)
    return result


def _groups(values, names):
    """[(value, [layer names])] in order of first appearance."""
    groups = {}
    for value, name in zip(values, names):
        groups.setdefault(value, []).append(name)
    return list(groups.items())


def _virtual_layout(path, items):
    """Per centerline segment, the (mode, side) of its virtual nodes in order."""
    count = max(0, len(_on_curve(items, bool(path.closed))) - (0 if path.closed else 1))
    layout = [[] for _ in range(count)]
    for spec in virtual_nodes(path, count, items):
        if 0 <= spec['segment'] < count:
            layout[spec['segment']].append((spec['t'], spec['mode'], spec['side']))
        if spec['mode'] == 'section' and 0 <= spec['endSegment'] < count:
            layout[spec['endSegment']].append((spec['endT'], 'section end', spec['side']))
    return [tuple(entry[1:] for entry in sorted(specs)) for specs in layout]


def _mismatch_reasons(entries, names):
    """Settings that differ between the (path, items) of one path in several layers
    and change the outline structure: [(kind, where, [(value, [layer names])])].
    `where` is 'start'/'end' for caps, node numbers for corners and the segment
    number for virtual nodes."""
    reasons = []
    for at_end, end in ((False, 'start'), (True, 'end')):
        key = CAP_END_KEY if at_end else CAP_START_KEY
        styles = [path.attributes.get(key, 'flat') for path, _ in entries]
        if len({style in ('round', 'ellipse') for style in styles}) > 1:
            reasons.append(('cap shape', end, _groups(styles, names)))
            continue  # a round cap has no cap curve
        curves = [cap_curve_enabled(path, at_end) for path, _ in entries]
        if len(set(curves)) > 1:
            reasons.append(('cap curve', end, _groups(curves, names)))
    profiled = [width_profile.divisions(profile) if profile is not None else None
                for profile in (path_profile(path) for path, _ in entries)]
    if len(set(profiled)) > 1:
        values = [profile_name(path) for path, _ in entries]
        reasons.append(('profile', None, _groups(values, names)))
    layouts = [_virtual_layout(path, items) for path, items in entries]
    if len({len(layout) for layout in layouts}) == 1:
        for segment in range(len(layouts[0])):
            values = [layout[segment] for layout in layouts]
            if len(set(values)) > 1:
                reasons.append(('virtual', segment + 1, _groups(values, names)))
    if any(crossing_spec(path) is not None for path, _ in entries):
        layouts = []
        for path, items in entries:
            try:
                layouts.append(crossing_layout(path, None, items))
            except Exception:
                layouts.append(None)
        shapes = [None if layout is None else
                  tuple((first[0], second[0]) for first, second in layout)
                  for layout in layouts]
        if len(set(shapes)) > 1:  # pieces alone are laid out alike (see _crossing_ranges)
            reasons.append(('crossing', None, _groups(layouts, names)))
    if not reasons:
        # A live corner in one master only usually gets a zero-size twin in the
        # others, so it is named only when nothing else explains the difference.
        corners = [[data is not None and bool(corner_on_of(data))
                    for _, _, _, data in _on_curve(items, bool(path.closed))]
                   for path, items in entries]
        patterns = {}
        if len({len(row) for row in corners}) == 1:
            for index, pattern in enumerate(zip(*corners)):
                if len(set(pattern)) > 1:
                    patterns.setdefault(pattern, []).append(index + 1)
        for pattern, nodes in patterns.items():
            reasons.append(('corner', tuple(nodes), _groups(pattern, names)))
    return reasons


def master_incompatibilities(glyph):
    """{path index in layer.paths: {'reasons': [(kind, where, [(value, [names])])],
    'layers': [names]}} for strokes whose centerlines are compatible but whose
    outlines get a different structure in some master, e.g. a cap curve switched
    on in one master only. `layers` names the masters that differ from the most
    common outline."""
    if glyph is None or not glyph_enabled(glyph):
        return {}
    layers = _interpolated_layers(glyph)
    if len(layers) < 2:
        return {}
    names = [getattr(layer, 'name', None) or '?' for layer in layers]
    table = []
    for layer in layers:
        defaults = layer_defaults(layer)
        rows = []
        for path in list(layer.paths):
            items = path_nodes(path)
            kinds = tuple(item[1] for item in items)
            signature = None
            if not generated(path) and not is_outline(path) and enabled(path) and \
                    items and _valid_structure(path, list(kinds)):
                try:
                    signature = outline_signature(path, defaults, items)
                except ValueError:
                    signature = None
            rows.append((path, items, (bool(path.closed), kinds), signature))
        table.append(rows)
    if len({len(rows) for rows in table}) != 1:
        return {}  # Glyphs reports differing path counts itself
    result = {}
    for index in range(len(table[0])):
        column = [rows[index] for rows in table]
        if len({row[2] for row in column}) != 1 or any(row[3] is None for row in column):
            continue  # different centerlines: Glyphs' own compatibility check shows them
        signatures = [row[3] for row in column]
        if len(set(signatures)) == 1:
            continue
        common = max(set(signatures), key=signatures.count)
        reasons = _mismatch_reasons([(row[0], row[1]) for row in column], names) or \
            [('outline', None, _groups(signatures, names))]
        result[index] = {
            'reasons': reasons,
            'layers': [name for name, signature in zip(names, signatures)
                       if signature != common]}
    return result


_CAP_LABELS = {'flat': ('flat', 'フラット'), 'round': ('round', '丸'),
               'ellipse': ('ellipse', '楕円'), 'square': ('square', '四角'),
               'horizontal': ('horizontal cut', '水平カット'),
               'vertical': ('vertical cut', '垂直カット'),
               'angle': ('angle cut', '角度カット'), 'curve': ('curve', 'カーブ')}


def _describe_value(kind, value, pick):
    if kind in ('cap curve', 'corner'):
        return 'ON' if value else 'OFF'
    if kind == 'crossing':
        if value is None:
            return '?'
        where = ', '.join('%d×%d' % (first[1] + 1, second[1] + 1) for first, second in value)
        return ('%d crossings (outline pieces %s)' % (len(value), where),
                '交差 %d か所（輪郭区間 %s）' % (len(value), where))[pick]
    if kind == 'cap shape':
        return _CAP_LABELS.get(value, (value, value))[pick]
    if kind == 'profile':
        return value or ('none', 'なし')[pick]
    if kind == 'virtual':
        if not value:
            return ('none', 'なし')[pick]
        modes = {'continuous': ('smooth', '連続'), 'step': ('step', '段差'),
                 'whole': ('whole step', '全体段差'),
                 'section': ('section', '区間'), 'section end': ('section end', '区間終点')}
        sides = {'left': ('left', '左'), 'right': ('right', '右'), 'both': ('both', '両方')}
        return ', '.join(('%s/%s', '%s・%s')[pick] % (modes[mode][pick], sides[side][pick])
                         for mode, side in value)
    # outline: segments per contour
    counts = '+'.join(str(len(contour)) for contour in value)
    return ('%s segments' % counts, '%s区間' % counts)[pick]


def describe_incompatibility(entry, japanese=False):
    """Lines for the edit view or the export log: a heading, then one line per
    setting with the value each master has."""
    pick = 1 if japanese else 0
    names = {'cap curve': ('Cap curve', 'キャップカーブ'),
             'cap shape': ('Cap shape', '線端の形'),
             'corner': ('Live corner', 'ライブコーナー'),
             'virtual': ('Virtual nodes', '仮想ノード'),
             'profile': ('Width profile', '線幅プロファイル'),
             'crossing': ('Crossing rounding', '交差角丸'),
             'outline': ('Outline structure', '輪郭構成')}
    ends = {'start': ('start', '始点'), 'end': ('end', '終点')}
    lines = [('Masters incompatible', 'マスター非互換')[pick] +
             (' (%s)' % ', '.join(entry['layers']) if entry['layers'] else '')]
    for kind, where, groups in entry['reasons']:
        label = names[kind][pick]
        if kind in ('cap curve', 'cap shape'):
            label += (' (%s)', '（%s）')[pick] % ends[where][pick]
        elif kind == 'corner':
            label += (' (node %s)', '（ノード %s）')[pick] % ', '.join(map(str, where))
        elif kind == 'virtual':
            label += (' (segment %d)', '（区間 %d）')[pick] % where
        values = ('; ', '／')[pick].join(
            '%s: %s' % (_describe_value(kind, value, pick), ', '.join(layers))
            for value, layers in groups)
        lines.append(('%s – %s', '%s：%s')[pick] % (label, values))
    return '\n'.join(lines)


def node_contour(path):
    """A path's own nodes as ('line'|'cubic', points) segments, starting on a
    node that is on the curve. Other off-curve runs (quadratics) become lines."""
    nodes = [(xy(node), node.type) for node in path.nodes]
    first = next((i for i, (_, kind) in enumerate(nodes) if kind != OFFCURVE), None)
    if first is None:
        return []
    sequence = nodes[first:] + nodes[:first] + [nodes[first]] if path.closed else nodes[first:]
    segments, start, controls = [], sequence[0][0], []
    for point, kind in sequence[1:]:
        if kind == OFFCURVE:
            controls.append(point)
            continue
        if len(controls) == 2:
            segments.append(('cubic', (start, controls[0], controls[1], point)))
        else:
            segments.append(('line', (start, point)))
        start, controls = point, []
    return segments


def drop_empty_segments(layer):
    """Remove segments of no length from this plugin's outlines in `layer`.

    The outlines keep such segments so every master has the same structure
    (a bevel or rounding of no size, an edge a rounding used up). A static
    instance, already interpolated, has no use for them: they are duplicate
    points there. Returns how many were removed."""
    removed = 0
    for index, shape in enumerate(list(layer.shapes)):
        if not isinstance(shape, GSPath) or not is_outline(shape) or not shape.closed:
            continue
        segments = node_contour(shape)
        kept = [segment for segment in segments
                if any(abs(point[0] - segment[1][0][0]) > 1e-3 or
                       abs(point[1] - segment[1][0][1]) > 1e-3 for point in segment[1][1:])]
        if not kept or len(kept) == len(segments):
            continue
        # What was left of a segment of almost no length: the next starts where
        # the one before ends.
        for k, (kind, points) in enumerate(kept):
            previous = kept[k-1][1][-1]
            if points[0] != previous:
                kept[k] = (kind, (previous,) + tuple(points[1:]))
        replacement = generated_paths(shape, contours=[kept], upright=False)[0]
        layer.shapes.remove(shape)
        layer.shapes.insert(index, replacement)
        removed += len(segments) - len(kept)
    return removed


def copied_contours(layer, selected):
    """What a copy of `selected` (the layer's selection) should look like outside
    Glyphs: each live stroke the selection touches becomes its outline, and fully
    selected plain paths stay as they are. Returns [(closed, segments)], or None
    when the selection holds no live stroke, so the copy needs no change."""
    state = layer_state(layer)
    if state is False or not selected:
        return None
    defaults = layer_defaults(layer)
    result, found = [], False
    for path in layer.paths:
        picked = [node in selected for node in path.nodes]
        if not any(picked):
            continue
        if not generated(path) and not is_outline(path) and (state or enabled(path)):
            items = path_nodes(path)
            if items and _valid_structure(path, [item[1] for item in items]):
                try:
                    contours = curves_for_path(path, defaults, items=items)
                except ValueError:
                    contours = None
                if contours is not None:
                    found = True
                    result.extend((True, contour) for contour in contours if contour)
                    continue
        if all(picked):
            segments = node_contour(path)
            if segments:
                result.append((bool(path.closed), segments))
    return result if found else None

# encoding: utf-8
"""Variable Stroke editing tool for Glyphs 3."""
import collections
import ctypes
import functools
import math
import os
import time
import traceback
import uuid
import objc
from AppKit import (NSAlert, NSApp, NSBezierPath, NSColor, NSEvent, NSImage, NSMenu, NSMenuItem, NSObject,
                    NSNotificationCenter,
                    NSThread, NSPasteboard, NSPasteboardTypePDF, NSData,
                    NSEventModifierFlagOption, NSEventModifierFlagShift,
                    NSEventModifierFlagCommand, NSEventTypeLeftMouseDragged,
                    NSRoundLineCapStyle, NSRoundLineJoinStyle,
                    NSAttributedString, NSFont, NSFontAttributeName,
                    NSForegroundColorAttributeName)
from GlyphsApp import (Glyphs, GSCallbackHandler, GSCustomParameter, GSComponent, GSNode, OFFCURVE,
                       DOCUMENTOPENED, DOCUMENTWASSAVED, DOCUMENTDIDCLOSE, UPDATEINTERFACE,
                       DRAWBACKGROUND,
                       CONTEXTMENUCALLBACK, WINDOW_MENU)
from GlyphsApp.plugins import SelectTool
from vanilla import (Window, FloatingWindow, Group, SegmentedButton, TextBox, EditText, PopUpButton,
                     ImageButton, Button, CheckBox, List, HorizontalLine)
from glyphs_bridge import (CAP_START_KEY, CAP_END_KEY, CAP_START_ANGLE_KEY, CAP_END_ANGLE_KEY,
                           CAP_START_CURVE_KEY, CAP_END_CURVE_KEY,
                           CAP_START_CURVE_ON_KEY, CAP_END_CURVE_ON_KEY,
                           cap_curve_of, cap_curve_enabled, cap_curve_widget,
                           CAP_TANGENT_KEYS, cap_tangent_of, cap_tangent_controls,
                           CAP_HANDLE_KEYS, cap_handle_of, transform_stroke_data,
                           reverse_stroke_data,
                           WIDTH_KEY, HEIGHT_SCALE_KEY, CORNER_KEY, CORNER_ON_KEY, CORNER_INNER_KEY,
                           CORNER_TENSION_KEY, CORNER_RATIO_KEY, DEFAULT_CORNER_RADIUS,
                           CORNER_INNER_TENSION_KEY, CORNER_INNER_RATIO_KEY,
                           corner_on, corner_spec, corner_widgets, note_corner,
                           corner_linked, set_corner_linked, corner_side_key,
                           cut_angle, STROKE_WIDTH_KEY, SCALE_KEY, EXPORT_FILTER,
                           enabled, plain_fill, set_plain_fill, CURVE_KEY, ARC_KEYS,
                           MASTER_CURVE_KEY, MASTER_ARC_KEYS, FULLNESS_RANGE, curve_override,
                           set_curve, arc_of, master_curve, master_fullness,
                           stroke_width, scale, height_scale,
                           migrate_path, interpolate_layer,
                           convert_glyph, layer_state, LAYER_ITALIC_KEY,
                           expand_layer, _expansion_plan, generated, undo_disabled,
                           STROKE_COMPONENTS_KEY, stroke_component_options, stroke_component_targets,
                           stroke_component_specs, stroke_component_anchor,
                           stroke_component_can_cut, CUT_ALIGNMENT,
                           bind_stroke_component_anchors, generated_paths, flag,
                           GENERATED_KEY, LEGACY_KEYS, LEGACY_HAIRLINE_KEY,
                           cleanup_legacy_layer, glyph_enabled, GLYPH_KEY, set_glyph_enabled,
                           normalize_layer, MASTER_WIDTH_KEY, master_default_width,
                           has_width_override, reset_width_overrides, STROKE_HEIGHT_KEY,
                           OFFSET_KEY, CORNER_OFFSET_LEFT_KEY, CORNER_OFFSET_RIGHT_KEY,
                           CORNER_HANDLE_KEYS,
                           ROTATION_KEY, MASTER_HEIGHT_KEY, MASTER_ANGLE_KEY,
                           LAYER_NIB_ANGLE_KEY, master_default_height, master_default_angle,
                           master_defaults, MASTER_LC_WIDTH_KEY, MASTER_LC_HEIGHT_KEY,
                           master_lowercase_width, master_lowercase_height,
                           layer_is_lowercase,
                           layer_defaults, stroke_height, has_height_override, offset, rotation,
                           edges_for_path, corner_slide_direction, corner_bezier_controls,
                           selected_nib_nodes, ellipse_cap_nodes,
                           set_node_nib_size, path_nodes, PROFILE, LAYER_STATE_KEY, has_live_corners, nib_of,
                           scale_of, height_scale_of, offset_of, rotation_of, corner_offset_of,
                           corner_handle_of,
                           corner_on_of, corner_spec_of, copied_contours,
                           copy_stroke_settings, compare_string_suffix, forget_interpolations,
                           _content_mark, outline_content, part_outline_cache, JOIN_KEY, GLYPH_BEVELS_KEY, join_of,
                           BEVEL_ANGLE_KEY, bevel_angle_of,
                           AFTER_SCALE_KEY, AFTER_HEIGHT_SCALE_KEY, MITER_LIMIT_KEY,
                           miter_limit_of, after_handles, set_after_size,
                           FOLD_ROUND_KEY, fold_round_of, SHEAR_KEY, shear_of,
                           CROSSING_HOLES_KEY, crossing_hole_widgets, set_crossing_hole,
                           set_hole_values, hole_settings,
                           master_incompatibilities, describe_incompatibility)
from glyphs_bridge import (VIRTUAL_KEY, virtual_nodes, virtual_widgets, virtual_point,
                           segments_for_path, _virtual_section_angle)
from glyphs_bridge import (PROFILE_KEY as PATH_PROFILE_KEY, PROFILE_DATA_KEY, profiles, profile_id,
                           profile_node_factors, forget_profiles)
from profile_editor import VariableStrokeProfileEditor, fill_popup, sorted_profiles
from clipboard_export import svg_document, pdf_document
from variable_stroke_core import (unit, sub, add, mul, length, outline_curves,
                                  cap_curve_coordinates,
                                  nib_edges, ellipse_nib_edges)

CAP_NAMES = [('flat', 'Flat', 'フラット'), ('round', 'Round', '丸'),
             ('ellipse', 'Ellipse', '楕円'),
             ('square', 'Square', '四角'), ('horizontal', 'Horizontal cut', '水平カット'),
             ('vertical', 'Vertical cut', '垂直カット'),
             ('angle', 'Cut at a custom angle', '角度カット')]
CAP_VALUES = [item[0] for item in CAP_NAMES]
# Callback names from GlyphsCore/GSCallbackHandler.h: the inspector strip and the
# outline preparation hooks.
INSPECTOR_CALLBACK = 'GSInspectorViewControllersCallback'
# Glyphs.defaults[PROFILE_KEY] = True (Macro panel) prints where the time of each
# drag on the canvas went, after the mouse is released.
PROFILE_KEY = 'com.codex.VariableStroke.profile'
# Diagnostics while profiling: a comma-separated list of 'nohandles' (no handles
# while nodes move) and 'noinspector' (the tool shows no panel at all).
EXPERIMENT_KEY = 'com.codex.VariableStroke.experiment'
# The panel is the tool's own inspector (the SDK's view() hook). Set this to
# 'callback' to deliver it through INSPECTOR_CALLBACK instead, as earlier builds
# did; Glyphs rebuilt that strip during node drags, stalling 100-250 ms each time.
INSPECTOR_MODE_KEY = 'com.codex.VariableStroke.inspectorMode'


def _inspector_via_callback():
    try:
        return str(Glyphs.defaults[INSPECTOR_MODE_KEY] or '') == 'callback'
    except Exception:
        return False
PREPARE_LAYER_CALLBACK = 'GSPrepareLayerCallback'
STEM_THICKNESS_OUTLINE_REQUEST = 'com.codex.VariableStroke.stemThicknessOutlineRequest'
PANEL_SIZE = (600, 129)
TAB_TOP = 56  # the tab row, below the stroke row and the path fill row
# Virtual node modes in the panel: smooth, step, a step whose two widths reach
# to the path's ends, and a section scaled between two handles.
VIRTUAL_MODE_TITLES = (('continuous', 'Smooth', '連続'), ('step', 'Step', '段差'),
                       ('whole', 'Whole', '全体'),
                       ('section', 'Section', '区間'))
VIRTUAL_MODE_NAMES = tuple(mode for mode, _, _ in VIRTUAL_MODE_TITLES)
TABS = (('node', 'Node', 'ノード'), ('caps', 'Caps', '線端'),
        ('corner', 'Corners', '角丸'), ('virtual', 'Virtual', '仮想'),
        ('profile', 'Profile', 'プロファイル'), ('component', 'Components', '部品'))
TAB_NAMES = [item[0] for item in TABS]
TAB_DEFAULTS_KEY = 'com.codex.VariableStroke.inspectorTab'
# Must be an NSObject, not a Python str. Glyphs already stores GSGlyph / GSAnchor
# on menu items; comparing that object with a str becomes -[glyph isEqual:str],
# which sends -name to the string (OC_BuiltinPythonUnicode).
class VariableStrokeMenuMarker(NSObject):
    pass


def _timed(name):
    """Count a Python-only method's time in PROFILE (not for Objective-C methods)."""
    def decorate(function):
        @functools.wraps(function)
        def timed(*args, **kwargs):
            with PROFILE.section(name):
                return function(*args, **kwargs)
        return timed
    return decorate


def _loc(english, japanese):
    return Glyphs.localize({'en': english, 'jp': japanese, 'ja': japanese})


def _one_sided_drag_values(reach, near, far, pct, offset, sign):
    """Move one edge along its handle axis while keeping the other edge fixed."""
    near_share = (1 + sign*offset) * pct
    far_share = (1 - sign*offset) * pct
    near_new = (reach / max(far, 1e-6) * far_share if near < 1e-6
                else near_share * reach / near)
    total = near_new + far_share
    if total < 1e-6:
        return None
    return max(1.0, round(total / 2.0, 1)), round(sign * (near_new - far_share) / total * 100.0, 1)


# Fonts known to use strokes, by objc.pyobjc_id(font) (the Glyphs object; id() of
# its Python proxy changes from call to call). Filled lazily by one scan per font
# and directly whenever a glyph is switched ON (tool panel or context menu).
_STROKE_FONTS = {}

# Fonts that may hold stroke paths, by objc.pyobjc_id(font): stroke glyphs, or
# stroke paths without the glyph key (a copy from an interpolated font). One scan
# per font once it has opened; see _font_may_have_strokes.
_MAY_STROKE_FONTS = {}

# Set when the layer processor let layers through unprepared because no open
# font was known to hold strokes yet (fonts are scanned only once they opened).
_PREPARE_SKIPPED = []


def _strokes_possible():
    """False while no open font is known to hold stroke paths. Pure Python:
    Glyphs asks the layer processor about every layer it prepares, including
    every smart component interpolation, millions of times while a CJK font
    built from nested smart components opens."""
    return True in _STROKE_FONTS.values() or True in _MAY_STROKE_FONTS.values()


def _known_without_strokes(glyph):
    """True when `glyph`'s font was scanned, holds no strokes and has no glyph
    switched ON since. A font not scanned yet (one still opening) is unknown."""
    try:
        font = glyph.parent if glyph is not None else None
        if font is None:
            return False
        key = objc.pyobjc_id(font)
        return _MAY_STROKE_FONTS.get(key) is False and not _STROKE_FONTS.get(key)
    except Exception:
        return False


# Every stroke key (GLYPH_KEY, PATH_KEY, ...) starts with this.
_STROKE_KEY_PREFIX = b'com.codex.VariableStroke'


def _file_mentions_strokes(path):
    """Whether the font file (or package / UFO folder) at `path` holds any stroke
    key; None when it cannot be read. A few milliseconds for a 5 MB file, where
    reading every path of a CJK font through PyObjC takes seconds."""
    if not path:
        return None
    try:
        if os.path.isdir(path):
            for folder, _, names in os.walk(path):
                for name in names:
                    with open(os.path.join(folder, name), 'rb') as handle:
                        if _STROKE_KEY_PREFIX in handle.read():
                            return True
            return False
        with open(path, 'rb') as handle:
            return _STROKE_KEY_PREFIX in handle.read()
    except (OSError, TypeError):
        return None


def _font_may_have_strokes(font):
    key = objc.pyobjc_id(font)
    known = _MAY_STROKE_FONTS.get(key)
    if known is None:
        # Scanned right after the font opened: its file still matches it. Fonts
        # without a file (new, unsaved) are read glyph by glyph.
        known = _file_mentions_strokes(font.filepath)
        if known is None:
            known = any(
                glyph.userData.get(GLYPH_KEY) is not None or
                any(enabled(path) for layer in glyph.layers for path in layer.paths)
                for glyph in font.glyphs)
        _MAY_STROKE_FONTS[key] = known
    return known


def _migration_checks(path):
    """Only skip legacy work when the saved Glyphs source rules it out.
    Packages are scanned one file at a time, without retaining glyph data."""
    full = (True, True, True)
    if not path:
        return full
    try:
        path = str(path)
        if path.endswith('.glyphspackage'):
            folder = os.path.join(path, 'glyphs')
            files = [os.path.join(folder, n) for n in os.listdir(folder)
                     if n.endswith('.glyph')]
            if not files:
                return full
        elif path.endswith('.glyphs'):
            files = [path]
        else:
            return full
        groups = ((GENERATED_KEY, LEGACY_HAIRLINE_KEY) + LEGACY_KEYS,
                  (WIDTH_KEY,), (STROKE_COMPONENTS_KEY,))
        needles = [tuple(k.encode() for k in group) for group in groups]
        found = [False] * len(groups)
        for filename in files:
            with open(filename, 'rb') as handle:
                data = handle.read()
            if not data or b'\x00' in data or data.startswith(b'bplist'):
                return full
            for i, keys in enumerate(needles):
                if not found[i]:
                    found[i] = any(k in data for k in keys)
            if all(found):
                return full
        return tuple(found)
    except (OSError, TypeError):
        return full


def _prepare_skipped_strokes(font):
    """Have Glyphs prepare again the stroke layers of a font whose layers went
    through unprepared while it was opening."""
    for glyph in font.glyphs:
        for layer in glyph.layers:
            paths = [path for path in layer.paths if enabled(path)]
            if paths:
                # Opening a document must not register edits for its redraw.
                with undo_disabled(glyph):
                    _invalidate(layer, paths)


def _ensure_export_filter(font):
    # PreInterpolationFilter expands each master before interpolation (static and
    # variable exports); Filter stays as a fallback and finds nothing left to do.
    if font is None:
        return
    _STROKE_FONTS[objc.pyobjc_id(font)] = True
    for instance in font.instances:
        for name in ('PreInterpolationFilter', 'Filter'):
            if any(parameter.name == name and str(parameter.value).split(';')[0] == EXPORT_FILTER
                   for parameter in instance.customParameters):
                continue
            instance.customParameters.append(GSCustomParameter(name, EXPORT_FILTER + ';'))


# Copy and cut in the edit view belong to GlyphsPathPlugin, the base of the select
# and drawing tools. Glyphs keeps its own pasteboard type (pasting back into Glyphs
# brings the centerlines and their stroke data); the representations other apps
# read are replaced by the outline when the selection holds a live stroke.
_PATH_TOOL_CLASS = 'GlyphsPathPlugin'
_SVG_TYPE = 'public.svg-image'
_DRAWING_TYPES = {NSPasteboardTypePDF, 'Apple PDF pasteboard type', _SVG_TYPE,
                  'com.adobe.svg', 'com.adobe.illustrator.svg', 'com.adobe.illustrator.svgm',
                  'com.adobe.illustrator.aicb', 'com.adobe.encapsulated-postscript',
                  'public.tiff', 'NeXT TIFF v4.0 pasteboard type', 'public.png',
                  'com.apple.pict', 'Apple PICT pasteboard type'}
_TEXT_TYPE = 'public.utf8-plain-text'
_hooked_copy = []


def _bezier_contours(bezier):
    """[(closed, segments)] of an NSBezierPath (a selected component)."""
    contours, segments, start, current = [], [], None, None
    for index in range(bezier.elementCount()):
        kind, points = bezier.elementAtIndex_associatedPoints_(index)
        points = [(float(point.x), float(point.y)) for point in points]
        if kind == 0:  # move
            if segments:
                contours.append((False, segments))
            segments, start, current = [], points[0], points[0]
        elif kind == 1:  # line
            segments.append(('line', (current, points[0])))
            current = points[0]
        elif kind == 2:  # curve
            segments.append(('cubic', (current, points[0], points[1], points[2])))
            current = points[2]
        elif kind == 3:  # close
            if current != start:
                segments.append(('line', (current, start)))
            if segments:
                contours.append((True, segments))
            segments, current = [], start
    if segments:
        contours.append((False, segments))
    return contours


def _copied_outline(tool):
    """Outline contours of what the tool is about to copy, or None to leave the copy alone."""
    try:
        layer = tool.editViewController().graphicView().activeLayer()
    except Exception:
        font = Glyphs.font
        layer = font.selectedLayers[0] if font and font.selectedLayers else None
    if layer is None:
        return None
    selection = list(layer.selection or [])
    contours = copied_contours(layer, set(selection))
    if contours is None:
        return None
    for item in selection:
        if isinstance(item, GSComponent):
            try:
                contours.extend(_bezier_contours(item.bezierPath))
            except Exception:
                pass
    return contours


def _put_outline_on_pasteboard(contours):
    svg = svg_document(contours)
    pdf = pdf_document(contours)
    if svg is None or pdf is None:
        return
    svg_data = NSData.dataWithBytes_length_(svg.encode('utf-8'), len(svg.encode('utf-8')))
    board = NSPasteboard.generalPasteboard()
    kept = []
    for kind in list(board.types() or []):
        if kind in _DRAWING_TYPES:
            continue
        data = board.dataForType_(kind)
        if data is None:
            continue
        if kind == _TEXT_TYPE:
            text = (board.stringForType_(kind) or '').lstrip()
            if text.startswith(('<svg', '<?xml', '%!')):  # a drawing as text: the outline
                data = svg_data
        kept.append((kind, data))
    board.clearContents()
    board.declareTypes_owner_([kind for kind, _ in kept] + [NSPasteboardTypePDF, _SVG_TYPE],
                              None)
    for kind, data in kept:
        board.setData_forType_(data, kind)
    board.setData_forType_(pdf, NSPasteboardTypePDF)
    board.setData_forType_(svg_data, _SVG_TYPE)


def _hook_copy():
    """Wrap -copy: and -cut: of every path tool, once per launch."""
    if _hooked_copy:
        return
    cls = objc.lookUpClass(_PATH_TOOL_CLASS)
    for name in (b'copy:', b'cut:'):
        original = cls.instanceMethodForSelector_(name)

        def wrapper(self, sender, original=original):
            contours = None
            try:  # before the original runs: cut removes the selection
                contours = _copied_outline(self)
            except Exception:
                print(traceback.format_exc())
            original(self, sender)
            if contours:
                try:
                    _put_outline_on_pasteboard(contours)
                except Exception:
                    print(traceback.format_exc())

        objc.classAddMethod(cls, name, objc.selector(wrapper, selector=name,
                                                     signature=original.signature))
    _hooked_copy.append(True)


_hooked_transform = []


def _hook_transform():
    """Follow Glyphs' flip, rotate and scale with the stroke values it does not
    move: outline-handle shifts, the centre of the thickness, virtual sections."""
    if _hooked_transform:
        return
    cls = objc.lookUpClass('GSPath')

    def matrix_of(transform):
        struct = transform.transformStruct()
        try:
            return (struct.m11, struct.m12, struct.m21, struct.m22)
        except AttributeError:
            return (struct[0], struct[1], struct[2], struct[3])

    def install(name, selected):
        original = cls.instanceMethodForSelector_(name)

        def wrapper(self, transform, selection=None, original=original, selected=selected):
            if selected:
                original(self, transform, selection)
            else:
                original(self, transform)
            try:
                if enabled(self):
                    nodes = list(selection) if selected and selection is not None else None
                    transform_stroke_data(self, matrix_of(transform), nodes)
            except Exception:
                print(traceback.format_exc())

        objc.classAddMethod(cls, name, objc.selector(wrapper, selector=name,
                                                     signature=original.signature))

    install(b'transform:', False)
    install(b'transform:selection:', True)
    # The flip buttons do not call those. They set node positions from
    # -[GSLayer transform:checkForSelection:doComponent:], then reverse any
    # path whose direction changed.
    layer = objc.lookUpClass('GSLayer')
    layer_name = b'transform:checkForSelection:doComponent:'
    # v36@0:8@16B24@?28. The last argument is a block. PyObjC refuses to hand a
    # block back to Glyphs unless it can read the block's signature, and that
    # aborts the flip before any node moves.
    layer_signature = layer.instanceMethodForSelector_(layer_name).signature
    libobjc = ctypes.CDLL('/usr/lib/libobjc.A.dylib')
    for function_name in ('objc_getClass', 'sel_registerName',
                          'class_getInstanceMethod', 'method_getImplementation'):
        getattr(libobjc, function_name).restype = ctypes.c_void_p
    libobjc.objc_getClass.argtypes = [ctypes.c_char_p]
    libobjc.sel_registerName.argtypes = [ctypes.c_char_p]
    libobjc.class_getInstanceMethod.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
    libobjc.method_getImplementation.argtypes = [ctypes.c_void_p]
    layer_class = libobjc.objc_getClass(b'GSLayer')
    layer_sel = libobjc.sel_registerName(layer_name)
    layer_method = (libobjc.class_getInstanceMethod(layer_class, layer_sel)
                    if layer_class else None)
    if layer_method:
        layer_call = ctypes.CFUNCTYPE(
            None, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p,
            ctypes.c_bool, ctypes.c_void_p)(
                libobjc.method_getImplementation(layer_method))

        def layer_pointer(value):
            return 0 if value is None else objc.pyobjc_id(value)

        def layer_transform(self, transform, check, callback, call=layer_call,
                            cmd=layer_sel):
            call(layer_pointer(self), cmd, layer_pointer(transform), bool(check),
                 layer_pointer(callback))
            try:
                matrix = matrix_of(transform)
                for path in self.paths:
                    if not enabled(path):
                        continue
                    if check:
                        chosen = [node for node in path.nodes if node.selected]
                        if not chosen:
                            continue
                        transform_stroke_data(path, matrix, chosen)
                    else:
                        transform_stroke_data(path, matrix)
            except Exception:
                print(traceback.format_exc())

        objc.classAddMethod(layer, layer_name,
                            objc.selector(layer_transform, selector=layer_name,
                                          signature=layer_signature))
    path_reverse = cls.instanceMethodForSelector_(b'reverse')

    def reverse_path(self, path_reverse=path_reverse):
        path_reverse(self)
        try:
            if enabled(self):
                reverse_stroke_data(self)
        except Exception:
            print(traceback.format_exc())

    objc.classAddMethod(cls, b'reverse',
                        objc.selector(reverse_path, selector=b'reverse',
                                      signature=path_reverse.signature))
    _hooked_transform.append(True)


_hooked_compare = []


# compare_string_suffix per (layer, glyph's last change, what the layer holds):
# Glyphs asks for compare strings on every interpolation (Variable Font Preview
# redraws, instance previews), and the outline structure only changes with an
# edit. Variable Font Preview swaps a master layer's content between the master
# and its alternate (bracket) design as it moves, and a layer object's id can be
# taken by another: a suffix of the other design makes the masters incompatible
# for Glyphs, which then draws nothing.
_SUFFIXES = collections.OrderedDict()
_SUFFIX_CACHE_SIZE = 4096


def _stroke_suffix(layer):
    """The compare string suffix of a master, brace or bracket layer of a stroke
    glyph in a font the user edits; '' for everything else. Export works on
    detached copies, often off the main thread; those keep Glyphs' own string."""
    if not NSThread.isMainThread():
        return ''
    try:
        # Layer kind before the glyph's userData: smart component and other
        # alternate layers are the bulk of the calls and are never compared.
        if not (layer.isMasterLayer or layer.isSpecialLayer):
            return ''  # interpolated layers are not compared
        glyph = layer.parent
        if glyph is None or not glyph_enabled(glyph):
            return ''
        font = glyph.parent
        if font is None or font.parent is None:
            return ''
        key = (objc.pyobjc_id(layer), str(glyph.lastChange), _content_mark(layer))
    except Exception:
        return ''
    suffix = _SUFFIXES.get(key)
    if suffix is None:
        suffix = compare_string_suffix(layer)
        _SUFFIXES[key] = suffix
        while len(_SUFFIXES) > _SUFFIX_CACHE_SIZE:
            _SUFFIXES.popitem(last=False)
    else:
        _SUFFIXES.move_to_end(key)
    return suffix


_order_hooked = False


def _order_paths(layer):
    """Keep each outline group at its source shape index, including counters."""
    state = glyph_enabled(layer.parent) if layer.parent is not None else None
    plan = _expansion_plan(layer, state, upright=True)
    if not plan:
        return None
    groups = {objc.pyobjc_id(source): outlines for source, outlines in plan}
    rows = []
    for shape in layer.shapes:
        filled = NSBezierPath.bezierPath()
        lines = NSBezierPath.bezierPath()
        for part in groups.get(objc.pyobjc_id(shape), (shape,)):
            closed = isinstance(part, GSComponent) or part.closed
            path = part.bezierPath if closed else part.openBezierPath
            if callable(path):
                path = path()
            if path is not None:
                (filled if closed else lines).appendBezierPath_(path)
        rows.append((filled, lines))
    return rows


def _draw_order_cell(cell, frame):
    from AppKit import NSAffineTransform
    rows = _order_paths(cell.objectValue())
    if not rows:
        return False
    combined = NSBezierPath.bezierPath()
    for filled, lines in rows:
        combined.appendBezierPath_(filled)
        combined.appendBezierPath_(lines)
    (x, y), (w, h) = combined.bounds()
    (left, bottom), (width, height) = frame
    if min(w, h, width, height) <= 0:
        return False
    scale = 0.85 * min(width / w, height / h)
    transform = NSAffineTransform.transform()
    transform.translateXBy_yBy_(left + width / 2, bottom + height / 2)
    transform.scaleXBy_yBy_(scale, -scale if cell.isFlipped() else scale)
    transform.translateXBy_yBy_(-x - w / 2, -y - h / 2)
    selected = cell.shapeIndex()
    for index in sorted(range(len(rows)), key=lambda i: i == selected):
        filled, lines = rows[index]
        filled.transformUsingAffineTransform_(transform)
        lines.transformUsingAffineTransform_(transform)
        color = NSColor.labelColor()
        if index != selected:
            color = color.colorWithAlphaComponent_(0.23)
        color.set()
        filled.fill()
        lines.setLineWidth_(1.0)
        lines.stroke()
    return True


def _hook_shape_order():
    global _order_hooked
    if _order_hooked:
        return
    try:
        cls = objc.lookUpClass('GSLayerPathsTableCell')
    except objc.nosuchclass_error:
        return  # ElementOrder may load after the tool.
    name = b'drawInFrame:'
    if not cls.instancesRespondToSelector_(name):
        return
    original = cls.instanceMethodForSelector_(name)

    def draw(cell, frame):
        try:
            if _draw_order_cell(cell, frame):
                return
        except Exception:
            print(traceback.format_exc())
        original(cell, frame)

    objc.classAddMethod(cls, name, objc.selector(draw, selector=name,
                                                 signature=original.signature))
    _order_hooked = True


def _hook_compare_string():
    """Add the strokes' outline structure to -[GSLayer compareString], the text
    Glyphs compares to decide whether masters are compatible. Masters whose
    outlines differ (a cap curve or round cap in one master only, ...) then show
    as incompatible in Glyphs itself although their centerlines match."""
    if _hooked_compare:
        return
    cls = objc.lookUpClass('GSLayer')
    name = b'compareString'
    original = cls.instanceMethodForSelector_(name)

    def wrapper(self, original=original):
        result = original(self)
        # Glyphs calls this for every layer of every interpolation, smart
        # components included: opening a CJK font built from nested smart
        # components makes millions of calls. Without a font known to use
        # strokes (see _STROKE_FONTS) return before touching any Glyphs object.
        if True not in _STROKE_FONTS.values():
            return result
        try:
            suffix = _stroke_suffix(self)
        except Exception:
            print(traceback.format_exc())
            suffix = ''
        return (result or '') + suffix if suffix else result

    objc.classAddMethod(cls, name, objc.selector(wrapper, selector=name,
                                                 signature=original.signature))
    _hooked_compare.append(True)


# -[GSNode elementString] writes the node and the text of its userData into a
# stack buffer and checks the canary afterwards. In Glyphs 3.5.1 that buffer
# holds 551 bytes plus a NUL (sp+0x20 up to the canary at sp+0x248). Copy does
# not ask for -description: -[GlyphsPathPlugin copy:] calls elementString
# directly, so a node whose stroke settings run past those 551 bytes aborts
# there. The string is built here instead, in the same form (coordinates, type,
# " SMOOTH" when connection is 100, then the userData description with newlines
# written as the two characters \n and every four spaces removed).
# A node that has userData is never handed back to that method. An earlier hook
# still called through when the rebuild raised or looked short, and the
# original sprintf then aborted the process.
_ELEMENT_LIMIT = 551
_SMOOTH_CONNECTION = 100
_FRAC_LO = 0.00099999
_FRAC_HI = 0.9990001
_ELEMENT_TYPES = {
    'line': 'LINE', 'curve': 'CURVE', 'qcurve': 'QCURVE', 'offcurve': 'OFFCURVE',
    'hobby': 'HOBBY', 'move': 'MOVE', 'special': 'SPECIAL',
}
_ELEMENT_TYPE_BYTES = {
    0x01: 'LINE', 0x11: 'MOVE', 0x23: 'CURVE', 0x24: 'QCURVE',
    0x25: 'HOBBY', 0x41: 'OFFCURVE', 0x65: 'SPECIAL',
}
# -[GSNode description] calls elementString too, and the undo manager asks for a
# node's description whenever it records a change. Such nodes are described
# briefly instead of letting that call overflow the same buffer.
_SAFE_DESCRIPTION = 400  # characters of userData text that still fit
# elementString loads the point with `ldp` from self+0x20, which is _position
# in Glyphs 3.5.1. The other offsets are the ivar values in that same build,
# used only when the runtime does not report them.
_ELEMENT_POINT = 0x20
_ELEMENT_IVAR_FALLBACK = {
    '_userData': 72, '_type': 80, '_connection': 81, '_orientation': 64, '_position': 32,
}
_hooked_description = []
_hooked_element = []
_element_busy = set()


def _round_ties_away(value):
    """fcvtas: round to the nearest integer, ties away from zero."""
    if value >= 0:
        return int(math.floor(value + 0.5))
    return int(math.ceil(value - 0.5))


def _element_coordinates(x, y):
    """The coordinate half of an element string, as elementString prints it."""
    fx, fy = abs(math.modf(x)[0]), abs(math.modf(y)[0])

    def almost(frac):
        return frac < _FRAC_LO or frac > _FRAC_HI

    if almost(fx) and almost(fy):
        return '%d %d' % (_round_ties_away(x), _round_ties_away(y))

    def one(value, frac, space):
        text = '%.3f' % value if _FRAC_LO <= frac <= _FRAC_HI else '%.0f' % value
        return text + (' ' if space else '')

    return one(x, fx, True) + one(y, fy, False)


def _flatten_described(described):
    """userData description the way elementString appends it."""
    if hasattr(described, 'stringByReplacingOccurrencesOfString_withString_'):
        text = described.stringByReplacingOccurrencesOfString_withString_('\n', '\\n')
        text = text.stringByReplacingOccurrencesOfString_withString_('    ', '')
        return str(text)
    return described.replace('\n', '\\n').replace('    ', '')


def _node_element_string(x, y, word, connection, orientation, described):
    """One node's element string, including userData when there is any."""
    body = _element_coordinates(float(x), float(y))
    if orientation:
        body = '|' + body
    body += ' ' + word
    if connection == _SMOOTH_CONNECTION and word != 'OFFCURVE':
        body += ' SMOOTH'
    if described:
        body += ' ' + _flatten_described(described)
    return body


def _element_type_word(node):
    try:
        kind = node.type
        text = kind.decode('utf-8') if isinstance(kind, bytes) else str(kind)
    except Exception:
        text = ''
    word = _ELEMENT_TYPES.get(text.lower())
    if word is not None:
        return word
    try:
        return _ELEMENT_TYPE_BYTES.get(int(node.pyobjc_instanceMethods.type()), 'n/a')
    except Exception:
        return 'n/a'


def _point_xy(point):
    try:
        return float(point.x), float(point.y)
    except Exception:
        return float(point[0]), float(point[1])


def _long_element_string(node, described):
    try:
        point = node.pyobjc_instanceMethods.positionPrecise()
    except Exception:
        point = node.position
    x, y = _point_xy(point)
    try:
        connection = int(node.pyobjc_instanceMethods.connection())
    except Exception:
        connection = 0
    try:
        orientation = int(node.pyobjc_instanceMethods.orientation())
    except Exception:
        orientation = 0
    return _node_element_string(x, y, _element_type_word(node), connection,
                                orientation, described)


def _element_text_from_fields(x, y, type_byte, connection, orientation, described):
    """elementString's text from the bytes it actually loads."""
    word = _ELEMENT_TYPE_BYTES.get(int(type_byte) & 0xff, 'n/a')
    return _node_element_string(x, y, word, int(connection), int(orientation), described)


def _copy_element_text(count, text):
    """The string elementString should return, or None to let Glyphs write it.

    Glyphs sprintfs into a 551-byte stack buffer. Once userData is present that
    buffer is not used, including when the text could not be measured: calling
    through is what aborts the process.
    """
    if not count:
        return None
    if text:
        return text
    return '0 0 LINE'


def _hook_node_description():
    if _hooked_description:
        return
    cls = objc.lookUpClass('GSNode')
    name = b'description'
    original = cls.instanceMethodForSelector_(name)

    def wrapper(self, original=original):
        try:
            data = self.pyobjc_instanceMethods.userData()
            if data is not None and data.count() > 4 and \
                    data.description().length() > _SAFE_DESCRIPTION:
                position = self.pyobjc_instanceMethods.position()
                return '<GSNode %g %g, %d userData keys>' % (position.x, position.y,
                                                             data.count())
        except Exception:
            pass
        return original(self)

    objc.classAddMethod(cls, name, objc.selector(wrapper, selector=name,
                                                 signature=original.signature))
    _hooked_description.append(True)


def _log_element_failure(message):
    try:
        with open('/tmp/VariableStroke-elementString.log', 'a', encoding='utf-8') as handle:
            handle.write(message)
            if not message.endswith('\n'):
                handle.write('\n')
    except Exception:
        pass


def _hook_element_string():
    """Keep -elementString off its stack buffer when the node has userData.

    pathDict:corners: releases the returned string with CFRelease, so the
    implementation has to hand back a +1 object. A method added from Python is
    autoreleased on the way out and that release frees the string the path is
    still holding, so the replacement is a C function. Nodes with no userData
    still go to Glyphs. Every other node comes back as a CFString created here.
    Calling the original after a failed measurement is the abort: the sprintf
    runs anyway and the canary fails."""
    if _hooked_element:
        return
    libobjc = ctypes.CDLL('/usr/lib/libobjc.A.dylib')
    core = ctypes.CDLL('/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation')
    for name in ('objc_getClass', 'class_getInstanceVariable', 'class_getInstanceMethod',
                 'object_getClass', 'sel_registerName', 'method_getImplementation',
                 'method_setImplementation'):
        getattr(libobjc, name).restype = ctypes.c_void_p
    libobjc.objc_getClass.argtypes = [ctypes.c_char_p]
    libobjc.class_getInstanceVariable.argtypes = [ctypes.c_void_p, ctypes.c_char_p]
    libobjc.class_getInstanceMethod.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
    libobjc.object_getClass.argtypes = [ctypes.c_void_p]
    libobjc.sel_registerName.argtypes = [ctypes.c_char_p]
    libobjc.method_getImplementation.argtypes = [ctypes.c_void_p]
    libobjc.method_setImplementation.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
    libobjc.ivar_getOffset.restype = ctypes.c_long
    libobjc.ivar_getOffset.argtypes = [ctypes.c_void_p]
    core.CFStringCreateWithCString.restype = ctypes.c_void_p
    core.CFStringCreateWithCString.argtypes = [ctypes.c_void_p, ctypes.c_char_p,
                                               ctypes.c_uint32]
    imp_type = ctypes.CFUNCTYPE(ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p)
    node_class = libobjc.objc_getClass(b'GSNode')
    selector = libobjc.sel_registerName(b'elementString')
    method = libobjc.class_getInstanceMethod(node_class, selector) if node_class else None
    if not method:
        return
    original = imp_type(libobjc.method_getImplementation(method))

    def ivar_offset(name, node_class=node_class):
        ivar = libobjc.class_getInstanceVariable(node_class, name.encode('ascii'))
        if ivar:
            offset = int(libobjc.ivar_getOffset(ivar))
            if 0 < offset < 512:
                return offset
        return _ELEMENT_IVAR_FALLBACK[name]

    offsets = {name: ivar_offset(name) for name in _ELEMENT_IVAR_FALLBACK}
    user_sel = libobjc.sel_registerName(b'userData')
    user_method = libobjc.class_getInstanceMethod(node_class, user_sel)
    user_imp = (imp_type(libobjc.method_getImplementation(user_method))
                if user_method else None)
    imps = {}

    def method_imp(cls, name, restype):
        key = (cls, name)
        cached = imps.get(key)
        if cached:
            return cached
        sel = libobjc.sel_registerName(name)
        found = libobjc.class_getInstanceMethod(cls, sel) if cls else None
        if not found:
            imps[key] = (sel, None)
            return sel, None
        function = ctypes.CFUNCTYPE(restype, ctypes.c_void_p, ctypes.c_void_p)(
            libobjc.method_getImplementation(found))
        imps[key] = (sel, function)
        return sel, function

    def field_pointer(obj, offset):
        return ctypes.cast(obj + offset, ctypes.POINTER(ctypes.c_void_p)).contents.value or 0

    def field_byte(obj, offset, signed):
        kind = ctypes.c_int8 if signed else ctypes.c_uint8
        return int(ctypes.cast(obj + offset, ctypes.POINTER(kind)).contents.value)

    def field_point(obj, offset):
        pair = ctypes.cast(obj + offset, ctypes.POINTER(ctypes.c_double))
        return float(pair[0]), float(pair[1])

    def user_data(self_ptr):
        # elementString reads the ivar, not the Python property.
        try:
            data = field_pointer(self_ptr, offsets['_userData'])
        except Exception:
            data = 0
        if data or user_imp is None:
            return data
        try:
            return user_imp(self_ptr, user_sel) or 0
        except Exception:
            return 0

    def object_count(obj):
        if not obj:
            return 0
        sel, function = method_imp(libobjc.object_getClass(obj), b'count', ctypes.c_uint64)
        if function is None:
            return 1
        return int(function(obj, sel))

    def described_text(data):
        cls = libobjc.object_getClass(data)
        sel, function = method_imp(cls, b'description', ctypes.c_void_p)
        if function is None:
            return None
        described = function(data, sel)
        if not described:
            return None
        usel, utf8 = method_imp(libobjc.object_getClass(described), b'UTF8String',
                                ctypes.c_void_p)
        if utf8 is None:
            return None
        raw = utf8(described, usel)
        if not raw:
            return None
        return ctypes.cast(raw, ctypes.c_char_p).value.decode('utf-8', 'replace')

    def text_for(self_ptr, data):
        try:
            described = described_text(data)
            if described is None:
                raise RuntimeError('userData description was empty')
            x, y = field_point(self_ptr, offsets['_position'])
            return _element_text_from_fields(
                x, y,
                field_byte(self_ptr, offsets['_type'], False),
                field_byte(self_ptr, offsets['_connection'], False),
                field_byte(self_ptr, offsets['_orientation'], True),
                described)
        except Exception:
            _log_element_failure(traceback.format_exc())
        try:
            node = objc.objc_object(c_void_p=self_ptr)
            described = objc.objc_object(c_void_p=data).description()
            return _long_element_string(node, described)
        except Exception:
            _log_element_failure(traceback.format_exc())
        return None

    def create(text, core=core):
        made = core.CFStringCreateWithCString(None, text.encode('utf-8'), 0x08000100)
        return made or 0

    def implementation(self_ptr, _sel, original=original):
        if not self_ptr or self_ptr in _element_busy:
            return create('0 0 LINE')
        _element_busy.add(self_ptr)
        try:
            data = user_data(self_ptr)
            count = object_count(data)
            owned = _copy_element_text(count, text_for(self_ptr, data) if count else None)
            if owned is None:
                return original(self_ptr, _sel)
            made = create(owned)
            return made or create('0 0 LINE')
        except Exception:
            _log_element_failure(traceback.format_exc())
            return create('0 0 LINE')
        finally:
            _element_busy.discard(self_ptr)

    callback = imp_type(implementation)
    libobjc.method_setImplementation(method, ctypes.cast(callback, ctypes.c_void_p))
    _hooked_element.append((callback, original, libobjc, core, imps, user_imp))


def _invalidate(layer, paths=None):
    """Tell Glyphs the layer changed so it prepares its preview outline again."""
    for path in (paths if paths is not None else list(layer.paths)):
        try:
            layer.elementDidChange_(path)
        except Exception:
            pass


def _stroke_component_dependents(font, name):
    for glyph in font.glyphs:
        if not glyph_enabled(glyph):
            continue
        for layer in glyph.layers:
            paths = [path for path in layer.paths if enabled(path) and not plain_fill(path)
                     and any(spec.get('name') == name
                             for spec in (path.attributes.get(STROKE_COMPONENTS_KEY) or ()))]
            if paths:
                yield layer, paths


def _stroke_component_revision(layer):
    # lastChange alone can have the same value for successive drag events.
    return (
        str(layer.parent.lastChange),
        tuple((path.closed, tuple((node.type, node.position.x, node.position.y, node.smooth)
                                  for node in path.nodes)) for path in layer.paths),
        tuple((anchor.name, anchor.position.x, anchor.position.y) for anchor in layer.anchors),
        tuple((component.componentName, tuple(component.transform)) for component in layer.components),
    )


def _cap_icon(style):
    """Template icon drawn with the real outline code: a diagonal stroke ending in `style`.

    AppKit runs the drawing handler on every redraw of the inspector (which Glyphs
    does while nodes move), so the outline is computed once, here, not there."""
    start, end = (-4.0, -3.0), (11.0, 8.0)
    nib = (7.0, 13.0, 0.0, 0.0) if style == 'ellipse' else 7.0
    contours = outline_curves([('line', (start, end), nib, nib)], False, 'flat', style,
                              end_angle=160.0)

    def draw(rect):
        with PROFILE.section('draw cap icon'):
            body = NSBezierPath.bezierPath()
            for contour in contours:
                body.moveToPoint_(contour[0][1][0])
                for kind, points in contour:
                    if kind == 'cubic':
                        body.curveToPoint_controlPoint1_controlPoint2_(points[3], points[1],
                                                                       points[2])
                    else:
                        body.lineToPoint_(points[1])
                body.closePath()
            NSColor.colorWithCalibratedWhite_alpha_(0.0, 0.45).set()
            body.fill()
            NSColor.blackColor().set()
            center = NSBezierPath.bezierPath()
            center.moveToPoint_(start)
            center.lineToPoint_(end)
            center.setLineWidth_(1.0)
            center.stroke()
            NSBezierPath.bezierPathWithOvalInRect_(((end[0]-1.6, end[1]-1.6), (3.2, 3.2))).fill()
        return True
    image = NSImage.imageWithSize_flipped_drawingHandler_((18, 14), False, draw)
    image.setTemplate_(True)
    return image


_LINK_ICONS = {}


def _eyedropper_icon():
    try:
        image = NSImage.imageWithSystemSymbolName_accessibilityDescription_(
            'eyedropper', 'Copy stroke settings')
        if image is not None:
            return image
    except AttributeError:
        pass

    def draw(rect):
        NSColor.labelColor().set()
        stem = NSBezierPath.bezierPath()
        stem.moveToPoint_((3, 2))
        stem.lineToPoint_((9, 8))
        stem.lineToPoint_((12, 11))
        stem.setLineWidth_(1.7)
        stem.stroke()
        bulb = NSBezierPath.bezierPathWithOvalInRect_(((10, 10), (4, 4)))
        bulb.fill()
        return True

    image = NSImage.imageWithSize_flipped_drawingHandler_((16, 16), False, draw)
    image.setTemplate_(True)
    return image


def _inside(points, point):
    """Even-odd test of `point` in the polygon `points`."""
    x, y = point
    inside = False
    for (x0, y0), (x1, y1) in zip(points, points[1:] + points[:1]):
        if (y0 > y) != (y1 > y) and x < x0 + (y - y0) * (x1 - x0) / (y1 - y0):
            inside = not inside
    return inside


def _link_icon(linked):
    """A small chain control, with a slash when its two values are independent."""
    if linked in _LINK_ICONS:
        return _LINK_ICONS[linked]
    symbol = 'link' if linked else 'link.slash'
    if hasattr(NSImage, 'imageWithSystemSymbolName_accessibilityDescription_'):
        image = NSImage.imageWithSystemSymbolName_accessibilityDescription_(symbol, symbol)
        if image is not None:
            _LINK_ICONS[linked] = image
            return image

    def draw(rect):
        NSColor.labelColor().set()
        chain = NSBezierPath.bezierPath()
        chain.setLineWidth_(1.4)
        chain.appendBezierPathWithRoundedRect_xRadius_yRadius_(((2, 5), (9, 6)), 3, 3)
        chain.appendBezierPathWithRoundedRect_xRadius_yRadius_(((7, 5), (9, 6)), 3, 3)
        chain.stroke()
        if not linked:
            NSColor.windowBackgroundColor().set()
            gap = NSBezierPath.bezierPath()
            gap.moveToPoint_((12, 3))
            gap.lineToPoint_((6, 13))
            gap.setLineWidth_(3)
            gap.stroke()
            NSColor.labelColor().set()
            gap.setLineWidth_(1.3)
            gap.stroke()
        return True

    image = NSImage.imageWithSize_flipped_drawingHandler_((18, 16), False, draw)
    image.setTemplate_(True)
    _LINK_ICONS[linked] = image
    return image


class _Only(object):
    """A layer-like view exposing only some of a layer's paths."""

    def __init__(self, layer, paths):
        self.paths = paths


def _master_for(layer):
    """The layer's master, also for detached preview copies (found by master id)."""
    try:
        master = layer.master
        if master is not None:
            return master
    except Exception:
        pass
    if not NSThread.isMainThread():
        return None  # the font list is AppKit state: main thread only
    master_id = getattr(layer, 'associatedMasterId', None)
    for font in Glyphs.fonts:
        for master in font.masters:
            if master.id == master_id:
                return master
    return None


def _is_instance(layer):
    """A layer Glyphs interpolated for an instance or a preview (it carries the
    state interpolate_layer writes). Interpolation previews report their layers
    as master layers, so only brace and bracket layers (also re-interpolated
    ones) are left out: they draw their own values. The blend lookup itself
    only matches a layer whose values are exactly the interpolated ones."""
    try:
        if layer.userData.get(LAYER_STATE_KEY) is None:
            return False
        return not layer.isSpecialLayer
    except Exception:
        return False


def _glyph_state(layer):
    return layer_state(layer)


def _layer_shape(layer):
    """What decides whether normalize_layer has anything to do: the glyph state
    and each path's identity, node count and stroke flag."""
    try:
        state = glyph_enabled(layer.parent)
        return (objc.pyobjc_id(layer), state,
                tuple((objc.pyobjc_id(path), len(path.nodes), enabled(path),
                       plain_fill(path)) for path in layer.paths))
    except Exception:
        return None


def _normalize_quietly(layer):
    """Sync path flags with the (real, edited) glyph's state without an undo step."""
    try:
        state = glyph_enabled(layer.parent)
    except Exception:
        return False
    try:
        manager = layer.parent.undoManager()
    except Exception:
        manager = None
    if manager is not None:
        manager.disableUndoRegistration()
    try:
        changed = normalize_layer(layer, state)
    finally:
        if manager is not None:
            manager.enableUndoRegistration()
    if changed:
        _invalidate(layer)
    return changed


_PATH_KEYS = (STROKE_WIDTH_KEY, STROKE_HEIGHT_KEY, CAP_START_KEY, CAP_END_KEY,
              CAP_START_ANGLE_KEY, CAP_END_ANGLE_KEY, CAP_START_CURVE_KEY,
              CAP_END_CURVE_KEY, CAP_START_CURVE_ON_KEY, CAP_END_CURVE_ON_KEY, VIRTUAL_KEY,
              CROSSING_HOLES_KEY, CURVE_KEY) + ARC_KEYS + tuple(CAP_TANGENT_KEYS.values())
_NODE_KEYS = (SCALE_KEY, HEIGHT_SCALE_KEY, OFFSET_KEY, CORNER_OFFSET_LEFT_KEY,
              CORNER_OFFSET_RIGHT_KEY) + CORNER_HANDLE_KEYS + (ROTATION_KEY, WIDTH_KEY,
              CORNER_ON_KEY, CORNER_KEY, CORNER_INNER_KEY,
              CORNER_TENSION_KEY, CORNER_INNER_TENSION_KEY,
              CORNER_RATIO_KEY, CORNER_INNER_RATIO_KEY, JOIN_KEY, BEVEL_ANGLE_KEY,
              AFTER_SCALE_KEY, AFTER_HEIGHT_SCALE_KEY, MITER_LIMIT_KEY, FOLD_ROUND_KEY,
              SHEAR_KEY)
_MISSING = object()
# Node fields of the live corner and the userData key each one writes.
CORNER_FIELDS = {'radius': CORNER_KEY, 'innerRadius': CORNER_INNER_KEY,
                 'tension': CORNER_TENSION_KEY, 'innerTension': CORNER_INNER_TENSION_KEY,
                 'ratio': CORNER_RATIO_KEY, 'innerRatio': CORNER_INNER_RATIO_KEY}
# Node fields of the size after a corner and the key each one writes.
AFTER_FIELDS = {'scaleAfter': AFTER_SCALE_KEY, 'heightScaleAfter': AFTER_HEIGHT_SCALE_KEY}
# Cap fields of the angle the outline leaves each cap corner along: (at end, side).
TANGENT_FIELDS = {'startLeftTangent': (False, 'left'), 'startRightTangent': (False, 'right'),
                  'endLeftTangent': (True, 'left'), 'endRightTangent': (True, 'right')}
# Path fields of how full arcs are outside and inside a bend.
ARC_FIELDS = dict(zip(('arcOuter', 'arcInner'), ARC_KEYS))
# The curve types in the order the settings window and the panel list them.
CURVE_TYPES = ('pen', 'arc')
NODE_FIELDS = ('scale', 'heightScale', 'offset', 'rotation', 'bevelAngle', 'miterLimit',
               'foldRound', 'shear') + \
    tuple(CORNER_FIELDS) + tuple(AFTER_FIELDS)


# The corners of the hole the panel's hole radius edits (the last one clicked
# on or dragged), or None; the field's module-level edit reads it.
_SELECTED_HOLE = [None]


# Panel fields of the selected hole and the value each one edits.
HOLE_FIELDS = {'holeBefore': 'before', 'holeAfter': 'after', 'holeTension': 'tension'}


def _hole_values(path):
    """The selected hole's values in this path, or None."""
    corners = _SELECTED_HOLE[0]
    return None if corners is None else hole_settings(path).get(tuple(corners))


def _number_or_none(value):
    try:
        return None if value is None else float(value)
    except (TypeError, ValueError):
        return None


def _same(values):
    """True when every value is set and (nearly) equal, so one number can show."""
    return bool(values) and all(v is not None and abs(v-values[0]) < 0.001 for v in values)


def _outline_control_color():
    """Handles that shape the generated outline itself (its control points
    at moved corners and caps, and the direction it leaves a cap) are magenta."""
    return NSColor.colorWithCalibratedRed_green_blue_alpha_(0.85, 0.2, 0.55, 1.0)


def _corner_color(which):
    """Outer corner handles are orange, inner ones green."""
    return (NSColor.colorWithCalibratedRed_green_blue_alpha_(0.95, 0.5, 0.0, 1.0)
            if which == 'outer' else
            NSColor.colorWithCalibratedRed_green_blue_alpha_(0.0, 0.62, 0.38, 1.0))


def _virtual_handle_ends(widget):
    """(end, shift along the stroke in screen points) of a virtual widget's width
    handles: steps show both ends apart, a section its inside at each end."""
    role = widget['role']
    if role == 'continuous':
        return (('before', 0.0),)
    if role in ('start', 'end'):
        return (('before', 5.0 if role == 'start' else -5.0),)
    return (('before', -5.0), ('after', 5.0))


_SEGMENT_KEYS = ('anchorStart', 'anchorEnd', 'anchorCount', 'startOpen', 'endOpen',
                 'anchorBefore', 'anchorAfter')
_END_KEYS = ('endSegment', 'endT', 'endAnchorStart', 'endAnchorEnd')


def _moved_section(spec, start, end):
    """A section with new ends; an end moved to another segment drops the
    anchors that would pull it back (virtual_nodes binds it again)."""
    changed = dict(spec)
    if start[0] != spec['segment']:
        for key in _SEGMENT_KEYS:
            changed.pop(key, None)
    if end[0] != spec['endSegment']:
        changed.pop('endAnchorStart', None)
        changed.pop('endAnchorEnd', None)
    changed.update(segment=start[0], t=start[1], endSegment=end[0], endT=end[1])
    return changed


# What a Shift-drag stores on a node: the corner slid along the edge, the
# curve handles adjusted afterwards, and the free position of a cap control.
_OUTLINE_HANDLE_KEYS = ((CORNER_OFFSET_LEFT_KEY, CORNER_OFFSET_RIGHT_KEY) +
                        CORNER_HANDLE_KEYS + tuple(CAP_HANDLE_KEYS.values()))


def _outline_handles_shifted(data):
    """True when a node keeps a Shift-drag of its outline corner, curve, or cap handle."""
    return any(key in data for key in _OUTLINE_HANDLE_KEYS)


def _clear_outline_handles(node):
    """Put a node's Shift-dragged outline corner, curve, and cap handles back."""
    data = node.userData
    for key in _OUTLINE_HANDLE_KEYS:
        try:
            del data[key]
        except (KeyError, TypeError):
            pass


def _cap_end_keys(path, node):
    """Path attributes of the cap handles on this open-path end, or nothing."""
    if path is None or getattr(path, 'closed', False):
        return ()
    on_curve = [item for item in path.nodes if getattr(item, 'type', None) != OFFCURVE]
    if not on_curve:
        return ()
    keys = []
    if on_curve[0] is node:
        keys.append(CAP_START_CURVE_KEY)
        keys.extend(CAP_TANGENT_KEYS[(False, side)] for side in ('left', 'right'))
    if on_curve[-1] is node:
        keys.append(CAP_END_CURVE_KEY)
        keys.extend(CAP_TANGENT_KEYS[(True, side)] for side in ('left', 'right'))
    return tuple(keys)


def _cap_handles_shifted(path, node):
    """True when this end keeps a dragged cap direction or curve."""
    try:
        attributes = path.attributes
    except AttributeError:
        return False
    return any(key in attributes for key in _cap_end_keys(path, node))


def _clear_cap_handles(path, node):
    """Put a cap's direction and curve controls back where the stroke draws them."""
    try:
        attributes = path.attributes
    except AttributeError:
        return
    for key in _cap_end_keys(path, node):
        try:
            del attributes[key]
        except (KeyError, TypeError):
            pass


def _set_virtual_mode(path, spec):
    """Fit a virtual node to the mode just set on it: a new section ends a
    quarter of the segment further on (or before its node, near the end)."""
    if spec['mode'] != 'section':
        for key in _END_KEYS:
            spec.pop(key, None)
        return
    spec['after'] = dict(spec['before'])
    if 'endT' in spec:
        return
    t = spec['t']
    if t <= 0.7:
        spec.update(endSegment=spec['segment'], endT=t + 0.25)
    else:
        spec.update(t=t - 0.25, endSegment=spec['segment'], endT=t)


def _parse_field(name, text):
    try:
        value = float(str(text).strip())
    except (TypeError, ValueError):
        return None
    if name == 'offset':
        return value if math.isfinite(value) else None
    if name.startswith('virtual'):
        if name == 'virtualAngle':
            return value if math.isfinite(value) else None
        return value if math.isfinite(value) and 0 < value < 10000 else None
    if name in ('rotation', 'bevelAngle') or name in TANGENT_FIELDS:
        return value % 180.0 if math.isfinite(value) else None
    if name in ARC_FIELDS:
        low, high = FULLNESS_RANGE
        return max(low, min(high, value)) if math.isfinite(value) else None
    if name == 'miterLimit':
        return value if math.isfinite(value) and 0 <= value < 1000 else None
    if name == 'foldRound':
        return value if math.isfinite(value) and 0 <= value < 1000 else None
    if name == 'shear':
        return max(-80.0, min(80.0, value)) if math.isfinite(value) else None
    if name in ('startAngle', 'endAngle'):
        return value % 360.0
    if name in ('radius', 'innerRadius', 'holeBefore', 'holeAfter'):
        return value if 0 <= value < 10000 else None
    if name == 'holeTension':
        return max(0.0, min(300.0, value))
    if name in ('tension', 'innerTension'):
        return max(0.0, min(300.0, value))
    if name in ('ratio', 'innerRatio'):
        return value if 1 <= value < 10000 else None
    return value if 0 < value < 10000 else None


def _apply_field(name, value, paths, nodes):
    for path in paths:
        migrate_path(path)
    if name == 'width':
        for path in paths:
            path.attributes[STROKE_WIDTH_KEY] = value
    elif name == 'height':
        for path in paths:
            path.attributes[STROKE_HEIGHT_KEY] = value
    elif name in ARC_FIELDS:
        # Empty: the default fullness.
        for path in paths:
            if value is None:
                _drop(path.attributes, (ARC_FIELDS[name],))
            else:
                path.attributes[ARC_FIELDS[name]] = value
    elif name == 'miterLimit':
        # A limit makes the corner a miter cut off beyond it; empty: a plain miter.
        for node in nodes:
            if value is None:
                if node.userData.get(MITER_LIMIT_KEY) is not None:
                    del node.userData[MITER_LIMIT_KEY]
            else:
                node.userData[MITER_LIMIT_KEY] = value
                if node.userData.get(JOIN_KEY) is not None:
                    del node.userData[JOIN_KEY]
        if value is not None and nodes and paths:
            note_corner(paths[0], GLYPH_BEVELS_KEY)
    elif name == 'foldRound':
        # Empty: the default rounding (100%).
        for node in nodes:
            if value is None:
                if node.userData.get(FOLD_ROUND_KEY) is not None:
                    del node.userData[FOLD_ROUND_KEY]
            else:
                node.userData[FOLD_ROUND_KEY] = value
    elif name == 'shear':
        # Empty or 0: the cross-section square to the centerline.
        for node in nodes:
            if not value:
                if node.userData.get(SHEAR_KEY) is not None:
                    del node.userData[SHEAR_KEY]
            else:
                node.userData[SHEAR_KEY] = value
    elif name in AFTER_FIELDS:
        # An empty field: the stroke goes on after the corner as before it.
        for node in nodes:
            if value is None:
                if node.userData.get(AFTER_FIELDS[name]) is not None:
                    del node.userData[AFTER_FIELDS[name]]
            else:
                node.userData[AFTER_FIELDS[name]] = value
    elif name in ('scale', 'heightScale'):
        key = SCALE_KEY if name == 'scale' else HEIGHT_SCALE_KEY
        for node in nodes:
            if value is None:
                if key in node.userData:
                    del node.userData[key]
            else:
                node.userData[key] = value
    elif name == 'offset':
        for node in nodes:
            node.userData[OFFSET_KEY] = value
    elif name == 'rotation':
        for node in nodes:
            node.userData[ROTATION_KEY] = value
    elif name == 'bevelAngle':
        # An empty field is the automatic cut; typing an angle selects the bevel.
        for node in nodes:
            if value is None:
                if node.userData.get(BEVEL_ANGLE_KEY) is not None:
                    del node.userData[BEVEL_ANGLE_KEY]
            else:
                node.userData[BEVEL_ANGLE_KEY] = value
                node.userData[JOIN_KEY] = 'bevel'
        if value is not None and nodes and paths:
            note_corner(paths[0], GLYPH_BEVELS_KEY)
    elif name in HOLE_FIELDS:
        # The selected hole in this master (see _SELECTED_HOLE).
        if _SELECTED_HOLE[0] is not None:
            for path in paths:
                set_hole_values(path, _SELECTED_HOLE[0], **{HOLE_FIELDS[name]: value})
    elif name in CORNER_FIELDS:
        for node in nodes:
            node.userData[CORNER_FIELDS[name]] = value
            node.userData[CORNER_ON_KEY] = True  # typing a corner value switches it on
        if nodes and paths:
            note_corner(paths[0])
    elif name in TANGENT_FIELDS:
        _set_cap_tangent(paths, TANGENT_FIELDS[name], value)
    else:
        key, angle_key = ((CAP_START_KEY, CAP_START_ANGLE_KEY) if name == 'startAngle'
                          else (CAP_END_KEY, CAP_END_ANGLE_KEY))
        for path in paths:
            path.attributes[angle_key] = value
            path.attributes[key] = 'angle'  # typing an angle selects the angle cut


def _set_cap_tangent(paths, end_side, value):
    """Store the angle a cap corner's outline leaves along; None: automatic."""
    key = CAP_TANGENT_KEYS[end_side]
    for path in paths:
        if value is None:
            if path.attributes.get(key) is not None:
                del path.attributes[key]
        else:
            path.attributes[key] = value


def _field_is(name, value, paths, nodes):
    """True when the targets already hold `value` (a repeated commit does nothing)."""
    if name in ('width', 'height'):
        key = STROKE_WIDTH_KEY if name == 'width' else STROKE_HEIGHT_KEY
        return all(path.attributes.get(key) == value for path in paths)
    if name in ARC_FIELDS:
        return all(_number_or_none(path.attributes.get(ARC_FIELDS[name])) == value
                   for path in paths)
    if name in HOLE_FIELDS:
        return all((_hole_values(path) or {}).get(HOLE_FIELDS[name]) == value
                   for path in paths)
    if name in CORNER_FIELDS:
        return all(corner_on(node) and node.userData.get(CORNER_FIELDS[name]) == value
                   for node in nodes)
    if name == 'bevelAngle':
        return all(node.userData.get(BEVEL_ANGLE_KEY) == value and
                   (value is None or join_of(node.userData)) for node in nodes)
    if name in AFTER_FIELDS:
        return all(node.userData.get(AFTER_FIELDS[name]) == value for node in nodes)
    if name == 'foldRound':
        return all(fold_round_of(node.userData) == value for node in nodes)
    if name == 'shear':
        return all((shear_of(node.userData) or 0.0) == (value or 0.0) for node in nodes)
    if name == 'miterLimit':
        return all(miter_limit_of(node.userData) == value and
                   join_of(node.userData) != 'bevel' for node in nodes)
    if name in ('scale', 'heightScale', 'offset', 'rotation'):
        key = {'scale': SCALE_KEY, 'heightScale': HEIGHT_SCALE_KEY, 'offset': OFFSET_KEY,
               'rotation': ROTATION_KEY}[name]
        return all(node.userData.get(key) == value for node in nodes)
    if name in TANGENT_FIELDS:
        return all(cap_tangent_of(path, *TANGENT_FIELDS[name]) == value for path in paths)
    key, angle_key = ((CAP_START_KEY, CAP_START_ANGLE_KEY) if name == 'startAngle'
                      else (CAP_END_KEY, CAP_END_ANGLE_KEY))
    return all(path.attributes.get(key) == 'angle' and path.attributes.get(angle_key) == value
               for path in paths)


def _snapshot(paths):
    """The stroke settings of `paths` and their nodes, to undo a live preview."""
    saved = []
    for path in paths:
        saved.append((path.attributes, {k: path.attributes.get(k, _MISSING) for k in _PATH_KEYS}))
        for node in path.nodes:
            saved.append((node.userData, {k: node.userData.get(k, _MISSING) for k in _NODE_KEYS}))
    return saved


def _restore(snapshot):
    for store, values in snapshot:
        for key, value in values.items():
            if value is _MISSING:
                if store.get(key) is not None:
                    del store[key]
            else:
                store[key] = value


# Settings a reset may clear, one checkbox each. Path keys, then node keys.
# Virtual nodes are not deleted: an empty list drops the layer's kept copy too.
_RESET_GROUPS = (
    ('pathWidth', 'Stroke width', '線の幅・高さ',
     (STROKE_WIDTH_KEY, STROKE_HEIGHT_KEY), ()),
    ('nodeWidth', 'Node percent', 'ノードの％', (),
     (SCALE_KEY, HEIGHT_SCALE_KEY, WIDTH_KEY, AFTER_SCALE_KEY, AFTER_HEIGHT_SCALE_KEY)),
    ('position', 'Position', '位置', (), (OFFSET_KEY,)),
    ('angle', 'Nib angle', 'ペン先の角度', (), (ROTATION_KEY,)),
    ('outline', 'Outline points', '輪郭ポイント', (),
     (CORNER_OFFSET_LEFT_KEY, CORNER_OFFSET_RIGHT_KEY) + CORNER_HANDLE_KEYS +
     tuple(CAP_HANDLE_KEYS.values())),
    ('caps', 'Cap shape', '線端の形',
     (CAP_START_KEY, CAP_END_KEY, CAP_START_ANGLE_KEY, CAP_END_ANGLE_KEY,
      CAP_START_CURVE_KEY, CAP_END_CURVE_KEY, CAP_START_CURVE_ON_KEY, CAP_END_CURVE_ON_KEY) +
     tuple(CAP_TANGENT_KEYS.values()), ()),
    ('join', 'Join and fold', '結合と内側の丸み', (),
     (JOIN_KEY, BEVEL_ANGLE_KEY, MITER_LIMIT_KEY, FOLD_ROUND_KEY)),
    ('shear', 'Shear', 'シアー', (), (SHEAR_KEY,)),
    ('corners', 'Corners', '角丸', (),
     (CORNER_ON_KEY, CORNER_KEY, CORNER_INNER_KEY, CORNER_TENSION_KEY,
      CORNER_INNER_TENSION_KEY, CORNER_RATIO_KEY, CORNER_INNER_RATIO_KEY)),
    ('virtual', 'Virtual nodes', '仮想ノード', (VIRTUAL_KEY,), ()),
    ('profile', 'Width profile', '線幅プロファイル', (PATH_PROFILE_KEY, PROFILE_DATA_KEY), ()),
    ('holes', 'Crossing holes', '交差の穴', (CROSSING_HOLES_KEY,), ()),
    ('curve', 'Curve type', '曲線タイプ', (CURVE_KEY,) + ARC_KEYS, ()),
)
_RESET_PATH_KEYS = tuple(dict.fromkeys(
    key for _, _, _, path_keys, _ in _RESET_GROUPS for key in path_keys))
_RESET_NODE_KEYS = tuple(dict.fromkeys(
    key for _, _, _, _, node_keys in _RESET_GROUPS for key in node_keys))


def _stored(store, key):
    try:
        return store.get(key) is not None
    except Exception:
        return True


def _send_remove(owner, selector, key):
    """Glyphs removes an attribute with removeAttributeForKey:, and node data
    with removeUserDataForKey:. `del` on an attribute proxy only calls
    setAttribute:nil, which leaves the entry in place."""
    if owner is None:
        return False
    try:
        if not owner.respondsToSelector_(selector):
            return False
    except Exception:
        return False
    try:
        getattr(owner, selector.replace(':', '_'))(key)
    except Exception:
        return False
    return True


def _drop(store, keys):
    """Remove keys from a Glyphs attribute or userData proxy.

    On an attribute proxy, `del` calls setAttribute:nil and the entry stays.
    Assigning None calls removeAttributeForKey:. On userData, `del` is the
    call that removes. A plain dict, as in the tests, only understands `del`.
    """
    owner = getattr(store, '_owner', None)
    for key in keys:
        if not _stored(store, key):
            continue
        if owner is not None:
            for selector in ('removeAttributeForKey:', 'removeUserDataForKey:'):
                _send_remove(owner, selector, key)
                if not _stored(store, key):
                    break
            else:
                try:
                    store[key] = None
                except Exception:
                    pass
            if not _stored(store, key):
                continue
        try:
            del store[key]
        except Exception:
            pass


def _clear_stroke_groups(paths, groups, layer=None):
    """Clear the chosen setting groups on `paths`. Other settings stay."""
    groups = set(groups)
    path_keys, node_keys = [], []
    for key, _, _, on_path, on_node in _RESET_GROUPS:
        if key not in groups or key == 'virtual':
            continue
        if key != 'pathWidth' or layer is None:
            path_keys.extend(on_path)
        node_keys.extend(on_node)
    if 'pathWidth' in groups and layer is not None:
        reset_width_overrides([layer], paths, include_disabled=True)
    for path in paths:
        _drop(path.attributes, path_keys)
        if 'virtual' in groups:
            path.attributes[VIRTUAL_KEY] = []
            try:
                virtual_nodes(path, items=path_nodes(path))
            except Exception:
                pass
        for node in path.nodes:
            _drop(node.userData, node_keys)


def _keeps_stroke_settings(path):
    """True when a path still stores a stroke, even if its on/off flag is off."""
    try:
        attributes = path.attributes
    except Exception:
        return False
    if any(key in attributes for key in _RESET_PATH_KEYS):
        return True
    for node in getattr(path, 'nodes', ()) or ():
        data = getattr(node, 'userData', None)
        if data is not None and any(key in data for key in _RESET_NODE_KEYS):
            return True
    return False


def _reset_paths(layer):
    """Strokes on this layer, including a path drawn filled that still keeps one."""
    if layer is None:
        return []
    try:
        paths = layer.paths
    except Exception:
        paths = []
    return [path for path in paths
            if not generated(path) and (enabled(path) or plain_fill(path) or
                                        _keeps_stroke_settings(path))]


def _same_glyph(one, other):
    if one is other:
        return True
    try:
        return one.id == other.id
    except Exception:
        return False


def _active_layer():
    """The layer open in the edit view, or None."""
    try:
        return Glyphs.font.currentTab.graphicView().activeLayer()
    except Exception:
        return None


def _current_master_id():
    try:
        return Glyphs.font.selectedFontMaster.id
    except Exception:
        return None


def _menu_glyphs(layers=None):
    """Glyphs a menu command applies to: the ones handed in, else the selection,
    else the glyph open in the edit view."""
    glyphs = []
    for layer in layers or []:
        glyph = getattr(layer, 'parent', None)
        if glyph is not None and glyph not in glyphs:
            glyphs.append(glyph)
    if glyphs:
        return glyphs
    font = Glyphs.font
    if not font:
        return []
    try:
        selected = [item for item in font.selection if getattr(item, 'layers', None) is not None]
    except Exception:
        selected = []
    if selected:
        return selected
    try:
        glyphs = [layer.parent for layer in font.selectedLayers
                  if getattr(layer, 'parent', None) is not None]
    except Exception:
        glyphs = []
    if glyphs:
        return glyphs
    active = _active_layer()
    parent = getattr(active, 'parent', None)
    return [parent] if parent is not None else []


def _layer_for_master(glyph, master_id):
    """The master's own layer. A brace or bracket layer is not it."""
    if glyph is None or master_id is None:
        return None
    try:
        layer = glyph.layers[master_id]
        if layer is not None:
            return layer
    except Exception:
        pass
    try:
        for layer in glyph.layers:
            if getattr(layer, 'layerId', None) == master_id:
                return layer
    except Exception:
        return None
    return None


def _font_selection_glyphs():
    """Glyphs selected in the font view. The edit view's selection is nodes
    and anchors, which have no layers, so it contributes nothing."""
    font = Glyphs.font
    if not font:
        return []
    try:
        items = font.selection
    except Exception:
        items = None
    if not items:
        try:
            items = font.parent.windowController().glyphsController().selectedObjects()
        except Exception:
            return []
    found = []
    for item in items or []:
        try:
            layers = item.layers
        except Exception:
            layers = None
        if layers is None:
            continue
        if all(not _same_glyph(item, other) for other in found):
            found.append(item)
    return found


def _font_tab_selected(font):
    """True on the font-view tab, False on an edit tab, None when unknown.
    The font view is the first tab."""
    try:
        index = font.parent.windowController().tabBarControl().selectionIndex()
    except Exception:
        return None
    try:
        return int(index) == 0
    except Exception:
        return None


def _master_layers(glyphs, master_id):
    """The current master's layer of each glyph. A brace layer open in the
    edit view is not the current master, so it is left alone."""
    return [layer for layer in (_layer_for_master(glyph, master_id) for glyph in glyphs)
            if layer is not None]


def _range_ends(value):
    """(start, length) of an NSRange, or None."""
    try:
        return int(value.location), int(value.length)
    except Exception:
        pass
    try:
        start, length = value
        return int(start), int(length)
    except Exception:
        return None


def _layers_in_text_selection(tab):
    """The glyphs highlighted in the edit view, in order.

    selectedLayerRange is that highlight. The caret alone has no length, and
    tab.layers is the whole line, so neither of those is the selection.
    """
    try:
        span = _range_ends(tab.graphicView().selectedLayerRange())
    except Exception:
        span = None
    if span is None:
        try:
            span = (int(tab.layersCursor), int(tab.textRange))
        except Exception:
            return []
    start, length = span
    if length < 1 or start < 0:
        return []
    try:
        layers = list(tab.layers)
    except Exception:
        return []
    if start >= len(layers):
        return []
    return [layer for layer in layers[start:start + length] if layer is not None]


def _edit_selected_layers(font):
    """Edit view: the text-tool highlight, or the one glyph open for editing."""
    try:
        tab = font.currentTab
    except Exception:
        tab = None
    if tab is not None:
        ranged = _layers_in_text_selection(tab)
        if len(ranged) > 1:
            return ranged
        try:
            layers = [layer for layer in tab.selectedLayers if layer is not None]
            if layers:
                return layers
        except Exception:
            pass
        if ranged:
            return ranged
    try:
        return [layer for layer in font.selectedLayers if layer is not None]
    except Exception:
        return []


def _choose_reset_layers(glyphs, text_layers, active, master_of, font_view):
    """Layers a reset edits.

    Font view: the current master of every glyph selected in the list.
    Edit view: the glyphs highlighted in the text, or the one glyph open for
    editing. A font-list selection left over from earlier is not used there.
    """
    if font_view:
        chosen = []
        for glyph in glyphs:
            layer = master_of(glyph)
            if layer is None:
                continue
            if any(_same_glyph(glyph, getattr(other, 'parent', None)) for other in chosen):
                continue
            chosen.append(layer)
        if chosen:
            return chosen
    chosen = []
    for layer in text_layers:
        if layer is None:
            continue
        glyph = getattr(layer, 'parent', None)
        if glyph is None:
            continue
        if any(_same_glyph(glyph, getattr(other, 'parent', None)) for other in chosen):
            continue
        chosen.append(layer)
    if chosen:
        return chosen
    if active is not None:
        return [active]
    return []


def _reset_layers():
    """The layers the menu should edit, read when the command runs."""
    font = Glyphs.font
    if font is None:
        return []
    font_view = _font_tab_selected(font)
    if font_view is None:
        try:
            font_view = font.currentTab is None
        except Exception:
            font_view = False
    return _choose_reset_layers(
        _font_selection_glyphs() if font_view else [],
        [] if font_view else _edit_selected_layers(font),
        None if font_view else _active_layer(),
        lambda glyph: _layer_for_master(glyph, _current_master_id()),
        bool(font_view))


def _with_changes(layer, action):
    """Record `action` on a layer that may not be open in the edit view.
    Without this, Glyphs drops userData edits when it next updates that layer."""
    began = False
    try:
        layer.beginChanges()
        began = True
    except Exception:
        began = False
    try:
        action()
    finally:
        if began:
            try:
                layer.endChanges()
            except Exception:
                pass


def _reset_snapshot(paths):
    """Settings a reset can clear, so a preview can be put back."""
    saved = []
    for path in paths:
        saved.append((path.attributes,
                      {key: path.attributes.get(key, _MISSING) for key in _RESET_PATH_KEYS}))
        for node in path.nodes:
            saved.append((node.userData,
                          {key: node.userData.get(key, _MISSING) for key in _RESET_NODE_KEYS}))
    return saved


GSInspectorView = objc.lookUpClass('GSInspectorView')
class InspectorGroup(Group):
    nsViewClass = GSInspectorView


class SteppingEditText(EditText):
    # Glyphs' own numeric field: arrow keys step by 1, with Shift by 10.
    try:
        nsTextFieldClass = objc.lookUpClass('GSSteppingTextField')
    except objc.nosuchclass_error:
        pass


class VariableStrokeFieldDelegate(NSObject):
    """Routes one numeric field to the tool: typing previews live, Return / Tab /
    leaving the field commits (one undo step), arrow-key steps commit at once."""

    def initWithTool_name_(self, tool, name):
        self = objc.super(VariableStrokeFieldDelegate, self).init()
        if self is None:
            return None
        self._tool, self._name = tool, name
        return self

    def controlTextDidChange_(self, notification):
        self._tool._field_edit(self._name, notification.object().stringValue(), False)

    def controlTextDidEndEditing_(self, notification):
        self._tool._field_edit(self._name, notification.object().stringValue(), True)

    def stepped_(self, sender):
        self._tool._field_edit(self._name, sender.stringValue(), True)


class VariableStrokeLayerProcessor(NSObject):
    """GSPrepareLayerCallback: Glyphs hands over the copy it builds for preview,
    inactive glyphs and metrics. Centerlines become outlines there only, so the
    editable layer keeps nothing but the centerline and its nodes."""

    def callOrder(self):
        return 0

    @objc.python_method
    def _invalidate_stem_thickness_outline(self):
        # Glyphs also sends updates that edit nothing (selecting, moving the
        # mouse): the next request compares the layer before expanding it again.
        self._stem_thickness_stale = True

    @objc.python_method
    def _forget_stem_thickness_outline(self):
        self._stem_thickness_cache = None

    @objc.python_method
    def _begin_move_preview(self, layer):
        glyph = layer.parent if layer is not None else None
        if glyph is not None and glyph_enabled(glyph):
            self._moving_outline_cache = (glyph, layer.layerId, {})

    @objc.python_method
    def _end_move_preview(self):
        self._moving_outline_cache = None
        self._native_move_cache = None

    @objc.python_method
    def _move_cache_for(self, layer):
        key = (layer.parent, layer.layerId)
        moving = getattr(self, '_moving_outline_cache', None)
        if moving is not None:
            return moving[2] if moving[:2] == key else None
        # Glyphs' own selection tool also moves Variable Stroke paths.
        event = NSApp.currentEvent()
        if event is None or event.type() != NSEventTypeLeftMouseDragged or \
                not NSEvent.pressedMouseButtons() & 1:
            self._native_move_cache = None
            return None
        moving = getattr(self, '_native_move_cache', None)
        if moving is None:
            font = Glyphs.font
            source = font.currentTab.activeLayer() if font and font.currentTab else None
            if source is None:
                return None
            moving = self._native_move_cache = (source.parent, source.layerId, {})
        return moving[2] if moving[:2] == key else None

    def stemThicknessOutlineRequest_(self, notification):
        """Give the reporter an expanded copy while keeping the editable centerlines."""
        with PROFILE.section('stem thickness outline request'):
            self._stem_thickness_outline(notification.object())

    @objc.python_method
    def _stem_thickness_outline(self, request):
        try:
            source = request.objectForKey_('layer')
            state = _glyph_state(source)
            if state is False or not any(enabled(path) for path in source.paths) and not state:
                return
            glyph = source.parent
            revision = str(glyph.lastChange) if glyph is not None else None
            cached = getattr(self, '_stem_thickness_cache', None)
            if cached is not None and cached[0] != source:
                cached = None
            defaults = content = None
            if cached is None or cached[1] != revision or \
                    getattr(self, '_stem_thickness_stale', False):
                defaults = master_defaults(_master_for(source), layer_is_lowercase(source))
                # Every frame of a drag differs: comparing would only add to it.
                dragging = NSEvent.pressedMouseButtons() & 1
                content = (state, None if dragging else outline_content(source, defaults))
                if cached is not None and (content[1] is None or cached[3] != content):
                    cached = None
                self._stem_thickness_stale = False
            if cached is not None:
                if content is not None:
                    self._stem_thickness_cache = (source, revision, cached[2], content)
                if cached[2] is not None:
                    request.setObject_forKey_(cached[2], 'outlineLayer')
                return
            with undo_disabled(glyph):
                outline = source.copy()
                # GSLayer.copy() detaches the layer from its glyph. Glyphs
                # needs that parent to find and decompose corner and cap glyphs.
                outline.setParent_(glyph)
                expanded = expand_layer(outline, state, defaults, merge_fills=True,
                                        part_cache=part_outline_cache(source))
            # Mouse movement redraws the reporter without editing the glyph.
            # Keep one read-only prepared layer until what it was made from changes.
            self._stem_thickness_cache = (source, revision, outline if expanded else None,
                                          content)
            if expanded:
                request.setObject_forKey_(outline, 'outlineLayer')
        except Exception:
            print(traceback.format_exc())

    @objc.signature(b'Z@:@@o^@')
    def processLayer_extraHandles_error_(self, layer, extraHandles, error):
        # Before touching the layer: no open font holds strokes (or the opening
        # one is not scanned yet; _sync_export_filters prepares those again).
        if not _strokes_possible():
            if not _PREPARE_SKIPPED:
                _PREPARE_SKIPPED.append(True)
            return True, None
        # Glyphs prepares export layers on worker threads while holding their
        # shape read lock. Replacing paths here deadlocks; the export filter
        # converts those layers later in the export pipeline.
        if not NSThread.isMainThread():
            return True, None
        if _known_without_strokes(layer.parent):
            return True, None
        start = time.perf_counter() if PROFILE.enabled else None
        name = 'prepare layer: no strokes'
        try:
            # Glyphs also prepares layers for other plugins, sometimes off the main
            # thread (e.g. a reporter building paths in a worker thread). Leave
            # every layer without strokes untouched and return at once.
            state = _glyph_state(layer)
            if state is False:
                return True, None
            paths = list(layer.paths)
            if not paths or (state is None and not any(enabled(path) for path in paths)):
                return True, None
            defaults = master_defaults(_master_for(layer), layer_is_lowercase(layer))
            try:
                italic = layer.userData.get(LAYER_ITALIC_KEY)
            except Exception:
                italic = None
            if italic is not None:  # interpolated layer: its own blended angle
                defaults.italic_angle = float(italic)
            nib_angle = layer.userData.get(LAYER_NIB_ANGLE_KEY)
            if nib_angle is not None:
                defaults.nib_angle = float(nib_angle)
            instance = _is_instance(layer)
            if start is not None:
                name = 'prepare layer: %s, %s thread' % (
                    'instance' if instance else 'interpolated brace/bracket'
                    if layer.userData.get(LAYER_STATE_KEY) is not None else 'master',
                    'main' if NSThread.isMainThread() else 'background')
            # Prepared layers can share the editing glyph's undo manager.
            # Do not leave undo targets pointing at temporary outline objects.
            with undo_disabled(layer.parent):
                expand_layer(layer, state, defaults, blends=instance, merge_fills=True,
                             move_cache=None if instance else self._move_cache_for(layer),
                             part_cache=None if instance else part_outline_cache(layer))
        except Exception:
            print(traceback.format_exc())
        finally:
            if start is not None:
                PROFILE.add(name, time.perf_counter() - start)
        return True, None

    @objc.signature(b'Z@:@@@o^@')
    def interpolateLayer_glyph_interpolation_error_(self, layer, glyph, interpolation, error):
        # Glyphs calls this for every layer it interpolates, every smart component
        # included: skip before reading anything while no open font holds strokes
        # (see processLayer_extraHandles_error_), or when the glyph's font is
        # known to hold none although another open font does.
        if not _strokes_possible():
            if not _PREPARE_SKIPPED:
                _PREPARE_SKIPPED.append(True)
            return True, None
        if _known_without_strokes(glyph):
            return True, None
        # Component-only CJK layers have no centerlines to interpolate.
        # Their referenced glyphs receive their own callbacks.
        if layer is None or not layer.paths:
            return True, None
        # Instances in the preview, interpolation previews, virtual masters: carry
        # the ON state, stroke settings and blended values onto the new layer.
        try:
            with PROFILE.section('interpolate layer'):
                try:
                    key = (objc.pyobjc_id(glyph), str(glyph.lastChange),
                           tuple(sorted((str(k), round(float(v), 9))
                                        for k, v in dict(interpolation).items())))
                except Exception:
                    key = None
                # Preview interpolation writes path and node data even on cache
                # hits. Never touch the editor's undo managers on export threads.
                from contextlib import nullcontext
                guard = (undo_disabled(glyph, getattr(layer, 'parent', None))
                         if NSThread.isMainThread() else nullcontext())
                with guard:
                    interpolate_layer(layer, glyph, interpolation, key,
                                      glyph_key=None if key is None else key[:2])
        except Exception:
            print(traceback.format_exc())
        return True, None


def _selected_component_node(layer, selected):
    if layer is None or len(selected) != 1 or not glyph_enabled(layer.parent):
        return None
    node = next(iter(selected))
    if not isinstance(node, GSNode) or node.type == OFFCURVE:
        return None
    path = node.parent
    if path is None or not enabled(path) or plain_fill(path):
        return None
    nodes = [candidate for candidate in path.nodes if candidate.type != OFFCURVE]
    return path, nodes.index(node)


def _stroke_component_modes(on_cut=False):
    """The snap choices; `on_cut`: for a corner of a line end or a flat apex."""
    modes = [(0, _loc('Left', '左')), (2, _loc('Center', '中央')),
             (1, _loc('Right', '右')), (4, _loc('Fixed', '固定'))]
    return [(CUT_ALIGNMENT, _loc('Cut', '線端'))] + modes if on_cut else modes


def _new_component_settings(path, index, side):
    """A corner part added at a line end or a flat apex stands on its cut."""
    on_cut = side != 'cap' and stroke_component_can_cut(path, index)
    return {'alignment': CUT_ALIGNMENT} if on_cut else {}


class VariableStrokeContextMenu(NSObject):
    def initWithTool_(self, tool):
        self = objc.super(VariableStrokeContextMenu, self).init()
        if self is None:
            return None
        self._tool = tool
        self._menu_marker = VariableStrokeMenuMarker.new()
        return self

    def name(self):
        return 'Variable Stroke'

    @objc.python_method
    def _already_has_menu(self, menu):
        marker = self._menu_marker
        marker_class = type(marker)
        for item in menu.itemArray():
            obj = item.representedObject()
            if obj is None:
                continue
            # Identity / class only. Never == : GSGlyph.isEqual_ may send -name
            # to whatever it is compared with.
            if obj is marker or obj.__class__ is marker_class:
                return True
        return False

    def contextMenuCallback_forSelectedLayers_event_(self, menu, layers, event):
        # Glyphs can register a tool callback again when another font opens.
        # Each callback receives the same menu, so only the first one adds items.
        if self._already_has_menu(menu):
            return
        glyphs = _menu_glyphs(layers)
        submenu = NSMenu.alloc().initWithTitle_(_loc('Variable Stroke', '可変ストローク'))
        submenu.setAutoenablesItems_(False)
        for title, action in ((_loc('Turn ON', 'オン'), 'turnOn_'),
                              (_loc('Turn OFF', 'オフ'), 'turnOff_'),
                              (_loc('Convert to Outlines', 'アウトライン化'), 'convert_')):
            item = NSMenuItem.alloc().initWithTitle_action_keyEquivalent_(title, getattr(self, action), '')
            item.setTarget_(self)
            item.setRepresentedObject_(glyphs)
            item.setEnabled_(bool(glyphs))
            if action == 'turnOn_':
                item.setState_(1 if glyphs and all(glyph_enabled(g) for g in glyphs) else 0)
            elif action == 'turnOff_':
                item.setState_(1 if glyphs and all(not glyph_enabled(g) for g in glyphs) else 0)
            submenu.addItem_(item)
        reset = NSMenuItem.alloc().initWithTitle_action_keyEquivalent_(
            _loc('Reset Stroke Settings…', 'ストローク設定を戻す…'), 'resetSettings:', '')
        reset.setTarget_(self)
        reset.setRepresentedObject_(glyphs)
        reset.setEnabled_(bool(glyphs))
        submenu.addItem_(reset)
        self._add_component_menu(submenu, layers)
        parent = NSMenuItem.alloc().initWithTitle_action_keyEquivalent_(_loc('Variable Stroke', '可変ストローク'), None, '')
        parent.setRepresentedObject_(self._menu_marker)
        parent.setSubmenu_(submenu)
        menu.addItem_(NSMenuItem.separatorItem())
        menu.addItem_(parent)

    @objc.python_method
    def _add_component_menu(self, menu, layers):
        if len(layers) != 1:
            return
        layer = layers[0]
        glyph = layer.parent
        if not glyph_enabled(glyph):
            return
        target = _selected_component_node(layer, set(layer.selection))
        if target is None:
            return
        path, index = target
        try:
            defaults = layer_defaults(layer)
            outlines = generated_paths(path, defaults)
        except ValueError:
            return
        for side, title in (('left', _loc('Left Corner', '左の角')),
                            ('right', _loc('Right Corner', '右の角')),
                            ('cap', _loc('Cap Component', 'キャップコンポーネント'))):
            prefix = '_cap.' if side == 'cap' else '_corner.'
            choices = NSMenu.alloc().initWithTitle_(title)
            current = next((item for item in
                            stroke_component_specs(path)
                            if int(item['node']) == index and item['side'] == side), {})
            existing = str(current.get('name', ''))
            eligible = stroke_component_targets(path, outlines, index, side, defaults) is not None
            if not eligible and not existing:
                continue
            names = sorted(str(g.name) for g in glyph.parent.glyphs
                           if eligible and g.name.startswith(prefix))
            for name in ['', *names]:
                item = NSMenuItem.alloc().initWithTitle_action_keyEquivalent_(
                    name or _loc('None', 'なし'), 'strokeComponent:', '')
                item.setTarget_(self)
                item.setRepresentedObject_([layer, path, index, side, name])
                item.setState_(int(name == existing))
                choices.addItem_(item)
            if existing:
                choices.addItem_(NSMenuItem.separatorItem())
                settings = NSMenuItem.alloc().initWithTitle_action_keyEquivalent_(
                    _loc('Alignment and Scale…', 'スナップと倍率…'), 'strokeComponentSettings:', '')
                settings.setTarget_(self)
                settings.setRepresentedObject_([layer, path, index, side, dict(current)])
                choices.addItem_(settings)
            item = NSMenuItem.alloc().initWithTitle_action_keyEquivalent_(title, None, '')
            item.setSubmenu_(choices)
            menu.addItem_(item)

    def strokeComponent_(self, sender):
        layer, path, index, side, name = sender.representedObject()
        self._set_stroke_component(layer, path, index, side, name,
                                   _new_component_settings(path, index, side))

    def strokeComponentSettings_(self, sender):
        layer, path, index, side, spec = sender.representedObject()
        modes = _stroke_component_modes(bool(_new_component_settings(path, index, side)))
        alignment, fit = stroke_component_options(spec, side)
        panel = Group((0, 0, 270, 140))
        panel.snapLabel = TextBox((0, 4, 100, 20), _loc('Alignment', 'スナップ'))
        panel.snap = PopUpButton((105, 0, 160, 24), [label for _, label in modes])
        panel.snap.set(next((i for i, (mode, _) in enumerate(modes)
                             if mode == alignment), 0))
        panel.fit = CheckBox((105, 88, 160, 20), _loc('Fit', 'フィット'), value=fit)
        panel.smooth = CheckBox((105, 112, 160, 20), _loc('Smooth joins', '滑らかに接続'),
                                value=flag(spec.get('smooth')))
        scale = spec.get('scale', (100, 100))
        panel.xLabel = TextBox((0, 34, 100, 20), _loc('Horizontal %', '横倍率 %'))
        panel.yLabel = TextBox((0, 63, 100, 20), _loc('Vertical %', '縦倍率 %'))
        panel.x = EditText((105, 30, 160, 24), '%g' % float(scale[0]))
        panel.y = EditText((105, 59, 160, 24), '%g' % float(scale[1]))
        alert = NSAlert.alloc().init()
        alert.setMessageText_(str(spec['name']))
        alert.setAccessoryView_(panel.getNSView())
        alert.addButtonWithTitle_(_loc('Apply', '適用'))
        alert.addButtonWithTitle_(_loc('Cancel', 'キャンセル'))
        while alert.runModal() == 1000:
            try:
                values = [float(field.get().strip().rstrip('%')) for field in (panel.x, panel.y)]
                if all(math.isfinite(value) and value != 0 for value in values):
                    self._set_stroke_component(layer, path, index, side, spec['name'],
                                               {'scale': values, 'alignment': modes[panel.snap.get()][0],
                                                'fit': bool(panel.fit.get()),
                                                'smooth': bool(panel.smooth.get())})
                    return
            except ValueError:
                pass
            alert.setInformativeText_(_loc('Enter nonzero percentages.', '0 以外の倍率を入力してください。'))

    @objc.python_method
    def _set_stroke_component(self, layer, path, index, side, name, settings=None):
        index, side, name = int(index), str(side), str(name)
        path_index = list(layer.paths).index(path)
        types = [node.type for node in path.nodes]
        glyph = layer.parent
        glyph.beginUndo()
        try:
            for sibling in glyph.layers:
                if sibling != layer and not (sibling.isMasterLayer or sibling.isSpecialLayer):
                    continue
                if path_index >= len(sibling.paths):
                    continue
                target = sibling.paths[path_index]
                if (not enabled(target) or target.closed != path.closed or
                        [node.type for node in target.nodes] != types):
                    continue
                specs = [item for item in stroke_component_specs(target)
                         if int(item['node']) != index or
                         (str(item['side']) != side and
                          (not name or 'cap' not in (side, str(item['side']))))]
                if name:
                    nodes = [node for node in target.nodes if node.type != OFFCURVE]
                    specs.append(dict(node=index, anchor=stroke_component_anchor(nodes[index]),
                                      side=side, name=name, **(settings or {})))
                target.attributes[STROKE_COMPONENTS_KEY] = specs
                _invalidate(sibling, [target])
        finally:
            glyph.endUndo()
        Glyphs.redraw()

    def turnOn_(self, sender):
        self._set_glyphs(sender.representedObject(), True)

    def turnOff_(self, sender):
        self._set_glyphs(sender.representedObject(), False)

    def resetSettings_(self, sender):
        # The menu item is built for the glyph under the pointer. The command
        # itself reads the font-view selection, which may be many glyphs.
        self._tool.openReset_(None)

    def convert_(self, sender):
        for glyph in sender.representedObject():
            glyph.beginUndo()
            try:
                convert_glyph(glyph, keep_marks=False)
                for layer in glyph.layers:
                    _invalidate(layer)
            finally:
                glyph.endUndo()
        Glyphs.redraw()

    @objc.python_method
    def _set_glyphs(self, glyphs, state):
        for glyph in glyphs:
            set_glyph_enabled(glyph, state)
            for layer in glyph.layers:
                _invalidate(layer)
        if state and glyphs:
            _ensure_export_filter(glyphs[0].parent)
        Glyphs.redraw()

    def callOrder(self):
        return 1000000


class VariableStrokeInspectorController(NSObject):
    """Supplies `-view` for the inspector strip."""

    def initWithTool_(self, tool):
        self = objc.super(VariableStrokeInspectorController, self).init()
        if self is None:
            return None
        self._tool = tool
        return self

    def view(self):
        return self._tool.infoBoxView


class VariableStrokeInspectorProvider(NSObject):
    """Answers Glyphs' inspector callback while the Variable Stroke tool is active."""

    def initWithTool_(self, tool):
        self = objc.super(VariableStrokeInspectorProvider, self).init()
        if self is None:
            return None
        self._tool = tool
        self._controller = VariableStrokeInspectorController.alloc().initWithTool_(tool)
        return self

    def inspectorViewControllersForLayer_(self, layer):
        if not self._tool._is_current():
            return []
        try:
            if 'noinspector' in str(Glyphs.defaults[EXPERIMENT_KEY] or ''):
                return []
        except Exception:
            pass
        with PROFILE.section('inspector callback'):
            if not self._tool._moving_nodes:  # moving nodes changes no shown value
                self._tool._last_ui_state = None
                self._tool._refresh_ui()
        return [self._controller]

    def showSettings_(self, sender):
        self._tool._show_settings()

    def reloadInspector_(self, sender):
        # Glyphs may build the strip before willActivate; ask it to rebuild.
        font = Glyphs.font
        targets = []
        try:
            targets.append(font.currentTab)
            targets.append(font.parent.windowController())
        except Exception:
            pass
        for target in targets:
            try:
                if target is not None and target.respondsToSelector_('updateInspector'):
                    target.updateInspector()
            except Exception:
                pass

    def callOrder(self):
        return 1000000


class VariableStrokeSettings(object):
    """Per-font settings window: default stroke dimensions and nib angle per master.

    Paths without their own width follow their master's default, so changing
    a value here restyles every such stroke of that master at once.
    """

    def __init__(self):
        self.font = None
        self.w = FloatingWindow((600, 310), _loc('Variable Stroke Settings', '可変ストローク設定'),
                                minSize=(520, 240))
        self.w.note = TextBox((12, 10, -12, 50), _loc(
            'Paths without their own width use the default of their master. '
            'Empty height = 40 units. Lowercase glyphs use the lowercase width and '
            'height; empty = the master default. Nib angle rotates width and height on the page.',
            'パスごとの線幅を指定していないストロークは、マスターの既定値に従います。'
            '高さが空欄なら40ユニット。小文字のグリフは小文字幅・小文字高さに従い、'
            '空欄なら既定幅・既定高さと同じです。角度で幅と高さの軸を回転します。'),
            sizeStyle='small')
        # One choice for the font, stored in every master.
        self.w.curveLabel = TextBox((12, 68, 70, 14), _loc('Curves', '曲線タイプ'),
                                    sizeStyle='small')
        self.w.curve = PopUpButton((84, 65, 236, 20), [
            _loc('Pen: the edge of the nib', 'ペン：ペン先がなぞる輪郭'),
            _loc('Arc: tension of the centerline', '円弧：中心線の張りに合わせる')],
            callback=self.curveEdited, sizeStyle='small')
        self.w.outerLabel = TextBox((334, 68, 84, 14), _loc('Fullness: out', '円弧の張り 外'),
                                    sizeStyle='small')
        self.w.outer = EditText((418, 65, 44, 19), sizeStyle='small', continuous=False,
                                callback=self.curveEdited)
        self.w.innerLabel = TextBox((472, 68, 18, 14), _loc('in', '内'), sizeStyle='small')
        self.w.inner = EditText((490, 65, 44, 19), sizeStyle='small', continuous=False,
                                callback=self.curveEdited)
        self.w.arcUnit = TextBox((538, 68, 14, 14), '%', sizeStyle='small')
        self.w.masters = List((12, 96, -12, -44), [], columnDescriptions=[
            {'title': _loc('Master', 'マスター'), 'key': 'name', 'editable': False},
            {'title': _loc('Width', '既定幅'), 'key': 'width', 'editable': True, 'width': 70},
            {'title': _loc('Height', '既定高さ'), 'key': 'height', 'editable': True, 'width': 70},
            {'title': _loc('LC Width', '小文字幅'), 'key': 'lcWidth', 'editable': True,
             'width': 70},
            {'title': _loc('LC Height', '小文字高さ'), 'key': 'lcHeight', 'editable': True,
             'width': 70},
            {'title': _loc('Angle', '既定角度'), 'key': 'angle', 'editable': True, 'width': 70}],
            editCallback=self.edited, allowsMultipleSelection=True)
        self.w.reset = Button((12, -34, -12, 22),
                              _loc('Reset path widths of selected masters to default',
                                   '選択マスターのパス個別線幅を既定に戻す'),
                              callback=self.resetOverrides, sizeStyle='small')
        self._loading = False

    def open(self):
        self.reload(force=True)
        self.w.open()
        self.w.makeKey()

    def is_open(self):
        try:
            return self.w.getNSWindow().isVisible()
        except Exception:
            return False

    def reload(self, force=False):
        font = Glyphs.font
        if font is self.font and not force:
            return
        self.font = font
        self._loading = True
        try:
            rows = []
            for master in (font.masters if font else []):
                height = master_default_height(master)
                lc_width, lc_height = master_lowercase_width(master), \
                    master_lowercase_height(master)
                rows.append({'name': master.name, 'width': '%g' % master_default_width(master),
                             'height': '%g' % height if height is not None else '',
                             'lcWidth': '%g' % lc_width if lc_width is not None else '',
                             'lcHeight': '%g' % lc_height if lc_height is not None else '',
                             'angle': '%g' % master_default_angle(master),
                             'id': master.id})
            self.w.masters.set(rows)
            self._show_curve()
        finally:
            self._loading = False

    def _show_curve(self):
        masters = list(self.font.masters) if self.font else []
        master = masters[0] if masters else None
        kind = master_curve(master)
        self.w.curve.set(CURVE_TYPES.index(kind))
        self.w.curve.enable(master is not None)
        for field, value in zip((self.w.outer, self.w.inner), master_fullness(master)):
            field.set('%g' % value)
            field.enable(master is not None and kind == 'arc')

    def curveEdited(self, sender):
        if self._loading or self.font is None or not len(self.font.masters):
            return
        kind = CURVE_TYPES[self.w.curve.get()]
        low, high = FULLNESS_RANGE
        for master in self.font.masters:
            changed = master_curve(master) != kind
            if changed:
                master.userData[MASTER_CURVE_KEY] = kind
            for key, field, current in zip(MASTER_ARC_KEYS, (self.w.outer, self.w.inner),
                                           master_fullness(master)):
                text = str(field.get() or '').strip().rstrip('%')
                try:
                    value = min(high, max(low, float(text))) if text else None
                except ValueError:
                    continue
                if value is None or value != value:  # empty: the built-in default
                    if master.userData.get(key) is not None:
                        del master.userData[key]
                        changed = True
                elif abs(value - current) > 1e-9:
                    master.userData[key] = value
                    changed = True
            if changed:
                self._invalidate_master(master.id)
        self._loading = True
        try:
            self._show_curve()
        finally:
            self._loading = False
        Glyphs.redraw()

    def edited(self, sender):
        if self._loading or self.font is None:
            return
        for item in sender.get():
            master = self.font.masters[item['id']]
            if master is None:
                continue
            changed = False
            try:
                value = float(item['width'])
            except (TypeError, ValueError):
                value = None
            if value is not None and 0 < value < 10000 and \
                    abs(master_default_width(master) - value) > 1e-9:
                master.userData[MASTER_WIDTH_KEY] = value
                changed = True
            text = str(item['height'] or '').strip()
            try:
                height = float(text) if text else None
            except ValueError:
                height = master_default_height(master)
            if height is not None and not 0 < height < 10000:
                height = master_default_height(master)
            if height != master_default_height(master):
                if height is None:
                    del master.userData[MASTER_HEIGHT_KEY]
                else:
                    master.userData[MASTER_HEIGHT_KEY] = height
                changed = True
            for key, store, current in (('lcWidth', MASTER_LC_WIDTH_KEY, master_lowercase_width),
                                        ('lcHeight', MASTER_LC_HEIGHT_KEY,
                                         master_lowercase_height)):
                if self._set_optional(master, item.get(key), store, current):
                    changed = True
            try:
                angle = float(item['angle']) % 180.0
            except (TypeError, ValueError):
                angle = master_default_angle(master)
            if abs(angle - master_default_angle(master)) > 1e-9:
                master.userData[MASTER_ANGLE_KEY] = angle
                changed = True
            if changed:
                self._invalidate_master(master.id)
        Glyphs.redraw()

    @staticmethod
    def _set_optional(master, text, key, current):
        """Store an optional size typed into the list (empty: unset). Returns
        whether it changed; a value out of range leaves it as it is."""
        text = str(text or '').strip()
        try:
            value = float(text) if text else None
        except ValueError:
            return False
        if value is not None and not 0 < value < 10000:
            return False
        if value == current(master):
            return False
        if value is None:
            del master.userData[key]
        else:
            master.userData[key] = value
        return True

    def resetOverrides(self, sender):
        if self.font is None:
            return
        forget_interpolations()
        items = self.w.masters.get()
        master_ids = {items[i]['id'] for i in self.w.masters.getSelection()}
        for glyph in self.font.glyphs:
            if not glyph_enabled(glyph):
                continue
            layers = [layer for layer in glyph.layers if layer.associatedMasterId in master_ids]
            if layers and reset_width_overrides(layers):
                for layer in layers:
                    _invalidate(layer)
        Glyphs.redraw()

    def _invalidate_master(self, master_id):
        forget_interpolations()
        for glyph in self.font.glyphs:
            if glyph_enabled(glyph):
                for layer in glyph.layers:
                    if layer.associatedMasterId == master_id:
                        _invalidate(layer)


class VariableStrokeReset(object):
    """A dialog that clears chosen stroke settings on the selected glyphs.

    Only the current master of each glyph changes. Checking a box updates them
    at once. Cancel, or closing the dialog, puts every box back. Reset keeps
    the cleared settings as one undo step.
    """

    def __init__(self, tool):
        self.tool = tool
        self.layers = []
        self.targets = []
        self.snapshot = None
        self._committed = False
        self._chosen = ()
        self._loading = False
        self._closing = False
        self.w = None
        self._boxes = {}
        self._build()

    def _build(self):
        """A fresh dialog. Closing one throws its window away, so the next
        opening builds another."""
        self.w = Window((380, 460), _loc('Reset Stroke Settings', 'ストローク設定を戻す'),
                        minSize=(380, 460), maxSize=(380, 460), miniaturizable=False)
        self.w.note = TextBox((12, 8, -12, 68), '', sizeStyle='small')
        self._boxes = {}
        for index, (key, english, japanese, _, _) in enumerate(_RESET_GROUPS):
            box = CheckBox((16, 80 + index * 22, -16, 20), _loc(english, japanese),
                           callback=self.toggled, sizeStyle='small')
            setattr(self.w, 'box_' + key, box)
            self._boxes[key] = box
        self.w.cancel = Button((12, -36, 110, 22), _loc('Cancel', 'キャンセル'),
                               callback=self.cancel, sizeStyle='small')
        self.w.confirm = Button((-122, -36, 110, 22), _loc('Reset', '戻す'),
                                callback=self.confirm, sizeStyle='small')
        self.w.cancel.getNSButton().setKeyEquivalent_(chr(27))
        confirm = self.w.confirm.getNSButton()
        confirm.setKeyEquivalent_('\r')
        window = self.w.getNSWindow()
        if window is not None:
            window.setDefaultButtonCell_(confirm.cell())
        self.w.bind('close', self._closed)

    def _ensure_window(self):
        try:
            alive = self.w is not None and self.w.getNSWindow() is not None
        except Exception:
            alive = False
        if not alive:
            self._build()

    def open(self, layers):
        """Show the dialog for these layers and wait until Reset or Cancel."""
        if not layers:
            return
        self._committed = False
        self._chosen = ()
        self._ensure_window()
        if self.snapshot is not None:
            self._revert()
            self.snapshot = None
        self.layers = list(layers)
        self.targets = [(layer, _reset_paths(layer)) for layer in self.layers]
        self.snapshot = _reset_snapshot(
            [path for _, paths in self.targets for path in paths])
        self._loading = True
        try:
            for box in self._boxes.values():
                box.set(0)
        finally:
            self._loading = False
        stroked = sum(1 for _, paths in self.targets if paths)
        self.w.note.set(_loc(
            '%d selected glyphs, on the current master only. %d of them have '
            'strokes. Checked items are cleared from every one of those strokes, '
            'and the glyphs update as you check them. Cancel, or closing this '
            'dialog, puts them back. Other masters stay as they are.',
            '選択中の %d 個、現在のマスターだけです。ストロークがあるのは %d 個です。'
            'チェックした項目を、そのストローク全部から外し、形はすぐ変わります。'
            'キャンセルか、このダイアログを閉じると元に戻ります。他のマスターは変わりません。')
            % (len(self.layers), stroked))
        title = _loc('Reset Stroke Settings', 'ストローク設定を戻す')
        if len(self.layers) == 1:
            try:
                name = self.layers[0].parent.name
            except Exception:
                name = ''
            if name:
                title = '%s — %s' % (title, name)
        else:
            title = '%s — %s' % (title, _loc('%d glyphs', '%d個') % len(self.layers))
        self.w.setTitle(title)
        self.w.center()
        self.w.open()
        self.w.makeKey()
        window = self.w.getNSWindow()
        if window is None:
            return
        try:
            NSApp.runModalForWindow_(window)
        finally:
            # Write after the modal session. A change made while it is running
            # does not stay, and a panel field can put the old value back as
            # the dialog closes.
            chosen = self._chosen if self._committed else ()
            targets = [(layer, paths) for layer, paths in self.targets if paths]
            if self.snapshot is not None:
                snapshot = self.snapshot
                self.snapshot = None
                self._quietly(lambda: _restore(snapshot))
            if chosen and targets:
                self._commit(targets, chosen)
            tool = self.tool
            if tool is not None:
                tool._updating_ui = False
            self._refresh()

    def chosen(self):
        return {key for key, box in self._boxes.items() if box.get()}

    def toggled(self, sender):
        if not self._loading:
            self._preview()

    def _owners(self):
        glyphs = []
        for layer in self.layers:
            glyph = getattr(layer, 'parent', None)
            if glyph is not None and all(not _same_glyph(glyph, other) for other in glyphs):
                glyphs.append(glyph)
        return glyphs

    def _quietly(self, action):
        with undo_disabled(*self._owners()):
            action()

    def _touch(self):
        for layer, paths in self.targets:
            _invalidate(layer, paths or None)
        self._refresh()

    def _preview(self):
        if self.snapshot is None or not self.targets:
            return
        chosen = self.chosen()

        def apply():
            _restore(self.snapshot)
            for layer, paths in self.targets:
                if paths:
                    _clear_stroke_groups(paths, chosen, layer)

        self._quietly(apply)
        self._touch()

    def _revert(self):
        if self.snapshot is None or not self.targets:
            return
        snapshot = self.snapshot
        self._quietly(lambda: _restore(snapshot))
        self._touch()

    def confirm(self, sender):
        if self._closing or self.snapshot is None:
            return
        self._chosen = tuple(self.chosen())
        self._committed = True
        # A field ending its edit as this dialog closes would write the old
        # number back. Hold the panel until the reset has been written.
        tool = self.tool
        if tool is not None:
            tool._updating_ui = True
            tool._live = None
        self._finish()

    def cancel(self, sender):
        if self._closing:
            return
        self._committed = False
        self._finish()

    def _commit(self, targets, chosen):
        """Write the reset the same way the panel writes a field.

        beginChanges on the layer, then the deletion. Wrapping that in the
        font's update lock, or in the glyph's own undo group as well, is what
        made Glyphs throw the edit away."""
        for layer, paths in targets:
            if not paths:
                continue
            _with_changes(layer, lambda paths=paths: _clear_stroke_groups(paths, chosen, layer))
            _invalidate(layer, paths)

    def _closed(self, sender):
        """The dialog's close box: the same as Cancel, and it ends the dialog.

        Putting the values back happens after the modal session, in open().
        Doing it here is inside that session, and Glyphs drops it."""
        if self._closing or self._committed:
            return
        self._stop_modal()

    def _stop_modal(self):
        try:
            NSApp.stopModal()
        except Exception:
            pass

    def _finish(self):
        self._closing = True
        try:
            self._stop_modal()
            self.w.close()
        finally:
            self._closing = False

    def _refresh(self):
        tool = self.tool
        if tool is not None:
            tool._last_ui_state = None
            try:
                tool._refresh_ui()
                tool._redraw()
            except Exception:
                pass
        try:
            Glyphs.redraw()
        except Exception:
            pass


class VariableStrokeTool(SelectTool):
    @objc.python_method
    def settings(self):
        self.name = _loc('Variable Stroke', '可変ストローク')
        self.toolbarPosition = 105
        self._icon = 'toolbarIconTemplate.pdf'
        self._drag = None
        self._angle_visual_node = None
        self._angle_visual_angle = 0.0
        self._syncing_export = False
        self._updating_ui = False
        self._last_ui_state = None
        self.generalContextMenus = []
        self._is_active = False
        self._normalizing = False
        self._live = None  # snapshot while a field is being typed into
        self._menu_callback = VariableStrokeContextMenu.alloc().initWithTool_(self)
        self._layer_processor = VariableStrokeLayerProcessor.new()
        self._settings = None
        self._profile_editor = None
        self._reset_window = None
        self._profile_ids = []  # popup index -> profile id (None: no profile)
        self._component_selection = None
        self._component_source = None
        self._component_rows = {}
        self._refresh_pending = False
        self._check_pending = False
        self._component_refresh_pending = False
        self._incompatible = (None, {})  # (glyph id, master_incompatibilities)
        self._moving_nodes = False  # a plain node drag is in progress
        self._virtual_selected = None  # (path, stable virtual id)
        self._virtual_adding = False
        self._virtual_click_consumed = False
        self._hole_path = None  # the path of the hole the panel edits (see _SELECTED_HOLE)
        self._virtual_error = ''
        self._sampling = False
        self._sample_targets = ()
        self._sample_click_consumed = False
        self._sample_error = ''
        self._frame_profile, self._frame_last, self._frame_times = False, None, []
        self._normalized = None  # what _normalize_quietly last saw (see _on_update)
        try:
            self._tab = str(Glyphs.defaults[TAB_DEFAULTS_KEY] or 'node')
        except Exception:
            self._tab = 'node'
        if self._tab not in TAB_NAMES:
            self._tab = 'node'
        self._build_inspector()
        self._inspector_provider = VariableStrokeInspectorProvider.alloc().initWithTool_(self)

    @objc.python_method
    def _build_inspector(self):
        # The stroke row (ON/OFF, width, height) stays; below it one tab at a time:
        # node values, caps or corners.
        width_px, height_px = PANEL_SIZE
        self.infoBoxWindow = Window((width_px, height_px))
        group = self.infoBoxWindow.group = InspectorGroup((0, 0, width_px, height_px))
        group.enableStroke = SegmentedButton((6, 4, 70, 20), [{'title': 'ON'}, {'title': 'OFF'}],
                                             callback=self.toggleFromInspector_, sizeStyle='small')
        group.widthLabel = TextBox((82, 7, 18, 14), _loc('W', '幅'), sizeStyle='small')
        group.widthField = SteppingEditText((100, 4, 42, 19), sizeStyle='small')
        group.heightLabel = TextBox((147, 7, 27, 14), _loc('H', '高さ'), sizeStyle='small')
        group.heightField = SteppingEditText((174, 4, 42, 19), sizeStyle='small')
        group.widthReset = ImageButton((218, 5, 17, 17), imageNamed='NSRefreshTemplate',
                                       bordered=False, callback=self.resetWidthFromInspector_)
        group.eyedropper = ImageButton((239, 5, 18, 18), imageObject=_eyedropper_icon(),
                                       bordered=False, callback=self.sampleFromInspector_)
        group.tabs = SegmentedButton((260, 4, width_px - 287, 20),
                                     [{'title': _loc(english, japanese)}
                                      for _, english, japanese in TABS],
                                     callback=self.tabFromInspector_, sizeStyle='small')
        group.settings = ImageButton((width_px - 23, 5, 17, 17), imageNamed='NSActionTemplate',
                                     bordered=False, callback=self.showSettingsFromInspector_)
        group.divider = HorizontalLine((6, 28, -6, 1))
        group.pathLabel = TextBox((6, 36, 36, 14), _loc('Path', 'パス'), sizeStyle='small')
        group.pathKind = SegmentedButton((42, 32, 120, 20),
                                         [{'title': _loc('Stroke', '線')},
                                          {'title': _loc('Fill', '塗り')}],
                                         callback=self.pathKindFromInspector_,
                                         sizeStyle='small')
        group.pathKind.getNSSegmentedButton().setToolTip_(_loc(
            'Draw the selected paths filled, as authored, instead of as strokes. '
            'The same path in every master follows. Stroke settings are kept.',
            '選択したパスを、描いた形のまま塗ります。ストロークの輪郭は作りません。'
            '同じ形のパスは全マスターで揃います。ストロークの設定は残ります。'))
        group.curveLabel = TextBox((176, 36, 30, 14), _loc('Curve', '曲線'), sizeStyle='small')
        group.curveType = SegmentedButton((208, 32, 144, 20),
                                          [{'title': _loc('Default', '既定')},
                                           {'title': _loc('Pen', 'ペン')},
                                           {'title': _loc('Arc', '円弧')}],
                                          callback=self.curveFromInspector_,
                                          sizeStyle='small')
        group.curveType.getNSSegmentedButton().setToolTip_(_loc(
            'Pen: the edge a nib of this width and height sweeps. Arc: both edges bend with '
            'the tension of the centerline. Default: as set in Variable Stroke Settings. '
            'The same path in every master follows.',
            'ペン：幅と高さのペン先がなぞる輪郭。円弧：中心線のカーブの張りを両側の輪郭に写します。'
            '既定：可変ストローク設定に従います。同じ形のパスは全マスターで揃います。'))
        group.arcOuterLabel = TextBox((364, 36, 48, 14), _loc('Full. out', '張り 外'),
                                      sizeStyle='small')
        group.arcOuterField = SteppingEditText((412, 32, 43, 19), sizeStyle='small')
        group.arcInnerLabel = TextBox((463, 36, 18, 14), _loc('in', '内'), sizeStyle='small')
        group.arcInnerField = SteppingEditText((482, 32, 43, 19), sizeStyle='small')
        group.arcUnit = TextBox((528, 36, 12, 14), '%', sizeStyle='small')
        for field in (group.arcOuterField, group.arcInnerField):
            field.getNSTextField().setToolTip_(_loc(
                'Outside and inside of a bend. 100: the tension of the centerline. Higher: '
                'flatter at the nodes, fuller shoulders. Lower: pointed at the nodes. '
                'Empty: the default.',
                'カーブの外側と内側。100 で中心線と同じ張り。大きいほどノード付近がゆるやかで'
                '肩が張り、小さいほどノード付近が尖ります。空欄で既定値に戻ります。'))
        group.sampleStatus = TextBox((6, TAB_TOP+6, -6, 20), '', sizeStyle='small')

        node = group.nodeTab = Group((0, TAB_TOP, -0, 72))
        node.scaleLabel = TextBox((6, 4, 24, 14), _loc('W', '幅'), sizeStyle='small')
        node.scaleField = SteppingEditText((31, 0, 43, 19), sizeStyle='small')
        node.scaleUnit = TextBox((76, 4, 12, 14), '%', sizeStyle='small')
        node.heightScaleLabel = TextBox((100, 4, 24, 14), _loc('H', '高'), sizeStyle='small')
        node.heightScaleField = SteppingEditText((125, 0, 43, 19), sizeStyle='small')
        node.heightScaleUnit = TextBox((170, 4, 12, 14), '%', sizeStyle='small')
        node.offsetLabel = TextBox((196, 4, 30, 14), _loc('Pos', '位置'), sizeStyle='small')
        node.offsetField = SteppingEditText((227, 0, 43, 19), sizeStyle='small')
        node.offsetUnit = TextBox((272, 4, 12, 14), '%', sizeStyle='small')
        node.rotationLabel = TextBox((296, 4, 33, 14), _loc('Ang', '角度'), sizeStyle='small')
        node.rotationField = SteppingEditText((331, 0, 43, 19), sizeStyle='small')
        node.rotationUnit = TextBox((376, 4, 7, 14), '°', sizeStyle='small')
        node.joinLabel = TextBox((396, 4, 30, 14), _loc('Join', '結合'), sizeStyle='small')
        node.join = SegmentedButton((428, 0, 112, 20),
                                    [{'title': _loc('Miter', 'マイター')},
                                     {'title': _loc('Bevel', 'ベベル')}],
                                    callback=self.joinFromInspector_, sizeStyle='small')
        node.bevelAngleField = SteppingEditText((544, 0, 40, 19), sizeStyle='small')
        node.bevelAngleUnit = TextBox((586, 4, 10, 14), '°', sizeStyle='small')
        # Corners: the size of the stroke after the corner.
        node.afterLabel = TextBox((6, 28, 60, 14), _loc('After', '角の後'), sizeStyle='small')
        node.scaleAfterLabel = TextBox((66, 28, 24, 14), _loc('W', '幅'), sizeStyle='small')
        node.scaleAfterField = SteppingEditText((91, 24, 43, 19), sizeStyle='small')
        node.scaleAfterUnit = TextBox((136, 28, 12, 14), '%', sizeStyle='small')
        node.heightScaleAfterLabel = TextBox((156, 28, 24, 14), _loc('H', '高'),
                                             sizeStyle='small')
        node.heightScaleAfterField = SteppingEditText((181, 24, 43, 19), sizeStyle='small')
        node.heightScaleAfterUnit = TextBox((226, 28, 12, 14), '%', sizeStyle='small')
        node.limitLabel = TextBox((262, 28, 70, 14), _loc('Miter limit', 'マイター上限'),
                                  sizeStyle='small')
        node.miterLimitField = SteppingEditText((334, 24, 43, 19), sizeStyle='small')
        node.afterHint = TextBox((386, 28, 210, 14), '', sizeStyle='small')
        # Inside a bend tighter than the stroke is wide: how round the inside
        # of a smooth node is (the stroke thickens there), in %.
        node.foldRoundLabel = TextBox((6, 52, 84, 14), _loc('Fold round', '内側の丸み'),
                                      sizeStyle='small')
        node.foldRoundField = SteppingEditText((91, 48, 43, 19), sizeStyle='small')
        node.foldRoundUnit = TextBox((136, 52, 12, 14), '%', sizeStyle='small')
        # The lean of the cross-section: both outline nodes slide along their
        # tangents, opposite ways.
        node.shearLabel = TextBox((160, 52, 40, 14), _loc('Shear', 'シアー'),
                                  sizeStyle='small')
        node.shearField = SteppingEditText((201, 48, 43, 19), sizeStyle='small')
        node.shearUnit = TextBox((246, 52, 10, 14), '°', sizeStyle='small')
        node.foldRoundHint = TextBox((266, 52, 270, 14),
                                     _loc('Fold round: tight smooth bends',
                                          '丸み：きついカーブのスムーズノード'),
                                     sizeStyle='small')
        node.handleReset = ImageButton((548, 48, 18, 18), imageNamed='NSRefreshTemplate',
                                       bordered=False,
                                       callback=self.resetOutlineHandlesFromInspector_)

        caps = [{'imageObject': _cap_icon(value), 'width': 21} for value in CAP_VALUES]
        cap = group.capsTab = Group((0, TAB_TOP, -0, 72))
        cap.startLabel = TextBox((6, 4, 30, 14), _loc('Start', '始点'), sizeStyle='small')
        cap.startCap = SegmentedButton((36, 0, 147, 20), caps,
                                       callback=self.startCapFromInspector_, sizeStyle='small')
        cap.startAngle = SteppingEditText((187, 0, 36, 19), sizeStyle='small')
        cap.startAngleUnit = TextBox((225, 4, 10, 14), '°', sizeStyle='small')
        cap.endLabel = TextBox((254, 4, 30, 14), _loc('End', '終点'), sizeStyle='small')
        cap.endCap = SegmentedButton((284, 0, 147, 20), caps,
                                     callback=self.endCapFromInspector_, sizeStyle='small')
        cap.endAngle = SteppingEditText((435, 0, 36, 19), sizeStyle='small')
        cap.endAngleUnit = TextBox((473, 4, 10, 14), '°', sizeStyle='small')
        curve_modes = [{'title': _loc('Line', '直線')},
                       {'title': _loc('Curve', 'カーブ')}]
        cap.startCurveMode = SegmentedButton((36, 25, 112, 20), curve_modes,
                                              callback=self.startCurveModeFromInspector_,
                                              sizeStyle='small')
        cap.endCurveMode = SegmentedButton((284, 25, 112, 20), curve_modes,
                                            callback=self.endCurveModeFromInspector_,
                                            sizeStyle='small')
        cap.curveHint = TextBox((405, 29, 130, 14),
                                _loc('Drag magenta handles', 'マゼンタのハンドルを操作'),
                                sizeStyle='small')
        # The angle the outline leaves each cap corner along (left / right of
        # the path's direction); empty: as the stroke makes it.
        cap.startTangentLabel = TextBox((6, 52, 30, 14), _loc('Dir', '向き'), sizeStyle='small')
        cap.startLeftLabel = TextBox((36, 52, 14, 14), _loc('L', '左'), sizeStyle='small')
        cap.startLeftTangent = SteppingEditText((50, 48, 36, 19), sizeStyle='small')
        cap.startLeftUnit = TextBox((88, 52, 10, 14), '°', sizeStyle='small')
        cap.startRightLabel = TextBox((98, 52, 14, 14), _loc('R', '右'), sizeStyle='small')
        cap.startRightTangent = SteppingEditText((112, 48, 36, 19), sizeStyle='small')
        cap.startRightUnit = TextBox((150, 52, 10, 14), '°', sizeStyle='small')
        cap.endTangentLabel = TextBox((254, 52, 30, 14), _loc('Dir', '向き'), sizeStyle='small')
        cap.endLeftLabel = TextBox((284, 52, 14, 14), _loc('L', '左'), sizeStyle='small')
        cap.endLeftTangent = SteppingEditText((298, 48, 36, 19), sizeStyle='small')
        cap.endLeftUnit = TextBox((336, 52, 10, 14), '°', sizeStyle='small')
        cap.endRightLabel = TextBox((346, 52, 14, 14), _loc('R', '右'), sizeStyle='small')
        cap.endRightTangent = SteppingEditText((360, 48, 36, 19), sizeStyle='small')
        cap.endRightUnit = TextBox((398, 52, 10, 14), '°', sizeStyle='small')
        cap.tangentHint = TextBox((405, 52, 190, 14),
                                  _loc('Select an end, drag its squares',
                                       '端点を選び四角をドラッグ'),
                                  sizeStyle='small')

        corner = group.cornerTab = Group((0, TAB_TOP, -0, 48))
        corner.toggle = SegmentedButton((6, 0, 64, 20), [{'title': 'ON'}, {'title': 'OFF'}],
                                        callback=self.cornerToggleFromInspector_,
                                        sizeStyle='small')
        # Every pair below is (outer, inner), or (left, right) at path ends.
        corner.sides = TextBox((76, 4, 44, 14), '', sizeStyle='small')
        corner.radiusLabel = TextBox((122, 4, 36, 14), _loc('Radius', '半径'), sizeStyle='small')
        corner.outerField = SteppingEditText((158, 0, 36, 19), sizeStyle='small')
        corner.innerField = SteppingEditText((196, 0, 36, 19), sizeStyle='small')
        corner.radiusLink = ImageButton((233, 0, 18, 19), imageObject=_link_icon(True),
                                        bordered=False, callback=self.radiusLinkFromInspector_)
        corner.tensionLabel = TextBox((259, 4, 46, 14), _loc('Strength', '強さ'),
                                      sizeStyle='small')
        corner.tensionField = SteppingEditText((305, 0, 36, 19), sizeStyle='small')
        corner.innerTensionField = SteppingEditText((343, 0, 36, 19), sizeStyle='small')
        corner.tensionLink = ImageButton((380, 0, 18, 19), imageObject=_link_icon(True),
                                         bordered=False, callback=self.tensionLinkFromInspector_)
        corner.ratioLabel = TextBox((406, 4, 38, 14), _loc('Ratio', '縦横比'), sizeStyle='small')
        corner.ratioField = SteppingEditText((444, 0, 36, 19), sizeStyle='small')
        corner.innerRatioField = SteppingEditText((482, 0, 36, 19), sizeStyle='small')
        corner.ratioLink = ImageButton((519, 0, 18, 19), imageObject=_link_icon(True),
                                       bordered=False, callback=self.ratioLinkFromInspector_)
        corner.holeLabel = TextBox((6, 28, 70, 14), _loc('Hole', '穴の角丸'), sizeStyle='small')
        corner.holeLengthLabel = TextBox((76, 28, 30, 14), _loc('Len', '長さ'),
                                         sizeStyle='small')
        corner.holeBeforeField = SteppingEditText((106, 24, 40, 19), sizeStyle='small')
        corner.holeAfterField = SteppingEditText((148, 24, 40, 19), sizeStyle='small')
        corner.holeTensionLabel = TextBox((198, 28, 30, 14), _loc('Str', '強さ'),
                                          sizeStyle='small')
        corner.holeTensionField = SteppingEditText((228, 24, 40, 19), sizeStyle='small')
        corner.holeTensionUnit = TextBox((270, 28, 12, 14), '%', sizeStyle='small')
        corner.holeHint = TextBox((290, 28, 300, 14), '', sizeStyle='small')

        virtual = group.virtualTab = Group((0, TAB_TOP, -0, 72))
        virtual.add = Button((6, 0, 55, 20), _loc('Add', '追加'),
                             callback=self.virtualAddFromInspector_, sizeStyle='small')
        virtual.delete = Button((65, 0, 55, 20), _loc('Delete', '削除'),
                                callback=self.virtualDeleteFromInspector_, sizeStyle='small')
        virtual.mode = SegmentedButton((126, 0, 210, 20),
                                       [{'title': _loc(english, japanese)}
                                        for _, english, japanese in VIRTUAL_MODE_TITLES],
                                       callback=self.virtualModeFromInspector_, sizeStyle='small')
        virtual.side = SegmentedButton((340, 0, 130, 20),
                                       [{'title': _loc('Left', '左')},
                                        {'title': _loc('Right', '右')},
                                        {'title': _loc('Both', '両方')}],
                                       callback=self.virtualSideFromInspector_, sizeStyle='small')
        virtual.link = Button((474, 0, 100, 20), _loc('Linked', '左右連動'),
                              callback=self.virtualLinkFromInspector_, sizeStyle='small')
        virtual.directionLabel = TextBox((6, 29, 32, 14), _loc('Axis', '方向'), sizeStyle='small')
        virtual.direction = PopUpButton((40, 23, 100, 20),
                                        [_loc('Normal', '線方向'), _loc('Horizontal', '水平'),
                                         _loc('Vertical', '垂直'), _loc('Angle', '角度')],
                                        callback=self.virtualDirectionFromInspector_,
                                        sizeStyle='small')
        virtual.angleField = SteppingEditText((145, 23, 43, 19), sizeStyle='small')
        virtual.angleUnit = TextBox((190, 28, 10, 14), '°', sizeStyle='small')
        virtual.beforeLabel = TextBox((210, 29, 46, 14), _loc('Before', '手前'), sizeStyle='small')
        virtual.beforeLeft = SteppingEditText((260, 23, 48, 19), sizeStyle='small')
        virtual.beforeRight = SteppingEditText((314, 23, 48, 19), sizeStyle='small')
        virtual.beforeUnit = TextBox((365, 29, 90, 14), _loc('% L / R', '% 左 / 右'), sizeStyle='small')
        virtual.afterLabel = TextBox((210, 53, 46, 14), _loc('After', '先'), sizeStyle='small')
        virtual.afterLeft = SteppingEditText((260, 47, 48, 19), sizeStyle='small')
        virtual.afterRight = SteppingEditText((314, 47, 48, 19), sizeStyle='small')
        virtual.afterUnit = TextBox((365, 53, 90, 14), _loc('% L / R', '% 左 / 右'), sizeStyle='small')
        virtual.message = TextBox((6, 51, 198, 17), '', sizeStyle='small')

        profile = group.profileTab = Group((0, TAB_TOP, -0, 48))
        profile.label = TextBox((6, 4, 70, 14), _loc('Profile', 'プロファイル'), sizeStyle='small')
        profile.popup = PopUpButton((78, 0, 230, 22), [], callback=self.profileFromInspector_,
                                    sizeStyle='small')
        profile.edit = Button((314, 0, 80, 20), _loc('Edit…', '編集…'),
                              callback=self.editProfileFromInspector_, sizeStyle='small')
        profile.note = TextBox((6, 26, -6, 17), _loc(
            'Width along the stroke, times the node widths. Shared by every master.',
            'ストローク全体に沿った太さの倍率（ノードの太さに掛け合わせ）。全マスター共通です。'),
            sizeStyle='small')

        components = group.componentTab = Group((0, TAB_TOP, -0, 72))
        components.note = TextBox((6, 4, -6, 17),
                                  _loc('Select one stroke node.', 'ストロークのノードを1つ選択してください。'),
                                  sizeStyle='small')
        for row_index, (side, label) in enumerate((
                ('left', _loc('Left corner', '左の角')),
                ('right', _loc('Right corner', '右の角')),
                ('cap', _loc('Cap', 'キャップ')))):
            row = Group((0, row_index * 24, -0, 24))
            setattr(components, side, row)
            row.label = TextBox((6, 4, 76, 15), label, sizeStyle='small')
            row.name = PopUpButton((84, 0, 136, 22), [], sizeStyle='small',
                                   callback=lambda sender, side=side:
                                       self._edit_inspector_component(side, 'name', sender))
            row.snapLabel = TextBox((223, 4, 55, 15), _loc('Snap', 'スナップ'), sizeStyle='small')
            row.snap = PopUpButton((277, 0, 65, 22), [], sizeStyle='small',
                                   callback=lambda sender, side=side:
                                       self._edit_inspector_component(side, 'snap', sender))
            row.fit = CheckBox((344, 2, 63, 19), _loc('Fit', 'フィット'), sizeStyle='small',
                               callback=lambda sender, side=side:
                                   self._edit_inspector_component(side, 'fit', sender))
            row.smooth = CheckBox((409, 2, 69, 19), _loc('Smooth', '滑らか'), sizeStyle='small',
                                  callback=lambda sender, side=side:
                                      self._edit_inspector_component(side, 'smooth', sender))
            row.xLabel = TextBox((480, 4, 22, 15), 'X %', sizeStyle='small')
            row.x = EditText((501, 0, 36, 20), sizeStyle='small', continuous=False,
                             callback=lambda sender, side=side:
                                 self._edit_inspector_component(side, 'x', sender))
            row.yLabel = TextBox((539, 4, 22, 15), 'Y %', sizeStyle='small')
            row.y = EditText((560, 0, 35, 20), sizeStyle='small', continuous=False,
                             callback=lambda sender, side=side:
                                 self._edit_inspector_component(side, 'y', sender))
            row.snap.getNSPopUpButton().setToolTip_(_loc(
                'Cut: stand the part on the cut of the line end, unslanted; only its joint follows the '
                'edge. The sign of the scale has no effect.',
                '線端：部品を傾けずに線端の切り口に沿わせ、付け根だけを輪郭の傾きに合わせます。倍率の符号は使いません。'))
            row.x.getNSTextField().setToolTip_(_loc(
                'Negative values flip horizontally.', '負の値で左右反転します。'))
            row.y.getNSTextField().setToolTip_(_loc(
                'Negative values flip vertically.', '負の値で上下反転します。'))

        group.widthReset.getNSButton().setToolTip_(
            _loc('Follow the master default width and height', 'マスターの既定の幅・高さに戻す'))
        node.handleReset.getNSButton().setToolTip_(_loc(
            'Put the selected nodes\' shifted outline corners, curve handles, and cap '
            'handles back where the stroke draws them. A cap keeps its shape.',
            '選択したノードの、ずらした輪郭の角・カーブのハンドル・線端のハンドルを、'
            'ストロークが描く位置に戻します。線端の種類はそのままです。'))
        group.settings.getNSButton().setToolTip_(
            _loc('Variable Stroke Settings…', '可変ストローク設定…'))
        group.eyedropper.getNSButton().setToolTip_(
            _loc('Select destination path nodes, then click to pick another stroke.',
                 'コピー先パスのノードを選び、ここを押してコピー元のストロークを選択します。'))
        group.heightField.getNSTextField().setToolTip_(
            _loc('Stroke height of the path (thickness of horizontal strokes). '
                 'Grey: follows the master default.',
                 'パスの高さ（横線の太さ）。'
                 'グレー表示はマスターの既定値に従っています。'))
        group.widthField.getNSTextField().setToolTip_(
            _loc('Stroke width of the path (thickness of vertical strokes). '
                 'Grey: follows the master default.',
                 'パスの幅（縦線の太さ）。グレー表示はマスターの既定値に従っています。'))
        node.scaleField.getNSTextField().setToolTip_(
            _loc('Selected node width %. Empty shares the height %; both empty = 100%.',
                 '選択ノードの幅％。空欄なら高さ％と共通。両方空欄なら100％。'))
        node.heightScaleField.getNSTextField().setToolTip_(
            _loc('Selected node height %. Empty shares the width %.',
                 '選択ノードの高さ％。空欄なら幅％と共通。'))
        node.offsetField.getNSTextField().setToolTip_(
            _loc('Where the centerline sits in the stroke at the selected nodes: 0 centre, '
                 '100 stroke on the left, -100 on the right (of the path direction). '
                 'Option-drag a handle to move one side only.',
                 '選択ノードでの中心線の位置：0 で中央、100 で線幅がパスの進行方向の左側、'
                 '−100 で右側。ハンドルを Option ドラッグすると片側だけ動かせます。'))
        node.rotationField.getNSTextField().setToolTip_(
            _loc('Page angle of the width and height axes. Grey follows the master default. '
                 'Drag the purple ellipse handle on the canvas.',
                 '幅と高さの軸のページ上の角度。グレー表示はマスターの既定値。'
                 'キャンバスの紫ハンドルでも回転できます。'))
        node.shearField.getNSTextField().setToolTip_(
            _loc('Lean of the cross-section at the selected nodes, in degrees: both outline '
                 'nodes slide along their own tangents, opposite ways. + leans it clockwise '
                 '(in a stroke running sideways, the top node to the right). Smooth outline '
                 'nodes only; 0 = square to the centerline.',
                 '選択ノードでの断面の傾き（°）。両側の輪郭ノードがそれぞれの接線に沿って'
                 '逆向きにずれます。＋で時計回り（横に流れる画では上側のノードが右へ）。'
                 '輪郭が滑らかに通るノードだけに働きます。0 で中心線に直角。'))
        for field in (cap.startAngle, cap.endAngle):
            field.getNSTextField().setToolTip_(_loc(
                'Cut angle on the page (0 horizontal, 90 vertical); typing one selects the angle cut',
                'カットの角度（ページ上、0 で水平、90 で垂直）。入力すると角度カットになります'))
        for field in (cap.startLeftTangent, cap.startRightTangent,
                      cap.endLeftTangent, cap.endRightTangent):
            field.getNSTextField().setToolTip_(_loc(
                'Angle on the page (0 horizontal, 90 vertical) along which the outline leaves '
                'this cap corner (left / right of the path direction). Empty: as the stroke '
                'makes it. Drag the magenta square on the canvas; Shift snaps to vertical or '
                'horizontal.',
                '線端の角から輪郭が出ていく向き（ページ上の角度、0 で水平、90 で垂直）。'
                '左右はパスの進行方向から見た側です。空欄なら自動。キャンバスのマゼンタの四角を'
                'ドラッグしても設定でき、Shift で縦横にスナップします。'))
        for control in (cap.startCap, cap.endCap):
            segmented = control.getNSSegmentedButton()
            for index, (_, english, japanese) in enumerate(CAP_NAMES):
                segmented.setToolTip_forSegment_(_loc(english, japanese), index)
        for control in (cap.startCurveMode, cap.endCurveMode):
            control.getNSSegmentedButton().setToolTip_forSegment_(
                _loc('Round and ellipse caps do not support editable curves.',
                     '円と楕円の線端ではカーブを使えません。'), 1)
        for field, english, japanese in (
                (corner.outerField, 'Radius of the outer corner at the selected nodes (also the '
                 'cap corners at ends). Drag the orange handle on the canvas.',
                 '選択ノードの外側の角丸の半径（端点では線端の角）。キャンバスのオレンジのハンドルでも調整できます'),
                (corner.innerField, 'Radius of the inner corner (defaults to the outer radius). '
                 'Drag the green handle on the canvas.',
                 '内側の角丸の半径（未指定なら外側と同じ）。キャンバスの緑のハンドルでも調整できます'),
                (corner.tensionField, 'Curve strength: 100 = circular arc, lower = tighter, '
                 'higher = squarer', 'カーブの強さ：100 で円弧、小さいほど尖り、大きいほど角張ります'),
                (corner.innerTensionField, 'Inner or right curve strength when unlinked',
                 'リンク解除時の内側または右側の強さ'),
                (corner.ratioField, 'Aspect ratio: 100 = symmetric; above 100 the rounding runs '
                 'further along the side before the node (path direction)',
                 '縦横比：100 で対称。大きいほどパスの進行方向の手前側に長く、小さいほど先側に長く丸めます'),
                (corner.innerRatioField, 'Inner or right aspect ratio when unlinked',
                 'リンク解除時の内側または右側の縦横比')):
            field.getNSTextField().setToolTip_(_loc(english, japanese))
        group.enableStroke.set(1)
        # Numeric fields: live preview while typing, Tab / Shift-Tab between them.
        self._field_delegates = []
        self._shown = {}  # text each field showed after the last refresh
        # Hidden tabs drop out of the Tab key loop by themselves.
        fields = [('width', group.widthField), ('height', group.heightField),
                  ('arcOuter', group.arcOuterField), ('arcInner', group.arcInnerField),
                  ('scale', node.scaleField), ('heightScale', node.heightScaleField),
                  ('offset', node.offsetField), ('rotation', node.rotationField),
                  ('bevelAngle', node.bevelAngleField),
                  ('miterLimit', node.miterLimitField),
                  ('foldRound', node.foldRoundField), ('shear', node.shearField),
                  ('scaleAfter', node.scaleAfterField),
                  ('heightScaleAfter', node.heightScaleAfterField),
                  ('startAngle', cap.startAngle), ('endAngle', cap.endAngle),
                  ('startLeftTangent', cap.startLeftTangent),
                  ('startRightTangent', cap.startRightTangent),
                  ('endLeftTangent', cap.endLeftTangent),
                  ('endRightTangent', cap.endRightTangent),
                  ('radius', corner.outerField), ('innerRadius', corner.innerField),
                  ('tension', corner.tensionField), ('innerTension', corner.innerTensionField),
                  ('ratio', corner.ratioField), ('innerRatio', corner.innerRatioField),
                  ('holeBefore', corner.holeBeforeField),
                  ('holeAfter', corner.holeAfterField),
                  ('holeTension', corner.holeTensionField),
                  ('virtualAngle', virtual.angleField),
                  ('virtualBeforeLeft', virtual.beforeLeft),
                  ('virtualBeforeRight', virtual.beforeRight),
                  ('virtualAfterLeft', virtual.afterLeft),
                  ('virtualAfterRight', virtual.afterRight)]
        self._fields = dict(fields)
        for name, field in fields:
            delegate = VariableStrokeFieldDelegate.alloc().initWithTool_name_(self, name)
            self._field_delegates.append(delegate)
            text_field = field.getNSTextField()
            text_field.setDelegate_(delegate)
            text_field.setTarget_(delegate)
            text_field.setAction_('stepped:')
        for (_, field), (_, following) in zip(fields, fields[1:] + fields[:1]):
            field.getNSTextField().setNextKeyView_(following.getNSTextField())
        self._show_tab(self._tab)
        view = group.getNSView()
        # Glyphs lays the strip out with Auto Layout. A frame-only view collapses to
        # zero size there, which is why the panel never appeared; pin its size.
        view.removeFromSuperview()
        view.setTranslatesAutoresizingMaskIntoConstraints_(False)
        view.widthAnchor().constraintEqualToConstant_(width_px).setActive_(True)
        view.heightAnchor().constraintEqualToConstant_(height_px).setActive_(True)
        self.infoBoxView = view
        self.inspectorDialogView = None if _inspector_via_callback() else view

    @objc.python_method
    def start(self):
        Glyphs.addCallback(self._on_document_opened, DOCUMENTOPENED)
        Glyphs.addCallback(self._on_document_saved, DOCUMENTWASSAVED)
        Glyphs.addCallback(self._on_document_closed, DOCUMENTDIDCLOSE)
        Glyphs.addCallback(self._on_update, UPDATEINTERFACE)
        Glyphs.addCallback(self._draw_centerlines, DRAWBACKGROUND)
        GSCallbackHandler.addCallback_forOperation_(self._menu_callback, CONTEXTMENUCALLBACK)
        if _inspector_via_callback():
            GSCallbackHandler.addCallback_forOperation_(self._inspector_provider,
                                                        INSPECTOR_CALLBACK)
        GSCallbackHandler.addCallback_forOperation_(self._layer_processor, PREPARE_LAYER_CALLBACK)
        NSNotificationCenter.defaultCenter().addObserver_selector_name_object_(
            self._layer_processor, 'stemThicknessOutlineRequest:',
            STEM_THICKNESS_OUTLINE_REQUEST, None)
        try:
            _hook_copy()
        except Exception:
            print(traceback.format_exc())
        try:
            _hook_compare_string()
            _hook_shape_order()
        except Exception:
            print(traceback.format_exc())
        title = _loc('Variable Stroke Settings…', '可変ストローク設定…')
        menu = Glyphs.menu[WINDOW_MENU]
        existing_items = [item for item in menu.submenu().itemArray()
                          if item.title() == title]
        if existing_items:
            existing_items[0].setTarget_(self._inspector_provider)
            for duplicate in existing_items[1:]:
                duplicate.menu().removeItem_(duplicate)
        else:
            item = NSMenuItem.alloc().initWithTitle_action_keyEquivalent_(
                title, 'showSettings:', '')
            item.setTarget_(self._inspector_provider)
            menu.append(item)
        reset_title = _loc('Reset Stroke Settings…', 'ストローク設定を戻す…')
        existing_reset = [item for item in menu.submenu().itemArray()
                          if item.title() == reset_title]
        if existing_reset:
            existing_reset[0].setTarget_(self)
            for duplicate in existing_reset[1:]:
                duplicate.menu().removeItem_(duplicate)
        else:
            item = NSMenuItem.alloc().initWithTitle_action_keyEquivalent_(
                reset_title, 'resetSettings:', '')
            item.setTarget_(self)
            menu.append(item)
        for font in Glyphs.fonts:
            try:
                clean = not font.parent.isDocumentEdited()
            except Exception:
                clean = False
            self._cleanup_font(font, from_disk=clean)
        self._sync_export()

    @objc.python_method
    def activate(self):
        self._is_active = True
        self._last_ui_state = None
        self._sync_export()  # also fills the panel (_refresh_ui)
        self._inspector_provider.performSelector_withObject_afterDelay_('reloadInspector:', None, 0.0)

    @objc.python_method
    def deactivate(self):
        self._layer_processor._end_move_preview()
        self._is_active = False
        self._moving_nodes = False
        self._virtual_adding = False
        self._virtual_click_consumed = False
        self._sampling = False
        self._sample_targets = ()
        self._sample_click_consumed = False
        self._sample_error = ''
        self._show_tab(self._tab)
        self._inspector_provider.performSelector_withObject_afterDelay_('reloadInspector:', None, 0.0)

    @objc.python_method
    def _is_current(self):
        if self._is_active:
            return True
        try:
            return Glyphs.font.tool == self.className()
        except Exception:
            return False

    @objc.python_method
    def _cleanup_font(self, font, from_disk=False):
        # Newly opened files only. Existing documents may have unsaved edits.
        cleanup, widths, anchors = (_migration_checks(font.filepath) if from_disk
                                     else (True, True, True))
        for glyph in font.glyphs:
            if GLYPH_KEY not in glyph.userData:
                continue
            on = glyph_enabled(glyph)
            if on and not (cleanup or widths or anchors):
                continue
            # Migration is startup bookkeeping, not a user edit.
            with undo_disabled(glyph):
                for layer in glyph.layers:
                    changed = cleanup and cleanup_legacy_layer(layer)
                    if widths or anchors:
                        for path in layer.paths:
                            if enabled(path):
                                if widths:
                                    changed = migrate_path(path) or changed
                                if anchors:
                                    changed = bind_stroke_component_anchors(path) or changed
                    if changed:
                        _invalidate(layer)
                if not on and any(enabled(path) for layer in glyph.layers
                                  for path in layer.paths):
                    set_glyph_enabled(glyph, False)

    @objc.python_method
    def _show_settings(self):
        # Vanilla tears down List callbacks when a window closes. A closed
        # settings window cannot be reopened with its existing controls.
        if self._settings is None or not self._settings.is_open():
            self._settings = VariableStrokeSettings()
        self._settings.open()

    def showSettingsFromInspector_(self, sender):
        self._show_settings()

    @objc.python_method
    def _show_tab(self, name):
        group = self.infoBoxWindow.group
        for tab, view in (('node', group.nodeTab), ('caps', group.capsTab),
                          ('corner', group.cornerTab), ('virtual', group.virtualTab),
                          ('profile', group.profileTab), ('component', group.componentTab)):
            view.show(tab == name and not self._sampling)
        group.sampleStatus.show(self._sampling)
        group.tabs.set(TAB_NAMES.index(name))

    @objc.python_method
    def _select_tab(self, name):
        """Show tab `name`, also when a canvas handle of that kind is grabbed."""
        if name == self._tab:
            return
        self._tab = name
        try:
            Glyphs.defaults[TAB_DEFAULTS_KEY] = name
        except Exception:
            pass
        self._show_tab(name)
        self._last_ui_state = None
        self._refresh_ui()

    def tabFromInspector_(self, sender):
        if 0 <= sender.get() < len(TAB_NAMES):
            self._select_tab(TAB_NAMES[sender.get()])

    @objc.python_method
    def _virtual_current(self, layer=None):
        layer = self._layer() if layer is None else layer
        selected = self._virtual_selected
        if layer is None or selected is None:
            return None, None
        path, identifier = selected
        if not any(path == candidate for candidate in layer.paths):
            return None, None
        spec = next((item for item in virtual_nodes(path) if item['id'] == identifier), None)
        return path, spec

    @objc.python_method
    def _virtual_siblings(self, path):
        """Current path and corresponding paths whose segment structure matches.

        Other layers are optional: an incompatible master must not prevent editing
        the current one.
        """
        layer = path.parent
        glyph = layer.parent
        index = next((i for i, candidate in enumerate(layer.paths) if candidate == path), None)
        if index is None:
            return [(layer, path)]
        structure = [(kind, len(points)) for kind, points, _, _ in segments_for_path(path)]
        result = [(layer, path)]
        for other_layer in glyph.layers:
            if other_layer is layer or other_layer == layer:
                continue
            paths = list(other_layer.paths)
            if index >= len(paths):
                continue
            other = paths[index]
            try:
                other_structure = [(kind, len(points)) for kind, points, _, _ in
                                   segments_for_path(other)]
            except ValueError:
                continue
            if other_structure != structure or bool(other.closed) != bool(path.closed):
                continue
            result.append((other_layer, other))
        return result

    @objc.python_method
    def _virtual_change(self, path, spec, message=None):
        """Replace one virtual section, validating geometry before keeping it."""
        if _virtual_section_angle(spec, self._virtual_tangent(path, spec)) is None:
            self._virtual_error = _loc('Direction nearly follows the stroke',
                                        '方向が中心線に近すぎます')
            return False
        before = path.attributes.get(VIRTUAL_KEY)
        specs = virtual_nodes(path)
        replaced = False
        for i, old in enumerate(specs):
            if old['id'] == spec['id']:
                specs[i] = spec
                replaced = True
                break
        if not replaced:
            return False
        path.attributes[VIRTUAL_KEY] = specs
        try:
            virtual_widgets(path)
        except (ValueError, ZeroDivisionError):
            if before is None:
                del path.attributes[VIRTUAL_KEY]
            else:
                path.attributes[VIRTUAL_KEY] = before
            self._virtual_error = message or _loc('Invalid width or direction',
                                                    '幅または方向が無効です')
            return False
        self._virtual_error = ''
        return True

    @objc.python_method
    def _virtual_set_common(self, key, value):
        path, spec = self._virtual_current()
        if spec is None:
            return
        siblings = self._virtual_siblings(path)
        old_values = []
        for layer, other in siblings:
            match = next((entry for entry in virtual_nodes(other)
                          if entry['id'] == spec['id']), None)
            if match is None:
                continue
            changed = dict(match)
            changed[key] = value
            if key == 'mode':
                _set_virtual_mode(other, changed)
            if key == 'side' and value != 'both':
                inactive = 'right' if value == 'left' else 'left'
                for end in ('before', 'after'):
                    changed[end] = dict(changed[end])
                    changed[end][inactive] = 100.0
            if key == 'side' and value == 'both' and changed['linked']:
                for end in ('before', 'after'):
                    changed[end] = dict(changed[end])
                    changed[end]['right'] = changed[end]['left']
            if key == 'linked' and value:
                for end in ('before', 'after'):
                    changed[end] = dict(changed[end])
                    changed[end]['right'] = changed[end]['left']
            old_values.append((layer, other, changed, other.attributes.get(VIRTUAL_KEY)))
        failed = False
        for layer, _, _, _ in old_values:
            layer.beginChanges()
        try:
            for layer, other, changed, _ in old_values:
                if not self._virtual_change(other, changed):
                    failed = True
                    break
                _invalidate(layer, [other])
            if failed:
                for layer, other, _, original in old_values:
                    if original is None:
                        if VIRTUAL_KEY in other.attributes:
                            del other.attributes[VIRTUAL_KEY]
                    else:
                        other.attributes[VIRTUAL_KEY] = original
                    _invalidate(layer, [other])
        finally:
            for layer, _, _, _ in reversed(old_values):
                layer.endChanges()
        self._last_ui_state = None
        self._refresh_ui()
        self._redraw()

    def virtualAddFromInspector_(self, sender):
        self._virtual_adding = not self._virtual_adding
        self._virtual_error = ''
        self._last_ui_state = None
        self._refresh_ui()
        self._redraw()

    def virtualDeleteFromInspector_(self, sender):
        path, spec = self._virtual_current()
        if spec is None:
            return
        siblings = [(layer, other) for layer, other in self._virtual_siblings(path)
                    if any(item['id'] == spec['id'] for item in virtual_nodes(other))]
        for layer, _ in siblings:
            layer.beginChanges()
        try:
            for layer, other in siblings:
                other.attributes[VIRTUAL_KEY] = [item for item in virtual_nodes(other)
                                                 if item['id'] != spec['id']]
                _invalidate(layer, [other])
        finally:
            for layer, _ in reversed(siblings):
                layer.endChanges()
        self._virtual_selected = None
        self._last_ui_state = None
        self._refresh_ui()
        self._redraw()

    def virtualModeFromInspector_(self, sender):
        if not self._updating_ui and 0 <= sender.get() < len(VIRTUAL_MODE_NAMES):
            self._virtual_set_common('mode', VIRTUAL_MODE_NAMES[sender.get()])

    def virtualSideFromInspector_(self, sender):
        if not self._updating_ui and sender.get() in (0, 1, 2):
            self._virtual_set_common('side', ('left', 'right', 'both')[sender.get()])

    def virtualLinkFromInspector_(self, sender):
        _, spec = self._virtual_current()
        if spec is not None:
            self._virtual_set_common('linked', not spec['linked'])

    def virtualDirectionFromInspector_(self, sender):
        _, spec = self._virtual_current()
        if spec is None or self._updating_ui:
            return
        direction = ('normal', 'horizontal', 'vertical', 'angle')[sender.get()]
        self._virtual_set_common('direction', direction)

    @objc.python_method
    def _drag_section_end(self, drag, point):
        """Move one end of a section along the stroke, across nodes if need be."""
        path = drag['path']
        nearest = self._nearest_virtual_position(path, point)
        spec = next((item for item in virtual_nodes(path) if item['id'] == drag['id']), None)
        if nearest is None or spec is None:
            return
        position = (nearest[1], min(max(nearest[2], 0.005), 0.995))
        start, end = (spec['segment'], spec['t']), (spec['endSegment'], spec['endT'])
        if drag['role'] == 'start':
            start = position
        else:
            end = position
        if start[0] == end[0] and abs(start[1]-end[1]) < 0.002:
            return
        if not path.closed and start > end:
            return  # the ends keep their order along an open stroke
        changed = _moved_section(spec, start, end)
        if self._virtual_change(path, changed):
            _invalidate(drag['layer'], [path])
            self._redraw()

    @objc.python_method
    def _virtual_tangent(self, path, spec):
        from variable_stroke_core import _derivative
        kind, points = segments_for_path(path)[spec['segment']][:2]
        return unit(_derivative(kind, points, spec['t']))

    @objc.python_method
    def _frame_tick(self):
        """With profiling on, time edit view draws while the mouse button is down,
        whichever tool is active (this callback draws for every tool), and print
        the result once it is released: a baseline to compare tools."""
        if not self._frame_profile:
            return
        now = time.perf_counter()
        if NSEvent.pressedMouseButtons() & 1:
            if self._frame_last is not None and now - self._frame_last > 0.0005:
                self._frame_times.append(now - self._frame_last)
            elif self._frame_last is None and not PROFILE.enabled:
                # Other tools and other windows (Variable Font Preview's sliders):
                # also sum this plugin's own work while the button is down.
                PROFILE.reset()
                PROFILE.enabled = self._frame_owns_profile = True
            self._frame_last = now
            return
        self._frame_last = None
        times, self._frame_times = self._frame_times, []
        report = None
        if getattr(self, '_frame_owns_profile', False):
            self._frame_owns_profile = PROFILE.enabled = False
            report = PROFILE.report()
        if len(times) >= 3:
            try:
                tool = Glyphs.font.tool
            except Exception:
                tool = '?'
            times.sort()
            print('Frame timing (%s): %d draws, average %.1f ms, median %.1f ms, slowest %.1f ms'
                  % (tool, len(times), sum(times) / len(times) * 1000,
                     times[len(times) // 2] * 1000, times[-1] * 1000))
            if report is not None:
                print(report)

    @objc.python_method
    @_timed('update callback')
    def _on_update(self, notification=None):
        self._layer_processor._invalidate_stem_thickness_outline()
        try:
            self._frame_profile = bool(Glyphs.defaults[PROFILE_KEY])
        except Exception:
            self._frame_profile = False
        # Runs after every edit with any tool: new paths in an ON glyph become
        # strokes, pasted strokes in an OFF glyph stop being strokes.
        # This tool already invalidates its edited path during a drag. A full
        # layer scan and inspector refresh on every mouse event stalls drawing.
        if getattr(self, '_drag', None) is not None or self._moving_nodes:
            return  # mouseUp_ catches up once
        # Font Info edits can replace instances without changing their count.
        # Coalesce drag notifications, but always run a trailing check.
        if not getattr(self, '_export_check_pending', False):
            self._export_check_pending = True
            self.performSelector_withObject_afterDelay_('deferredExportCheck:', None, 0.2)
        layer = None
        if not self._normalizing:
            self._normalizing = True
            try:
                layer = Glyphs.font.currentTab.activeLayer() if Glyphs.font and \
                    Glyphs.font.currentTab else None
                if layer is not None:
                    # Dragging nodes sends this for every mouse event, but only new,
                    # pasted, re-flagged or newly drawn-into paths need a look.
                    shape = _layer_shape(layer)
                    if shape is None or shape != self._normalized:
                        _normalize_quietly(layer)
                        self._normalized = _layer_shape(layer)
                if self._settings is not None and self._settings.is_open():
                    self._settings.reload()
            except Exception:
                pass
            finally:
                self._normalizing = False
        if not self._component_refresh_pending and (self._component_source is not None or
                (layer is not None and layer.parent is not None and
                 layer.parent.name.startswith(('_corner.', '_cap.')))):
            self._component_refresh_pending = True
            self.performSelector_withObject_afterDelay_('deferredComponentRefresh:', None, 0.0)
        if not self._check_pending:
            self._check_pending = True
            self.performSelector_withObject_afterDelay_('deferredCompatibility:', None, 0.1)
        # Several updates can arrive for one event; refresh the panel once after it.
        if not self._refresh_pending and self._is_current():
            self._refresh_pending = True
            self.performSelector_withObject_afterDelay_('deferredRefresh:', None, 0.0)

    @objc.python_method
    def _refresh_stroke_component_dependents(self, layer):
        glyph = layer.parent if layer is not None else None
        if glyph is None or not glyph.name.startswith(('_corner.', '_cap.')):
            self._component_source = None
            return
        name = str(glyph.name)
        key = (objc.pyobjc_id(glyph), name)
        revision = (objc.pyobjc_id(layer), _stroke_component_revision(layer))
        previous = self._component_source
        if previous is None or previous[0] != key:
            dependents = list(_stroke_component_dependents(glyph.parent, name))
        else:
            if previous[1] == revision:
                return
            dependents = previous[2]
        # Record before invalidation, which can trigger another interface update.
        self._component_source = (key, revision, dependents)
        for target, paths in dependents:
            _invalidate(target, paths)
        if dependents:
            Glyphs.redraw()

    def deferredComponentRefresh_(self, sender):
        self._component_refresh_pending = False
        try:
            font = Glyphs.font
            layer = font.currentTab.activeLayer() if font and font.currentTab else None
            self._refresh_stroke_component_dependents(layer)
        except Exception:
            print(traceback.format_exc())

    def deferredExportCheck_(self, sender):
        self._export_check_pending = False
        self._sync_export_filters()

    def deferredCompatibility_(self, sender):
        # Why masters are incompatible (Glyphs only says that they are): checked
        # once per edit for the glyph in the edit view, drawn by _draw_centerlines.
        self._check_pending = False
        result = (None, {})
        try:
            layer = Glyphs.font.currentTab.activeLayer() if Glyphs.font and \
                Glyphs.font.currentTab else None
            glyph = layer.parent if layer is not None else None
            if glyph is not None and glyph_enabled(glyph):
                result = (objc.pyobjc_id(glyph), master_incompatibilities(glyph))
        except Exception:
            print(traceback.format_exc())
        if result != self._incompatible:
            self._incompatible = result
            try:
                Glyphs.font.currentTab.redraw()
            except Exception:
                pass

    def deferredRefresh_(self, sender):
        self._refresh_pending = False
        self._refresh_ui()

    @objc.python_method
    def _on_document_opened(self, notification=None):
        try:
            _hook_shape_order()
        except Exception:
            print(traceback.format_exc())
        forget_profiles()  # a new font may reuse a closed one's address
        try:
            self._cleanup_font(notification.object().font, from_disk=True)
        except Exception:
            print(traceback.format_exc())
        self._sync_export()

    @objc.python_method
    def _on_document_closed(self, notification=None):
        self._layer_processor._forget_stem_thickness_outline()
        self._component_source = None
        try:
            document = notification.object()
            font = document.font if document is not None else None
            if font is not None:
                _STROKE_FONTS.pop(objc.pyobjc_id(font), None)
                _MAY_STROKE_FONTS.pop(objc.pyobjc_id(font), None)
        except Exception:
            print(traceback.format_exc())

    @objc.python_method
    def _on_document_saved(self, notification=None):
        self._sync_export_filters()

    @objc.python_method
    def _centerline(self, source):
        # Geometry only: drawn on every redraw, so no widths are computed here.
        nodes = list(source.nodes)
        first = next((i for i, node in enumerate(nodes) if node.type != OFFCURVE), None)
        line = NSBezierPath.bezierPath()
        if first is None:
            return line
        if source.closed:  # walk all the way round, back to the first on-curve node
            ordered = nodes[first:] + nodes[:first] + [nodes[first]]
        else:
            ordered = nodes[first:]
        line.moveToPoint_(ordered[0].position)
        controls = []
        for node in ordered[1:]:
            if node.type == OFFCURVE:
                controls.append(node.position)
            elif len(controls) == 2:
                line.curveToPoint_controlPoint1_controlPoint2_(node.position, controls[0],
                                                               controls[1])
                controls = []
            else:
                line.lineToPoint_(node.position)
                controls = []
        if source.closed:
            line.closePath()
        return line

    @objc.python_method
    @_timed('draw centerlines')
    def _draw_centerlines(self, layer, options=None):
        self._frame_tick()
        # Glyphs draws the prepared outline itself; only the light blue
        # centerline is ours.
        if layer is None or not glyph_enabled(getattr(layer, 'parent', None)):
            return
        try:
            scale = max(0.05, float(options['Scale']))
        except Exception:
            scale = self._scale()
        glyph_id, incompatible = self._incompatible
        if glyph_id != objc.pyobjc_id(layer.parent):
            incompatible = {}
        for index, source in enumerate(layer.paths):
            if not enabled(source) or generated(source):
                continue
            try:
                # Glyphs keeps the path's own Bézier path ready; copy it so the
                # styling below never touches its cache.
                line = source.bezierPath.copy()
            except Exception:
                line = None
            if line is None:
                try:
                    line = self._centerline(source)
                except ValueError:
                    continue
            line.setLineWidth_(3.0 / scale)
            line.setLineCapStyle_(NSRoundLineCapStyle)
            line.setLineJoinStyle_(NSRoundLineJoinStyle)
            if index in incompatible:
                NSColor.colorWithCalibratedRed_green_blue_alpha_(0.9, 0.15, 0.1, 0.85).set()
            elif self._sampling and any(source == target for target in self._sample_targets):
                NSColor.colorWithCalibratedRed_green_blue_alpha_(0.13, 0.67, 0.39, 0.85).set()
            else:
                NSColor.colorWithCalibratedRed_green_blue_alpha_(0.45, 0.62, 0.86, 0.55).set()
            line.stroke()
            if index in incompatible:
                self._draw_incompatibility(source, incompatible[index], scale)

    @objc.python_method
    def _draw_incompatibility(self, source, entry, scale):
        node = next((node for node in source.nodes if node.type != OFFCURVE), None)
        if node is None:
            return
        text = describe_incompatibility(entry, _loc('en', 'ja') == 'ja')
        attributes = {NSFontAttributeName: NSFont.systemFontOfSize_(11.0 / scale),
                      NSForegroundColorAttributeName:
                          NSColor.colorWithCalibratedRed_green_blue_alpha_(0.85, 0.1, 0.05, 1.0)}
        label = NSAttributedString.alloc().initWithString_attributes_(text, attributes)
        # One line per setting: a light backing keeps it readable over outlines.
        size = label.size()
        origin = (node.position.x + 6.0 / scale, node.position.y + 6.0 / scale)
        pad = 3.0 / scale
        NSColor.colorWithCalibratedWhite_alpha_(1.0, 0.85).set()
        NSBezierPath.fillRect_(((origin[0] - pad, origin[1] - pad),
                                (size.width + 2 * pad, size.height + 2 * pad)))
        label.drawAtPoint_(origin)

    @objc.python_method
    def _font_has_strokes(self, font):
        # Scanning a large (e.g. CJK) font is slow, so it happens once per font; turning
        # a glyph ON marks the font directly (see _set_enabled).
        key = objc.pyobjc_id(font)
        if key not in _STROKE_FONTS:
            _STROKE_FONTS[key] = any(glyph.userData.get(GLYPH_KEY) for glyph in font.glyphs)
        return _STROKE_FONTS[key]

    @objc.python_method
    def _sync_export_filters(self):
        # Count alone misses replaced instances and removed parameters. Check the
        # actual parameters, including variable styles, and guard reentrant UI
        # notifications caused by adding a parameter.
        if self._syncing_export:
            return
        self._syncing_export = True
        try:
            # A font opening while no stroke font was open had its layers let
            # through unprepared (see processLayer_extraHandles_error_).
            skipped = bool(_PREPARE_SKIPPED)
            del _PREPARE_SKIPPED[:]
            for font in list(Glyphs.fonts):
                unscanned = objc.pyobjc_id(font) not in _MAY_STROKE_FONTS
                if _font_may_have_strokes(font) and unscanned and skipped:
                    _prepare_skipped_strokes(font)
                if self._font_has_strokes(font):
                    _ensure_export_filter(font)
        finally:
            self._syncing_export = False

    @objc.python_method
    def _sync_export(self, notification=None):
        self._sync_export_filters()
        self._refresh_ui()

    @objc.python_method
    def _layer(self):
        try:
            return self.editViewController().graphicView().activeLayer()
        except Exception:
            return None

    @objc.python_method
    def _redraw(self):
        try:
            self.editViewController().graphicView().setNeedsDisplay_(True)
        except Exception:
            pass

    @objc.python_method
    def _scale(self):
        try:
            return max(0.05, float(self.editViewController().graphicView().scale()))
        except Exception:
            return 1.0

    @objc.python_method
    def _selected_paths(self, layer, selected=None):
        selected = set(layer.selection) if selected is None else selected
        if not selected:
            return []
        return [path for path in layer.paths if not generated(path) and
                any(node in selected for node in path.nodes)]

    @objc.python_method
    def _target_paths(self, layer, selected=None):
        paths = self._selected_paths(layer, selected)
        if paths:
            return paths
        editable_paths = [path for path in layer.paths if not generated(path)]
        if len(editable_paths) == 1:
            return editable_paths
        return [path for path in editable_paths if enabled(path)]

    @objc.python_method
    def _target_nodes(self, layer, paths, selected=None):
        selected = set(layer.selection) if selected is None else selected
        nodes = [node for path in paths for node in path.nodes
                 if node.type != OFFCURVE and node in selected]
        return nodes if nodes else [node for path in paths for node in path.nodes
                                   if node.type != OFFCURVE]

    @objc.python_method
    def _target_entries(self, paths, selected):
        """[(node, data, endpoint)] for the selected on-curve nodes of `paths` (all
        of them if none is selected), with node_data read once; `endpoint` marks
        the ends of open paths."""
        entries = []
        for path in paths:
            on_curve = [(node, data) for node, _, _, data in path_nodes(path)
                        if data is not None]
            ends = (on_curve[0][0], on_curve[-1][0]) if on_curve and not path.closed else ()
            entries.extend((node, data, any(node is end for end in ends))
                           for node, data in on_curve)
        chosen = [entry for entry in entries if entry[0] in selected]
        return chosen or entries

    @objc.python_method
    @_timed('refresh panel')
    def _refresh_ui(self, notification=None):
        if self._updating_ui or self._live is not None or not hasattr(self, 'infoBoxWindow') \
                or not self._is_current():
            return
        layer = self._layer()
        # One set for all membership tests: layer.selection builds a new list per call.
        selected = set(layer.selection) if layer is not None else set()
        paths = self._target_paths(layer, selected) if layer is not None else []
        active = bool(layer) and glyph_enabled(layer.parent)
        editable = bool(paths) and active
        # A path shown as a fill has nothing for the stroke fields to edit.
        if paths and all(plain_fill(path) for path in paths):
            editable = False
        component_target = _selected_component_node(layer, selected)
        component_selection = (layer, *component_target) if component_target else None
        component_specs = ()
        if component_target:
            path, index = component_target
            component_specs = tuple(spec for spec in stroke_component_specs(path)
                                    if int(spec['node']) == index)
        if component_selection != self._component_selection:
            self._component_selection = component_selection
            if component_specs and not self._sampling:
                self._tab = 'component'
                self._show_tab(self._tab)
        tab = self._tab
        # Only the stroke row and the visible tab are read and compared.
        if not editable:
            paths = []
        stroke = (layer is not None, active, editable,
                  tuple(stroke_width(path) for path in paths),
                  tuple(stroke_height(path) for path in paths),
                  tuple(has_width_override(path) for path in paths),
                  tuple(has_height_override(path) for path in paths))
        if tab == 'component':
            names = tuple(str(g.name) for g in layer.parent.parent.glyphs
                          if g.name.startswith(('_corner.', '_cap.'))) if component_target else ()
            details = (component_selection, component_specs, names)
        elif tab == 'virtual':
            virtual_path, virtual_spec = self._virtual_current(layer)
            details = (id(virtual_path) if virtual_path is not None else None,
                       tuple(sorted((key, tuple(sorted(value.items())) if isinstance(value, dict)
                                     else value) for key, value in virtual_spec.items()))
                       if virtual_spec is not None else None,
                       self._virtual_adding, self._virtual_error)
        elif tab == 'profile':
            font = layer.parent.parent if layer is not None else None
            details = (tuple(profile_id(path) for path in paths),
                       tuple((pid, profile['name'], tuple(map(tuple, profile['points'])))
                             for pid, profile in sorted_profiles(profiles(font))))
        elif tab == 'caps':
            open_paths = [path for path in paths if not path.closed]
            details = tuple((path.attributes.get(CAP_START_KEY, 'flat'),
                             path.attributes.get(CAP_END_KEY, 'flat'),
                             cut_angle(path, CAP_START_ANGLE_KEY),
                             cut_angle(path, CAP_END_ANGLE_KEY),
                             cap_curve_enabled(path, False),
                             cap_curve_enabled(path, True)) +
                            tuple(cap_tangent_of(path, *TANGENT_FIELDS[name])
                                  for name in TANGENT_FIELDS) for path in open_paths)
        else:
            entries = self._target_entries(paths, selected) if paths else []
            if tab == 'node':
                default_angle = layer_defaults(layer).nib_angle if layer is not None else 0.0
                details = tuple((
                    # Glyphs may deserialize userData numbers as NSString; the
                    # accessors return floats for comparison and %g formatting.
                    scale_of(data) if SCALE_KEY in data or HEIGHT_SCALE_KEY not in data
                    else None,
                    height_scale_of(data) if HEIGHT_SCALE_KEY in data else None,
                    offset_of(data), rotation_of(data, default_angle), ROTATION_KEY in data,
                    join_of(data), bevel_angle_of(data),
                    _number_or_none(data.get(AFTER_SCALE_KEY)),
                    _number_or_none(data.get(AFTER_HEIGHT_SCALE_KEY)),
                    miter_limit_of(data), fold_round_of(data), shear_of(data),
                    node in selected and (_outline_handles_shifted(data) or
                                          _cap_handles_shifted(getattr(node, 'parent', None), node)),
                    not endpoint and bool(join_of(data) or not getattr(node, 'smooth', False)))
                    for node, data, endpoint in entries)
            else:
                details = (tuple((corner_on_of(data),
                                  tuple(sorted((corner_spec_of(data) or {}).items())),
                                  CORNER_INNER_KEY not in data,
                                  CORNER_INNER_TENSION_KEY not in data,
                                  CORNER_INNER_RATIO_KEY not in data)
                                 for _, data, _ in entries),
                           bool(entries) and all(end for _, _, end in entries),
                           (_SELECTED_HOLE[0],) + tuple(
                               tuple(sorted((_hole_values(path) or {}).items()))
                               for path in paths if self._hole_path == path))
        selected_paths = self._selected_paths(layer, selected) if layer else []
        selected_targets = any(enabled(path) for path in selected_paths)
        path_kinds = tuple(plain_fill(path) for path in selected_paths)
        defaults = layer_defaults(layer) if paths and active else None
        curves = tuple((curve_override(path), arc_of(path, defaults)) +
                       tuple(path.attributes.get(key) is not None for key in ARC_KEYS)
                       for path in paths if defaults is not None and enabled(path))
        ui_state = (tab, stroke, details, selected_targets, path_kinds, curves,
                    self._sampling, self._sample_error)
        if ui_state == self._last_ui_state:
            return
        self._last_ui_state = ui_state
        group = self.infoBoxWindow.group
        self._updating_ui = True
        try:
            self._show_stroke_row(group, layer, active, editable, stroke)
            self._show_path_kind(group, active, path_kinds)
            self._show_curve(group, curves)
            if tab == 'component':
                self._show_component_tab(group.componentTab, layer, component_target, component_specs, names)
            elif tab == 'virtual':
                self._show_virtual_tab(group.virtualTab, editable, virtual_spec)
            elif tab == 'node':
                self._show_node_tab(group.nodeTab, editable, details)
            elif tab == 'profile':
                self._show_profile_tab(group.profileTab, editable, layer, details[0])
            elif tab == 'caps':
                self._show_caps_tab(group.capsTab, bool(details), details)
            else:
                self._show_corner_tab(group.cornerTab, editable, *details)
            self._shown = {name: str(field.getNSTextField().stringValue())
                           for name, field in self._fields.items()}
        finally:
            self._updating_ui = False

    @objc.python_method
    def _show_component_tab(self, panel, layer, target, specs, names):
        self._component_rows.clear()
        outlines = ()
        if target is not None:
            path, index = target
            try:
                defaults = layer_defaults(layer)
                outlines = generated_paths(path, defaults)
            except ValueError:
                pass
        for side in ('left', 'right', 'cap'):
            row = getattr(panel, side)
            spec = next((spec for spec in specs if spec['side'] == side), {})
            name = str(spec.get('name', ''))
            eligible = bool(outlines) and stroke_component_targets(path, outlines, index, side, defaults) is not None
            row.show(bool(eligible or name))
            if not eligible and not name:
                continue
            prefix = '_cap.' if side == 'cap' else '_corner.'
            choices = [''] + sorted(candidate for candidate in names
                                    if eligible and candidate.startswith(prefix))
            if name not in choices:
                choices.append(name)
            settings = _new_component_settings(path, index, side)
            modes = _stroke_component_modes(bool(settings))
            alignment, fit = stroke_component_options(spec or settings, side)
            free = bool(name) and alignment != CUT_ALIGNMENT
            scale = spec.get('scale', (100, 100))
            row.name.setItems([_loc('None', 'なし')] + choices[1:])
            row.name.set(choices.index(name))
            row.snap.setItems([label for _, label in modes])
            row.snap.set(next((i for i, (mode, _) in enumerate(modes) if mode == alignment), 0))
            row.snap.enable(bool(name))
            row.fit.set(fit)
            row.fit.enable(free)  # a part on the cut always joins cleanly
            smooth = flag(spec.get('smooth'))
            row.smooth.set(smooth)
            row.smooth.enable(free)
            for field, value in zip((row.x, row.y), scale):
                field.set('%g' % float(value))
                field.enable(bool(name))
            self._component_rows[side] = (choices, modes, name, alignment, scale, fit, smooth)
        panel.note.set(_loc('No component slots on this node.', 'このノードには部品の取り付け先がありません。')
                       if target else _loc('Select one stroke node.', 'ストロークのノードを1つ選択してください。'))
        panel.note.show(not self._component_rows)

    @objc.python_method
    def _edit_inspector_component(self, side, field, sender):
        if self._updating_ui or self._tab != 'component' or side not in self._component_rows:
            return
        layer = self._layer()
        target = _selected_component_node(layer, set(layer.selection)) if layer is not None else None
        if target is None or (layer, *target) != self._component_selection:
            return
        path, index = target
        choices, modes, name, alignment, scale, fit, smooth = self._component_rows[side]
        if field == 'name':
            choice = sender.get()
            if not 0 <= choice < len(choices) or choices[choice] == name:
                return
            name = choices[choice]
        elif name:
            values = [float(value) for value in scale]
            if field == 'snap':
                choice = sender.get()
                if not 0 <= choice < len(modes) or modes[choice][0] == alignment:
                    return
                alignment = modes[choice][0]
            elif field == 'fit':
                fit = bool(sender.get())
            elif field == 'smooth':
                smooth = bool(sender.get())
            else:
                axis = 0 if field == 'x' else 1
                try:
                    value = float(sender.get().strip().rstrip('%'))
                except ValueError:
                    value = 0
                if not math.isfinite(value) or value == 0:
                    sender.set('%g' % values[axis])
                    return
                if value == values[axis]:
                    return
                values[axis] = value
            scale = values
        settings = {'scale': list(scale), 'alignment': alignment, 'fit': fit, 'smooth': smooth}
        self._menu_callback._set_stroke_component(layer, path, index, side, name, settings)
        self._refresh_ui()

    @objc.python_method
    def _show_path_kind(self, group, active, kinds):
        """Stroke / Fill for the selected paths. No selection, or a mix, selects neither."""
        group.pathKind.enable(bool(active and kinds))
        if active and kinds and all(kinds):
            group.pathKind.set(1)
        elif active and kinds and not any(kinds):
            group.pathKind.set(0)
        else:
            group.pathKind.getNSSegmentedButton().setSelectedSegment_(-1)

    @objc.python_method
    def _show_curve(self, group, curves):
        """The curve type of the target strokes and, for arcs, how full they are."""
        kinds = {curve[0] for curve in curves}
        group.curveType.enable(bool(curves))
        if len(kinds) == 1:
            kind = next(iter(kinds))
            group.curveType.set(0 if kind is None else 1 + CURVE_TYPES.index(kind))
        else:
            group.curveType.getNSSegmentedButton().setSelectedSegment_(-1)
        arcs = [curve for curve in curves if curve[1] is not None]
        for which, field in enumerate((group.arcOuterField, group.arcInnerField)):
            values = [curve[1][which] for curve in arcs]
            field.enable(bool(arcs))
            field.set(('%g' % round(values[0], 2)) if _same(values) else '')
            field.getNSTextField().setTextColor_(
                NSColor.labelColor() if any(curve[2 + which] for curve in arcs)
                else NSColor.secondaryLabelColor())

    @objc.python_method
    def _show_stroke_row(self, group, layer, active, editable, stroke):
        _, _, _, bases, heights, overridden, height_overridden = stroke
        group.enableStroke.enable(layer is not None)
        group.enableStroke.set(0 if active else 1)
        for field in (group.widthField, group.heightField):
            field.enable(editable)
        group.widthField.set(('%g' % bases[0]) if _same(bases) else '')
        group.heightField.set(('%g' % round(heights[0], 2)) if _same(heights) else '')
        group.widthReset.enable(editable)
        group.eyedropper.enable(self._sampling or
                                (active and layer is not None and
                                 any(enabled(path) for path in self._selected_paths(layer))))
        group.eyedropper.getNSButton().setState_(1 if self._sampling else 0)
        group.sampleStatus.set(self._sample_error or _loc(
            'Click the source stroke centerline. Esc cancels.',
            'コピー元の中心線をクリック。Escで中止。'))
        for field, flags in ((group.widthField, overridden),
                             (group.heightField, height_overridden)):
            field.getNSTextField().setTextColor_(
                NSColor.labelColor() if any(flags) else NSColor.secondaryLabelColor())

    @objc.python_method
    def _show_profile_tab(self, tab, editable, layer, ids):
        font = layer.parent.parent if layer is not None else None
        library = profiles(font)
        known = [pid if pid in library else None for pid in ids]
        selected = known[0] if known and len(set(known)) == 1 else ''
        self._profile_ids = fill_popup(tab.popup, sorted_profiles(library), selected,
                                       _loc('None', 'なし'))
        tab.popup.enable(editable)
        tab.edit.enable(font is not None)

    def profileFromInspector_(self, sender):
        index = sender.get()
        if self._updating_ui or not 0 <= index < len(self._profile_ids):
            return
        self._set_profile(self._profile_ids[index])

    def editProfileFromInspector_(self, sender):
        layer = self._layer()
        paths = self._target_paths(layer) if layer is not None else []
        ids = [profile_id(path) for path in paths]
        self._show_profile_editor(ids[0] if ids and len(set(ids)) == 1 else None)

    @objc.python_method
    def _show_profile_editor(self, pid=None):
        if self._profile_editor is None or not self._profile_editor.is_open():
            self._profile_editor = VariableStrokeProfileEditor(self)
        self._profile_editor.open(pid)

    @objc.python_method
    def _set_profile(self, pid):
        """Give the target strokes profile `pid` (None: no profile), in every
        master with the same path, so the masters stay compatible."""
        layer = self._layer()
        if layer is None or not glyph_enabled(layer.parent):
            return
        for path in self._target_paths(layer):
            for other_layer, other in self._virtual_siblings(path):
                if profile_id(other) == pid:
                    continue
                other_layer.beginChanges()
                if pid is None:
                    if PATH_PROFILE_KEY in other.attributes:
                        del other.attributes[PATH_PROFILE_KEY]
                else:
                    other.attributes[PATH_PROFILE_KEY] = pid
                other_layer.endChanges()
                _invalidate(other_layer, [other])
        forget_interpolations()
        self._last_ui_state = None
        self._refresh_ui()
        self._redraw()

    @objc.python_method
    def _show_node_tab(self, tab, editable, details):
        (scales, height_scales, offsets, rotations, rotation_overridden, joins, bevel_angles,
         scales_after, height_scales_after, limits, fold_rounds, shears, handle_shifts,
         corners) = [list(column) for column in zip(*details)] or ([],) * 14
        tab.handleReset.enable(editable and any(handle_shifts))
        tab.join.enable(editable)
        # The angle field: bevels only; empty for the automatic cut (or mixed values).
        bevels = bool(joins) and all(join == 'bevel' for join in joins)
        tab.bevelAngleField.enable(editable and bevels)
        tab.bevelAngleField.set(('%g' % bevel_angles[0])
                                if bevels and _same(bevel_angles) else '')
        # The miter limit: miters only; empty for a plain miter (or mixed values).
        miters = bool(joins) and all(join != 'bevel' for join in joins)
        tab.miterLimitField.enable(editable and miters)
        tab.miterLimitField.set(('%g' % limits[0]) if miters and _same(limits) else '')
        tab.foldRoundField.enable(editable)
        # Unset is the default 100%, shown so the arrow keys step from it.
        rounds = [100.0 if value is None else value for value in fold_rounds]
        tab.foldRoundField.set(('%g' % rounds[0]) if _same(rounds) else '')
        tab.shearField.enable(editable)
        # Unset is 0° (square), shown so the arrow keys step from it.
        leans = [0.0 if value is None else value for value in shears]
        tab.shearField.set(('%g' % leans[0]) if _same(leans) else '')
        # Mixed selection: neither segment.
        tab.join.set(-1 if len(set(joins)) != 1 else 1 if joins[0] == 'bevel' else 0)
        for field in (tab.scaleField, tab.heightScaleField, tab.offsetField, tab.rotationField):
            field.enable(editable)
        tab.scaleField.set(('%g' % scales[0]) if _same(scales) else '')
        tab.heightScaleField.set(('%g' % height_scales[0]) if _same(height_scales) else '')
        tab.offsetField.set(('%g' % offsets[0]) if _same(offsets) else '')
        tab.rotationField.set(('%g' % rotations[0]) if _same(rotations) else '')
        tab.rotationField.getNSTextField().setTextColor_(
            NSColor.labelColor() if any(rotation_overridden) else NSColor.secondaryLabelColor())
        # After a corner: empty where the stroke goes on as before it.
        turning = bool(corners) and all(corners)
        for field, values in ((tab.scaleAfterField, scales_after),
                              (tab.heightScaleAfterField, height_scales_after)):
            field.enable(editable and turning)
            field.set(('%g' % values[0]) if turning and _same(values) else '')
        tab.afterHint.set('' if turning else
                          _loc('After: corner nodes only', '角の後：角のノードのみ'))

    @objc.python_method
    def _show_virtual_tab(self, tab, editable, spec):
        selected = editable and spec is not None
        tab.add.enable(editable)
        tab.add.setTitle(_loc('Cancel', '中止') if self._virtual_adding else _loc('Add', '追加'))
        tab.delete.enable(selected)
        for control in (tab.mode, tab.side, tab.link, tab.direction):
            control.enable(selected)
        tab.message.set(self._virtual_error or
                        (_loc('Click the centerline', '中心線をクリック') if self._virtual_adding
                         else ''))
        if spec is None:
            for field in (tab.angleField, tab.beforeLeft, tab.beforeRight,
                          tab.afterLeft, tab.afterRight):
                field.enable(False)
                field.set('')
            return
        tab.mode.set(VIRTUAL_MODE_NAMES.index(spec['mode']))
        mode = spec['mode']
        tab.beforeLabel.set(_loc('Before', '以前') if mode == 'whole' else
                            _loc('Inside', '区間') if mode == 'section' else
                            _loc('Before', '手前'))
        tab.afterLabel.set(_loc('After', '以降') if mode == 'whole' else _loc('After', '先'))
        if not self._virtual_error and mode == 'whole' and \
                self._virtual_selected and self._virtual_selected[0].closed:
            tab.message.set(_loc('A step on a closed path', '閉じたパスでは段差になります'))
        tab.side.set({'left': 0, 'right': 1, 'both': 2}[spec['side']])
        tab.link.setTitle(_loc('Linked', '左右連動') if spec['linked'] else
                          _loc('Unlinked', '左右別々'))
        tab.link.enable(selected and spec['side'] == 'both')
        tab.direction.set({'normal': 0, 'horizontal': 1, 'vertical': 2,
                           'angle': 3}[spec['direction']])
        tab.angleField.enable(selected and spec['direction'] == 'angle')
        tab.angleField.set('%g' % spec['angle'])
        for end in ('before', 'after'):
            for side in ('left', 'right'):
                field = getattr(tab, end + side.title())
                field.enable(selected and (end == 'before' or
                                           spec['mode'] in ('step', 'whole'))
                             and (spec['side'] == side or spec['side'] == 'both')
                             and (not spec['linked'] or side == 'left'
                                  or spec['side'] != 'both'))
                field.set('%g' % spec[end][side])

    @objc.python_method
    def _show_caps_tab(self, tab, open_paths, details):
        tab.curveHint.show(any(item[4] or item[5] for item in details))
        for index, (control, field, mode) in enumerate((
                (tab.startCap, tab.startAngle, tab.startCurveMode),
                (tab.endCap, tab.endAngle, tab.endCurveMode))):
            styles = {'flat' if item[index] == 'curve' else item[index]
                      for item in details}
            angles = [item[2 + index] for item in details]
            control.enable(open_paths)
            if len(styles) == 1 and next(iter(styles)) in CAP_VALUES:
                control.set(CAP_VALUES.index(next(iter(styles))))
            else:
                control.getNSSegmentedButton().setSelectedSegment_(-1)  # mixed or none
            field.enable(open_paths)
            field.set(('%g' % angles[0]) if _same(angles) else '')
            field.getNSTextField().setTextColor_(
                NSColor.labelColor() if 'angle' in styles else NSColor.secondaryLabelColor())
            eligible = [item for item in details
                        if item[index] not in ('round', 'ellipse')]
            mode.enable(bool(eligible))
            states = [item[4 + index] for item in eligible]
            if states and all(state == states[0] for state in states):
                mode.set(1 if states[0] else 0)
            else:
                mode.getNSSegmentedButton().setSelectedSegment_(-1)
        for k, name in enumerate(TANGENT_FIELDS):
            at_end = TANGENT_FIELDS[name][0]
            eligible = [item for item in details
                        if item[1 if at_end else 0] not in ('round', 'ellipse')]
            values = [item[6 + k] for item in eligible]
            field = getattr(tab, name)
            field.enable(bool(eligible))
            field.set(('%g' % values[0]) if values and _same(values) and
                      values[0] is not None else '')

    @objc.python_method
    def _show_corner_tab(self, tab, editable, details, cap_mode, crossings=(None,)):
        states = [item[0] for item in details]
        values = [dict(item[1]) for item in details]
        has_nodes = bool(details)
        tab.toggle.enable(editable and has_nodes)
        if states and all(states):
            tab.toggle.set(0)
        elif states and not any(states):
            tab.toggle.set(1)
        else:
            tab.toggle.getNSSegmentedButton().setSelectedSegment_(-1)
        tab.sides.set(_loc('L / R', '左 / 右') if cap_mode else _loc('Out / In', '外 / 内'))
        color = NSColor.labelColor() if any(states) else NSColor.secondaryLabelColor()
        for field, key in ((tab.outerField, 'outer'), (tab.innerField, 'inner'),
                           (tab.tensionField, 'tension'),
                           (tab.innerTensionField, 'inner_tension'),
                           (tab.ratioField, 'ratio'), (tab.innerRatioField, 'inner_ratio')):
            shown = [v[key] for v in values if v]
            if not shown:  # all off: show what switching on would give
                shown = [{'outer': DEFAULT_CORNER_RADIUS, 'inner': DEFAULT_CORNER_RADIUS,
                          'tension': 100.0, 'inner_tension': 100.0,
                          'ratio': 100.0, 'inner_ratio': 100.0}[key]] if has_nodes else []
            field.enable(editable)
            field.set(('%g' % round(shown[0], 2)) if _same(shown) else '')
            field.getNSTextField().setTextColor_(color)
        for index, button, field in ((0, tab.radiusLink, tab.innerField),
                                     (1, tab.tensionLink, tab.innerTensionField),
                                     (2, tab.ratioLink, tab.innerRatioField)):
            linked = has_nodes and all(item[2 + index] for item in details)
            button.enable(editable and has_nodes)
            button.getNSButton().setImage_(_link_icon(linked))
            button.getNSButton().setToolTip_(
                _loc('Linked; click to separate values', '連動中。クリックで独立') if linked else
                _loc('Independent; click to link values', '独立中。クリックで連動'))
            field.enable(editable and not linked)
        values = [dict(item) for item in crossings[1:] if item]
        values = values[0] if values else None
        for field, key in ((tab.holeBeforeField, 'before'), (tab.holeAfterField, 'after'),
                           (tab.holeTensionField, 'tension')):
            field.enable(editable and values is not None)
            shown = None if values is None else values.get(key, values.get('radius')
                                                            if key != 'tension' else 100.0)
            field.set('%g' % round(shown, 1) if shown is not None else '')
        tab.holeHint.set(
            _loc('Drag the diamonds along the edges; click the hole to switch it off',
                 '菱形を辺に沿ってドラッグ、穴をクリックでオフ') if values is not None else
            _loc('Click a highlighted hole to join and round it',
                 'ハイライトされた穴をクリックで合成して角丸'))

    def pathKindFromInspector_(self, sender):
        if self._updating_ui:
            return
        choice = sender.get()
        if choice not in (0, 1):
            return
        layer = self._layer()
        if layer is None or not glyph_enabled(layer.parent):
            return
        plain = choice == 1
        changed = False
        for path in self._selected_paths(layer):
            for other_layer, other in self._virtual_siblings(path):
                other_layer.beginChanges()
                try:
                    did = set_plain_fill(other, plain)
                finally:
                    other_layer.endChanges()
                if not did:
                    continue
                _invalidate(other_layer, [other])
                changed = True
        if not changed:
            return
        forget_interpolations()
        self._last_ui_state = None
        self._refresh_ui()
        self._redraw()

    def curveFromInspector_(self, sender):
        """Draw the target strokes with the default, pen or arc curves, in every
        master with the same path."""
        if self._updating_ui or sender.get() not in (0, 1, 2):
            return
        kind = ((None,) + CURVE_TYPES)[sender.get()]
        for path in self._edit_paths(self._layer()):
            for other_layer, other in self._virtual_siblings(path):
                other_layer.beginChanges()
                try:
                    changed = set_curve(other, kind)
                finally:
                    other_layer.endChanges()
                if changed:
                    _invalidate(other_layer, [other])
        forget_interpolations()
        self._last_ui_state = None
        self._refresh_ui()
        self._redraw()

    def toggleStroke_(self, sender):
        layer = self._layer()
        if layer is None:
            return
        paths = self._target_paths(layer)
        self._set_enabled(paths, not glyph_enabled(layer.parent))

    def toggleFromInspector_(self, sender):
        if self._updating_ui:
            return
        layer = self._layer()
        if layer is not None:
            self._set_enabled(self._target_paths(layer), sender.get() == 0)

    @objc.python_method
    def _set_enabled(self, paths, state):
        layer = self._layer()
        if layer is None:
            return
        # The switch applies to the whole glyph. Path selection only controls
        # which widths and caps are edited after the glyph is enabled.
        layer.beginChanges()
        try:
            set_glyph_enabled(layer.parent, state)
        finally:
            layer.endChanges()
        for glyph_layer in layer.parent.layers:
            _invalidate(glyph_layer)
        if state:
            _ensure_export_filter(layer.parent.parent)
        self._refresh_ui()
        Glyphs.redraw()

    def sampleFromInspector_(self, sender):
        if self._sampling:
            self._sampling = False
            self._sample_targets = ()
            self._sample_error = ''
        else:
            layer = self._layer()
            targets = [path for path in self._selected_paths(layer)
                       if enabled(path)] if layer is not None else []
            if not targets:
                self._sample_error = _loc('Select destination path nodes first',
                                          '先にコピー先パスのノードを選択してください')
                self._last_ui_state = None
                self._refresh_ui()
                return
            self._virtual_adding = False
            self._virtual_error = ''
            self._sampling = True
            self._sample_targets = tuple(targets)
            self._sample_error = ''
        self._show_tab(self._tab)
        self._last_ui_state = None
        self._refresh_ui()
        self._redraw()

    @objc.python_method
    def _sample_at(self, layer, point, strokes, defaults, threshold):
        candidates = []
        for path, _ in strokes:
            if any(path == target for target in self._sample_targets):
                continue
            try:
                nearest = self._nearest_virtual_position(path, point, defaults)
            except ValueError:
                continue
            if nearest is not None and nearest[0] <= threshold:
                candidates.append((nearest[0], path))
        if not candidates:
            self._sample_error = _loc('Click another stroke centerline',
                                      '別のストロークの中心線をクリックしてください')
            self._last_ui_state = None
            self._refresh_ui()
            return False
        source = min(candidates, key=lambda item: item[0])[1]
        targets = [path for path in self._sample_targets
                   if any(path == current for current in layer.paths)]
        changed = []
        layer.beginChanges()
        try:
            for target in targets:
                if copy_stroke_settings(source, target):
                    changed.append(target)
        finally:
            layer.endChanges()
        if not changed:
            self._sample_error = _loc('The destination path cannot use these settings',
                                      'コピー先のパスへ設定を適用できません')
            self._last_ui_state = None
            self._refresh_ui()
            return False
        _invalidate(layer, changed)
        self._sampling = False
        self._sample_targets = ()
        self._sample_error = ''
        self._show_tab(self._tab)
        self._last_ui_state = None
        self._refresh_ui()
        self._redraw()
        return True

    @objc.python_method
    def _set_cap(self, side, style):
        layer = self._layer()
        if layer is None:
            return
        key = CAP_START_KEY if side == 'start' else CAP_END_KEY
        curve_key = CAP_START_CURVE_ON_KEY if side == 'start' else CAP_END_CURVE_ON_KEY
        layer.beginChanges()
        changed = []
        try:
            for path in self._target_paths(layer):
                if enabled(path) and glyph_enabled(layer.parent) and not path.closed:
                    if path.attributes.get(key) == 'curve':
                        path.attributes[curve_key] = True
                    path.attributes[key] = style
                    changed.append(path)
        finally:
            layer.endChanges()
        _invalidate(layer, changed)
        self._refresh_ui()
        self._redraw()

    def startCapFromInspector_(self, sender):
        if not self._updating_ui and 0 <= sender.get() < len(CAP_VALUES):
            self._set_cap('start', CAP_VALUES[sender.get()])

    def endCapFromInspector_(self, sender):
        if not self._updating_ui and 0 <= sender.get() < len(CAP_VALUES):
            self._set_cap('end', CAP_VALUES[sender.get()])

    @objc.python_method
    def _set_curve_cap(self, side, on):
        layer = self._layer()
        if layer is None:
            return
        style_key = CAP_START_KEY if side == 'start' else CAP_END_KEY
        mode_key = CAP_START_CURVE_ON_KEY if side == 'start' else CAP_END_CURVE_ON_KEY
        changed = []
        layer.beginChanges()
        try:
            for path in self._edit_paths(layer):
                if path.closed or path.attributes.get(style_key) in ('round', 'ellipse'):
                    continue
                if path.attributes.get(style_key) == 'curve':
                    path.attributes[style_key] = 'flat'
                path.attributes[mode_key] = bool(on)
                changed.append(path)
        finally:
            layer.endChanges()
        _invalidate(layer, changed)
        self._last_ui_state = None
        self._refresh_ui()
        self._redraw()

    def startCurveModeFromInspector_(self, sender):
        if not self._updating_ui and sender.get() in (0, 1):
            self._set_curve_cap('start', sender.get() == 1)

    def endCurveModeFromInspector_(self, sender):
        if not self._updating_ui and sender.get() in (0, 1):
            self._set_curve_cap('end', sender.get() == 1)

    @objc.python_method
    def _edit_paths(self, layer):
        if layer is None or not glyph_enabled(layer.parent):
            return []
        return [path for path in self._target_paths(layer) if enabled(path)]

    @objc.python_method
    def _field_targets(self, name, layer):
        """(paths, nodes) a field edits: widths/heights and cut angles act on the
        target paths, node % and position on the selected nodes (all if none)."""
        paths = self._edit_paths(layer)
        if name in HOLE_FIELDS:
            return [path for path in paths if path == self._hole_path], []
        if name in ARC_FIELDS:
            return [path for path in paths if arc_of(path) is not None], []
        if name in ('startAngle', 'endAngle') or name in TANGENT_FIELDS:
            return [path for path in paths if not path.closed], []
        if name in NODE_FIELDS:
            return paths, (self._target_nodes(layer, paths) if paths else [])
        return paths, []

    @objc.python_method
    def _apply_field(self, name, value, paths, nodes):
        _apply_field(name, value, paths, nodes)

    @objc.python_method
    def _quietly(self, layer, action):
        """Run `action` without recording undo (live preview while typing)."""
        try:
            manager = layer.parent.undoManager()
        except Exception:
            manager = None
        if manager is not None:
            manager.disableUndoRegistration()
        try:
            action()
        finally:
            if manager is not None:
                manager.enableUndoRegistration()

    @objc.python_method
    def _field_edit(self, name, text, commit):
        """Typing previews the value live without undo; committing restores the
        pre-edit state and applies the final value once, as one undo step."""
        if self._updating_ui:
            return
        if name.startswith('virtual'):
            self._virtual_field_edit(name, text, commit)
            return
        layer = self._layer()
        live = self._live
        if live is not None and (live['name'] != name or live['layer'] != layer):
            self._quietly(live['layer'], lambda: _restore(live['snapshot']))
            _invalidate(live['layer'], live['paths'])
            self._live = live = None
        paths, nodes = self._field_targets(name, layer)
        value = _parse_field(name, text)
        clear_scale = name in ('scale', 'heightScale', 'bevelAngle', 'miterLimit',
                               'foldRound', 'shear') + \
            tuple(AFTER_FIELDS) + tuple(TANGENT_FIELDS) + tuple(ARC_FIELDS) and not str(text).strip()
        if not paths or (name in NODE_FIELDS and not nodes):
            return
        if commit and str(text) == self._shown.get(name):
            # Only focused (clicked in, tabbed through, Return) or typed back to the
            # shown value: nothing changes, e.g. an angle field must not switch the
            # cap to an angle cut just because the cursor passed through it.
            if live is not None:
                self._quietly(layer, lambda: _restore(live['snapshot']))
                self._live = None
                _invalidate(layer, paths)
                self._redraw()
            return
        if not commit:
            if live is None:
                live = self._live = {'name': name, 'layer': layer, 'paths': paths,
                                     'snapshot': _snapshot(paths)}

            def preview():
                _restore(live['snapshot'])  # half-typed text shows the original
                if value is not None or clear_scale:
                    _apply_field(name, value, paths, nodes)
            self._quietly(layer, preview)
            _invalidate(layer, paths)
            self._redraw()
            return
        if live is not None:
            self._quietly(layer, lambda: _restore(live['snapshot']))
            self._live = None
        if (value is not None or clear_scale) and not _field_is(name, value, paths, nodes):
            layer.beginChanges()
            try:
                _apply_field(name, value, paths, nodes)
            finally:
                layer.endChanges()
        _invalidate(layer, paths)
        self._last_ui_state = None
        self._refresh_ui()
        self._redraw()

    @objc.python_method
    def _virtual_field_edit(self, name, text, commit):
        path, spec = self._virtual_current()
        if spec is None:
            return
        layer = path.parent
        value = _parse_field(name, text)
        live = self._live
        if live is not None and (live['name'] != name or live['layer'] != layer):
            self._quietly(live['layer'], lambda: _restore(live['snapshot']))
            _invalidate(live['layer'], live['paths'])
            self._live = live = None
        if commit and str(text) == self._shown.get(name):
            if live is not None:
                self._quietly(layer, lambda: _restore(live['snapshot']))
                self._live = None
                _invalidate(layer, [path])
                self._redraw()
            return

        def apply():
            current = next((item for item in virtual_nodes(path)
                            if item['id'] == spec['id']), None)
            if current is None:
                return False
            changed = dict(current)
            if name == 'virtualAngle':
                changed['angle'] = value
                if _virtual_section_angle(changed, self._virtual_tangent(path, changed)) is None:
                    self._virtual_error = _loc('Direction nearly follows the stroke',
                                                '方向が中心線に近すぎます')
                    return False
            else:
                end = 'before' if 'Before' in name else 'after'
                side = 'left' if name.endswith('Left') else 'right'
                changed[end] = dict(changed[end])
                changed[end][side] = value
                if changed['side'] == 'both' and changed['linked']:
                    changed[end]['left'] = changed[end]['right'] = value
                if changed['mode'] in ('continuous', 'section'):
                    changed['after'] = dict(changed['before'])
            return self._virtual_change(path, changed)

        if not commit:
            if live is None:
                live = self._live = {'name': name, 'layer': layer, 'paths': [path],
                                     'snapshot': _snapshot([path])}
            def preview():
                _restore(live['snapshot'])
                if value is not None:
                    apply()
            self._quietly(layer, preview)
            _invalidate(layer, [path])
            self._redraw()
            return
        if live is not None:
            self._quietly(layer, lambda: _restore(live['snapshot']))
            self._live = None
        if value is not None:
            layer.beginChanges()
            try:
                apply()
            finally:
                layer.endChanges()
        _invalidate(layer, [path])
        self._last_ui_state = None
        self._refresh_ui()
        self._redraw()

    def joinFromInspector_(self, sender):
        """Miter or bevel the corners of the selected nodes (all nodes if none)."""
        if self._updating_ui or sender.get() not in (0, 1):
            return
        bevel = sender.get() == 1
        layer = self._layer()
        paths = self._edit_paths(layer)
        nodes = self._target_nodes(layer, paths) if paths else []
        if not nodes:
            return
        layer.beginChanges()
        try:
            for node in nodes:
                if bevel:
                    node.userData[JOIN_KEY] = 'bevel'
                elif node.userData.get(JOIN_KEY) is not None:
                    del node.userData[JOIN_KEY]
            if bevel:
                note_corner(paths[0], GLYPH_BEVELS_KEY)
        finally:
            layer.endChanges()
        _invalidate(layer, paths)
        self._last_ui_state = None
        self._refresh_ui()
        self._redraw()

    def cornerToggleFromInspector_(self, sender):
        """Switch the live corner of the selected nodes (all nodes if none) on/off.
        Switching off keeps the values, so switching back restores the shape."""
        if self._updating_ui:
            return
        state = sender.get() == 0
        layer = self._layer()
        paths = self._edit_paths(layer)
        nodes = self._target_nodes(layer, paths) if paths else []
        if not nodes:
            return
        layer.beginChanges()
        try:
            for node in nodes:
                node.userData[CORNER_ON_KEY] = state
                if state and node.userData.get(CORNER_KEY) is None:
                    node.userData[CORNER_KEY] = DEFAULT_CORNER_RADIUS
            if state:
                note_corner(paths[0])
        finally:
            layer.endChanges()
        _invalidate(layer, paths)
        self._last_ui_state = None
        self._refresh_ui()
        self._redraw()

    @objc.python_method
    def _toggle_corner_link(self, kind):
        if self._updating_ui:
            return
        layer = self._layer()
        paths = self._edit_paths(layer)
        nodes = self._target_nodes(layer, paths) if paths else []
        if not nodes:
            return
        linked = not all(corner_linked(node, kind) for node in nodes)
        layer.beginChanges()
        try:
            for node in nodes:
                set_corner_linked(node, kind, linked)
        finally:
            layer.endChanges()
        _invalidate(layer, paths)
        self._last_ui_state = None
        self._refresh_ui()
        self._redraw()

    def radiusLinkFromInspector_(self, sender):
        self._toggle_corner_link('radius')

    def tensionLinkFromInspector_(self, sender):
        self._toggle_corner_link('tension')

    def ratioLinkFromInspector_(self, sender):
        self._toggle_corner_link('ratio')

    def resetSettings_(self, sender):
        """Window menu: the glyphs selected now, on the current master."""
        self.openReset_(None)

    @objc.python_method
    def openReset_(self, glyphs):
        if self._reset_window is None:
            self._reset_window = VariableStrokeReset(self)
        self._reset_window.open(_reset_layers())

    def resetWidthFromInspector_(self, sender):
        """Drop the path's own width/height so it follows the master default again."""
        layer = self._layer()
        paths = self._edit_paths(layer)
        if not paths:
            return
        layer.beginChanges()
        try:
            reset_width_overrides([layer], paths)
        finally:
            layer.endChanges()
        _invalidate(layer, paths)
        self._last_ui_state = None
        self._refresh_ui()
        self._redraw()

    def resetOutlineHandlesFromInspector_(self, sender):
        """Drop Shift-drags of the selected nodes' outline corners, curves, and caps."""
        layer = self._layer()
        paths = self._edit_paths(layer)
        selected = set(layer.selection) if layer is not None else set()
        targets = [(path, node) for path in paths for node in path.nodes
                   if node.type != OFFCURVE and node in selected and
                   (_outline_handles_shifted(node.userData) or
                    _cap_handles_shifted(path, node))]
        if not targets:
            return
        layer.beginChanges()
        try:
            for path, node in targets:
                _clear_outline_handles(node)
                _clear_cap_handles(path, node)
        finally:
            layer.endChanges()
        _invalidate(layer, paths)
        self._last_ui_state = None
        self._refresh_ui()
        self._redraw()

    @objc.python_method
    def _strokes(self, layer):
        """(defaults, [(path, path_nodes)]) of the layer's editable strokes: each
        node is read once for all handles of a redraw or a click."""
        if layer is None or not glyph_enabled(getattr(layer, 'parent', None)):
            return None, []
        return layer_defaults(layer), [(path, path_nodes(path)) for path in layer.paths
                                       if enabled(path) and not generated(path)]

    @objc.python_method
    def _node_tangent(self, items, closed, index):
        """Direction of the centerline through a node, from its own handles/neighbours."""
        count = len(items)
        here = items[index][2]

        def neighbour(step):
            i = index
            for _ in range(count-1):
                i += step
                if not closed and not 0 <= i < count:
                    return None
                other = items[i % count][2]
                if length(sub(other, here)) > 1e-6:
                    return other
            return None

        before, after = neighbour(-1), neighbour(1)
        directions = [unit(sub(here, before)) if before else None,
                      unit(sub(after, here)) if after else None]
        directions = [d for d in directions if d]
        if not directions:
            return (1.0, 0.0)
        return unit(add(directions[0], directions[-1])) if len(directions) == 2 and \
            length(add(directions[0], directions[-1])) > 1e-6 else directions[-1]

    @objc.python_method
    def _handles(self, strokes, defaults):
        """Width handles where the outline really passes each centerline node:
        across the stroke on smooth nodes, on the miter / inner corner at corners."""
        for path, items in strokes:
            ellipse_ends = set(ellipse_cap_nodes(path, items))
            on_curve = {node: point for node, kind, point, _ in items if kind != OFFCURVE}
            if ellipse_ends and len(ellipse_ends) == len(on_curve):
                continue
            try:
                edges = edges_for_path(path, defaults, items)
            except ValueError:
                continue
            for node, pair in edges:
                if node in ellipse_ends:
                    continue
                yield path, node, on_curve[node], pair

    @objc.python_method
    def _after_handles(self, strokes, defaults, selected):
        """[(path, handle, left, right)] for the stroke's size after each
        corner that has handles for it (see after_handles), drawn a little along the way it goes on so
        they stand apart from the node's own width handles."""
        shift = 10.0 / self._scale()
        result = []
        for path, items in strokes:
            try:
                handles = after_handles(path, defaults, items, selected)
            except ValueError:
                continue
            for handle in handles:
                along = mul(unit(handle['tangent']), shift)
                result.append((path, handle, add(handle['left'], along),
                               add(handle['right'], along)))
        return result

    @objc.python_method
    def _corner_handles(self, strokes, defaults):
        """[(path, widget)] for every rounded outline corner of nodes whose live
        corner is on (widget: see corner_widgets)."""
        result = []
        for path, items in strokes:
            if has_live_corners(items):
                result.extend((path, widget) for widget in corner_widgets(path, defaults, items))
        return result

    @objc.python_method
    def _corner_parts(self, strokes, defaults, selected):
        """Draggable corner handles: (kind, path, widget, position). The radius handle
        (arc midpoint) is always shown; the ratio handles (arc ends) and tension
        handle (on the corner diagonal) only for selected nodes."""
        parts = []
        for path, widget in self._corner_handles(strokes, defaults):
            parts.append(('radius', path, widget, widget['middle']))
            if widget['node'] not in selected:
                continue
            parts.append(('ratio1', path, widget, widget['p1']))
            parts.append(('ratio2', path, widget, widget['p2']))
            chord_middle = ((widget['p1'][0] + widget['p2'][0]) / 2,
                            (widget['p1'][1] + widget['p2'][1]) / 2)
            diagonal = unit(sub(widget['corner'], chord_middle))
            reach = 24 / self._scale()
            position = add(widget['middle'], (diagonal[0] * reach,
                                               diagonal[1] * reach))
            parts.append(('tension', path, dict(widget, tension_origin=position), position))
        return parts

    @objc.python_method
    def _selected_nibs(self, strokes, defaults, selected):
        """Selected nibs; only ellipse caps receive the full preview."""
        if not selected:
            return
        for path, items in strokes:
            owners = set(selected_nib_nodes(path, selected, items))
            if not owners:
                continue
            ellipse_ends = set(ellipse_cap_nodes(path, items))
            base_w = stroke_width(path, defaults)
            base_h = stroke_height(path, defaults)
            factors = profile_node_factors(path, items)
            for index, (node, _, point, data) in enumerate(items):
                if node not in owners:
                    continue
                nib = nib_of(data, base_w, base_h, defaults.nib_angle)
                factor = factors.get(index, 1.0)
                nib = (nib[0]*factor, nib[1]*factor) + tuple(nib[2:])
                tangent = self._node_tangent(items, path.closed, index)
                ellipse_end = node in ellipse_ends
                left, right = (ellipse_nib_edges if ellipse_end else nib_edges)(
                    point, tangent, nib)
                middle = ((left[0] + right[0]) / 2.0,
                          (left[1] + right[1]) / 2.0)
                yield path, node, middle, nib, ellipse_end

    @objc.python_method
    def _angle_handles(self, previews):
        """Angle knobs for every selected stroke node."""
        reach = 18.0 / self._scale()
        for path, node, middle, nib, ellipse_end in previews:
            degrees = nib[3]
            if node == getattr(self, '_angle_visual_node', None) and abs(
                    (self._angle_visual_angle - degrees + 90.0) % 180.0 - 90.0) < 0.11:
                degrees = self._angle_visual_angle
            angle = math.radians(degrees)
            direction = (math.cos(angle), math.sin(angle))
            tip = add(middle, (direction[0] * nib[0]/2.0,
                               direction[1] * nib[0]/2.0))
            knob = add(tip, (direction[0] * reach, direction[1] * reach))
            yield path, node, middle, tip, knob, ellipse_end

    @objc.python_method
    def _nib_size_handles(self, previews):
        """Width and height knobs on the selected node's nib ellipse."""
        for path, node, middle, nib, _ in previews:
            angle = math.radians(nib[3])
            u = (math.cos(angle), math.sin(angle))
            v = (-u[1], u[0])
            for axis, direction, diameter in (('width', u, nib[0]),
                                               ('height', v, nib[1])):
                tip = add(middle, (direction[0]*diameter/2.0,
                                   direction[1]*diameter/2.0))
                yield axis, path, node, middle, direction, tip

    @objc.python_method
    def _curve_cap_handles(self, strokes, defaults):
        for path, items in strokes:
            for at_end in (False, True):
                try:
                    widget = cap_curve_widget(path, at_end, defaults, items)
                except ValueError:
                    continue
                if widget is not None:
                    yield path, widget

    @objc.python_method
    def _cap_free_handles(self, strokes, defaults, selected):
        """(path, widget) for cap-corner controls that are not already a node's
        outline handle: the far handle of a curve running into the cap, as at
        the end of an open stroke. Shown with the end node or the node before
        it selected, and dragged freely (see cap handles)."""
        if not selected:
            return []
        result = []
        for path, items in strokes:
            if path.closed:
                continue
            on_curve = [node for node, kind, _, _ in items if kind != OFFCURVE]
            if len(on_curve) < 2:
                continue
            ends = set()
            if on_curve[0] in selected or on_curve[1] in selected:
                ends.add(False)
            if on_curve[-1] in selected or on_curve[-2] in selected:
                ends.add(True)
            if not ends:
                continue
            try:
                widgets = cap_tangent_controls(path, defaults, items)
                beziers = corner_bezier_controls(path, defaults, items)
            except ValueError:
                continue
            for widget in widgets:
                if widget['at_end'] not in ends:
                    continue
                if any(length(sub(widget['control'], other['control'])) < 1e-3
                       for other in beziers):
                    continue
                result.append((path, widget))
        return result

    @objc.python_method
    def _cap_tangent_handles(self, strokes, defaults, selected):
        """(path, widget) for the handles by which the outline leaves the cap
        corners: on the caps tab, at the selected end nodes only."""
        if self._tab != 'caps' or not selected:
            return
        for path, items in strokes:
            if path.closed:
                continue
            try:
                widgets = cap_tangent_controls(path, defaults, items)
            except ValueError:
                continue
            for widget in widgets:
                if widget['node'] in selected:
                    yield path, widget

    @objc.python_method
    def _corner_bezier_handles(self, strokes, defaults, selected):
        for path, items in strokes:
            if not any(node in selected and data is not None and
                       (CORNER_OFFSET_LEFT_KEY in data or CORNER_OFFSET_RIGHT_KEY in data)
                       for node, _, _, data in items):
                continue
            for widget in corner_bezier_controls(path, defaults, items):
                node = widget['node']
                if node not in selected:
                    continue
                key = CORNER_OFFSET_LEFT_KEY if widget['side'] == 'left' else CORNER_OFFSET_RIGHT_KEY
                if key in node.userData:
                    yield path, widget

    @objc.python_method
    @_timed('draw handles (foreground)')
    def foreground(self, layer):
        if layer is None:
            return
        if PROFILE.enabled and getattr(self, '_drag_handled', None) is not None:
            PROFILE.add('gap: event handled -> handles drawn', time.perf_counter() -
                        self._drag_handled)
            self._drag_handled = None
        try:
            self._draw_handles(layer)
        finally:
            if PROFILE.enabled:
                self._handles_drawn = time.perf_counter()

    @objc.python_method
    def _holes(self, strokes, defaults):
        """[(path, hole widget)] for the holes at the strokes' own crossings."""
        result = []
        for path, items in strokes:
            try:
                result.extend((path, hole) for hole in
                              crossing_hole_widgets(path, defaults, items))
            except ValueError:
                continue
        return result

    @objc.python_method
    def _draw_holes(self, strokes, defaults, scale):
        # Joined holes green with a radius handle at each rounded corner, the
        # others orange with a dashed edge: a click on one switches it.
        radius = 4.0 / scale
        for path, hole in self._holes(strokes, defaults):
            shape = NSBezierPath.bezierPath()
            points = hole['points']
            shape.moveToPoint_(points[0])
            for point in points[1:]:
                shape.lineToPoint_(point)
            shape.closePath()
            color = _corner_color('inner' if hole['on'] else 'outer')
            selected = path == self._hole_path and hole['corners'] == _SELECTED_HOLE[0]
            color.colorWithAlphaComponent_(0.22 if hole['on'] else 0.14).set()
            shape.fill()
            color.colorWithAlphaComponent_(0.8).set()
            shape.setLineWidth_((2.0 if selected else 1.0) / scale)
            if not hole['on']:
                shape.setLineDash_count_phase_([4.0 / scale, 3.0 / scale], 2, 0.0)
            shape.stroke()
            if not hole['on']:
                continue
            color.set()
            small = 3.0 / scale
            for corner in hole['rounded']:
                line = NSBezierPath.bezierPath()
                line.moveToPoint_(corner['corner'])
                line.lineToPoint_(corner['middle'])
                line.setLineWidth_(1.0 / scale)
                color.colorWithAlphaComponent_(0.6).set()
                line.stroke()
                color.set()
                for x, y in (corner['start'], corner['end']):  # diamonds: the ends
                    diamond = NSBezierPath.bezierPath()
                    diamond.moveToPoint_((x, y-small*1.3))
                    diamond.lineToPoint_((x+small*1.3, y))
                    diamond.lineToPoint_((x, y+small*1.3))
                    diamond.lineToPoint_((x-small*1.3, y))
                    diamond.closePath()
                    diamond.fill()
                x, y = corner['middle']  # square: the strength
                NSBezierPath.bezierPathWithRect_(((x-small, y-small), (small*2, small*2))).fill()

    @objc.python_method
    def _hole_handle_at(self, layer, point, strokes, defaults, threshold):
        """Start dragging an end (diamond) or the strength (square) of a joined
        hole's rounding under `point`."""
        for path, hole in self._holes(strokes, defaults):
            if not hole['on']:
                continue
            for corner in hole['rounded']:
                # Ends slide along their edge, away from the corner to lengthen.
                spots = (('before', corner['start'], (-corner['in'][0], -corner['in'][1])),
                         ('after', corner['end'], corner['out']),
                         ('tension', corner['middle'], None))
                for key, spot, away in spots:
                    if length(sub(point, spot)) > threshold:
                        continue
                    self._select_hole(path, hole['corners'])
                    layer.beginChanges()
                    toward = sub(corner['middle'], corner['corner'])
                    self._drag = {'kind': 'hole', 'key': key, 'layer': layer, 'path': path,
                                  'corners': hole['corners'], 'rounded': corner,
                                  'start': point, 'away': away,
                                  'initial': corner[key] if key != 'tension'
                                  else corner['tension'],
                                  'depth': max(length(toward), 1.0),
                                  'toward': unit(toward) if length(toward) > 1e-6
                                  else (0.0, 0.0)}
                    return True
        return False

        return False

        return False

    @objc.python_method
    def _select_hole(self, path, corners):
        self._hole_path = path
        _SELECTED_HOLE[0] = corners
        self._last_ui_state = None
        self._refresh_ui()

    @objc.python_method
    def _toggle_hole_at(self, layer, point, strokes, defaults):
        """Join and round the hole under `point`, or leave it again, in every
        master with the same path; False when no hole is there."""
        hit = next(((path, hole) for path, hole in self._holes(strokes, defaults)
                    if _inside(hole['points'], point)), None)
        if hit is None:
            return False
        path, hole = hit
        state = not hole['on']
        siblings = self._virtual_siblings(path)
        for other_layer, _ in siblings:
            other_layer.beginChanges()
        try:
            for other_layer, other in siblings:
                set_crossing_hole(other, hole['corners'], state)
                _invalidate(other_layer, [other])
        finally:
            for other_layer, _ in reversed(siblings):
                other_layer.endChanges()
        if state:
            self._select_hole(path, hole['corners'])
        elif path == self._hole_path and hole['corners'] == _SELECTED_HOLE[0]:
            self._select_hole(None, None)
        self._last_ui_state = None
        self._refresh_ui()
        self._redraw()
        return True

    @objc.python_method
    def _draw_handles(self, layer):
        # Glyphs keeps its nodes and the prepared outline visible during a move.
        # Extra stroke handles are only useful again once the mouse is released.
        if self._moving_nodes:
            return
        scale = self._scale()
        radius = 4.0 / scale
        small = 3.0 / scale
        defaults, strokes = self._strokes(layer)
        if not strokes:
            return
        if self._tab == 'corner':
            self._draw_holes(strokes, defaults, scale)
        self._draw_virtual_handles(strokes, defaults, scale)
        self._draw_curve_caps(strokes, defaults, scale)
        selected = set(layer.selection)
        handles = list(self._handles(strokes, defaults))
        tangent_handles = list(self._cap_tangent_handles(strokes, defaults, selected))
        bezier_handles = [(path, widget) for path, widget in
                          self._corner_bezier_handles(strokes, defaults, selected)
                          if not any(length(sub(widget['control'], other['control'])) < 1e-3
                                     for _, other in tangent_handles)]
        free_handles = [(path, widget) for path, widget in
                        self._cap_free_handles(strokes, defaults, selected)
                        if not any(length(sub(widget['control'], other['control'])) < 1e-3
                                   for _, other in tangent_handles)]
        selected_nibs = list(self._selected_nibs(strokes, defaults, selected))
        previews = [item for item in selected_nibs if item[4]]
        for kind, _, widget, position in self._corner_parts(strokes, defaults, selected):
            color = _corner_color(widget['which'])
            line = NSBezierPath.bezierPath()
            if kind == 'radius':
                line.moveToPoint_(widget['corner'])
                line.lineToPoint_(position)
            elif kind == 'tension':
                line.moveToPoint_(widget['middle'])
                line.lineToPoint_(position)
            line.setLineWidth_(1.0 / scale)
            color.colorWithAlphaComponent_(0.6).set()
            line.stroke()
            color.set()
            x, y = position
            if kind == 'radius':
                ring = NSBezierPath.bezierPathWithOvalInRect_(((x-radius, y-radius), (radius*2, radius*2)))
                ring.setLineWidth_(1.5 / scale)
                ring.stroke()
                NSBezierPath.bezierPathWithOvalInRect_(
                    ((x-radius/2.5, y-radius/2.5), (radius/1.25, radius/1.25))).fill()
            elif kind.startswith('ratio'):  # diamond
                diamond = NSBezierPath.bezierPath()
                diamond.moveToPoint_((x, y-small*1.3))
                diamond.lineToPoint_((x+small*1.3, y))
                diamond.lineToPoint_((x, y+small*1.3))
                diamond.lineToPoint_((x-small*1.3, y))
                diamond.closePath()
                diamond.fill()
            else:  # square
                NSBezierPath.bezierPathWithRect_(((x-small, y-small), (small*2, small*2))).fill()
        color = NSColor.colorWithCalibratedRed_green_blue_alpha_(0.02, 0.36, 0.81, 1.0)
        for _, _, center, (left, right) in handles:
            color.colorWithAlphaComponent_(0.5).set()
            line = NSBezierPath.bezierPath()
            line.moveToPoint_(left)
            line.lineToPoint_(center)
            line.lineToPoint_(right)
            line.setLineWidth_(1.0 / scale)
            line.stroke()
            color.set()
            for handle in (left, right):
                NSBezierPath.bezierPathWithOvalInRect_(((handle[0]-radius, handle[1]-radius),
                                                        (radius*2, radius*2))).fill()
        # After a corner: squares for the size the stroke goes on with.
        for _, _, left, right in self._after_handles(strokes, defaults, selected):
            color.colorWithAlphaComponent_(0.5).set()
            line = NSBezierPath.bezierPath()
            line.moveToPoint_(left)
            line.lineToPoint_(right)
            line.setLineWidth_(1.0 / scale)
            line.stroke()
            color.set()
            for x, y in (left, right):
                NSBezierPath.bezierPathWithRect_(((x-small, y-small), (small*2, small*2))).fill()
        control_color = _outline_control_color()
        for _, widget in bezier_handles:
            corner, control = widget['corner'], widget['control']
            control_color.colorWithAlphaComponent_(0.6).set()
            line = NSBezierPath.bezierPath()
            line.moveToPoint_(corner)
            line.lineToPoint_(control)
            line.setLineWidth_(1.0 / scale)
            line.stroke()
            control_color.set()
            NSBezierPath.bezierPathWithOvalInRect_(
                ((control[0]-small, control[1]-small), (small*2, small*2))).fill()
        for _, widget in free_handles:
            corner, control = widget['corner'], widget['control']
            control_color.colorWithAlphaComponent_(0.6).set()
            line = NSBezierPath.bezierPath()
            line.moveToPoint_(corner)
            line.lineToPoint_(control)
            line.setLineWidth_(1.0 / scale)
            line.stroke()
            control_color.set()
            NSBezierPath.bezierPathWithOvalInRect_(
                ((control[0]-small, control[1]-small), (small*2, small*2))).fill()
        # Cap corners: a square, filled where the angle is set.
        for _, widget in tangent_handles:
            corner, control = widget['corner'], widget['control']
            control_color.colorWithAlphaComponent_(0.6).set()
            line = NSBezierPath.bezierPath()
            line.moveToPoint_(corner)
            line.lineToPoint_(control)
            line.setLineWidth_(1.0 / scale)
            line.stroke()
            control_color.set()
            square = NSBezierPath.bezierPathWithRect_(
                ((control[0]-small, control[1]-small), (small*2, small*2)))
            if widget['angle'] is None:
                square.setLineWidth_(1.3 / scale)
                square.stroke()
            else:
                square.fill()
        angle_color = NSColor.colorWithCalibratedRed_green_blue_alpha_(0.5, 0.25, 0.85, 1.0)
        for _, _, middle, nib, _ in previews:
            angle = math.radians(nib[3])
            u = (math.cos(angle), math.sin(angle))
            v = (-u[1], u[0])
            rx, ry = nib[0]/2.0, nib[1]/2.0
            k = 0.5522847498307936
            ellipse = NSBezierPath.bezierPath()
            ellipse.moveToPoint_(add(middle, (u[0]*rx, u[1]*rx)))
            for i in range(4):
                a = math.pi*i/2.0
                b = a + math.pi/2.0
                p0 = add(middle, (u[0]*rx*math.cos(a)+v[0]*ry*math.sin(a),
                                  u[1]*rx*math.cos(a)+v[1]*ry*math.sin(a)))
                p3 = add(middle, (u[0]*rx*math.cos(b)+v[0]*ry*math.sin(b),
                                  u[1]*rx*math.cos(b)+v[1]*ry*math.sin(b)))
                d0 = (-u[0]*rx*math.sin(a)+v[0]*ry*math.cos(a),
                      -u[1]*rx*math.sin(a)+v[1]*ry*math.cos(a))
                d3 = (-u[0]*rx*math.sin(b)+v[0]*ry*math.cos(b),
                      -u[1]*rx*math.sin(b)+v[1]*ry*math.cos(b))
                ellipse.curveToPoint_controlPoint1_controlPoint2_(
                    p3, add(p0, (d0[0]*k, d0[1]*k)),
                    sub(p3, (d3[0]*k, d3[1]*k)))
            ellipse.closePath()
            angle_color.colorWithAlphaComponent_(0.08).set()
            ellipse.fill()
            angle_color.colorWithAlphaComponent_(0.55).set()
            ellipse.setLineWidth_(1.0 / scale)
            ellipse.stroke()
        for axis, _, _, middle, _, tip in self._nib_size_handles(previews):
            color = (NSColor.colorWithCalibratedRed_green_blue_alpha_(0.05, 0.48, 0.82, 1.0)
                     if axis == 'width' else
                     NSColor.colorWithCalibratedRed_green_blue_alpha_(0.25, 0.65, 0.88, 1.0))
            line = NSBezierPath.bezierPath()
            line.moveToPoint_(middle)
            line.lineToPoint_(tip)
            line.setLineWidth_(1.0 / scale)
            color.colorWithAlphaComponent_(0.5).set()
            line.stroke()
            color.set()
            x, y = tip
            if axis == 'width':
                NSBezierPath.bezierPathWithRect_(
                    ((x-small, y-small), (small*2, small*2))).fill()
            else:
                diamond = NSBezierPath.bezierPath()
                diamond.moveToPoint_((x, y-small*1.4))
                diamond.lineToPoint_((x+small*1.4, y))
                diamond.lineToPoint_((x, y+small*1.4))
                diamond.lineToPoint_((x-small*1.4, y))
                diamond.closePath()
                diamond.fill()
        for _, _, middle, tip, knob, ellipse_end in self._angle_handles(selected_nibs):
            line = NSBezierPath.bezierPath()
            line.moveToPoint_(tip if ellipse_end else middle)
            line.lineToPoint_(knob)
            line.setLineWidth_(1.0 / scale)
            angle_color.colorWithAlphaComponent_(0.65).set()
            line.stroke()
            angle_color.set()
            x, y = knob
            NSBezierPath.bezierPathWithOvalInRect_(
                ((x-small, y-small), (small*2, small*2))).fill()

    @objc.python_method
    def _draw_curve_caps(self, strokes, defaults, scale):
        color = _outline_control_color()
        radius = 4.0 / scale
        for _, widget in self._curve_cap_handles(strokes, defaults):
            first, control1, control2, last = widget['points']
            for anchor, control in ((first, control1), (last, control2)):
                line = NSBezierPath.bezierPath()
                line.moveToPoint_(anchor)
                line.lineToPoint_(control)
                line.setLineWidth_(1.0 / scale)
                color.colorWithAlphaComponent_(0.65).set()
                line.stroke()
                color.set()
                NSBezierPath.bezierPathWithOvalInRect_(
                    ((control[0]-radius, control[1]-radius), (2*radius, 2*radius))).fill()

    @objc.python_method
    def _draw_virtual_handles(self, strokes, defaults, scale):
        color = NSColor.colorWithCalibratedRed_green_blue_alpha_(0.58, 0.24, 0.78, 1.0)
        radius = 4.0 / scale
        for path, items in strokes:
            try:
                widgets = virtual_widgets(path, defaults, items)
            except ValueError:
                continue
            for widget in widgets:
                center = widget['center']
                selected = self._virtual_selected == (path, widget['spec']['id'])
                x, y = center
                diamond = NSBezierPath.bezierPath()
                diamond.moveToPoint_((x, y+radius))
                diamond.lineToPoint_((x+radius, y))
                diamond.lineToPoint_((x, y-radius))
                diamond.lineToPoint_((x-radius, y))
                diamond.closePath()
                color.set()
                if selected:
                    diamond.fill()
                else:
                    diamond.setLineWidth_(1.3/scale)
                    diamond.stroke()
                if not selected:
                    continue
                for end, shift in _virtual_handle_ends(widget):
                    shift /= scale
                    shift_vector = (widget['tangent'][0]*shift, widget['tangent'][1]*shift)
                    shifted_center = add(center, shift_vector)
                    for side, point in zip(('left', 'right'), widget[end]):
                        if widget['spec']['side'] not in (side, 'both'):
                            continue
                        tip = add(point, shift_vector)
                        line = NSBezierPath.bezierPath()
                        line.moveToPoint_(shifted_center)
                        line.lineToPoint_(tip)
                        line.setLineWidth_(1.0/scale)
                        color.colorWithAlphaComponent_(0.55).set()
                        line.stroke()
                        color.set()
                        NSBezierPath.bezierPathWithOvalInRect_(
                            ((tip[0]-radius, tip[1]-radius), (2*radius, 2*radius))).fill()

    @objc.python_method
    def _nearest_virtual_position(self, path, point, defaults=None, segment_index=None):
        segments = segments_for_path(path, defaults)
        best = None
        for index, segment in enumerate(segments):
            if segment_index is not None and index != segment_index:
                continue
            for sample in range(65):
                t = sample/64.0
                candidate = virtual_point(segment, t)
                distance = length(sub(point, candidate))
                if best is None or distance < best[0]:
                    best = (distance, index, t)
        if best is None:
            return None
        _, index, t = best
        lo, hi = max(0.005, t-1/64.0), min(0.995, t+1/64.0)
        segment = segments[index]
        for _ in range(22):
            a, b = lo+(hi-lo)/3.0, hi-(hi-lo)/3.0
            if length(sub(point, virtual_point(segment, a))) < \
                    length(sub(point, virtual_point(segment, b))):
                hi = b
            else:
                lo = a
        t = (lo+hi)/2.0
        return length(sub(point, virtual_point(segment, t))), index, t

    @objc.python_method
    def _add_virtual_at(self, layer, point, strokes, defaults, threshold):
        candidates = []
        for path, _ in strokes:
            nearest = self._nearest_virtual_position(path, point, defaults)
            if nearest is not None and nearest[0] <= threshold:
                candidates.append((nearest[0], path, nearest[1], nearest[2]))
        if not candidates:
            self._virtual_error = _loc('Click a centerline', '中心線をクリックしてください')
            return False
        _, path, segment, t = min(candidates, key=lambda item: item[0])
        if not 0.005 < t < 0.995:
            self._virtual_error = _loc('Use the real endpoint here',
                                        '端点付近は実ノードを使用してください')
            return False
        siblings = self._virtual_siblings(path)
        if any(item['segment'] == segment and abs(item['t']-t) < 0.002
               for item in virtual_nodes(path)):
            self._virtual_error = _loc('Too close to another virtual node',
                                        '別の仮想ノードに近すぎます')
            return False
        siblings = [(other_layer, other) for other_layer, other in siblings
                    if not any(item['segment'] == segment and abs(item['t']-t) < 0.002
                               for item in virtual_nodes(other))]
        identifier = uuid.uuid4().hex
        spec = {'id': identifier, 'segment': segment, 't': t, 'mode': 'continuous',
                'side': 'both', 'linked': True, 'direction': 'normal', 'angle': 0.0,
                'before': {'left': 100.0, 'right': 100.0},
                'after': {'left': 100.0, 'right': 100.0}}
        for other_layer, _ in siblings:
            other_layer.beginChanges()
        try:
            for other_layer, other in siblings:
                other.attributes[VIRTUAL_KEY] = virtual_nodes(other) + [dict(spec)]
                _invalidate(other_layer, [other])
        finally:
            for other_layer, _ in reversed(siblings):
                other_layer.endChanges()
        self._virtual_selected = (path, identifier)
        self._virtual_adding = False
        self._virtual_error = ''
        self._select_tab('virtual')
        self._last_ui_state = None
        self._refresh_ui()
        self._redraw()
        return True

    @objc.python_method
    def _select_node(self, layer, node):
        """Grabbing a handle selects its node (Shift adds it), so the panel shows it."""
        if not NSEvent.modifierFlags() & NSEventModifierFlagShift:
            try:
                layer.clearSelection()
            except Exception:
                layer.selection = []
        node.selected = True

    def mouseDown_(self, event):
        self._layer_processor._end_move_preview()
        self._moving_nodes = False  # in case a drag ended outside this tool
        try:
            PROFILE.enabled = bool(Glyphs.defaults[PROFILE_KEY])
        except Exception:
            PROFILE.enabled = False
        if PROFILE.enabled:
            PROFILE.reset()
            self._last_drag_event = None
            self._drag_handled = self._handles_drawn = None
        layer = self._layer()
        if layer is not None:
            loc = self.editViewController().graphicView().getActiveLocation_(event)
            point = (loc.x, loc.y)
            threshold = 8.0 / self._scale()
            defaults, strokes = self._strokes(layer)
            if self._sampling:
                self._sample_click_consumed = True
                self._sample_at(layer, point, strokes, defaults, 10.0/self._scale())
                return
            if self._virtual_adding:
                self._virtual_click_consumed = True
                self._add_virtual_at(layer, point, strokes, defaults, threshold)
                self._last_ui_state = None
                self._refresh_ui()
                self._redraw()
                return
            # The holes' handles sit on the stroke edges, where the width
            # handles are too: in the corner tab, where they show, they win.
            if self._tab == 'corner' and \
                    self._hole_handle_at(layer, point, strokes, defaults, threshold):
                return
            for path, items in strokes:
                try:
                    widgets = virtual_widgets(path, defaults, items)
                except ValueError:
                    continue
                for widget in widgets:
                    spec = widget['spec']
                    if length(sub(point, widget['center'])) <= 4.0/self._scale():
                        self._virtual_selected = (path, spec['id'])
                        layer.beginChanges()
                        self._drag = {'kind': 'virtual-position', 'layer': layer,
                                      'path': path, 'id': spec['id'],
                                      'role': widget['role'],
                                      'segment': spec['segment']}
                        self._select_tab('virtual')
                        self._last_ui_state = None
                        self._refresh_ui()
                        return
                    if self._virtual_selected is None or \
                            not (self._virtual_selected[0] == path and
                                 self._virtual_selected[1] == spec['id']):
                        continue
                    for end, shift in _virtual_handle_ends(widget):
                        shift /= self._scale()
                        translation = (widget['tangent'][0]*shift,
                                       widget['tangent'][1]*shift)
                        for side, tip in zip(('left', 'right'), widget[end]):
                            if spec['side'] not in (side, 'both') or \
                                    length(sub(point, add(tip, translation))) > threshold:
                                continue
                            self._virtual_selected = (path, spec['id'])
                            layer.beginChanges()
                            sign = 1 if side == 'left' else -1
                            initial = sign * sum((tip[i]-widget['center'][i]) *
                                                 widget['axis'][i] for i in (0, 1))
                            self._drag = {'kind': 'virtual-width', 'layer': layer,
                                          'path': path, 'id': spec['id'], 'end': end,
                                          'side': side, 'widget': widget,
                                          'translation': translation,
                                          'base_distance': initial*100.0/spec[end][side]}
                            self._select_tab('virtual')
                            self._last_ui_state = None
                            self._refresh_ui()
                            return
            cap_hits = [(length(sub(point, control)), path, widget, index)
                        for path, widget in self._curve_cap_handles(strokes, defaults)
                        for index, control in enumerate(widget['points'][1:3])]
            if cap_hits:
                distance, path, widget, index = min(cap_hits, key=lambda hit: hit[0])
                if distance <= threshold:
                    self._select_node(layer, widget['node'])
                    layer.beginChanges()
                    self._drag = {'kind': 'cap-curve', 'layer': layer, 'path': path,
                                  'widget': widget, 'control': index}
                    self._select_tab('caps')
                    self._last_ui_state = None
                    self._refresh_ui()
                    return
            tangent_hits = [(length(sub(point, widget['control'])), path, widget)
                            for path, widget in self._cap_tangent_handles(
                                strokes, defaults, set(layer.selection))]
            if tangent_hits:
                distance, path, widget = min(tangent_hits, key=lambda hit: hit[0])
                if distance <= threshold:
                    self._select_node(layer, widget['node'])
                    layer.beginChanges()
                    self._drag = {'kind': 'cap-tangent', 'layer': layer, 'path': path,
                                  'node': widget['node'], 'side': widget['side'],
                                  'corner': widget['corner'], 'start': point,
                                  'initial': cap_handle_of(widget['node'].userData,
                                                           widget['side']),
                                  'end_side': (widget['at_end'], widget['side'])}
                    self._select_tab('caps')
                    self._last_ui_state = None
                    self._refresh_ui()
                    return
            free_hits = [(length(sub(point, widget['control'])), path, widget)
                         for path, widget in self._cap_free_handles(
                             strokes, defaults, set(layer.selection))
                         if not any(length(sub(widget['control'], other['control'])) < 1e-3
                                    for _, _, other in tangent_hits)]
            if free_hits:
                distance, path, widget = min(free_hits, key=lambda hit: hit[0])
                if distance <= threshold:
                    self._select_node(layer, widget['node'])
                    layer.beginChanges()
                    self._drag = {'kind': 'cap-handle', 'layer': layer, 'path': path,
                                  'node': widget['node'], 'side': widget['side'],
                                  'corner': widget['corner'], 'start': point,
                                  'initial': cap_handle_of(widget['node'].userData,
                                                           widget['side'])}
                    self._select_tab('node')
                    self._last_ui_state = None
                    self._refresh_ui()
                    return
            selected = set(layer.selection)
            handles = list(self._handles(strokes, defaults))
            for path, handle, left, right in self._after_handles(strokes, defaults, selected):
                for spot in (left, right):
                    distance = length(sub(point, spot))
                    if distance > threshold:
                        continue
                    if any(length(sub(point, other)) < distance
                           for _, _, _, pair in handles for other in pair):
                        continue  # on a node's own width handle beside it
                    middle = mul(add(left, right), 0.5)
                    direction = unit(sub(spot, middle))
                    near = length(sub(spot, middle))
                    if near < 1e-6:
                        continue
                    # Across a stroke running sideways the size is its height.
                    key = AFTER_SCALE_KEY if abs(direction[0]) >= abs(direction[1]) \
                        else AFTER_HEIGHT_SCALE_KEY
                    self._select_node(layer, handle['node'])
                    layer.beginChanges()
                    self._drag = {'kind': 'after-size', 'layer': layer, 'path': path,
                                  'node': handle['node'], 'handle': handle, 'key': key,
                                  'center': middle, 'direction': direction, 'near': near,
                                  'percent': handle['scale'] if key == AFTER_SCALE_KEY
                                  else handle['height_scale']}
                    self._select_tab('node')
                    self._last_ui_state = None
                    self._refresh_ui()
                    return
            bezier_hits = [(length(sub(point, widget['control'])), path, widget)
                           for path, widget in self._corner_bezier_handles(
                               strokes, defaults, selected)]
            if bezier_hits:
                distance, path, widget = min(bezier_hits, key=lambda hit: hit[0])
                if distance <= threshold:
                    node = widget['node']
                    tangent = None
                    if getattr(node, 'smooth', False):
                        path_items = next((items for candidate, items in strokes
                                           if candidate == path), ())
                        index = next((i for i, item in enumerate(path_items)
                                      if item[0] == node), None)
                        if index is not None:
                            tangent = self._node_tangent(path_items, path.closed, index)
                    self._select_node(layer, node)
                    layer.beginChanges()
                    self._drag = {'kind': 'corner-bezier', 'layer': layer, 'path': path,
                                  'node': node, 'side': widget['side'],
                                  'incoming': widget['incoming'], 'start': point,
                                  'tangent': tangent,
                                  'initial': corner_handle_of(node.userData,
                                                              widget['side'], widget['incoming'])}
                    self._select_tab('node')
                    self._last_ui_state = None
                    self._refresh_ui()
                    return
            selected_nibs = list(self._selected_nibs(strokes, defaults, selected))
            previews = [item for item in selected_nibs if item[4]]
            # Small handles first: they can sit right next to the radius handle.
            parts = sorted(self._corner_parts(strokes, defaults, selected),
                           key=lambda part: part[0] == 'radius')
            for kind, path, widget, position in parts:
                if length(sub(point, position)) > threshold:
                    continue
                node = widget['node']
                self._select_node(layer, node)
                layer.beginChanges()
                spec = corner_spec(node) or {}
                self._drag = {'kind': 'corner-' + kind, 'layer': layer, 'path': path,
                              'node': node, 'widget': widget,
                              'radius': spec.get(widget['which'], 0.0),
                              'tension': spec.get('inner_tension' if widget['which'] == 'inner'
                                                  else 'tension', 100.0)}
                self._select_tab('corner')  # show the values being dragged
                self._last_ui_state = None
                self._refresh_ui()
                return
            for path, node, origin, _, knob, _ in self._angle_handles(selected_nibs):
                if length(sub(point, knob)) > threshold:
                    continue
                self._select_node(layer, node)
                layer.beginChanges()
                self._angle_visual_node = node
                self._angle_visual_angle = math.degrees(math.atan2(
                    knob[1]-origin[1], knob[0]-origin[0]))
                self._drag = {'kind': 'rotation', 'layer': layer, 'path': path,
                              'node': node, 'center': origin}
                self._select_tab('node')
                self._last_ui_state = None
                self._refresh_ui()
                return
            for axis, path, node, origin, direction, knob in self._nib_size_handles(previews):
                if length(sub(point, knob)) > threshold:
                    continue
                self._select_node(layer, node)
                layer.beginChanges()
                migrate_path(path)
                items = path_nodes(path)
                factor = profile_node_factors(path, items).get(
                    next((i for i, item in enumerate(items) if item[0] == node), -1), 1.0)
                # The handle shows the profiled size; the node keeps its own share.
                self._drag = {'kind': 'nib-size', 'axis': axis, 'layer': layer,
                              'path': path, 'node': node, 'center': origin,
                              'direction': direction,
                              'base_width': stroke_width(path, defaults)*factor,
                              'base_height': stroke_height(path, defaults)*factor}
                self._select_tab('node')
                self._last_ui_state = None
                self._refresh_ui()
                return
            for path, node, center, (left, right) in handles:
                for sign, handle, other in ((1, left, right), (-1, right, left)):
                    if length(sub(point, handle)) > threshold:
                        continue
                    self._select_node(layer, node)
                    layer.beginChanges()
                    migrate_path(path)
                    if NSEvent.modifierFlags() & NSEventModifierFlagShift:
                        side = 'left' if sign > 0 else 'right'
                        self._drag = {'kind': 'corner-offset', 'layer': layer,
                                      'path': path, 'node': node, 'side': side,
                                      'start': point, 'initial': corner_offset_of(node.userData, side),
                                      'line_direction': corner_slide_direction(
                                          path, node, side, defaults)}
                        self._select_tab('node')
                        self._last_ui_state = None
                        self._refresh_ui()
                        return
                    near, far = length(sub(handle, center)), length(sub(other, center))
                    direction = unit(sub(handle, center)) if near > 1e-6 \
                        else unit(sub(center, other))
                    scale_key = SCALE_KEY if abs(direction[0]) >= abs(direction[1]) \
                        else HEIGHT_SCALE_KEY
                    self._drag = {'layer': layer, 'path': path, 'node': node, 'sign': sign,
                                  'center': center, 'direction': direction,
                                  'near': near, 'far': far,
                                  'offset': offset(node) / 100.0,
                                  'scale': scale(node) if scale_key == SCALE_KEY else height_scale(node),
                                  'scale_key': scale_key,
                                  'rotation': rotation(node, defaults.nib_angle)}
                    self._select_tab('node')
                    self._last_ui_state = None
                    self._refresh_ui()
                    return
        if layer is not None and self._tab == 'corner' and \
                self._toggle_hole_at(layer, point, strokes, defaults):
            self._virtual_click_consumed = True  # the drag and mouse up are this click's
            return
        objc.super(VariableStrokeTool, self).mouseDown_(event)

    def keyDown_(self, event):
        if self._sampling and (event.keyCode() == 53 or
                               str(event.charactersIgnoringModifiers()) == '\x1b'):
            self._sampling = False
            self._sample_targets = ()
            self._sample_error = ''
            self._show_tab(self._tab)
            self._last_ui_state = None
            self._refresh_ui()
            self._redraw()
            return
        if self._virtual_adding and (event.keyCode() == 53 or
                                     str(event.charactersIgnoringModifiers()) == '\x1b'):
            self._virtual_adding = False
            self._virtual_error = ''
            self._last_ui_state = None
            self._refresh_ui()
            self._redraw()
            return
        objc.super(VariableStrokeTool, self).keyDown_(event)

    @objc.python_method
    def _move_cap_handle(self, drag, mouse):
        """Put a cap corner's outgoing control on `mouse`. Shift keeps it on
        the horizontal or vertical through the corner."""
        initial, start, corner = drag['initial'], drag['start'], drag['corner']
        target = mouse
        if NSEvent.modifierFlags() & NSEventModifierFlagShift:
            away = (mouse[0]-corner[0], mouse[1]-corner[1])
            if abs(away[0]) >= abs(away[1]):
                target = (mouse[0], corner[1])
            else:
                target = (corner[0], mouse[1])
        drag['node'].userData[CAP_HANDLE_KEYS[drag['side']]] = [
            round(initial[0] + target[0] - start[0], 2),
            round(initial[1] + target[1] - start[1], 2)]
        _invalidate(drag['layer'], [drag['path']])
        self._redraw()

    @objc.python_method
    def _drag_corner(self, drag, mouse):
        widget, node = drag['widget'], drag['node']
        kind = drag['kind']
        corner, turn = widget['corner'], widget['turn']
        radius_key = corner_side_key(node, 'radius', widget['which'])

        def along(origin, direction):
            delta = sub(mouse, origin)
            return delta[0]*direction[0] + delta[1]*direction[1]

        if kind == 'corner-radius':
            # The arc scales with the radius, so the handle distance does too.
            reach = length(sub(widget['middle'], corner))
            if reach > 1e-3:
                direction = unit(sub(widget['middle'], corner))
            else:  # zero radius: outer arcs grow towards the node, inner ones away
                towards = unit(sub((node.position.x, node.position.y), corner))
                direction = towards if widget['which'] == 'outer' else (-towards[0], -towards[1])
            distance = max(0.0, along(corner, direction))
            if reach > 1e-3 and drag['radius'] > 1e-3:
                node.userData[radius_key] = round(drag['radius'] * distance / reach, 1)
            else:
                node.userData[radius_key] = round(distance * 2.0, 1)
        elif kind in ('corner-ratio1', 'corner-ratio2'):
            # Slide one end of the arc along its edge; the other end stays. The two
            # trims give the radius (their geometric mean) and the aspect ratio.
            if turn < 1e-3:
                return
            first, second = widget['first'], widget['second']
            if kind == 'corner-ratio1':
                first = max(0.5, along(corner, (-widget['in'][0], -widget['in'][1])))
            else:
                second = max(0.5, along(corner, widget['out']))
            before, after = (second, first) if widget['flip'] else (first, second)
            reach = math.sqrt(before * after)
            node.userData[radius_key] = round(reach / math.tan(turn / 2.0), 1)
            ratio_key = corner_side_key(node, 'ratio', widget['which'])
            node.userData[ratio_key] = round(max(1.0, 100.0 * before / after), 1)
        else:
            origin = widget['tension_origin']
            slope = widget['middle_slope']
            travel_squared = slope[0]*slope[0] + slope[1]*slope[1]
            if travel_squared < 1e-8:
                return
            movement = sub(mouse, origin)
            tension = max(0.0, min(300.0, drag['tension'] +
                                   (movement[0]*slope[0] + movement[1]*slope[1]) /
                                   travel_squared))
            tension_key = corner_side_key(node, 'tension', widget['which'])
            node.userData[tension_key] = round(tension, 1)
        node.userData[CORNER_ON_KEY] = True

    def mouseDragged_(self, event):
        if self._virtual_click_consumed or self._sample_click_consumed:
            return
        if PROFILE.enabled:
            now = time.perf_counter()
            if getattr(self, '_last_drag_event', None) is not None:
                PROFILE.add('time between drag events', now - self._last_drag_event)
                if self._handles_drawn is not None:
                    PROFILE.add('gap: handles drawn -> next event', now - self._handles_drawn)
                else:
                    PROFILE.add('gap: event without handle drawing', now - self._last_drag_event)
            self._last_drag_event = now
            self._handles_drawn = None
        if self._drag is None:
            # Moving nodes changes nothing the panel shows; skip its updates.
            if not self._moving_nodes:
                self._layer_processor._begin_move_preview(self._layer())
                self._moving_nodes = True
            with PROFILE.section('Glyphs moves the nodes (super)'):
                objc.super(VariableStrokeTool, self).mouseDragged_(event)
            # No full view redraw here: Glyphs redraws what the move changes, and
            # repainting the whole edit view cost ~17 ms per event.
            if PROFILE.enabled:
                self._drag_handled = time.perf_counter()
            return
        drag = self._drag
        loc = self.editViewController().graphicView().getActiveLocation_(event)
        if drag.get('kind') == 'hole':
            moved = sub((loc.x, loc.y), drag['start'])
            if drag['key'] == 'tension':
                # Pulling the middle towards the corner fills it out.
                along = moved[0]*drag['toward'][0] + moved[1]*drag['toward'][1]
                value = max(0.0, min(300.0, drag['initial'] - along * 100.0 / drag['depth']))
            else:
                along = moved[0]*drag['away'][0] + moved[1]*drag['away'][1]
                value = max(0.0, drag['initial'] + along)
            set_hole_values(drag['path'], drag['corners'], drag['rounded'],
                            **{drag['key']: round(value, 1)})
            _invalidate(drag['layer'], [drag['path']])
            self._last_ui_state = None
            self._refresh_ui()
            self._redraw()
            return
        if drag.get('kind') == 'corner-bezier':
            initial, start = drag['initial'], drag['start']
            index = (0 if drag['side'] == 'left' else 2) + (0 if drag['incoming'] else 1)
            delta = (loc.x-start[0], loc.y-start[1])
            tangent = drag['tangent']
            along = tangent is not None and \
                not (NSEvent.modifierFlags() & NSEventModifierFlagOption)
            if along:
                distance = delta[0]*tangent[0] + delta[1]*tangent[1]
                delta = (distance*tangent[0], distance*tangent[1])
            # The third value says how it was made, so a move along the
            # tangent follows the tangent when the centerline turns later
            # (see move_outline_vertices); 0 keeps a free move as it is.
            drag['node'].userData[CORNER_HANDLE_KEYS[index]] = [
                round(initial[0] + delta[0], 2),
                round(initial[1] + delta[1], 2), 1 if along else 0]
            _invalidate(drag['layer'], [drag['path']])
            self._redraw()
            return
        if drag.get('kind') == 'corner-offset':
            initial = drag['initial']
            start = drag['start']
            delta = (loc.x-start[0], loc.y-start[1])
            direction = drag['line_direction']
            if direction is not None and not (NSEvent.modifierFlags() & NSEventModifierFlagOption):
                distance = delta[0]*direction[0] + delta[1]*direction[1]
                delta = (distance*direction[0], distance*direction[1])
            value = [round(initial[0] + delta[0], 2),
                     round(initial[1] + delta[1], 2)]
            key = CORNER_OFFSET_LEFT_KEY if drag['side'] == 'left' else CORNER_OFFSET_RIGHT_KEY
            drag['node'].userData[key] = value
            _invalidate(drag['layer'], [drag['path']])
            self._redraw()
            return
        if drag.get('kind') == 'cap-handle' or (
                drag.get('kind') == 'cap-tangent' and
                NSEvent.modifierFlags() & NSEventModifierFlagOption):
            self._move_cap_handle(drag, (loc.x, loc.y))
            return
        if drag.get('kind') == 'cap-tangent':
            away = sub((loc.x, loc.y), drag['corner'])
            if length(away) > 1e-6:
                angle = math.degrees(math.atan2(away[1], away[0])) % 180.0
                if NSEvent.modifierFlags() & NSEventModifierFlagShift:
                    angle = 90.0 if 45.0 <= angle < 135.0 else 0.0
                _set_cap_tangent([drag['path']], drag['end_side'], round(angle, 1) % 180.0)
                _invalidate(drag['layer'], [drag['path']])
                self._last_ui_state = None
                self._refresh_ui()
                self._redraw()
            return
        if drag.get('kind') == 'cap-curve':
            widget = drag['widget']
            coordinates = cap_curve_coordinates(
                widget['left'], widget['right'], widget['tangent'],
                widget['at_end'], (loc.x, loc.y))
            if coordinates is not None:
                path = drag['path']
                values = [list(point) for point in cap_curve_of(path, widget['at_end'])]
                values[drag['control']] = [round(value, 3) for value in coordinates]
                path.attributes[CAP_END_CURVE_KEY if widget['at_end']
                                else CAP_START_CURVE_KEY] = values
                _invalidate(drag['layer'], [path])
                self._redraw()
            return
        if drag.get('kind') == 'virtual-position' and drag['role'] in ('start', 'end'):
            self._drag_section_end(drag, (loc.x, loc.y))
            return
        if drag.get('kind') == 'virtual-position':
            nearest = self._nearest_virtual_position(
                drag['path'], (loc.x, loc.y), segment_index=drag['segment'])
            if nearest is not None:
                spec = next((item for item in virtual_nodes(drag['path'])
                             if item['id'] == drag['id']), None)
                if spec is not None:
                    others = [item['t'] for item in virtual_nodes(drag['path'])
                              if item['segment'] == spec['segment'] and item['id'] != spec['id']]
                    limits = [0.005] + [t+0.002 for t in others if t < spec['t']]
                    upper = [0.995] + [t-0.002 for t in others if t > spec['t']]
                    changed = dict(spec, t=min(max(nearest[2], max(limits)), min(upper)))
                    if self._virtual_change(drag['path'], changed):
                        _invalidate(drag['layer'], [drag['path']])
                        self._redraw()
            return
        if drag.get('kind') == 'virtual-width':
            spec = next((item for item in virtual_nodes(drag['path'])
                         if item['id'] == drag['id']), None)
            if spec is not None:
                widget = drag['widget']
                side, end = drag['side'], drag['end']
                sign = 1 if side == 'left' else -1
                axis = widget['axis']
                center = add(widget['center'], drag['translation'])
                base_distance = drag['base_distance']
                if abs(base_distance) > 1e-6:
                    delta = sub((loc.x, loc.y), center)
                    distance = sign*(delta[0]*axis[0]+delta[1]*axis[1])
                    pct = max(0.1, min(9999.0, distance/base_distance*100.0))
                    changed = dict(spec)
                    changed[end] = dict(changed[end])
                    changed[end][side] = round(pct, 1)
                    if changed['side'] == 'both' and changed['linked']:
                        changed[end]['left'] = changed[end]['right'] = round(pct, 1)
                    if changed['mode'] in ('continuous', 'section'):
                        changed['after'] = dict(changed['before'])
                    if self._virtual_change(drag['path'], changed):
                        _invalidate(drag['layer'], [drag['path']])
                        self._redraw()
            return
        if drag.get('kind', '').startswith('corner-'):
            self._drag_corner(drag, (loc.x, loc.y))
            _invalidate(drag['layer'], [drag['path']])
            self._redraw()
            return
        if drag.get('kind') == 'rotation':
            delta = sub((loc.x, loc.y), drag['center'])
            if length(delta) > 1e-6:
                angle = math.degrees(math.atan2(delta[1], delta[0]))
                self._angle_visual_node = drag['node']
                self._angle_visual_angle = angle
                drag['node'].userData[ROTATION_KEY] = round(angle % 180.0, 1)
                _invalidate(drag['layer'], [drag['path']])
                self._redraw()
            return
        if drag.get('kind') == 'after-size':
            # Both sides move together, as a node's own width handles do.
            delta = sub((loc.x, loc.y), drag['center'])
            reach = delta[0]*drag['direction'][0] + delta[1]*drag['direction'][1]
            value = max(1.0, round(drag['percent'] * max(0.0, reach) / drag['near'], 1))
            set_after_size(drag['node'], drag['key'], value, drag['handle'])
            _invalidate(drag['layer'], [drag['path']])
            self._last_ui_state = None
            self._refresh_ui()
            self._redraw()
            return
        if drag.get('kind') == 'nib-size':
            delta = sub((loc.x, loc.y), drag['center'])
            direction = drag['direction']
            size = max(1.0, 2.0*(delta[0]*direction[0] + delta[1]*direction[1]))
            set_node_nib_size(drag['node'], drag['axis'], size,
                              drag['base_width'], drag['base_height'])
            _invalidate(drag['layer'], [drag['path']])
            self._redraw()
            return
        delta = sub((loc.x, loc.y), drag['center'])
        if NSEvent.modifierFlags() & NSEventModifierFlagCommand:
            direction = drag['direction']
            if length(delta) > 1e-6:
                change = math.degrees(math.atan2(
                    direction[0]*delta[1]-direction[1]*delta[0],
                    direction[0]*delta[0]+direction[1]*delta[1]))
                angle = drag['rotation'] + change
                self._angle_visual_node = drag['node']
                self._angle_visual_angle = angle
                drag['node'].userData[ROTATION_KEY] = round(angle % 180.0, 1)
                _invalidate(drag['layer'], [drag['path']])
                self._redraw()
            return
        # The handle slides on the line from the node through its outline point
        # (across the stroke, or towards the corner at corners).
        reach = delta[0]*drag['direction'][0] + delta[1]*drag['direction'][1]
        node, sign, o, pct = drag['node'], drag['sign'], drag['offset'], drag['scale']
        if NSEvent.modifierFlags() & NSEventModifierFlagOption or drag['near'] < 1e-6:
            # Option: keep the opposite edge where it is and move this one only.
            values = _one_sided_drag_values(reach, drag['near'], drag['far'], pct, o, sign)
            if values is None:
                return
            node.userData[drag['scale_key']], node.userData[OFFSET_KEY] = values
        else:
            node.userData[drag['scale_key']] = max(1.0, round(pct * max(0.0, reach) / drag['near'], 1))
        _invalidate(drag['layer'], [drag['path']])
        self._redraw()

    def mouseUp_(self, event):
        try:
            self._mouse_up(event)
        finally:
            if PROFILE.enabled:
                print(PROFILE.report())
                PROFILE.enabled = False

    @objc.python_method
    def _mouse_up(self, event):
        if self._sample_click_consumed:
            self._sample_click_consumed = False
            return
        if self._virtual_click_consumed:
            self._virtual_click_consumed = False
            return
        if self._drag is not None:
            layer, path = self._drag['layer'], self._drag['path']
            self._drag = None
            layer.endChanges()
            _invalidate(layer, [path])
            self._last_ui_state = None
            self._refresh_ui()
            self._redraw()
            return
        self._layer_processor._end_move_preview()
        objc.super(VariableStrokeTool, self).mouseUp_(event)
        if self._moving_nodes:
            self._moving_nodes = False
            self._on_update()
        self._refresh_ui()
        self._redraw()

    @objc.python_method
    def __file__(self):
        return __file__


try:
    _hook_node_description()
except Exception:
    print(traceback.format_exc())
try:
    _hook_element_string()
except Exception:
    print(traceback.format_exc())
try:
    _hook_transform()
except Exception:
    print(traceback.format_exc())

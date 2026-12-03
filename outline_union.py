"""Union generated stroke contours before Glyphs' export overlap pass."""
import os
import sys

from glyphs_bridge import OUTLINE_KEY, generated_paths, xy


def _pathops():
    try:
        import pathops
        return pathops
    except ImportError:
        vendor = os.path.join(os.path.dirname(__file__), 'vendor')
        if not os.path.isdir(vendor):
            vendor = os.path.join(os.path.dirname(__file__),
                'VariableStrokeExport.glyphsFilter', 'Contents', 'Resources', 'vendor')
        if not os.path.isdir(vendor):
            vendor = os.path.normpath(os.path.join(os.path.dirname(__file__), '..', '..', '..',
                'VariableStrokeExport.glyphsFilter', 'Contents', 'Resources', 'vendor'))
        if vendor not in sys.path:
            sys.path.insert(0, vendor)
        import pathops
        return pathops


class _ContourPen(object):
    """Receive a PathOps union as the same line/cubic contours as the bridge."""
    def __init__(self):
        self.contours = []
        self.current = None
        self.start = None
        self.point = None

    def moveTo(self, point):
        self.current = []
        self.start = self.point = tuple(point)

    def lineTo(self, point):
        point = tuple(point)
        if point != self.point:
            self.current.append(('line', (self.point, point)))
        self.point = point

    def curveTo(self, first, second, point):
        point = tuple(point)
        self.current.append(('cubic', (self.point, tuple(first), tuple(second), point)))
        self.point = point

    def qCurveTo(self, *points):
        # PathOps can return quadratic segments even when its input was cubic.
        # Convert each quadratic to a cubic for Glyphs' outline representation.
        controls = [tuple(point) for point in points[:-1]]
        end = tuple(points[-1]) if points[-1] is not None else self.start
        for index, control in enumerate(controls):
            target = (tuple((a + b) / 2.0 for a, b in zip(control, controls[index + 1]))
                      if index + 1 < len(controls) else end)
            start = self.point
            first = tuple(a + (b - a) * 2.0 / 3.0 for a, b in zip(start, control))
            second = tuple(a + (b - a) * 2.0 / 3.0 for a, b in zip(target, control))
            self.curveTo(first, second, target)

    def closePath(self):
        if self.current is None:
            return
        if self.point != self.start:
            self.lineTo(self.start)
        if self.current:
            self.contours.append(self.current)
        self.current = None

    def endPath(self):
        self.closePath()


def _skia_path(path, pathops):
    from GlyphsApp import OFFCURVE
    nodes = list(path.nodes)
    first = next((i for i, node in enumerate(nodes) if node.type != OFFCURVE), None)
    if first is None:
        raise ValueError('Outline has no on-curve node')
    nodes = nodes[first:] + nodes[:first+1]
    result = pathops.Path()
    result.moveTo(*xy(nodes[0]))
    controls = []
    for node in nodes[1:]:
        if node.type == OFFCURVE:
            controls.append(xy(node))
        elif len(controls) == 2:
            if node.type == 'qcurve':
                midpoint = tuple((a + b) / 2 for a, b in zip(controls[0], controls[1]))
                result.quadTo(*controls[0], *midpoint)
                result.quadTo(*controls[1], *xy(node))
            else:
                result.cubicTo(*controls[0], *controls[1], *xy(node))
            controls = []
        elif controls and node.type == 'qcurve':
            for index, control in enumerate(controls):
                target = (tuple((a + b) / 2 for a, b in zip(control, controls[index + 1]))
                          if index + 1 < len(controls) else xy(node))
                result.quadTo(*control, *target)
            controls = []
        elif not controls:
            result.lineTo(*xy(node))
        else:
            raise ValueError('Invalid outline control points')
    if controls:
        raise ValueError('Outline ends with loose control points')
    result.close()
    return result


def union_preview_fills(layer, plan, applied=False):
    """Subtract strokes from plain fills on the disposable preview.

    Keep fill contours together, so counter contours remain holes. The stroke
    outlines stay separate and unchanged, preserving their editing boundaries.
    Removing their covered area from the fill prevents opposite directions from
    cancelling where the fill and strokes overlap.
    """
    from glyphs_bridge import plain_fill
    fills = [path for path in layer.paths if plain_fill(path) and path.closed]
    if not fills or not plan:
        return False
    try:
        pathops = _pathops()
        combined = pathops.Path()
        for path in fills:
            combined.addPath(_skia_path(path, pathops))
        for _, outlines in plan:
            stroke = pathops.Path()
            for outline in outlines:
                stroke.addPath(_skia_path(outline, pathops))
            combined = pathops.op(combined, stroke, pathops.PathOp.DIFFERENCE)
        pen = _ContourPen()
        combined.draw(pen)
        replacements = generated_paths(fills[0], contours=pen.contours)
    except Exception as error:
        print('VariableStroke: preview union failed: %s' % error)
        return False
    for path in fills:
        layer.shapes.remove(path)
    if not applied:
        for path, _ in plan:
            layer.shapes.remove(path)
    for path in replacements:
        layer.shapes.append(path)
    if not applied:
        for _, outlines in plan:
            for outline in outlines:
                layer.shapes.append(outline)
    return True


def union_layer_outlines(layer):
    """Replace this plugin's overlapping outlines with a PathOps union.

    The export filter calls this on throwaway export layers only. On any
    failure it leaves the original paths in place so the user can still export
    with Glyphs' Remove Overlap setting disabled.
    """
    from GlyphsApp import GSPath
    paths = [shape for shape in layer.shapes
             if isinstance(shape, GSPath) and shape.attributes.get(OUTLINE_KEY)]
    if len(paths) < 2:
        return 0
    try:
        pathops = _pathops()
        pen = _ContourPen()
        pathops.union([_skia_path(path, pathops) for path in paths], pen)
        replacements = generated_paths(paths[0], contours=pen.contours)
        if not replacements:
            raise ValueError('Union removed every outline')
    except Exception as error:
        print('VariableStrokeExport: outline union failed: %s' % error)
        return 0
    for path in paths:
        layer.shapes.remove(path)
    for path in replacements:
        layer.shapes.append(path)
    return len(paths) - len(replacements)

"""Convert corresponding generated cubic contours to compatible quadratics.

Each corresponding cubic is subdivided at the same parameter values in every
master. The error bound compares the cubic's control polygon with the degree-
elevated quadratic, so it applies to the entire curve, not just samples.
"""
import math
from GlyphsApp import GSPath, GSNode, LINE, CURVE, OFFCURVE, QCURVE


def _mid(a, b):
    return ((a[0] + b[0]) * .5, (a[1] + b[1]) * .5)


def _split(c):
    a, b, d = _mid(c[0], c[1]), _mid(c[1], c[2]), _mid(c[2], c[3])
    e, f = _mid(a, b), _mid(b, d)
    g = _mid(e, f)
    return (c[0], a, e, g), (g, f, d, c[3])


def _control(c):
    return tuple((3*c[1][i] + 3*c[2][i] - c[0][i] - c[3][i]) / 4.0
                 for i in range(2))


def _error_bound(c, q):
    a = tuple((c[0][i] + 2*q[i]) / 3.0 for i in range(2))
    b = tuple((c[3][i] + 2*q[i]) / 3.0 for i in range(2))
    return max(math.hypot(*(c[1][i] - a[i] for i in range(2))),
               math.hypot(*(c[2][i] - b[i] for i in range(2))))


def compatible_curves(curves, tolerance=.25, depth=0):
    controls = [_control(c) for c in curves]
    if all(_error_bound(c, q) <= tolerance for c, q in zip(curves, controls)):
        return [[(q, c[3])] for c, q in zip(curves, controls)]
    if depth >= 12:
        raise ValueError('Unable to approximate cubic within tolerance')
    halves = [_split(c) for c in curves]
    left = compatible_curves([h[0] for h in halves], tolerance, depth + 1)
    right = compatible_curves([h[1] for h in halves], tolerance, depth + 1)
    return [a + b for a, b in zip(left, right)]


def _point(node):
    return (float(node.position.x), float(node.position.y))


def _plan(paths):
    nodes = [list(p.nodes) for p in paths]
    if not nodes or not nodes[0] or any(not p.closed for p in paths):
        return None
    types = [tuple(n.type for n in row) for row in nodes]
    if len(set(types)) != 1 or types[0][0] == OFFCURVE:
        return None
    results = [[(LINE, _point(row[0]))] for row in nodes]
    i, count = 1, len(nodes[0])
    while i <= count:
        kind = types[0][i % count]
        if kind == LINE:
            for result, row in zip(results, nodes):
                result.append((LINE, _point(row[i % count])))
            i += 1
        elif (kind == OFFCURVE and i + 2 <= count and
              types[0][(i + 1) % count] == OFFCURVE and
              types[0][(i + 2) % count] == CURVE):
            curves = [[_point(row[j % count]) for j in (i - 1, i, i + 1, i + 2)]
                      for row in nodes]
            for result, pieces in zip(results, compatible_curves(curves)):
                for control, end in pieces:
                    result.extend(((OFFCURVE, control), (QCURVE, end)))
            i += 3
        else:
            return None
    # The final endpoint coincides with the first on-curve point.
    for result in results:
        result[0] = (result[-1][0], result[0][1])
        result.pop()
    return results


def convert_glyph(glyph, is_generated):
    """Convert generated paths only; leave incompatible/non-generated paths alone."""
    layers = [layer for layer in glyph.layers
              if getattr(layer, 'isMasterLayer', False) or
              getattr(layer, 'isSpecialLayer', False)]
    if len(layers) < 2:
        return 0
    paths = [list(layer.paths) for layer in layers]
    if len({len(row) for row in paths}) != 1:
        return 0
    plans = []
    for group in zip(*paths):
        if not all(is_generated(path) for path in group):
            continue
        plan = _plan(group)
        if plan is None:
            continue
        plans.append((group, plan))
    for group, plan in plans:
        for layer, original, sequence in zip(layers, group, plan):
            path = GSPath()
            path.closed = True
            for key, value in dict(original.attributes or {}).items():
                path.attributes[key] = value
            for kind, pt in sequence:
                path.nodes.append(GSNode(pt, kind))
            index = list(layer.shapes).index(original)
            layer.shapes[index] = path
    return len(plans)

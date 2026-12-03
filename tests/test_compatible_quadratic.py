"""Compatible quadratic conversion preserves geometry and master topology."""
import math
import sys
import types
import unittest
from pathlib import Path

from test_bridge import fake, Node, Path as GSPath
fake.QCURVE = 'qcurve'
sys.path.insert(0, str(Path(__file__).resolve().parents[1] /
                       'VariableStrokeExport.glyphsFilter/Contents/Resources'))
import compatible_quadratic as quad


def cubic(c, t):
    s = 1-t
    return tuple(s**3*c[0][i] + 3*s*s*t*c[1][i] + 3*s*t*t*c[2][i] + t**3*c[3][i]
                 for i in range(2))


class CompatibleQuadraticTests(unittest.TestCase):
    def test_corresponding_curves_share_splits_and_respect_error(self):
        curves = [((0, 0), (0, 400), (400, -200), (500, 0)),
                  ((0, 0), (100, 10), (200, 20), (300, 0))]
        result = quad.compatible_curves(curves, tolerance=.25)
        self.assertEqual(len(result[0]), len(result[1]))
        # All splits are dyadic and the two masters use the same intervals.
        # The implementation's bound applies to every accepted segment.
        def check(curves):
            qs = [quad._control(c) for c in curves]
            if all(quad._error_bound(c, q) <= .25 for c, q in zip(curves, qs)):
                for c, q in zip(curves, qs):
                    for i in range(21):
                        t = i / 20
                        target = cubic(c, t)
                        point = tuple((1-t)**2*c[0][j] + 2*t*(1-t)*q[j] + t*t*c[3][j]
                                      for j in range(2))
                        self.assertLessEqual(math.dist(target, point), .25)
                return 1
            halves = [quad._split(c) for c in curves]
            return check([h[0] for h in halves]) + check([h[1] for h in halves])
        self.assertEqual(check(curves), len(result[0]))

    def test_only_compatible_generated_paths_are_converted(self):
        def path(y):
            p = GSPath([Node(0, y), Node(20, y+100, 'offcurve'),
                        Node(80, y+100, 'offcurve'), Node(100, y, 'curve'),
                        Node(0, y)], closed=True)
            p.nodes.pop()  # the last line closes the contour
            p.attributes['generated'] = True
            return p
        a, b = path(0), path(40)
        layers = [types.SimpleNamespace(paths=[p], shapes=[p], isMasterLayer=True,
                                        isSpecialLayer=False) for p in (a, b)]
        glyph = types.SimpleNamespace(layers=layers)
        self.assertEqual(quad.convert_glyph(glyph, lambda p: p.attributes.get('generated')), 1)
        self.assertEqual([n.type for n in layers[0].shapes[0].nodes],
                         [n.type for n in layers[1].shapes[0].nodes])
        self.assertIn('qcurve', [n.type for n in layers[0].shapes[0].nodes])
        self.assertEqual(quad.convert_glyph(glyph, lambda p: False), 0)

    def test_incompatible_node_types_are_left_untouched(self):
        first = GSPath([Node(0, 0), Node(100, 0)], closed=True)
        second = GSPath([Node(0, 0), Node(50, 0, 'curve')], closed=True)
        layers = [types.SimpleNamespace(paths=[p], shapes=[p], isMasterLayer=True,
                                        isSpecialLayer=False) for p in (first, second)]
        self.assertEqual(quad.convert_glyph(types.SimpleNamespace(layers=layers), lambda p: True), 0)
        self.assertIs(layers[0].shapes[0], first)

if __name__ == '__main__':
    unittest.main()

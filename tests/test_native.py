"""The C loops (native/stroke_native.c) against their Python twins, bit for bit."""
import math
import os
import random
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import variable_stroke_core as core

try:
    import _stroke_native as native
except ImportError:
    native = None


def bits(value):
    """The value with every number as its exact text, lists and tuples alike."""
    if isinstance(value, (list, tuple)):
        return [bits(item) for item in value]
    if value is None or isinstance(value, str):
        return value
    return float(value).hex()


@unittest.skipIf(native is None, 'the compiled module does not load here')
class NativeTests(unittest.TestCase):
    ROUNDS = 1500

    def setUp(self):
        self.random = random.Random(7)
        self.loaded = core._native

    def tearDown(self):
        core.use_native(self.loaded)

    def point(self):
        r = self.random
        kind = r.random()
        if kind < 0.2:  # whole units, as Glyphs has them, also as ints
            return (r.randrange(-50, 1000), r.randrange(-200, 900))
        if kind < 0.3:  # points that coincide or line up
            return (r.choice((0.0, 100.0)), r.choice((0.0, 100.0)))
        return (r.uniform(-200, 1200), r.uniform(-300, 1000))

    def cubic(self):
        return tuple(self.point() for _ in range(4))

    def same(self, name, *args):
        core.use_native(None)
        try:
            want = bits(getattr(core, name)(*args))
        except (ValueError, ZeroDivisionError, IndexError) as error:
            want = type(error)
        core.use_native(native)
        if isinstance(want, type):
            return
        self.assertEqual(bits(getattr(native, name)(*args)), want, (name, args))

    def test_vectors_and_curves(self):
        for _ in range(self.ROUNDS):
            a, b, c, d = self.cubic()
            t = self.random.choice((0, 1, 0.5, self.random.random()))
            self.same('length', a)
            self.same('unit', a)
            self.same('cubic', a, b, c, d, t)
            self.same('cubic_derivative', a, b, c, d, t)
            self.same('_point_segment_distance', a, b, c)
            self.same('_segment_intersection', a, b, c, d)
        for tiny in ((0, 0), (1e-12, 0), (3e-5, -4e-5), (1e9, 1e-9)):
            self.same('length', tiny)
            self.same('unit', tiny)

    def test_length_is_math_hypot(self):
        for _ in range(50000):
            p = (self.random.uniform(-1, 1) * 10 ** self.random.randrange(-8, 6),
                 self.random.uniform(-1, 1) * 10 ** self.random.randrange(-8, 6))
            self.assertEqual(native.length(p), math.hypot(*p))

    def test_fitting(self):
        r = self.random
        core.use_native(None)
        for _ in range(self.ROUNDS // 3):
            a, b = self.cubic(), self.cubic()
            count = r.randrange(1, 40)
            samples = [core._PYTHON['cubic'](*b, (i + 1) / (count + 1.0)) for i in range(count)]
            us = [(i + 1) / (count + 1.0) for i in range(count)]
            d0, d1 = (core._PYTHON['unit'](self.point()) for _ in range(2))
            self.same('_fit_distances', a, samples)
            self.same('_curve_distance', samples, a)
            self.same('_curve_distance', b, a)
            self.same('_nearest_on', samples + [a[0], a[1]], a[2])
            self.same('_handles', a[0], a[3], d0, d1, samples, us, r.uniform(0, 500))
            self.same('_refit_far', samples, a, r.random() < 0.5)
            tangents = [(core._PYTHON['cubic'](*a, t),
                         core._PYTHON['unit'](core._PYTHON['cubic_derivative'](*a, t)))
                        for t in us]
            targets = [(p, u, core.normal(u), 60.0) for p, u in tangents]
            shift = r.uniform(-60, 60)
            self.same('_ribbon_hits', tuple((x + shift, y) for x, y in a), targets)

    def test_curvature_at_a_smooth_node(self):
        for _ in range(self.ROUNDS):
            a, b = self.cubic(), self.cubic()
            b = (a[3],) + b[1:]
            self.same('_curvature_ratio', ('cubic', a), ('cubic', b), self.random.uniform(0.3, 3),
                      self.random.choice((None, 0.001, 0.02)))
        line = ('line', (a[0], a[1]))
        self.assertIs(native._curvature_ratio(line, ('cubic', b), 1.0, None)[0], line)

    def test_shear_band(self):
        for _ in range(self.ROUNDS // 10):
            a = self.cubic()
            b = tuple((x + 60, y + self.random.uniform(-9, 9)) for x, y in a)
            core.use_native(None)
            band = core._StrokeBand(('cubic', a), ('cubic', b))
            self.same('_band_score', band.samples, band.outward, band.opposite, band.thickness,
                      band.low, band.high, self.cubic(), b, 25.0, 40.0)

    def test_sides(self):
        r = self.random
        for _ in range(self.ROUNDS // 5):
            kind = r.choice(('line', 'cubic'))
            pts = self.cubic()[:2 if kind == 'line' else 4]
            nibs = [(r.uniform(5, 200), r.uniform(5, 200), r.uniform(-1.5, 1.5),
                     r.uniform(-200, 400), r.choice((0.0, r.uniform(-40, 40)))) for _ in range(2)]
            slopes = r.choice((None, ((r.uniform(-90, 90), r.uniform(-90, 90)),
                                      (r.uniform(-90, 90), r.uniform(-90, 90)))))
            found = []
            for module in (None, native):
                core.use_native(module)
                sides = core._side_pair(kind, pts, *nibs)
                for side in sides:
                    side.size_slopes = slopes
                sides[0]._edges.clear()
                found.append(bits([side.at(i / 7.0) for i in range(8) for side in sides]))
            self.assertEqual(*found)

    def test_whole_outlines(self):
        r = self.random
        for _ in range(60):
            points = [self.point() for _ in range(7)]
            segments = [('cubic', tuple(points[:4]), (r.uniform(10, 120), 40.0), 60.0),
                        ('cubic', tuple(points[3:]), 60.0, (r.uniform(10, 120), 30.0))]
            found = []
            for module in (None, native):
                core.use_native(module)
                core._EDGE_FITS.clear()
                core._fit_ribbon_scales.cache_clear()
                edges = {}
                contours = core.outline_curves(list(segments), False, 'round', 'flat', edges=edges)
                contours = core.settle_ribbon(contours, segments, edges)
                found.append(bits(contours))
            self.assertEqual(*found)

    def test_wrong_input_raises(self):
        for name in core.NATIVE_NAMES + ('_side_edges',):
            for args in ((), (None,), (None,) * 5, ('x',) * 7, ((1, 2), (3,), [None], 4)):
                with self.assertRaises((TypeError, ValueError, IndexError), msg=name):
                    getattr(native, name)(*args)

    def test_plugins_carry_the_same_module(self):
        built = (ROOT / '_stroke_native.abi3.so').read_bytes()
        for plugin in ('VariableStrokeTool.glyphsTool', 'VariableStrokeExport.glyphsFilter'):
            path = ROOT / plugin / 'Contents/Resources/_stroke_native.abi3.so'
            self.assertEqual(path.read_bytes(), built)


class FallbackTests(unittest.TestCase):
    def test_python_runs_without_the_module(self):
        code = ('import variable_stroke_core as c; assert c._native is None; '
                'print(len(c.outline_curves([("line", ((0, 0), (0, 500)), 60, 60)], False)))')
        result = subprocess.run([sys.executable, '-c', code], cwd=str(ROOT), text=True,
                                capture_output=True, env=dict(os.environ, VARIABLE_STROKE_PURE='1'))
        self.assertEqual((result.stdout.strip(), result.returncode), ('1', 0), result.stderr)


if __name__ == '__main__':
    unittest.main()

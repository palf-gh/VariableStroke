import math
import sys
import unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from variable_stroke_core import (outline, outline_curves, node_edges, nib_edges,
                                  move_outline_vertices, outline_direction_at_vertex,
                                  cap_curve_geometry, cap_curve_coordinates,
                                  _Side, _join, sub, unit, length, cubic,
                                  contour_crossings, crossing_loops, joined_outline,
                                  _winding, _flat_piece)


# A stroke down, left, up and right across itself: a square hole whose corner
# at (-10, 240) is where the last stroke runs into the first.
LOOP = [('line', ((0, 400), (0, 100)), 20, 20), ('line', ((0, 100), (-150, 100)), 20, 20),
        ('line', ((-150, 100), (-150, 250)), 20, 20),
        ('line', ((-150, 250), (150, 250)), 20, 20)]


def _windings(contours, points):
    polygons = [[p for piece in contour for _, p in _flat_piece(piece)[:-1]]
                for contour in contours]
    return [_winding(polygons, point) for point in points]


class GeometryTests(unittest.TestCase):
    def test_loop_is_found_with_the_crossings_around_its_overlap(self):
        contours = outline_curves(LOOP)
        every = contour_crossings(contours, holes_only=False)
        loops = crossing_loops(contours, every)
        self.assertEqual(len(loops), 1)
        points, corners, part = loops[0]
        self.assertEqual([every[x][0] for x in corners], [(-10.0, 240.0)])
        self.assertEqual(len(part), 4)  # the corners of the overlap behind the hole
        xs, ys = [p[0] for p in points], [p[1] for p in points]
        self.assertEqual((min(xs), max(xs), min(ys), max(ys)), (-140.0, -10.0, 110.0, 240.0))

    def test_joined_loop_is_one_outline_and_its_hole(self):
        contours = outline_curves(LOOP)
        every = contour_crossings(contours, holes_only=False)
        _, corners, part = crossing_loops(contours, every)[0]
        sharp = joined_outline(contours, every, part)
        self.assertEqual(len(sharp), 2)  # the outline and the hole, no overlap
        for contour in sharp:  # every contour stays closed and connected
            for piece, following in zip(contour, contour[1:] + contour[:1]):
                self.assertLess(length(sub(piece[1][-1], following[1][0])), 1e-6)
        grid = [(x, y) for x in range(-170, 170, 4) for y in range(80, 420, 4)]
        self.assertEqual([w != 0 for w in _windings(sharp, grid)],
                         [w != 0 for w in _windings(contours, grid)])
        rounded = joined_outline(contours, every, part, {x: 15 for x in corners})
        inside_corner, hole, ink = (-12, 238), (-60, 180), (0, 300)
        self.assertEqual(_windings(contours, [inside_corner])[0], 0)
        after = _windings(rounded, (inside_corner, hole, ink))
        self.assertNotEqual(after[0], 0)  # the corner of the hole is filled
        self.assertEqual(after[1], 0)
        self.assertNotEqual(after[2], 0)

    def test_hole_around_a_rounding_has_nodes_at_its_extremes(self):
        contours = outline_curves(LOOP)
        every = contour_crossings(contours, holes_only=False)
        _, corners, part = crossing_loops(contours, every)[0]
        for before, after in ((20, 20), (40, 10), (100, 60)):
            joined = joined_outline(contours, every, part,
                                    {x: {'before': before, 'after': after} for x in corners})
            hole = min(joined, key=len)
            nodes = [points[-1] for _, points in hole]
            # The square hole's top right is rounded: the nodes there are where
            # it is furthest right and furthest up.
            from variable_stroke_core import _piece_point
            points = [_piece_point(piece, i / 50.0) for piece in hole for i in range(51)]
            right = max(p[0] for p in points)
            top = max(p[1] for p in points)
            self.assertTrue(any(abs(n[0] - right) < 0.5 for n in nodes), (before, after))
            self.assertTrue(any(abs(n[1] - top) < 0.5 for n in nodes), (before, after))

    def test_rounding_end_near_a_node_goes_onto_it(self):
        contours = outline_curves(LOOP)
        every = contour_crossings(contours, holes_only=False)
        _, corners, part = crossing_loops(contours, every)[0]
        # The hole's edges are 130 long to the next corner: 129 ends on it.
        report = {}
        joined_outline(contours, every, part, {x: {'before': 129, 'after': 40} for x in corners},
                       report=report)
        self.assertAlmostEqual(report[corners[0]]['before'], 130.0)
        report = {}
        joined_outline(contours, every, part, {x: {'before': 127, 'after': 40} for x in corners},
                       report=report)
        self.assertAlmostEqual(report[corners[0]]['before'], 127.0)

    def test_joined_loop_keeps_one_structure_for_any_radius_or_width(self):
        def kinds(contours):
            return [[kind for kind, _ in contour] for contour in contours]
        def joined(width, radius):
            segments = [(kind, pts, width, width) for kind, pts, _, _ in LOOP]
            contours = outline_curves(segments)
            every = contour_crossings(contours, holes_only=False)
            _, corners, part = crossing_loops(contours, every)[0]
            return joined_outline(contours, every, part, {x: radius for x in corners})
        reference = kinds(joined(20, 0))
        for radius in (0, 5, 40, 400):
            for width in (10, 20, 40):
                self.assertEqual(kinds(joined(width, radius)), reference, (radius, width))

    def test_corner_slide_uses_line_before_curve_and_curve_handle_otherwise(self):
        point = (10, 10)
        curve = ('cubic', ((0, 0), (2, 8), (8, 6), point))
        line = ('line', (point, (20, 10)))
        direction = outline_direction_at_vertex([[curve]], point)
        self.assertAlmostEqual(direction[0], 1 / math.sqrt(5))
        self.assertAlmostEqual(direction[1], 2 / math.sqrt(5))
        direction = outline_direction_at_vertex([[curve, line]], point)
        self.assertEqual(direction, (1.0, 0.0))

    def test_moving_bezier_corner_preserves_its_handle_direction(self):
        curve = ('cubic', ((0, 0), (2, 8), (8, 6), (10, 10)))
        moved = move_outline_vertices([[curve]], {0: ((10, 10), (50, 50))},
                                      {0: ((-3, 4), (0, 0))})[0][0][1]
        self.assertEqual(moved[-1], (7, 14))
        self.assertEqual(moved[-2], (5, 10))
        self.assertEqual(sub(moved[-1], moved[-2]),
                         sub(curve[1][-1], curve[1][-2]))

    def test_corner_offset_moves_one_outline_vertex_without_changing_structure(self):
        segments = [('line', ((0, 0), (100, 0)), 20, 20),
                    ('line', ((100, 0), (100, 100)), 20, 20)]
        edges = {}
        original = outline_curves(segments, edges=edges)
        target = edges[1][0]
        moved = move_outline_vertices(original, edges, {1: ((-25, -10), (0, 0))})
        self.assertEqual(edges[1][0], (target[0]-25, target[1]-10))
        self.assertEqual([piece[0] for piece in moved[0]],
                         [piece[0] for piece in original[0]])
        for before, after in zip(moved[0], moved[0][1:] + moved[0][:1]):
            self.assertEqual(before[1][-1], after[1][0])
        self.assertIn(edges[1][0], [piece[1][0] for piece in moved[0]])

    def test_editable_cubic_caps_keep_endpoints_and_allow_concave_shape(self):
        segments = [('line', ((0, 0), (0, 100)), 20, 20)]
        settings = ((0.6, -0.5), (-0.4, -0.3))
        contour = outline_curves(segments, cap_start='curve', cap_end='curve',
                                 cap_end_curve=settings)[0]
        self.assertEqual([piece[0] for piece in contour],
                         ['line', 'cubic', 'line', 'cubic'])
        self.assertEqual(contour[1][1][0], (-10.0, 100.0))
        self.assertEqual(contour[1][1][-1], (10.0, 100.0))
        self.assertLess(contour[1][1][1][1], 100.0)
        self.assertLess(contour[1][1][2][1], 100.0)
        for before, after in zip(contour, contour[1:] + contour[:1]):
            self.assertEqual(before[1][-1], after[1][0])

    def test_cap_control_coordinates_follow_width_and_tangent(self):
        values = ((0.7, -0.2), (-0.6, 0.4))
        for left, right, tangent, at_end in (
                ((-10, 100), (10, 100), (0, 1), True),
                ((-20, 100), (20, 100), (0, 1), True),
                ((0, 10), (0, -10), (1, 0), False)):
            points, _ = cap_curve_geometry(left, right, tangent, at_end, values)
            for value, point in zip(values, points[1:3]):
                measured = cap_curve_coordinates(left, right, tangent, at_end, point)
                self.assertAlmostEqual(measured[0], value[0])
                self.assertAlmostEqual(measured[1], value[1])

    def test_curve_mode_preserves_each_cap_cut_and_ignores_round_and_ellipse(self):
        segments = [('line', ((0, 0), (100, 100)), 20, 20)]
        settings = ((0.6, -0.5), (-0.4, -0.3))
        for style in ('flat', 'square', 'horizontal', 'vertical', 'angle'):
            with self.subTest(style=style):
                straight = outline_curves(segments, cap_end=style)[0]
                curved = outline_curves(segments, cap_end=style,
                                        cap_end_curve=settings)[0]
                self.assertEqual(curved[1][0], 'cubic')
                self.assertEqual((curved[1][1][0], curved[1][1][-1]),
                                 (straight[1][1][0], straight[1][1][-1]))
        for style in ('round', 'ellipse'):
            self.assertEqual(outline_curves(segments, cap_end=style),
                             outline_curves(segments, cap_end=style,
                                            cap_end_curve=settings))

    def test_nib_angle_rotates_width_and_height_axes(self):
        left, right = nib_edges((0, 0), (1, 0), (165, 140, 0, 30))
        expected = math.hypot(165*math.sin(math.radians(30)),
                              140*math.cos(math.radians(30)))
        self.assertAlmostEqual(length(sub(left, right)), expected)
        self.assertAlmostEqual(left[1] - right[1], expected)
        self.assertAlmostEqual(left[0], -right[0])
        self.assertAlmostEqual(left[0], 0)
        plain = nib_edges((0, 0), (1, 0), (165, 140, 0, 0))
        self.assertEqual(plain, ((0.0, 70.0), (0.0, -70.0)))
        turned = nib_edges((0, 0), (1, 0), (165, 140, 0, 90))
        self.assertAlmostEqual(turned[0][1] - turned[1][1], 165)
        vertical = nib_edges((0, 0), (0, 1), (165, 140, 0, 90))
        self.assertAlmostEqual(vertical[0][0] - vertical[1][0], -140)

    def test_node_rotation_changes_only_its_own_width_section(self):
        nib0, nib1 = (165, 140, 0, 0), (165, 140, 0, 30)
        contour = outline_curves([('line', ((0, 0), (100, 0)), nib0, nib1)])[0]
        self.assertEqual(contour[0][1][0], (0.0, 70.0))
        self.assertEqual(contour[0][1][1][0], 100)
        self.assertGreater(contour[0][1][1][1], 70)
        self.assertLess(contour[2][1][0][1], -70)

    def test_nib_angle_crossing_180_does_not_turn_through_90(self):
        side = _Side('line', ((0, 0), (100, 0)),
                     (165, 40, 0, 179), (165, 40, 0, 1), 1)
        self.assertLess(side.at(0.5)[1], 25)
        self.assertAlmostEqual(side.at(0.5)[1], 20, delta=0.1)

    def test_line_after_smooth_join_takes_next_corner(self):
        # J: a curve flowing smoothly into a short stem, then a corner into
        # the top bar. The stem's sides must end at that corner's join.
        segments = [('cubic', ((0, 0), (354, 0), (447, 225), (447, 534)), 90, 90),
                    ('line', ((447, 534), (447, 670)), 90, 90),
                    ('line', ((447, 670), (98, 670)), 90, 90)]
        contour = outline_curves(segments)[0]
        for (_, before), (_, after) in zip(contour, contour[1:] + contour[:1]):
            self.assertLess(length(sub(before[-1], after[0])), 1e-6)

    def test_smooth_centerline_join_preserves_outline_tangent(self):
        nib0, nib1, nib2 = ((165, 140, 0, 0),
                              (165, 140, 0, 0),
                              (165, 70, 0, 0))
        segments = [
            ('cubic', ((0, 0), (70, 0), (130, 100), (200, 100)), nib0, nib1),
            ('cubic', ((200, 100), (270, 100), (330, 0), (400, 0)), nib1, nib2),
        ]
        contour = outline_curves(segments)[0]
        for incoming, outgoing in ((contour[0][1], contour[1][1]),
                                    (contour[3][1], contour[4][1])):
            before = unit(sub(incoming[-1], incoming[-2]))
            after = unit(sub(outgoing[1], outgoing[0]))
            self.assertGreater(before[0]*after[0] + before[1]*after[1], 0.995)

    def test_nearly_smooth_svg_join_stays_smooth_at_heavy_width(self):
        # SVG: M0,78.928c100-95,285-115,349,0c53,95,216,103,305,41
        nib = (165, 140, 0, 0)
        segments = [
            ('cubic', ((0, 78.928), (100, -16.072), (285, -36.072),
                       (349, 78.928)), nib, nib),
            ('cubic', ((349, 78.928), (402, 173.928), (565, 181.928),
                       (654, 119.928)), nib, nib),
        ]
        contour = outline_curves(segments)[0]
        for incoming, outgoing in ((contour[0][1], contour[1][1]),
                                    (contour[3][1], contour[4][1])):
            before = unit(sub(incoming[-1], incoming[-2]))
            after = unit(sub(outgoing[1], outgoing[0]))
            self.assertGreater(before[0]*after[0] + before[1]*after[1], 0.995)

    def test_nearby_svg_paths_keep_nearby_outlines(self):
        nib = (165, 140, 0, 0)
        outlines = []
        for y, first_control, second_control in ((33.374, 48, -41),
                                                  (33.224, 49, -42)):
            segments = [
                ('cubic', ((0, y), (100, y-95), (227, y+first_control),
                           (349, y)), nib, nib),
                ('cubic', ((349, y), (453, y+second_control), (565, y+103),
                           (654, y+41)), nib, nib),
            ]
            outlines.append(outline_curves(segments)[0])
        for index in (0, 1, 3, 4):
            first, second = outlines[0][index][1], outlines[1][index][1]
            for p, q in zip(first, second):
                self.assertLess(length(sub(p, q)), 3.0)

    def test_nearby_svg_paths_across_gentle_curve_threshold(self):
        nib = (165, 140, 0, 0)
        outlines = []
        for y, x, first_control, second_control in ((29.7, 244, 75, -74),
                                                     (29.823, 243, 74, -73)):
            segments = [
                ('cubic', ((0, y), (100, y-95), (x, y+first_control),
                           (349, y)), nib, nib),
                ('cubic', ((349, y), (453, y+second_control), (565, y+103),
                           (654, y+41)), nib, nib),
            ]
            outlines.append(outline_curves(segments)[0])
        for index in (0, 1, 3, 4):
            for p, q in zip(outlines[0][index][1], outlines[1][index][1]):
                self.assertLess(length(sub(p, q)), 3.0)

    def test_rotated_smooth_node_keeps_source_handle_angle(self):
        plain, tilted = (165, 140, 0, 0), (165, 140, 0, 30)
        segments = [
            ('cubic', ((0, 0), (70, 0), (130, 100), (200, 100)), plain, tilted),
            ('cubic', ((200, 100), (270, 100), (330, 0), (400, 0)), tilted, plain),
        ]
        contour = outline_curves(segments)[0]
        for incoming, outgoing in ((contour[0][1], contour[1][1]),
                                    (contour[3][1], contour[4][1])):
            self.assertEqual(incoming[-1], outgoing[0])
            before = sub(incoming[-1], incoming[-2])
            after = sub(outgoing[1], outgoing[0])
            self.assertGreater(length(before), 1)
            self.assertGreater(length(after), 1)
            self.assertAlmostEqual(before[1], 0, places=5)
            self.assertAlmostEqual(after[1], 0, places=5)

    def test_cut_extension_does_not_change_the_curve_handles(self):
        segment = [('cubic', ((0, 0), (50, 50), (150, 100), (200, 150)),
                    (120, 80, 0), (120, 80, 0))]
        flat = outline_curves(segment)[0]
        cut = outline_curves(segment, cap_end='horizontal')[0]
        # The right side extends its existing cubic polynomial, so the original
        # curve interval is identical even though the endpoint moves.
        from variable_stroke_core import cubic, length
        original = tuple(reversed(flat[2][1]))
        extended = tuple(reversed(cut[2][1]))
        factor = length(sub(extended[1], extended[0])) / \
                 length(sub(original[1], original[0]))
        self.assertGreater(factor, 1)
        for i in range(11):
            u = i/(10*factor)
            self.assertLess(length(sub(cubic(*extended, u), cubic(*original, u*factor))),
                            1e-6)
        self.assertEqual(len(cut), len(flat))
        self.assertTrue(all(abs(point[1]-150) < 1e-6 for point in cut[1][1]))

    def test_shallow_cut_keeps_the_long_edge_beside_the_centerline(self):
        # The sweeping stroke of 夜: a horizontal cut at a stroke ending under 20
        # degrees from horizontal reaches far along the inner edge. Both edges
        # must stay as far from the centerline as each other.
        import variable_stroke_core as core
        # Exact continuation of the cubic, then the refit beyond the travel limit.
        for limit, tolerance in ((core.CUT_LIMIT, 1.0), (0.5, 3.0)):
            saved, core.CUT_LIMIT = core.CUT_LIMIT, limit
            usable, core._usable_cap = core._usable_cap, lambda style, *args: style
            try:
                segments = [('line', ((1000, 510), (1000, 420)), (40, 30, 0), (40, 30, 0)),
                            ('cubic', ((1000, 420), (1000, 273), (899, 58), (445, -72)),
                             (40, 30, 0), (25.36, 25.26, 0))]
                contour = outline_curves(segments, cap_end='horizontal')[0]
            finally:
                core.CUT_LIMIT, core._usable_cap = saved, usable
            outer, inner = contour[1][1], contour[3][1]
            self.assertAlmostEqual(inner[0][1], -72, places=6)
            edges = [[cubic(*edge, i/400.0) for i in range(401)] for edge in (outer, inner)]
            for i in range(1, 10):
                center = cubic(*segments[1][1], i/10.0)
                distances = [min(length(sub(p, center)) for p in edge) for edge in edges]
                self.assertLess(abs(distances[0] - distances[1]), tolerance)

    def test_growing_nib_does_not_swell_past_its_ends(self):
        # The right sweep of 夜 (Condensed ExtraLight High-Contrast): the width
        # axis grows while the stroke turns towards the thinner height axis.
        pts = ((392, 560), (418, 328), (514, 37), (740, -91))
        left = _Side('cubic', pts, (12.24, 20, 0), (54.32, 27.16, 0), 1)
        right = _Side('cubic', pts, (12.24, 20, 0), (54.32, 27.16, 0), -1)
        thickness = [length(sub(left.at(i/40.0), right.at(i/40.0))) for i in range(41)]
        self.assertLessEqual(max(thickness), thickness[-1] + 1e-6)
        self.assertTrue(all(b >= a - 1e-6 for a, b in zip(thickness, thickness[1:])))

    def test_unchanged_nib_still_thickens_where_the_stroke_turns(self):
        pts = ((0, 100), (55, 100), (100, 55), (100, 0))  # horizontal into vertical
        nib = (60, 20, 0)
        left, right = _Side('cubic', pts, nib, nib, 1), _Side('cubic', pts, nib, nib, -1)
        middle = length(sub(left.at(0.5), right.at(0.5)))
        self.assertGreater(middle, length(sub(left.at(0.0), right.at(0.0))) + 10)

    def test_horizontal_cut_holds_on_a_stroke_nine_degrees_from_horizontal(self):
        # The left sweep of 夢 (Wide ExtraLight Low-Contrast).
        segments = [('line', ((985, 255), (985, 204)), (40, 40, 0), (40, 40, 0)),
                    ('cubic', ((985, 204), (985, 74), (658, 6), (172, -72)),
                     (40, 40, 0), (40, 25.16, 0))]
        contour = outline_curves(segments, cap_end='horizontal')[0]
        cut = contour[2]
        self.assertEqual(cut[0], 'line')
        self.assertTrue(all(abs(point[1] + 72) < 1e-6 for point in cut[1]))
        self.assertTrue(cut[1][1][0] < 172 < cut[1][0][0])

    def test_cut_corner_widgets_stay_on_the_cut(self):
        segment = [('cubic', ((0, 0), (50, 50), (150, 100), (200, 150)),
                    (120, 80, 0), (120, 80, 0))]
        report = []
        outline_curves(segment, cap_end='horizontal',
                       corner_radii=[None, {'outer': 10}], report=report)
        self.assertEqual(len(report), 2)
        self.assertTrue(all(widget['node'] == 1 and widget['cap'] and
                            abs(widget['corner'][1]-150) < 1e-6 for widget in report))

    def test_gentle_centerline_keeps_a_forward_outline_at_large_width(self):
        from variable_stroke_core import cubic
        side = _Side('cubic', ((0, 0), (100, 10), (200, 90), (300, 100)),
                     800, 800, -1)
        controls = side.piece()[1]
        chord = unit(sub(controls[-1], controls[0]))
        points = [cubic(*controls, i/32.0) for i in range(33)]
        progress = [p[0]*chord[0] + p[1]*chord[1] for p in points]
        self.assertTrue(all(b > a for a, b in zip(progress, progress[1:])))
        last_handle = unit(sub(controls[-1], controls[-2]))
        self.assertGreater(last_handle[0]*chord[0] + last_handle[1]*chord[1], 0.5)

    def test_gentle_bend_remains_visible_in_wide_outline(self):
        from variable_stroke_core import cubic, normal
        source = ((0, 0), (70, 20), (230, 120), (300, 100))
        side = _Side('cubic', source, 200, 200, -1)
        edge = side.piece()[1]
        bend_normal = normal(unit(sub(source[-1], source[0])))

        def bend(points):
            middle = cubic(*points, 0.5)
            chord_middle = tuple((a+b)*0.5 for a, b in zip(points[0], points[-1]))
            return sum((middle[i]-chord_middle[i])*bend_normal[i] for i in range(2))

        self.assertGreater(bend(edge)/bend(source), 0.65)
        direction = unit(sub(edge[-1], edge[0]))
        positions = [cubic(*edge, i/32.0) for i in range(33)]
        progress = [sum(p[j]*direction[j] for j in range(2)) for p in positions]
        self.assertTrue(all(b > a for a, b in zip(progress, progress[1:])))

    def test_curved_cut_keeps_variable_outline_structure(self):
        points = ((0, 0), (50, 50), (150, 100), (200, 150))
        for style in ('horizontal', 'vertical', 'angle', 'square'):
            counts = set()
            for width in (30, 120, 300, 600):
                segment = [('cubic', points, width, width)]
                contour = outline_curves(segment, cap_end=style, end_angle=10)[0]
                counts.add(len(contour))
                if style == 'horizontal':
                    self.assertTrue(all(abs(p[1]-150) < 1e-4
                                        for p in contour[1][1]))
                    start_cut = outline_curves(segment, cap_start='horizontal')[0][-1][1]
                    self.assertTrue(all(abs(p[1]) < 1e-4 for p in start_cut))
            self.assertEqual(counts, {4})

    def test_curve_line_corner_follows_curve_or_bends_smoothly(self):
        points = ((0, 0), (100, 0), (200, 50), (300, 50))
        for sign in (-1, 1):
            curve = _Side('cubic', points, 200, 200, sign)
            following = _Side('line', ((300, 50), (300, 200)), 200, 200, sign)
            _join(curve, following, 200)
            self.assertEqual(curve.end, following.start)
            self.assertIsNotNone(curve.override_piece)
            controls = curve.override_piece[1]
            from variable_stroke_core import cubic
            samples = [cubic(*controls, i/32.0) for i in range(33)]
            progress = [p[0] for p in samples]
            self.assertTrue(all(b >= a for a, b in zip(progress, progress[1:])))

    def test_bulging_ear_keeps_the_thin_stroke_on_its_nib(self):
        """A corner trim must not aim a forward handle along the chord.

        The thin 阝 ear bends about 60 degrees off its chord. Treating that
        tangent as a backwards handle swells the inner edge to several times
        the nib.
        """
        nib = (14, 13, 0)
        segments = [
            ('line', ((112, -120), (112, 730)), nib, nib),
            ('line', ((112, 730), (306, 730)), nib, nib),
            ('cubic', ((306, 730), (290, 643), (259, 534), (231, 466)), nib, nib),
            ('cubic', ((231, 466), (334, 415), (342, 266), (242, 124)), nib, nib),
        ]
        contour = outline_curves(segments, cap_start='flat', cap_end='horizontal',
                                 end_angle=100)[0]
        centre = ((231.0, 466.0), (334.0, 415.0), (342.0, 266.0), (242.0, 124.0))
        centre_samples = [cubic(*centre, i/80.0) for i in range(81)]
        ear = next(points for kind, points in contour
                   if kind == 'cubic' and abs(points[0][1]-124) < 2)
        # The miter at the corner may stand off the centreline. The run of the
        # edge has to stay on the nib (half of 14).
        for i in range(2, 16):
            point = cubic(*ear, i/16.0)
            distance = min(math.dist(point, sample) for sample in centre_samples)
            self.assertLess(distance, 8.2)

    def test_long_curve_line_miter_keeps_a_visible_turn(self):
        from variable_stroke_core import cubic, _bend_curve_endpoint
        nib = (240, 326, 0)
        line = _Side('line', ((282, 0), (282, 415)), nib, nib, 1)
        curve = _Side('cubic', ((282, 415), (362, 291), (575, 232), (646, 212)),
                      nib, nib, 1)
        original = curve.piece()[1]
        _join(line, curve, 240)
        controls = curve.override_piece[1]
        plain = _bend_curve_endpoint(original, False, curve.start)
        self.assertEqual(line.end, curve.start)
        def nearest(piece, point):
            return min(math.dist(cubic(*piece, i/100.0), point)
                       for i in range(101))
        self.assertLess(sum(nearest(controls, curve.at(t)) for t in (0.25, 0.5)),
                        sum(nearest(plain, curve.at(t)) for t in (0.25, 0.5)))
        # The first tangent still reads as an extension of the blue curve,
        # rather than turning almost vertical at the miter.
        self.assertGreater(unit(sub(controls[1], controls[0]))[0], 0.25)
        points = [cubic(*controls, i/32.0) for i in range(33)]
        vectors = [sub(b, a) for a, b in zip(points, points[1:])]
        self.assertTrue(all(a[0]*b[1]-a[1]*b[0] > 0
                            for a, b in zip(vectors, vectors[1:])))

    def test_two_curved_mountain_sides_keep_their_offset_shape(self):
        from variable_stroke_core import cubic, _bend_curve_endpoint
        nib = (430, 340, 0)
        left_points = ((289, 709), (459, 612), (755, 311), (834, 227))
        right_points = ((834, 227), (913, 311), (1209, 612), (1379, 709))
        left = _Side('cubic', left_points, nib, nib, -1)
        right = _Side('cubic', right_points, nib, nib, -1)
        original = left.piece()[1]
        _join(left, right, 430)
        actual = left.override_piece[1]
        plain = _bend_curve_endpoint(original, True, left.end)
        self.assertEqual(left.end, right.start)
        def nearest(controls, target):
            return min(math.dist(cubic(*controls, i/100.0), target)
                       for i in range(101))
        self.assertLess(nearest(actual, left.at(0.5)),
                        nearest(plain, left.at(0.5)))
        samples = [cubic(*actual, i/32.0) for i in range(33)]
        directions = [sub(b, a) for a, b in zip(samples, samples[1:])]
        self.assertTrue(all(v[0] > 0 and v[1] < 0 for v in directions))

    def test_svg_curve_corner_tracks_width_derived_offset(self):
        from variable_stroke_core import cubic
        points = ((0, 457), (31, 419), (114, 385), (142, 377))
        nib = (95, 140, 0)
        for sign in (-1, 1):
            line = _Side('line', ((0, 0), (0, 457)), nib, nib, sign)
            curve = _Side('cubic', points, nib, nib, sign)
            _join(line, curve, 95)
            self.assertAlmostEqual(line.end[0], sign*-47.5, places=5)
            self.assertEqual(line.end, curve.start)
            controls = curve.override_piece[1]
            outline = [cubic(*controls, i/100.0) for i in range(101)]
            for t in (0.5, 0.75):
                self.assertLess(min(math.dist(curve.at(t), point)
                                    for point in outline), 10)

    def test_svg_open_path_keeps_inside_gentler_than_outside(self):
        from variable_stroke_core import _normalized_bend
        nib = (95, 140, 0)
        segments = [
            ('line', ((142, 512), (142, 0)), nib, nib),
            ('line', ((142, 0), (0, 0)), nib, nib),
            ('line', ((0, 0), (0, 457)), nib, nib),
            ('cubic', ((0, 457), (31, 419), (114, 385), (142, 377)), nib, nib),
        ]
        contour = outline_curves(segments, cap_end='vertical')[0]
        outside = abs(_normalized_bend(contour[3][1]))
        inside = abs(_normalized_bend(contour[5][1]))
        self.assertGreater(outside, 1.4*inside)
        source = abs(_normalized_bend(segments[-1][1]))
        self.assertGreater(outside, 1.2*source)
        self.assertLess(inside, source)

    def test_svg_mountain_inner_peak_trims_at_offset_crossing(self):
        left = ((0, 315), (93, 251), (306, 55), (357, 0))
        right = ((357, 0), (408, 55), (621, 251), (714, 315))
        nib = (165, 140, 0)
        a = _Side('cubic', left, nib, nib, 1)
        b = _Side('cubic', right, nib, nib, 1)
        _join(a, b, 165)
        self.assertEqual(a.end, b.start)
        self.assertAlmostEqual(a.end[0], 357)
        self.assertLess(math.dist(a.at(a.tb), a.end), 0.5)

    def test_svg_mountain_horizontal_cuts_follow_curves(self):
        from variable_stroke_core import _normalized_bend
        left = ((0, 315), (93, 251), (306, 55), (357, 0))
        right = ((357, 0), (408, 55), (621, 251), (714, 315))
        nib = (165, 140, 0)
        contour = outline_curves([('cubic', left, nib, nib),
                                  ('cubic', right, nib, nib)],
                                 cap_start='horizontal', cap_end='horizontal')[0]
        for cap in (contour[2], contour[-1]):
            self.assertEqual(cap[0], 'line')
            self.assertTrue(all(abs(p[1]-315) < 1e-6 for p in cap[1]))
        self.assertGreater(abs(_normalized_bend(contour[4][1])),
                           abs(_normalized_bend(contour[0][1])))
        self.assertGreater(abs(_normalized_bend(contour[4][1])),
                           1.1*abs(_normalized_bend(left)))

    def test_width_and_height_follow_stroke_direction_independently(self):
        for angle in (0, 15):
            horizontal = nib_edges((0, 0), (1, 0), (200, 30, 0), angle)
            vertical = nib_edges((0, 0), (0, 1), (200, 30, 0), angle)
            diagonal = nib_edges((0, 0), (1, 1), (200, 30, 0), angle)
            self.assertAlmostEqual(horizontal[0][1] - horizontal[1][1], 30)
            self.assertAlmostEqual(vertical[1][0] - vertical[0][0], 200)
            self.assertLess(30, math.dist(*diagonal))
            self.assertLess(math.dist(*diagonal), 200)

    def test_thick_curve_follows_offset_tangents(self):
        side = _Side('cubic', ((0, 0), (0, 100), (90, 200), (110, 300)),
                     220, 360, 1)
        p0, c1, c2, p3 = side.piece()[1]
        for actual, fitted in ((side.edge_tangent(0), unit(sub(c1, p0))),
                               (side.edge_tangent(1), unit(sub(p3, c2)))):
            self.assertGreater(actual[0]*fitted[0] + actual[1]*fitted[1], 0.999)

    def test_moved_curve_ends_do_not_create_spurious_s_bend(self):
        from variable_stroke_core import cubic
        side = _Side('cubic', ((0, 0), (95, 11), (261, 103), (320, 160)),
                     (134, 106, 0), (99, 113, 0), -1)
        side.start = (side.start[0]-9, side.start[1]+100)
        side.end = (side.end[0]+70, side.end[1]+95)
        controls = side.piece()[1]
        points = [cubic(*controls, i/20.0) for i in range(21)]
        vectors = [sub(b, a) for a, b in zip(points, points[1:])]
        turns = [a[0]*b[1]-a[1]*b[0] for a, b in zip(vectors, vectors[1:])]
        self.assertTrue(all(turn > 0 for turn in turns))

    def test_variable_width_vertical_line(self):
        poly = outline([('line', ((0, 0), (0, 100)), 20, 40)])[0]
        self.assertIn((-10.0, 0.0), poly)
        self.assertIn((10.0, 0.0), poly)
        self.assertIn((-20.0, 100.0), poly)
        self.assertIn((20.0, 100.0), poly)

    def test_absolute_cuts_through_endpoints(self):
        seg = [('line', ((0, 0), (100, 80)), 20, 20)]
        horizontal = outline(seg, cap_start='horizontal', cap_end='horizontal')[0]
        self.assertEqual(horizontal[0][1], 0)
        self.assertEqual(horizontal[-1][1], 0)
        self.assertEqual(sum(1 for _, y in horizontal if y == 80), 2)
        vertical = outline(seg, cap_start='vertical', cap_end='vertical')[0]
        self.assertEqual(vertical[0][0], 0)
        self.assertEqual(vertical[-1][0], 0)

    def test_cut_line_end_beside_a_smooth_curve_cuts_both_sides(self):
        # A straight end joined smoothly to a curve: the smooth join stores the
        # line's piece, and the cut must still move both of its corners.
        nib = (90, 20, 0, 0)
        segments = [('line', ((222, 32), (222, 167)), nib, nib),
                    ('cubic', ((222, 167), (222, 319), (281, 421), (453, 421)), nib, nib),
                    ('line', ((453, 421), (633, 421)), nib, nib)]
        for style, angle in (('horizontal', 0.0), ('angle', 18.0)):
            contour = outline_curves(segments, False, style, style, start_angle=angle,
                                     end_angle=angle)[0]
            m = (-math.sin(math.radians(angle)), math.cos(math.radians(angle)))
            for node in ((222, 32), (633, 421)):
                on_cut = [point for point in (segment[1][0] for segment in contour)
                          if abs((point[0]-node[0])*m[0] + (point[1]-node[1])*m[1]) < 1e-6]
                if style == 'horizontal' and node == (633, 421):
                    continue  # parallel to the stroke: falls back to flat
                with self.subTest(style=style, node=node):
                    self.assertEqual(len(on_cut), 2)

    def test_flat_nib_bend_edges_turn_one_way(self):
        # A wide, flat nib from a stem into a thin diagonal: the true offsets bend
        # back (inner notch, outer flattening). Both edges turn as one fillet.
        nib = (90, 20, 0, 0)
        segments = [('line', ((0, 227), (0, 144)), nib, nib),
                    ('cubic', ((0, 144), (0, 67), (78, 89), (113, 102)), nib, nib),
                    ('line', ((113, 102), (162, 121)), nib, nib)]
        contour = outline_curves(segments)[0]
        for start in ((45.0, 144.0), (-45.0, 144.0)):
            edge = next(points for kind, points in contour
                        if kind == 'cubic' and start in (points[0], points[3]))
            samples = [cubic(*edge, i/32.0) for i in range(33)]
            turns = [math.atan2(a[0]*b[1]-a[1]*b[0], a[0]*b[0]+a[1]*b[1])
                     for a, b in ((sub(q, p), sub(r, q)) for p, q, r
                                  in zip(samples, samples[1:], samples[2:]))]
            with self.subTest(start=start):
                self.assertTrue(all(t >= -1e-9 for t in turns) or
                                all(t <= 1e-9 for t in turns))
                if start[0] > 0:  # inner edge stays off the stem's outside
                    self.assertGreaterEqual(min(x for x, _ in samples), 45.0 - 1e-6)
                else:  # outer edge no further out than the stem's half width
                    self.assertGreaterEqual(min(x for x, _ in samples), -45.0 - 1e-6)

    def test_round_nib_bends_keep_their_fit(self):
        segments = [('line', ((0, 227), (0, 144)), 60, 60),
                    ('cubic', ((0, 144), (0, 67), (78, 89), (113, 102)), 60, 60),
                    ('line', ((113, 102), (162, 121)), 60, 60)]
        import variable_stroke_core as core
        saved = core.FILLET_REVERSE
        try:
            core.FILLET_REVERSE = float('inf')
            plain = outline_curves(segments)
        finally:
            core.FILLET_REVERSE = saved
        self.assertEqual(outline_curves(segments), plain)

    def test_square_and_round_extend(self):
        seg = [('line', ((0, 0), (100, 0)), 20, 20)]
        square = outline(seg, cap_start='square', cap_end='square')[0]
        self.assertAlmostEqual(min(x for x, _ in square), -10)
        self.assertAlmostEqual(max(x for x, _ in square), 110)
        round_poly = outline(seg, cap_start='round', cap_end='round')[0]
        self.assertLess(min(x for x, _ in round_poly), 0)
        self.assertGreater(max(x for x, _ in round_poly), 100)

    def test_cubic_and_closed_path(self):
        cubic = [('cubic', ((0, 0), (0, 50), (100, 50), (100, 0)), 20, 30)]
        self.assertGreater(len(outline(cubic)[0]), 20)
        square = [
            ('line', ((0, 0), (100, 0)), 20, 20),
            ('line', ((100, 0), (100, 100)), 20, 20),
            ('line', ((100, 100), (0, 100)), 20, 20),
            ('line', ((0, 100), (0, 0)), 20, 20),
        ]
        self.assertEqual(len(outline(square, closed=True)), 2)

    def test_bezier_fit_and_caps(self):
        seg = [('cubic', ((0, 0), (0, 80), (100, 80), (100, 0)), 20, 40)]
        contour = outline_curves(seg, cap_start='round', cap_end='horizontal')[0]
        self.assertTrue(any(kind == 'cubic' for kind, _ in contour))
        self.assertTrue(any(kind == 'line' for kind, _ in contour))
        horizontal = [points for kind, points in contour if kind == 'line'
                      and abs(points[0][1]) < 0.001 and abs(points[-1][1]) < 0.001]
        self.assertTrue(horizontal)

    def test_ellipse_cap_uses_along_path_nib_dimension(self):
        horizontal = [('line', ((0, 0), (100, 0)), (165, 140, 0, 0),
                       (165, 140, 0, 0))]
        round_end = outline_curves(horizontal, cap_end='round')[0]
        ellipse_end = outline_curves(horizontal, cap_end='ellipse')[0]
        self.assertEqual([kind for kind, _ in round_end],
                         [kind for kind, _ in ellipse_end])
        self.assertAlmostEqual(max(points[-1][0] for _, points in round_end), 170)
        self.assertAlmostEqual(max(points[-1][0] for _, points in ellipse_end), 182.5)
        vertical = [('line', ((0, 0), (0, 100)), (165, 140, 0, 0),
                     (165, 140, 0, 0))]
        vertical_end = outline_curves(vertical, cap_end='ellipse')[0]
        self.assertAlmostEqual(max(points[-1][1] for _, points in vertical_end), 170)

    def test_rotated_ellipse_cap_follows_the_previewed_nib(self):
        from variable_stroke_core import cubic, ellipse_nib_edges
        nib = (165, 70, 0.2, 30)
        contour = outline_curves([('line', ((0, 0), (100, 0)), nib, nib)],
                                 cap_end='ellipse')[0]
        left, right = ellipse_nib_edges((100, 0), (1, 0), nib)
        self.assertEqual(contour[0][1][-1], left)
        self.assertEqual(contour[1][1][0], left)
        self.assertEqual(contour[2][1][-1], right)
        self.assertEqual(contour[3][1][0], right)
        center = tuple((a+b)/2 for a, b in zip(left, right))
        angle = math.radians(nib[3])
        u = (math.cos(angle), math.sin(angle))
        v = (-u[1], u[0])
        for piece in contour[1:3]:
            for index in range(33):
                delta = sub(cubic(*piece[1], index/32), center)
                x = sum(a*b for a, b in zip(delta, u)) / (nib[0]/2)
                y = sum(a*b for a, b in zip(delta, v)) / (nib[1]/2)
                self.assertAlmostEqual(x*x + y*y, 1, delta=0.001)

    def test_corner_handles_sit_on_the_outline_corner(self):
        segments = [('line', ((0, 0), (300, 0)), (40, 40, 0), (40, 40, 0)),
                    ('line', ((300, 0), (300, 300)), (100, 100, 0), (100, 100, 0))]
        edges = node_edges(segments)
        left, right = edges[1]
        # Turning left: the left side is the inner corner, the right side the miter.
        self.assertAlmostEqual(left[0], 250.0)
        self.assertAlmostEqual(left[1], 20.0)
        self.assertAlmostEqual(right[0], 350.0)
        self.assertAlmostEqual(right[1], -20.0)
        self.assertEqual(sorted(edges), [0, 1, 2])

    def test_corner_midpoint_moves_linearly_with_tension(self):
        segments = [('line', ((0, 0), (200, 0)), 40, 40),
                    ('line', ((200, 0), (200, 200)), 40, 40)]
        reports = []
        for tension in (100, 150):
            report = []
            outline_curves(segments, corner_radii=[None,
                {'outer': 40, 'inner': 40, 'tension': tension, 'ratio': 100}],
                report=report)
            reports.append(report)
        for first, second in zip(*reports):
            predicted = tuple(first['middle'][axis] +
                              first['middle_slope'][axis] * 50 for axis in (0, 1))
            self.assertAlmostEqual(predicted[0], second['middle'][0])
            self.assertAlmostEqual(predicted[1], second['middle'][1])

    def test_custom_angle_cut(self):
        seg = [('line', ((0, 0), (0, 300)), 60, 60)]
        contour = outline_curves(seg, False, 'flat', 'angle', end_angle=30)[0]
        # The cap remains one line through (0, 300).
        cap = contour[1][1]
        (x0, y0), (x1, y1) = cap
        self.assertAlmostEqual(math.degrees(math.atan2(y1 - y0, x1 - x0)) % 180, 30, places=3)
        self.assertAlmostEqual((y0 - 300) * math.cos(math.radians(30)) -
                               x0 * math.sin(math.radians(30)), 0, places=3)

    def test_miter_limit_cuts_the_point_off_as_affinity_does(self):
        # A V of two lines meeting at the node (200, 40); half width 15.
        segs = [('line', ((0, 100), (200, 40)), 30, 30), ('line', ((200, 40), (0, -20)), 30, 30)]
        def tip(limit):
            contour = outline_curves(segs, bevels=[None, ('clip', limit), None])[0]
            return contour[0][1][1], contour[1][1][1]  # the ends of the cut line
        a, b = tip(0)  # 0: a bevel
        bevel = outline_curves(segs, bevels=[None, 'bevel', None])[0]
        self.assertEqual((a, b), (bevel[0][1][1], bevel[1][1][1]))
        for limit in (1, 2, 3):  # cut across the corner `limit` half widths out
            a, b = tip(limit)
            self.assertAlmostEqual(a[0], 200 + limit * 15, places=6)
            self.assertAlmostEqual(b[0], 200 + limit * 15, places=6)
        a, b = tip(10)  # beyond the full miter: a point, the cut line of no size
        self.assertEqual(a, b)
        self.assertAlmostEqual(a[1], 40.0, places=6)
        # The cut moves smoothly into the point.
        previous = None
        for step in range(0, 81):
            a, b = tip(step / 10.0)
            if previous is not None:
                self.assertLess(length(sub(a, previous)), 2.0)
            previous = a

    def test_bend_tighter_than_half_the_width_follows_the_pen(self):
        # あ's loop (wide bold): a smooth node where the centerline bends by a
        # radius of about 21 under a stroke 120 x 90 wide. The pen never
        # reaches the fold of the inner edge: the outline must follow where
        # the nib really goes, not a cubic fitted over the fold.
        from variable_stroke_core import _side_pair
        segs = [('cubic', ((233, 13), (184, 13), (98, 63), (98, 98)), (120, 90, 0.0), (120, 90, 0.0)),
                ('cubic', ((98, 98), (98, 195), (417, 337), (683, 337)), (120, 90, 0.0), (120, 90, 0.0))]
        contour = outline_curves(segs)[0]
        _, right = _side_pair(*segs[1][:4])
        inner = next(points for kind, points in contour if kind == 'cubic' and
                     (points[0] == (683.0, 292.0) or points[-1] == (683.0, 292.0)))
        fitted = [cubic(*inner, i / 800.0) for i in range(801)]
        for t in (0.15, 0.3, 0.5, 0.7, 0.9):
            edge = right.at(t)
            self.assertLess(min(length(sub(edge, p)) for p in fitted), 4.0, t)

    def test_fold_at_a_smooth_node_stays_with_the_pen_for_short_handles(self):
        # あ's loop again, with the centerline's handles at the node shortened
        # (15 and 40): the inner edges past the fold run on past each other.
        # The inside outline must not cut into the nib's sweep (the round may
        # thicken the stroke, never thin it) and keeps a node upright to the
        # centerline's handles.
        segs = [('cubic', ((722, 337), (722, 169), (473, 13), (233, 13)), (120, 90, 0.0), (120, 90, 0.0)),
                ('cubic', ((233, 13), (184, 13), (98, 83), (98, 98)), (120, 90, 0.0), (120, 90, 0.0)),
                ('cubic', ((98, 98), (98, 138), (417, 337), (683, 337)), (120, 90, 0.0), (120, 90, 0.0))]
        centers = [cubic(*s[1], i / 300.0) for s in segs for i in range(301)]

        def depth(p):  # 1 on the sweep's edge, less inside it
            return min(math.hypot((p[0]-c[0]) / 60.0, (p[1]-c[1]) / 45.0) for c in centers)
        contour = outline_curves(segs)[0]
        # The inside's node at the loop's left: where the inner pieces meet.
        pieces = [points for kind, points in contour]
        meet = [k for k in range(len(pieces))
                if 120 < pieces[k][-1][0] < 220 and 60 < pieces[k][-1][1] < 140 and
                pieces[(k+1) % len(pieces)][0] == pieces[k][-1]]
        self.assertEqual(len(meet), 1)
        into, out_of = pieces[meet[0]], pieces[(meet[0] + 1) % len(pieces)]
        node = into[-1]
        for handle in (into[2], out_of[1]):
            self.assertLess(abs(handle[0] - node[0]), 1e-6)
            self.assertGreater(abs(handle[1] - node[1]), 1.0)
        for points in (into, out_of):
            for i in range(1, 20):
                self.assertGreater(depth(cubic(*points, i / 20.0)), 0.8)

    def test_fold_past_a_smooth_node_is_rounded_its_way(self):
        # れ (condensed bold): right past the smooth top node the inside edge
        # stalls and runs back. No hook: the inside turns the corner the edges
        # make, rounded off by the node's rounding, its node heading the
        # centerline's way (horizontal) unless the rounding is 0.
        base = [((112, 630), (143, 649), (186, 668), (218, 668)),
                ((218, 668), (245, 668), (265, 645), (265, 607)),
                ((265, 607), (265, 558), (249, 461), (89, 79))]
        segs = [('cubic', base[0], (84, 63, 0, 0), (120, 90, 0, 0)),
                ('cubic', base[1], (120, 90, 0, 0), (120, 90, 0, 0)),
                ('cubic', base[2], (120, 90, 0, 0), (120, 90, 0, 0))]

        def inside(rounds):
            contour = outline_curves(segs, fold_rounds=rounds)[0]
            # From the second piece's end up the inside: the pieces next to the top node.
            return [points for kind, points in contour][5:7]
        for rounds in (None, {1: 2.0}):
            into, out_of = inside(rounds)
            node = into[3]
            self.assertEqual(node, out_of[0])
            self.assertLess(node[0], 205.0)  # off the corner, the stroke thicker
            for handle in (into[2], out_of[1]):
                self.assertLess(abs(handle[1] - node[1]), 1e-6)
            # Never back past the vertical edge below (no hook).
            self.assertLess(max(cubic(*into, i / 20.0)[0] for i in range(21)), 205.5)
        into, out_of = inside({1: 0.0})
        self.assertAlmostEqual(into[3][0], 205.0, delta=3.0)
        # A corner: the inside comes up into it, not round it.
        just_before = sub(into[3], cubic(*into, 0.9))
        self.assertGreater(abs(just_before[1]), 2.0 * abs(just_before[0]))

    def test_sharp_fold_past_a_smooth_node_is_rounded_too(self):
        # れ's second stroke: it climbs at 45 degrees into a smooth top node and
        # drops straight down; the inside folds into a corner far sharper
        # than a right angle. It is rounded off all the same: the inside
        # node heads the centerline's way with handles that round it.
        n = (120, 90, 0, 0)
        segs = [('cubic', ((424, 696), (468, 753), (507, 782), (541, 782)), n, n),
                ('cubic', ((541, 782), (573, 782), (595, 750), (595, 708)), n, n),
                ('cubic', ((595, 708), (595, 579), (557, 231), (557, 72)), n, n)]
        contour = outline_curves(segs)[0]
        down, up = [points for kind, points in contour][5:7]  # into / out of the node
        node = up[0]
        self.assertEqual(down[3], node)
        for handle in (down[2], up[1]):
            self.assertLess(abs(handle[1] - node[1]), 1e-6)
            self.assertGreater(abs(handle[0] - node[0]), 2.0)

    def test_side_swallowed_by_a_fold_rounds_between_its_neighbours(self):
        # れ (condensed bold, edited): between the smooth top node and the
        # smooth node below it the inside edge runs on, turns back midway and
        # runs down again, all inside the stroke. The inside rounds off the
        # corner where the edges beside it meet, each node heading its own
        # way: horizontal at the top, upright below.
        n = (120, 90, 0, 0)
        segs = [('cubic', ((112, 620), (143, 639), (186, 658), (218, 658)), (84, 63, 0, 0), n),
                ('cubic', ((218, 658), (245, 658), (265, 645), (265, 607)), n, n),
                ('cubic', ((265, 607), (265, 558), (249, 461), (89, 82)), n, n)]
        contour = outline_curves(segs)[0]
        below, middle, top = [points for kind, points in contour][4:7]
        self.assertEqual(middle[0], below[3])
        self.assertEqual(middle[3], top[0])
        self.assertLess(abs(middle[2][1] - middle[3][1]), 1e-6)  # horizontal at the top
        self.assertLess(abs(top[1][1] - top[0][1]), 1e-6)
        self.assertLess(abs(middle[1][0] - middle[0][0]), 1e-6)  # upright below
        self.assertLess(abs(below[2][0] - below[3][0]), 1e-6)
        # A round, not a hook: the inside never runs back to the right.
        xs = [cubic(*middle, i / 20.0)[0] for i in range(21)]
        self.assertTrue(all(x2 <= x1 + 1e-6 for x1, x2 in zip(xs, xs[1:])))

    def test_corner_moves_continuously(self):
        previous = None
        for step in range(0, 1700):
            angle = math.radians(step * 0.1 + 0.05)
            end = (400 + 300*math.cos(angle), 300*math.sin(angle))
            segments = [('line', ((0, 0), (400, 0)), 60, 60), ('line', ((400, 0), end), 60, 60)]
            left, right = node_edges(segments)[1]
            # Inside the turn the sides are cut where they really cross, which
            # races away from the node as the corner gets sharp: no jump beyond
            # how far that crossing itself moves.
            half = math.radians(180 - (step * 0.1 + 0.05)) / 2.0
            inner = 30.0 / math.tan(half) if half > 1e-6 else 0.0
            if previous:
                jump = max(math.hypot(left[0]-previous[0][0], left[1]-previous[0][1]),
                           math.hypot(right[0]-previous[1][0], right[1]-previous[1][1]))
                self.assertLess(jump, 2.0 + 2.0 * abs(inner - previous[2]),
                                'jump at %.1f degrees' % (step * 0.1))
            previous = (left, right, inner)

    def test_corner_handles_round_trip(self):
        # Moving an arc end to a new trim must reproduce that trim when the radius
        # and ratio derived from it (as the tool does) are fed back in.
        segments = [('line', ((0, 0), (0, 300)), 100, 100), ('line', ((0, 300), (300, 300)), 100, 100)]
        for which in ('outer', 'inner'):
            report = []
            outline_curves(segments, corner_radii=[None, {'outer': 30, 'inner': 30}, None],
                           report=report)
            widget = next(w for w in report if w['which'] == which)
            first, second = 45.0, widget['second']
            before, after = (second, first) if widget['flip'] else (first, second)
            radius = math.sqrt(before * after) / math.tan(widget['turn'] / 2.0)
            ratio = 100.0 * before / after
            again = []
            outline_curves(segments, corner_radii=[None, {'outer': radius, 'inner': radius,
                                                         'ratio': ratio}, None], report=again)
            widget = next(w for w in again if w['which'] == which)
            self.assertAlmostEqual(widget['first'], 45.0, places=3)
            self.assertAlmostEqual(widget['second'], second, places=3)

    def test_corner_may_take_more_than_half_of_its_pieces(self):
        segments = [('line', ((0, 0), (0, 300)), 40, 40), ('line', ((0, 300), (300, 300)), 40, 40)]
        report = []
        outline_curves(segments, corner_radii=[None, {'outer': 200, 'inner': 200}, None],
                       report=report)
        for widget in report:
            self.assertAlmostEqual(widget['first'], 200.0, places=3)
            self.assertAlmostEqual(widget['second'], 200.0, places=3)
        # Beyond its pieces, an arc takes them whole.
        report = []
        outline_curves(segments, corner_radii=[None, {'outer': 900, 'inner': 900}, None],
                       report=report)
        inner = next(widget for widget in report if widget['which'] == 'inner')
        self.assertAlmostEqual(inner['first'], 280.0, places=3)
        self.assertAlmostEqual(inner['second'], 280.0, places=3)

    def test_overlapping_corners_share_their_piece_and_meet_smoothly(self):
        # A U: both top corners rounded far beyond the 100 unit top.
        segments = [('line', ((0, 0), (0, 300)), 40, 40),
                    ('line', ((0, 300), (100, 300)), 40, 40),
                    ('line', ((100, 300), (100, 0)), 40, 40)]
        plain = outline_curves(segments)[0]
        for radius in (60, 200, 1000):
            report = []
            corner = {'outer': radius, 'inner': radius}
            contour = outline_curves(segments, corner_radii=[None, corner, corner, None],
                                     report=report)[0]
            self.assertEqual(len(contour), len(plain) + 4)  # one arc per rounded vertex
            for before, after in zip(contour, contour[1:] + contour[:1]):
                self.assertAlmostEqual(before[1][-1][0], after[1][0][0], places=6)
                self.assertAlmostEqual(before[1][-1][1], after[1][0][1], places=6)
            for which, top in (('outer', 140.0), ('inner', 60.0)):
                first, second = sorted((w for w in report if w['which'] == which),
                                       key=lambda w: w['node'])
                along = second['first'] if not second['flip'] else second['second']
                shared = (first['second'] if not first['flip'] else first['first']) + along
                self.assertLessEqual(shared, top + 1e-6)
                if radius >= 200:  # they meet: the top is used up
                    self.assertAlmostEqual(shared, top, places=3)
            # Where two arcs meet they run in the same direction.
            arcs = [piece for piece in contour if piece[0] == 'cubic']
            for a, b in zip(arcs, arcs[1:]):
                if length(sub(a[1][3], b[1][0])) < 1e-6:
                    out, into = unit(sub(a[1][3], a[1][2])), unit(sub(b[1][1], b[1][0]))
                    self.assertAlmostEqual(out[0]*into[1] - out[1]*into[0], 0.0, places=6)
                    self.assertGreater(out[0]*into[0] + out[1]*into[1], 0.0)

    def test_short_segment_inside_a_corner_keeps_the_stem_parallel(self):
        # ら: a stem, then a horizontal only 7 units long, then the hook. The
        # short piece's inner offset lies inside the stem. The stem's edge has
        # to stay parallel to the centreline; it must not be pulled across to
        # the short piece, and that piece must not run back on itself.
        nib = (165, 140, 0)
        segments = [('line', ((312, 645), (229, 242)), nib, nib),
                    ('line', ((229, 242), (236, 242)), nib, nib),
                    ('cubic', ((236, 242), (328, 319), (443, 357), (527, 357)), nib, nib)]
        contour = outline_curves(segments, cap_start='horizontal', cap_end='flat')[0]
        stem, short = contour[0][1], contour[1][1]
        edge, centre = unit(sub(stem[1], stem[0])), unit(sub((229, 242), (312, 645)))
        self.assertGreater(edge[0]*centre[0] + edge[1]*centre[1], 0.999)
        self.assertGreater(stem[1][1], 360)  # trimmed where the hook's edge meets it
        self.assertLess(length(sub(short[-1], short[0])), 1.0)

    def test_short_segment_before_a_corner_keeps_the_bar_level(self):
        # Z: the diagonal, a vertical only 2 units long, then the bottom bar.
        # The short piece's inner offset lies inside the bar, so the diagonal's
        # inner edge meets the bar's top edge directly; the bar must not taper.
        nib = (32, 30, 0)
        segments = [('line', ((269, 1533), (41, 17)), nib, nib),
                    ('line', ((41, 17), (41, 15)), nib, nib),
                    ('line', ((41, 15), (269, 15)), nib, nib)]
        contour = outline_curves(segments)[0]
        bar = contour[2][1]
        self.assertAlmostEqual(bar[0][1], 30.0, delta=0.01)
        self.assertAlmostEqual(bar[-1][1], 30.0, delta=0.01)
        self.assertGreater(bar[0][0], 57.5)  # on the diagonal's edge, past the short piece
        short = contour[1][1]
        self.assertLess(length(sub(short[-1], short[0])), 1e-6)

    def test_sharp_miter_reaches_its_crossing_and_keeps_the_stroke_centred(self):
        # A line meeting a curve at a sharp angle: both edges go straight on to
        # their crossing, so near the corner the centerline stays in the middle.
        segments = [('line', ((331, 948), (569, 262)), (40, 20, 0), (40, 20, 0)),
                    ('cubic', ((569, 262), (530, 309), (462, 348), (384, 348)),
                     (40, 20, 0), (40, 20, 0))]
        contour = outline_curves(segments)[0]
        tip = contour[0][1][1]
        self.assertAlmostEqual(tip[0], 619.4, delta=0.5)
        self.assertAlmostEqual(tip[1], 175.1, delta=0.5)
        # The outer edge keeps its distance from the centerline up to the corner
        # (the inner side there is the line's edge, trimmed at the crossing).
        outer_points = [cubic(*contour[1][1], i/400.0) for i in range(401)]

        def distance(t):
            center = cubic(*segments[1][1], t)
            return min(math.dist(center, p) for p in outer_points)
        reference = distance(0.3)
        for t in (0.02, 0.05, 0.1, 0.2):
            self.assertAlmostEqual(distance(t), reference, delta=0.08*reference)

    def test_moderate_miter_stays_within_its_bound(self):
        # The SVG corner of test_svg_open_path_keeps_inside_gentler_than_outside:
        # pulled in by less than half a nib, it keeps its bound.
        nib = (95, 140, 0)
        segments = [('line', ((0, 0), (0, 457)), nib, nib),
                    ('cubic', ((0, 457), (31, 419), (114, 385), (142, 377)), nib, nib)]
        contour = outline_curves(segments)[0]
        self.assertAlmostEqual(contour[0][1][1][1], 552, delta=1)

    def test_bevel_cuts_only_the_outer_side(self):
        segments = [('line', ((0, 0), (0, 100)), 20, 20), ('line', ((0, 100), (100, 100)), 20, 20)]
        plain = outline_curves(segments)[0]
        cut = outline_curves(segments, bevels=[None, 'bevel', None])[0]
        zero = outline_curves(segments, bevels=[None, 'zero', None])[0]
        # One line cuts the outside, one folds the inside in (each inner
        # edge runs to its own end; the outline overlaps itself there).
        self.assertEqual(len(cut), len(plain) + 2)
        self.assertIn(('line', ((-10.0, 100.0), (0.0, 110.0))), cut)
        # The inside folds back a little past the inner edges' crossing at (10, 90).
        self.assertTrue(any(kind == 'line' and abs(p[0][1] - 90) < 1e-6 and 0 <= p[0][0] < 10 and
                            abs(p[1][0] - 10) < 1e-6 and 90 < p[1][1] <= 100
                            for kind, p in cut))
        self.assertEqual([kind for kind, _ in zero], [kind for kind, _ in cut])
        self.assertIn(('line', ((-10.0, 110.0), (-10.0, 110.0))), zero)
        # Turning the other way, the right side is outside.
        mirrored = [('line', ((0, 0), (0, 100)), 20, 20),
                    ('line', ((0, 100), (-100, 100)), 20, 20)]
        cut = outline_curves(mirrored, bevels=[None, 'bevel', None])[0]
        self.assertIn(('line', ((0.0, 110.0), (10.0, 100.0))), cut)

    def test_bevel_angle_turns_the_cut_about_its_middle(self):
        segments = [('line', ((0, 0), (0, 100)), 20, 20), ('line', ((0, 100), (100, 100)), 20, 20)]
        def rounded(contour):
            return [(kind, tuple((round(x, 6), round(y, 6)) for x, y in points))
                    for kind, points in contour]
        automatic = rounded(outline_curves(segments, bevels=[None, 'bevel', None])[0])
        self.assertEqual(rounded(outline_curves(segments, bevels=[None, ('bevel', 45), None])[0]),
                         automatic)  # the automatic cut of a right angle runs at 45°
        cut = outline_curves(segments, bevels=[None, ('bevel', 60), None])[0]
        (x0, y0), (x1, y1) = cut[1][1]
        self.assertAlmostEqual(math.degrees(math.atan2(y1-y0, x1-x0)) % 180, 60)
        # through the middle of the automatic cut, each edge ending on it
        self.assertAlmostEqual((y0-105)*math.cos(math.radians(60)) -
                               (x0+5)*math.sin(math.radians(60)), 0)
        self.assertAlmostEqual(x0, -10)
        self.assertAlmostEqual(y1, 110)
        self.assertEqual(cut[0][1][1], cut[1][1][0])
        # A cut along an edge cannot meet it: the automatic cut stays.
        self.assertEqual(rounded(outline_curves(segments, bevels=[None, ('bevel', 90), None])[0]),
                         automatic)

    def test_bad_width(self):
        with self.assertRaises(ValueError):
            outline([('line', ((0, 0), (10, 0)), 0, 10)])

    def test_straight_stroke_is_left_on_its_nib(self):
        from variable_stroke_core import settle_ribbon
        segments = [('cubic', ((0, 0), (30, 0), (70, 0), (100, 0)), 40, 40)]
        edges = {}
        contours = outline_curves(segments)
        before = [piece for piece in contours[0]]
        settle_ribbon(contours, segments, edges, False)
        self.assertEqual(contours[0], before)

    def test_curve_fit_is_reused_until_the_join_changes(self):
        from unittest.mock import patch
        import variable_stroke_core as core

        points = ((2, 7), (40, 94), (80, 29), (103, 42))
        first = core._Side('cubic', points, 38, 41, 1)
        expected = first.piece()
        other = core._Side('cubic', points, 38, 41, 1)
        with patch.object(other, '_fit_piece', wraps=other._fit_piece) as fit:
            self.assertEqual(other.piece(), expected)
            fit.assert_not_called()
            other.start = core.add(other.start, (4, -3))
            self.assertNotEqual(other.piece(), expected)
            fit.assert_called_once()

    def test_ribbon_hit_matches_full_scan_on_folded_curves(self):
        import random
        import variable_stroke_core as core

        rng = random.Random(812)
        curves = [((-10, 4), (60, 20), (-60, -30), (10, 6)),
                  ((0, -10), (0, 20), (0, -30), (0, 10))]
        curves.extend(tuple((rng.uniform(-100, 100), rng.uniform(-100, 100))
                            for _ in range(4)) for _ in range(100))
        for points in curves:
            for offset in (-10, 0, 10):
                samples = [core.cubic(*points, i / 96) for i in range(97)]
                hits = []
                for (x0, y0), (x1, y1) in zip(samples, samples[1:]):
                    a, b = x0 - offset, x1 - offset
                    if a * b <= 0:
                        span = abs(a) + abs(b)
                        hits.append(y1 if span < 1e-12 else
                                    y0 * (abs(b) / span) + y1 * (abs(a) / span))
                expected = min(hits, key=abs) if hits else None
                actual = core._ribbon_hit(points, (offset, 0), (1, 0), (0, 1))
                if expected is None:
                    self.assertIsNone(actual)
                else:
                    self.assertAlmostEqual(actual, expected)

    def test_ribbon_loss_samples_each_candidate_curve_once(self):
        from unittest.mock import patch
        import variable_stroke_core as core
        segment = ('cubic', ((0, 0), (30, 40), (70, -40), (100, 0)), 20, 20)
        left = ((0, 10), (30, 50), (70, -30), (100, 10))
        right = ((0, -10), (30, 30), (70, -50), (100, -10))
        targets = core._ribbon_targets(segment)
        with patch.object(core, 'cubic', wraps=core.cubic) as sample:
            self.assertIsNotNone(core._ribbon_loss(left, right, segment, targets))
        self.assertLess(sample.call_count, 194)
        self.assertEqual(len(set(call.args for call in sample.call_args_list)), sample.call_count)

    def test_inflected_spine_is_brought_back_onto_the_nib(self):
        """Thin s: the spine's one cubic thickens and drifts; handle lengths
        along the existing tangents put it back. A hand-placed corner is kept."""
        from variable_stroke_core import (settle_ribbon, shear_outline_vertices,
                                          cubic_derivative, _ribbon_loss, _ribbon_hit,
                                          normal as core_normal)
        width, height = 14.0, 13.0

        def nib(scale=100.0, offset=0.0):
            return (width * scale / 100.0, height * scale / 100.0, offset / 100.0, 0.0)

        nodes = [((39, 35), nib()), ((152, -4), nib()),
                 ((267, 113), nib(102.9, 3.4)), ((60, 380), nib(101.8, -1.8)),
                 ((156, 481), nib()), ((254, 449), nib())]
        controls = [((79, 9), (120, -4)), ((223, -4), (267, 58)),
                    ((267, 231), (60, 253)), ((60, 435), (98, 481)),
                    ((184, 481), (221, 470))]
        segments = [('cubic', (nodes[i][0], c0, c1, nodes[i + 1][0]),
                     nodes[i][1], nodes[i + 1][1])
                    for i, (c0, c1) in enumerate(controls)]
        edges = {}
        contours = outline_curves(segments, cap_start='vertical', cap_end='vertical',
                                  edges=edges)

        def tangent(points, t):
            direction = cubic_derivative(*points, t)
            return direction if direction != (0.0, 0.0) else (0.0, 1.0)

        frames = [(points[0], tangent(points, 0.0)) for _, points, _, _ in segments]
        frames.append((segments[-1][1][-1], tangent(segments[-1][1], 1.0)))
        contours = shear_outline_vertices(
            contours, edges, {1: (-10.0,) + frames[1], 4: (-6.0,) + frames[4]})
        before = _ribbon_loss(
            next(piece[1] for piece in contours[0]
                 if piece[0] == 'cubic' and abs(piece[1][0][1] - edges[2][0][1]) < 0.6
                 and abs(piece[1][-1][1] - edges[3][0][1]) < 0.6),
            next(piece[1] for piece in contours[0]
                 if piece[0] == 'cubic' and abs(piece[1][0][1] - edges[3][1][1]) < 0.6
                 and abs(piece[1][-1][1] - edges[2][1][1]) < 0.6),
            segments[2])
        self.assertGreater(before[1], 0.05)
        held = [[piece for piece in contour] for contour in contours]
        settle_ribbon(contours, segments, edges, False, skip={2, 3})
        self.assertEqual(contours, held)
        settle_ribbon(contours, segments, edges, False)
        from variable_stroke_core import _fit_ribbon_scales

        def shifted(points):
            return tuple((x + 327, y - 172) for x, y in points)

        moved = [[(kind, shifted(points)) for kind, points in contour] for contour in held]
        moved_segments = [(kind, shifted(points), start, end)
                          for kind, points, start, end in segments]
        moved_edges = {index: shifted(pair) for index, pair in edges.items()}
        before_move = _fit_ribbon_scales.cache_info()
        settle_ribbon(moved, moved_segments, moved_edges)
        after_move = _fit_ribbon_scales.cache_info()
        self.assertGreater(after_move.hits, before_move.hits)
        self.assertEqual(after_move.misses, before_move.misses)
        for contour, moved_contour in zip(contours, moved):
            for (_, points), (_, moved_points) in zip(contour, moved_contour):
                for expected, actual in zip(shifted(points), moved_points):
                    self.assertAlmostEqual(expected[0], actual[0])
                    self.assertAlmostEqual(expected[1], actual[1])

        left = next(piece[1] for piece in contours[0]
                    if piece[0] == 'cubic' and length(sub(piece[1][0], edges[2][0])) < 0.6)
        right = next(piece[1] for piece in contours[0]
                     if piece[0] == 'cubic' and length(sub(piece[1][0], edges[3][1])) < 0.6)
        after = _ribbon_loss(left, right, segments[2])
        self.assertLess(after[1], 0.02)
        self.assertLess(after[2], 0.3)
        centre = cubic(*segments[2][1], 0.5)
        tangent = unit(cubic_derivative(*segments[2][1], 0.5))
        axis = core_normal(tangent)
        left_hit = _ribbon_hit(left, centre, tangent, axis)
        right_hit = _ribbon_hit(right, centre, tangent, axis)
        self.assertLess(abs(left_hit + right_hit) / 2.0, 0.1)
        self.assertAlmostEqual(abs(left_hit - right_hit), 13.65, delta=0.3)


if __name__ == '__main__':
    unittest.main()

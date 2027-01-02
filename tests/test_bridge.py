import collections
import importlib
import math
import sys
import types
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

fake = types.ModuleType('GlyphsApp')
fake.LINE = 'line'
fake.CURVE = 'curve'
fake.OFFCURVE = 'offcurve'


class Node:
    def __init__(self, x, y=None, kind='line', width=20):
        if isinstance(x, tuple):
            x, y, kind = x[0], x[1], y
        self.position = types.SimpleNamespace(x=x, y=y)
        self.type = kind
        self.userData = {'com.codex.VariableStroke.width': width}


class Path:
    def __init__(self, nodes=None, closed=False):
        self.nodes = nodes or []
        self.closed = closed
        self.attributes = {'com.codex.VariableStroke.enabled': True} if nodes else {}
        self.locked = False

    def reverse(self):
        # Invert each segment, including the destination node's segment type.
        types = [node.type for node in self.nodes]
        for index, node in enumerate(self.nodes):
            following = (index + 1) % len(self.nodes)
            while types[following] == fake.OFFCURVE:
                following = (following + 1) % len(self.nodes)
            if node.type != fake.OFFCURVE:
                node.type = types[following]
        self.nodes.reverse()


class Layer:
    def __init__(self, paths):
        self.shapes = list(paths)
        self.userData = {}
        for path in self.shapes:
            path.parent = self

    @property
    def paths(self):
        return [shape for shape in self.shapes if isinstance(shape, Path)]


fake.GSPath = Path
fake.GSNode = Node
sys.modules['GlyphsApp'] = fake
bridge = importlib.import_module('glyphs_bridge')


class BridgeTests(unittest.TestCase):
    def falling_stroke(self):
        """A left-falling stroke: down from the top, curving off to the left."""
        path = Path([Node(170, 700), Node(170, 400, 'offcurve'),
                     Node(120, 150, 'offcurve'), Node(25, 0, 'curve')])
        for node in path.nodes:
            node.userData.clear()
        path.nodes[0].userData[bridge.SCALE_KEY] = 300
        path.nodes[-1].userData[bridge.SCALE_KEY] = 20
        path.attributes[bridge.CAP_START_KEY] = 'horizontal'
        return path

    def cap_controls(self, path):
        return {(item['at_end'], item['side']): item
                for item in bridge.cap_tangent_controls(path)}

    def slanted_oval(self, curve='arc', fullness=(100, 100)):
        """A slanted ellipse with nodes at its extremes, wide and flat nib."""
        points = [(582, 215), (646, 304), (646, 382), (646, 439), (612, 481), (562, 481),
                  (486, 481), (421, 393), (421, 313), (421, 255), (455, 215), (506, 215)]
        path = Path([Node(x, y, 'curve' if i % 3 == 2 else 'offcurve')
                     for i, (x, y) in enumerate(points)], closed=True)
        for node in path.nodes:
            node.userData.clear()
        path.attributes[bridge.STROKE_WIDTH_KEY] = 112
        path.attributes[bridge.STROKE_HEIGHT_KEY] = 25
        if curve is not None:
            path.attributes[bridge.CURVE_KEY] = curve
        if fullness is not None:
            path.attributes.update(zip(bridge.ARC_KEYS, fullness))
        Layer([path])
        return path

    def ellipse_error(self, contour):
        """Largest distance of a contour from the ellipse through its extremes."""
        points = [bridge.cubic(*piece[1], i/16.0) for piece in contour for i in range(16)]
        xs, ys = [p[0] for p in points], [p[1] for p in points]
        cx, cy = (min(xs)+max(xs))/2, (min(ys)+max(ys))/2
        rx, ry = (max(xs)-min(xs))/2, (max(ys)-min(ys))/2
        lean = ((max(points)[1] - cy)/ry + (max(points, key=lambda p: p[1])[0] - cx)/rx) / 2
        return max(abs(math.sqrt(max(0.0, (a*a - 2*lean*a*b + b*b) / (1-lean*lean))) - 1)
                   for a, b in (((x-cx)/rx, (y-cy)/ry) for x, y in points)) * max(rx, ry)

    def curvature_jumps(self, contours):
        """|curvature after / before - 1| at each smooth node of closed contours."""
        def bend(points):
            (x0, y0), (x1, y1), (x2, y2) = points
            hx, hy = x1 - x0, y1 - y0
            return abs(hx*(y2-y0) - hy*(x2-x0)) / math.hypot(hx, hy)**3
        return [abs(bend(piece[1][:3]) / bend(contour[k-1][1][:0:-1]) - 1)
                for contour in contours for k, piece in enumerate(contour)]

    def test_arcs_draw_an_oval_without_corners_or_lumps(self):
        pen = bridge.curves_for_path(self.slanted_oval('pen'))
        path = self.slanted_oval()
        arc = bridge.curves_for_path(path)
        self.assertLess(max(map(self.ellipse_error, arc)),
                        max(map(self.ellipse_error, pen)) / 2)
        self.assertLess(max(self.curvature_jumps(arc)), max(self.curvature_jumps(pen)) / 2)
        # One structure, so masters interpolate; the set thickness at the extremes.
        self.assertEqual([[kind for kind, _ in contour] for contour in pen],
                         [[kind for kind, _ in contour] for contour in arc])
        for before, after in zip(pen, arc):
            for axis in (0, 1):
                for pick in (min, max):
                    self.assertAlmostEqual(pick(piece[1][0][axis] for piece in before),
                                           pick(piece[1][0][axis] for piece in after), 6)
            for piece, following in zip(after, after[1:] + after[:1]):
                self.assertEqual(piece[1][-1], following[1][0])
        # The width handles sit on the outline's own nodes.
        corners = [piece[1][0] for contour in arc for piece in contour]
        for _, pair in bridge.edges_for_path(path):
            for point in pair:
                self.assertLess(min(math.dist(point, corner) for corner in corners), 1e-6)

    def test_arcs_work_on_open_strokes(self):
        def outline(curve):
            path = self.falling_stroke()
            path.attributes[bridge.CURVE_KEY] = curve
            return bridge.curves_for_path(path)
        pen, arc = outline('pen'), outline('arc')
        self.assertNotEqual(pen, arc)
        for before, after in zip(pen, arc):
            self.assertEqual([(kind, p[0], p[-1]) for kind, p in before],
                             [(kind, p[0], p[-1]) for kind, p in after])
            for (kind, old), (_, new) in zip(before, after):
                if kind == 'cubic':  # the edges leave in the same directions
                    for a, b, c in ((0, 1, 1), (3, 2, 2)):
                        u = (old[b][0]-old[a][0], old[b][1]-old[a][1])
                        v = (new[c][0]-new[a][0], new[c][1]-new[a][1])
                        self.assertAlmostEqual((u[0]*v[1]-u[1]*v[0]) /
                                               (math.hypot(*u)*math.hypot(*v)), 0, 6)

    def test_arcs_reach_instances_and_blend_their_fullness(self):
        first, second = self.slanted_oval(fullness=(100, 120)), self.slanted_oval()
        second.attributes[bridge.ARC_KEYS[1]] = 200
        # The first master draws arcs by its default, not by the path.
        del first.attributes[bridge.CURVE_KEY]
        first.parent.master = types.SimpleNamespace(
            userData={bridge.MASTER_CURVE_KEY: 'arc'}, italicAngle=0)
        glyph = types.SimpleNamespace(layers={'a': first.parent, 'b': second.parent},
                                      userData={bridge.GLYPH_KEY: True})
        target = self.slanted_oval(None, None)
        self.assertTrue(bridge.interpolate_layer(target.parent, glyph, {'a': 0.5, 'b': 0.5}))
        self.assertEqual(bridge.arc_of(target), (100, 160))

    def test_straight_and_s_shaped_strokes_keep_the_pen(self):
        for nodes in ([Node(0, 0), Node(0, 200)],
                      [Node(0, 0), Node(100, 0, 'offcurve'), Node(100, 200, 'offcurve'),
                       Node(200, 200, 'curve')]):
            path = Path(nodes)
            Layer([path])
            pen = bridge.curves_for_path(path)
            path.attributes[bridge.CURVE_KEY] = 'arc'
            self.assertEqual(bridge.curves_for_path(path), pen)

    def test_arcs_are_the_same_walked_the_other_way(self):
        path = self.slanted_oval(fullness=(110, 180))
        there = bridge.curves_for_path(path)
        back = bridge.curves_for_path(bridge._reversed_stroke(path))

        def nodes(contours):
            return sorted((round(x, 3), round(y, 3)) for contour in contours
                          for _, points in contour for x, y in points[:3])
        for a, b in zip(nodes(there), nodes(back)):
            self.assertAlmostEqual(a[0], b[0], 2)
            self.assertAlmostEqual(a[1], b[1], 2)

    def test_curve_type_follows_the_master_until_the_path_has_its_own(self):
        master = types.SimpleNamespace(userData={}, italicAngle=0)
        self.assertEqual(bridge.master_defaults(master).curve, 'pen')
        master.userData[bridge.MASTER_CURVE_KEY] = 'arc'
        master.userData[bridge.MASTER_ARC_KEYS[1]] = 160
        defaults = bridge.master_defaults(master)
        path = self.slanted_oval(None, None)
        self.assertEqual(bridge.arc_of(path, defaults), (110, 160))
        self.assertNotEqual(bridge.curves_for_path(path, defaults),
                            bridge.curves_for_path(path, bridge.StrokeDefaults()))
        path.attributes[bridge.ARC_KEYS[0]] = 125
        self.assertEqual(bridge.arc_of(path, defaults), (125, 160))
        self.assertTrue(bridge.set_curve(path, 'pen'))
        self.assertFalse(bridge.set_curve(path, 'pen'))
        self.assertIsNone(bridge.arc_of(path, defaults))
        self.assertTrue(bridge.set_curve(path, None))
        self.assertNotIn(bridge.CURVE_KEY, path.attributes)

    def test_component_targets_follow_stroke_edges_in_both_windings(self):
        path = Path([Node(0, 0), Node(0, 200), Node(100, 200)])
        Layer([path])
        defaults = bridge.StrokeDefaults(20, 20)
        for upright in (False, True):
            outlines = bridge.generated_paths(path, defaults, upright=upright)
            for index in range(3):
                left = bridge.stroke_component_targets(path, outlines, index, 'left', defaults)
                right = bridge.stroke_component_targets(path, outlines, index, 'right', defaults)
                self.assertIsNotNone(left)
                self.assertIsNotNone(right)
                self.assertIsNot(left[1], right[1])
                cap = bridge.stroke_component_targets(path, outlines, index, 'cap', defaults)
                if index == 1:
                    self.assertIsNone(cap)
                else:
                    self.assertEqual(set(cap[1:]), {left[1], right[1]})

    def test_preview_attaches_cap_in_export_order_then_restores_winding(self):
        from unittest.mock import patch

        orders = []
        for upright in (False, True):
            source = Path([Node(0, 0), Node(100, 0)])
            source.attributes[bridge.STROKE_COMPONENTS_KEY] = [
                {'node': 0, 'side': 'cap', 'name': '_cap.asymmetric'}]
            layer = Layer([source])
            defaults = bridge.StrokeDefaults(20, 20)
            original, = bridge.generated_paths(source, defaults, upright=upright)
            original_area = bridge._ink_area([bridge.node_contour(original)])
            self.assertNotEqual(original_area, 0)

            def record(_layer, attachments):
                _, outline, first, second = attachments[0]
                self.assertLess(bridge._ink_area([bridge.node_contour(outline)]), 0)
                orders.append((bridge.xy(first), bridge.xy(second)))

            with patch.object(bridge, '_apply_stroke_components', side_effect=record):
                bridge.expand_layer(layer, glyph_on=True, defaults=defaults, upright=upright)
            self.assertAlmostEqual(bridge._ink_area([bridge.node_contour(layer.paths[0])]),
                                   original_area)
        self.assertEqual(orders[0], orders[1])

    def test_cap_decomposition_reverses_edge_and_restores_outline_winding(self):
        from unittest.mock import patch

        source = Path([Node(100, 0), Node(0, 0)])
        outline, = bridge.generated_paths(source, bridge.StrokeDefaults(20, 20))
        _, first, second = bridge.stroke_component_targets(source, [outline], 0, 'cap')
        before = bridge._ink_area([bridge.node_contour(outline)])
        self.assertLess(before, 0)
        spec = {'side': 'cap', 'name': '_cap.asymmetric'}

        def decompose(layer, details, path, start, end):
            self.assertEqual((start, end), (second, first))
            self.assertAlmostEqual(bridge._ink_area([bridge.node_contour(path)]), -before)

        with patch.object(bridge, '_decompose_stroke_component', side_effect=decompose) as apply:
            bridge._apply_stroke_components(Layer([outline]), [(spec, outline, first, second)])
            apply.assert_called_once()
        self.assertAlmostEqual(bridge._ink_area([bridge.node_contour(outline)]), before)

    def test_canonical_outline_fits_thickness_once(self):
        from unittest.mock import patch

        path = Path([Node(240, 300), Node(40, 300), Node(40, 240, 'offcurve'),
                     Node(180, 240, 'offcurve'), Node(180, 160, 'curve')])
        Layer([path])
        self.assertGreater(bridge._path_area(path), 0)
        with patch.object(bridge, 'settle_ribbon', wraps=bridge.settle_ribbon) as fit:
            self.assertTrue(bridge.curves_for_path(path, bridge.StrokeDefaults(23, 17)))
            fit.assert_called_once()

    def test_moving_outline_reuses_decorated_paths_until_shape_changes(self):
        from copy import deepcopy
        from unittest.mock import patch

        defaults = bridge.StrokeDefaults(20, 20)
        cache = {}
        attachments_applied = []

        def transform(path, matrix):
            for node in path.nodes:
                node.position.x += matrix[4]
                node.position.y += matrix[5]

        def decorate(layer, attachments):
            for _, outline, node, _ in attachments:
                node.position.x -= 10
                attachments_applied.append(outline)

        def expand(dx, endpoint=100, scale=(100, 100)):
            source = Path([Node(dx, 0), Node(dx + endpoint, 0)])
            source.attributes[bridge.STROKE_COMPONENTS_KEY] = [
                {'node': 0, 'side': 'cap', 'name': '_cap.test', 'scale': scale}]
            layer = Layer([source])
            bridge.expand_layer(layer, True, defaults, move_cache=cache)
            return [(node.position.x, node.position.y) for node in layer.paths[0].nodes]

        with patch.object(Path, 'copy', deepcopy, create=True), \
                patch.object(Path, 'applyTransform', transform, create=True), \
                patch.object(bridge, '_apply_stroke_components', side_effect=decorate):
            original = expand(0)
            self.assertEqual(expand(25), [(x + 25, y) for x, y in original])
            self.assertEqual(len(attachments_applied), 1)
            expand(40, endpoint=120)
            expand(50, endpoint=120, scale=(110, 100))
            self.assertEqual(len(attachments_applied), 3)

    def test_component_anchor_follows_node_after_insertion_and_deletion(self):
        original = Node(50, 20)
        path = Path([Node(0, 0), original, Node(100, 0)])
        path.attributes[bridge.STROKE_COMPONENTS_KEY] = [
            {'node': 1, 'side': 'right', 'name': '_corner.test'}]
        self.assertTrue(bridge.bind_stroke_component_anchors(path))
        self.assertFalse(bridge.bind_stroke_component_anchors(path))
        path.nodes.insert(1, Node(25, 10))
        self.assertEqual(bridge.stroke_component_specs(path)[0]['node'], 2)
        path.nodes.remove(original)
        self.assertEqual(bridge.stroke_component_specs(path), [])
        path.nodes.insert(2, original)  # an undo restores the same attachment
        self.assertEqual(bridge.stroke_component_specs(path)[0]['node'], 2)

    def test_component_finds_its_node_among_copies_with_the_same_anchor(self):
        def path(*specs):
            path = Path([Node(0, 0), Node(0, 500), Node(300, 0), Node(300, 500)])
            for index in (1, 3):  # one is a copy of the other
                path.nodes[index].userData[bridge.STROKE_COMPONENT_ANCHOR_KEY] = 'same'
            path.attributes[bridge.STROKE_COMPONENTS_KEY] = [
                {'node': node, 'anchor': 'same', 'side': 'left', 'name': '_corner.test'}
                for node in specs]
            Layer([path])
            return path
        resolved = lambda path: [spec['node'] for spec in bridge.stroke_component_specs(path)]
        anchors = lambda path: [node.userData.get(bridge.STROKE_COMPONENT_ANCHOR_KEY)
                                for node in path.nodes]
        single = path(3)
        self.assertEqual(resolved(single), [3])  # before the file is ever edited
        self.assertTrue(bridge.bind_stroke_component_anchors(single))
        self.assertFalse(bridge.bind_stroke_component_anchors(single))
        self.assertEqual(anchors(single), [None, None, None, 'same'])
        single.nodes.insert(1, Node(0, 200))
        self.assertEqual(resolved(single), [4])
        both = path(1, 3)
        self.assertEqual(resolved(both), [1, 3])
        self.assertTrue(bridge.bind_stroke_component_anchors(both))
        self.assertEqual(len(set(anchors(both))), 3)
        both.nodes.insert(0, Node(-50, 0))
        self.assertEqual(resolved(both), [2, 4])
        unknown = path(2)  # neither copy is where the part was
        self.assertEqual(resolved(unknown), [])
        self.assertFalse(bridge.bind_stroke_component_anchors(unknown))

    def test_component_smoothing_rotates_only_the_splice_handle(self):
        class PositionNode(Node):
            @property
            def position(self):
                return self._position

            @position.setter
            def position(self, value):
                self._position = (types.SimpleNamespace(x=value[0], y=value[1])
                                  if isinstance(value, tuple) else value)

        old_start = PositionNode(0, 0)
        old_end = PositionNode(130, 20)
        splice = PositionNode(60, 0, fake.CURVE)
        handle = PositionNode(45, 7, fake.OFFCURVE)
        part_handle = PositionNode(75, 0, fake.OFFCURVE)
        part_end = PositionNode(100, 15, fake.CURVE)
        nodes = [old_start, PositionNode(20, 0, fake.OFFCURVE), handle, splice,
                 part_handle, PositionNode(90, 10, fake.OFFCURVE), part_end, old_end]
        outline = Path(nodes, closed=True)
        before = [bridge.xy(node) for node in nodes]
        bridge._smooth_component_connections(outline, {old_start, old_end})
        self.assertEqual(outline.nodes, nodes)
        self.assertEqual(bridge.xy(handle)[1], 0)
        self.assertAlmostEqual(math.dist(bridge.xy(handle), bridge.xy(splice)),
                               math.dist(before[2], before[3]))
        self.assertEqual(bridge.xy(part_handle), before[4])
        self.assertEqual(bridge.xy(splice), before[3])

        reaches = []
        for width in (6, 36):
            handle.position = before[2]
            nib = (width, width, 0, 0)
            segments = [('line', ((0, 0), (60, 0)), nib, nib)]
            bridge._smooth_component_connections(outline, {old_start, old_end}, segments)
            reaches.append(math.dist(bridge.xy(handle), bridge.xy(splice)))
            self.assertEqual(bridge.xy(handle)[1], 0)
        self.assertLess(reaches[0], reaches[1])

    def test_component_splice_uses_tapered_width_in_the_stroke_direction(self):
        start, end = (80, 10, 0, 0), (120, 50, 0, 0)
        horizontal = [('line', ((0, 0), (100, 0)), start, end)]
        vertical = [('line', ((0, 0), (0, 100)), start, end)]
        self.assertAlmostEqual(bridge._splice_width((25, 4), horizontal), 20)
        self.assertAlmostEqual(bridge._splice_width((4, 25), vertical), 90)
        self.assertAlmostEqual(bridge._splice_width((75, 4), horizontal), 40)

    def test_component_splice_reduces_curvature_step_and_keeps_far_tangent(self):
        center, near, far, end = (0, 0), (60, 80), (90, 20), (140, 80)
        tangent = (1, 0)
        reach, width = 15, 30
        reference = ((-25, 0), (-50, -8))
        near_after, far_after = bridge._splice_controls(
            center, near, far, end, tangent, reach, width, reference)
        target = -8 / 25**2
        before = abs(far[1] / reach**2 - target)
        after = abs(far_after[1] / near_after[0]**2 - target)
        self.assertLess(after, before)
        self.assertEqual(near_after[1], 0)
        a, b = bridge.sub(far, end), bridge.sub(far_after, end)
        self.assertAlmostEqual(a[0] * b[1] - a[1] * b[0], 0)

    def test_component_splice_follows_the_original_stroke_edge(self):
        center, near, far, end = (0, 0), (20, 50), (90, 65), (120, 0)
        original = ('line', (end, center))
        result = bridge._splice_controls(
            center, near, far, end, (1, 0), 10, 30, None, original)
        self.assertLess(result[1][0], end[0])
        self.assertEqual(result[0][1], 0)
        self.assertEqual(result[1][1], 0)

    def test_splice_width_error_detects_a_bulge_between_matched_endpoints(self):
        sections = tuple(((x, 0), (1, 0), (0, 1), 1) for x in (25, 50, 75))
        straight = ((0, 0), (25, 0), (75, 0), (100, 0))
        bulged = ((0, 0), (25, 15), (75, 15), (100, 0))
        self.assertEqual(bridge._splice_width_error(straight, sections, 20), 0)
        self.assertGreater(bridge._splice_width_error(bulged, sections, 20), 0.25)
        self.assertGreater(bridge._splice_width_error(bulged, sections, 10),
                           bridge._splice_width_error(bulged, sections, 20))

    def test_stroke_component_fit_is_independent_of_alignment(self):
        self.assertEqual(bridge.stroke_component_options({}, 'cap'), (2, True))
        self.assertEqual(bridge.stroke_component_options({'alignment': 10}, 'cap'), (2, True))
        self.assertEqual(bridge.stroke_component_options({'alignment': 10, 'fit': False}, 'cap'),
                         (2, False))
        self.assertEqual(bridge.stroke_component_options({'alignment': 1, 'fit': True}, 'left'),
                         (1, True))

    # A small slab serif: a fillet from the edge, a round tip, back along the cut.
    SERIF = [((0, 24), 'line'), ((0, 21), 'offcurve'), ((-2, 19), 'offcurve'),
             ((-5, 19), 'curve'), ((-11, 19), 'offcurve'), ((-15, 15), 'offcurve'),
             ((-15, 10), 'curve'), ((-15, 4), 'offcurve'), ((-11, 0), 'offcurve'),
             ((-5, 0), 'curve'), ((10, 0), 'line')]

    def assert_points(self, found, expected):
        self.assertEqual(len(found), len(expected))
        for a, b in zip(found, expected):
            self.assertAlmostEqual(a[0], b[0], places=5)
            self.assertAlmostEqual(a[1], b[1], places=5)

    def test_part_on_a_square_cut_stays_as_drawn(self):
        placed, rest = bridge.fit_part_on_cut(
            self.SERIF, (0, 0), (120, 0), ('line', [(0, 0), (0, 500)]))
        self.assert_points(placed, [point for point, _ in self.SERIF])
        self.assert_points(rest, [(0, 24), (0, 500)])

    def test_part_on_a_slanted_cut_keeps_its_tip_and_joins_the_edge(self):
        drawn = [point for point, _ in self.SERIF]
        # Receding from the tip of the cut, then leaning out below it.
        for far, moved in (((500, 500), 0), ((-500, 500), -19)):
            placed, rest = bridge.fit_part_on_cut(
                self.SERIF, (0, 0), (120, 0), ('line', [(0, 0), far]))
            slant = 1 if far[0] > 0 else -1
            self.assert_points(placed[3:-1], [(x + moved, y) for x, y in drawn[3:-1]])
            self.assert_points([placed[0], placed[-1]], [(24 * slant, 24), (10, 0)])
            # Leaves along the edge, arrives along the underside, without a loop.
            self.assertAlmostEqual(placed[1][0], placed[1][1] * slant)
            self.assertTrue(19 < placed[1][1] < 24)
            self.assertAlmostEqual(placed[2][1], 19)
            self.assertTrue(placed[3][0] < placed[2][0] < 19 * slant + 1e-9)
            self.assert_points(rest, [placed[0], far])

    def test_part_on_a_cut_splits_a_curved_edge_without_changing_it(self):
        edge = [(0, 0), (40, 60), (120, 150), (300, 200)]
        placed, rest = bridge.fit_part_on_cut(
            self.SERIF, (0, 0), (120, 0), ('cubic', edge))
        self.assertAlmostEqual(placed[0][1], 24)
        self.assert_points([rest[0], rest[-1]], [placed[0], edge[-1]])
        middle = bridge._split_segment('cubic', rest, 0.5)[0][-1]
        nearest = min(math.dist(middle, bridge.cubic(*edge, i / 4000)) for i in range(4001))
        self.assertLess(nearest, 0.05)

    def test_part_that_cannot_stand_on_the_cut_is_refused(self):
        part = self.SERIF
        fit = bridge.fit_part_on_cut
        self.assertIsNone(fit(part, (0, 0), (8, 0), ('line', [(0, 0), (0, 500)])))  # short cut
        self.assertIsNone(fit(part, (0, 0), (120, 0), ('line', [(0, 0), (0, 20)])))  # short edge
        self.assertIsNone(fit(part, (0, 0), (120, 0), ('line', [(0, 0), (-900, 90)])))  # no corner
        self.assertIsNone(fit(part[::-1], (0, 0), (120, 0), ('line', [(0, 0), (0, 500)])))

    def slab_cap(self, width=120):
        """SERIF on both sides of a square end, joined along the cut."""
        left = self.SERIF[:-1]
        right = [((width - x, y), kind) for (x, y), kind in reversed(left)]
        return left + [(right[0][0], 'line')] + right[1:-3] + [
            (right[-3][0], 'offcurve'), (right[-2][0], 'offcurve'), (right[-1][0], 'curve')]

    def test_cap_on_a_square_end_stays_as_drawn(self):
        cap = self.slab_cap()
        placed, start, end = bridge.fit_cap_on_cut(
            cap, (0, 0), (120, 0), ('line', [(0, 0), (0, 500)]), ('line', [(120, 0), (120, 500)]))
        self.assert_points(placed, [point for point, _ in cap])
        self.assert_points(start + end, [(0, 24), (0, 500), (120, 24), (120, 500)])

    def test_cap_on_a_curved_stroke_follows_both_edges_without_bending_them(self):
        # A short falling stroke: both edges bend to the left below the cut.
        cap = self.slab_cap()
        edges = ([(0, 0), (0, 80), (-10, 150), (-45, 190)],
                 [(120, 0), (115, 100), (50, 160), (16, 190)])
        placed, *rests = bridge.fit_cap_on_cut(
            cap, (0, 0), (120, 0), ('cubic', edges[0]), ('cubic', edges[1]))
        for edge, rest, joint, handle in zip(edges, rests, (placed[0], placed[-1]),
                                             (placed[1], placed[-2])):
            self.assertAlmostEqual(joint[1], 24)
            self.assert_points([rest[0], rest[-1]], [joint, edge[-1]])
            for share in (0.25, 0.5, 0.75):
                point = bridge.cubic(*rest, share)
                self.assertLess(min(math.dist(point, bridge.cubic(*edge, i / 4000))
                                    for i in range(4001)), 0.05)
            # The joint is smooth: the part leaves on the line the edge arrives on.
            a, b = bridge.sub(handle, joint), bridge.sub(joint, rest[1])
            self.assertAlmostEqual((a[0] * b[1] - a[1] * b[0]) / math.hypot(*a) / math.hypot(*b), 0)
        # The inner edge recedes, so its slab stays; the outer one leans out.
        drawn = [point for point, _ in cap]
        moved = [b[0] - a[0] for a, b in zip(drawn, placed)]
        self.assertTrue(-1 < moved[3] <= 0)
        self.assertTrue(all(abs(d - moved[3]) < 1e-6 for d in moved[3:10]))
        self.assertTrue(all(abs(d) < 1e-6 for d in moved[10:17]))

    def test_cap_replaces_both_corners_of_a_straight_slanted_stroke(self):
        from unittest.mock import patch

        part = [(point, Node(*point, kind)) for point, kind in self.slab_cap()]
        for _, node in part:
            node.smooth = False

        def place(outline, node, point):
            node.position.x, node.position.y = point
        outline = Path([Node(0, 0), Node(120, 0), Node(220, 400), Node(100, 400)], closed=True)
        first, second = outline.nodes[0], outline.nodes[1]
        with patch.object(bridge, '_square_cap_part', return_value=part), \
                patch.object(bridge, '_set_splice_handle', side_effect=place):
            self.assertTrue(bridge._attach_cap_on_cut(None, {}, outline, first, second))
        self.assertEqual(len(outline.nodes), 2 + len(part))
        points = [bridge.xy(node) for node in outline.nodes]
        self.assert_points([points[0], points[len(part) - 1]], [(6, 24), (126, 24)])
        self.assertAlmostEqual(min(x for x, _ in points), -15)
        self.assertAlmostEqual(max(y for _, y in points), 400)

    def test_cap_that_starts_at_the_corners_is_left_to_glyphs(self):
        ball = [((0, 0), 'line'), ((0, -60), 'offcurve'), ((60, -60), 'offcurve'),
                ((60, 0), 'curve'), ((40, 0), 'line')]
        self.assertIsNone(bridge.fit_cap_on_cut(
            ball, (0, 0), (40, 0), ('line', [(0, 0), (9, 500)]), ('line', [(40, 0), (60, 500)])))

    def test_ball_cap_carries_on_the_bend_of_the_stroke(self):
        from unittest.mock import patch
        import variable_stroke_core as core

        def place(outline, node, point):
            node.position.x, node.position.y = point
        off, curve = fake.OFFCURVE, fake.CURVE
        # The outer edge of a c's terminal running into a ball of radius 59.
        ball = [((0, 0), curve), ((-32, 0), off), ((-59, -27), off), ((-59, -59), curve),
                ((-59, -91), off), ((-32, -118), off), ((0, -118), curve)]
        edge = [((140, -110), curve), ((140, -50), off), ((66, 0), off)]
        for mirror in (1, -1):
            for backwards in (False, True):
                points = [((x * mirror, y), kind) for (x, y), kind in edge + ball]
                points.append(((20 * mirror, -60), 'line'))
                nodes = [Node(*point, kind) for point, kind in points]
                stroke = {nodes[0], nodes[-1]}
                if backwards:
                    nodes.reverse()
                outline = Path(list(nodes), closed=True)
                before = [bridge.xy(node) for node in nodes]
                with patch.object(bridge, '_set_splice_handle', side_effect=place):
                    bridge._ease_cap_joints(outline, stroke, 42)
                self.assertEqual(outline.nodes, nodes)
                if backwards:
                    nodes, before = nodes[::-1], before[::-1]
                after = [bridge.xy(node) for node in nodes]
                self.assertEqual(after[0], before[0])
                self.assertEqual(after[6:], before[6:])
                bends = [abs(core._cubic_curvature(piece, t)) for piece, t in (
                    (before[:4], 1), (before[3:7], 0), (after[:4], 1), (after[3:7], 0))]
                self.assertLess(bends[0], 0.5 * bends[1])
                self.assertGreater(bends[2], 0.59 * bends[3])
                for i in range(1, 10):  # what is left of the ball is still the ball
                    self.assertAlmostEqual(math.dist(bridge.cubic(*after[3:7], i / 10),
                                                     (0, -59)), 59, delta=0.5)
                for i in range(1, 20):
                    point = bridge.cubic(*after[:4], i / 20)
                    self.assertLess(min(math.dist(point, bridge.cubic(*piece, k / 200))
                                        for piece in (before[:4], before[3:7])
                                        for k in range(201)), 42 / 4)

    def test_only_a_smooth_joint_in_one_bend_is_eased(self):
        ease = __import__('variable_stroke_core').ease_round_joint
        edge = ((140, -110), (140, -50), (66, 0), (0, 0))
        arc = ((0, 0), (-32, 0), (-59, -27), (-59, -59))
        self.assertIsNotNone(ease(edge, arc, 42))
        flip = tuple((x, -y) for x, y in arc)
        self.assertIsNone(ease(edge, flip, 42))  # bends the other way
        turned = tuple((-y, x) for x, y in arc)
        self.assertIsNone(ease(edge, turned, 42))  # a corner
        same = tuple((-x, y) for x, y in arc[::-1])
        self.assertIsNone(ease(same, arc, 42))  # one circle already

    def test_part_on_the_cut_takes_the_place_of_the_corner_at_both_sides(self):
        from unittest.mock import patch

        part = [(point, Node(*point, kind)) for point, kind in self.SERIF]
        for _, node in part:
            node.smooth = False

        def place(outline, node, point):
            node.position.x, node.position.y = point
        path = Path([Node(700, 750), Node(300, 400)])
        path.attributes[bridge.CAP_START_KEY] = 'horizontal'
        Layer([path])
        defaults = bridge.StrokeDefaults(120, 40)
        specs = [{'node': 0, 'side': side, 'name': '_corner.serif', 'alignment': bridge.CUT_ALIGNMENT}
                 for side in ('left', 'right')]
        path.attributes[bridge.STROKE_COMPONENTS_KEY] = specs
        for upright in (False, True):
            outlines = bridge.generated_paths(path, defaults, upright=upright)
            outline = outlines[0]
            before = len(outline.nodes)
            corners = [bridge.xy(node) for node in outline.nodes if abs(node.position.y - 750) < 1e-6]
            self.assertEqual(len(corners), 2)
            for spec, target, first, second in bridge._component_attachments(path, outlines, defaults):
                self.assertIsNone(second)
                with patch.object(bridge, '_square_corner_part', return_value=part), \
                        patch.object(bridge, '_set_splice_handle', side_effect=place):
                    self.assertTrue(bridge._attach_on_cut(None, spec, target, first))
            self.assertEqual(len(outline.nodes), before + 2 * (len(part) - 1))
            on_cut = [node for node in outline.nodes if abs(node.position.y - 750) < 1e-6]
            self.assertAlmostEqual(max(node.position.y for node in outline.nodes), 750)
            self.assertEqual(len(on_cut), 6)
            nodes = list(outline.nodes)
            for previous, node in zip([nodes[-1]] + nodes[:-1], nodes):
                if node.type != 'offcurve':
                    self.assertEqual(node.type == 'curve', previous.type == 'offcurve')

    def test_parts_stand_on_a_flat_apex_of_unequal_stems(self):
        from unittest.mock import patch

        part = [(point, Node(*point, kind)) for point, kind in self.SERIF]
        for _, node in part:
            node.smooth = False

        def place(outline, node, point):
            node.position.x, node.position.y = point
        defaults = bridge.StrokeDefaults(120, 42)
        for flip in (False, True):
            path = Path([Node(31, 0), Node(282, 789), Node(304, 789), Node(555, 0)])
            for node in path.nodes:
                node.userData.clear()
            for node in path.nodes[:2]:
                node.userData.update({bridge.SCALE_KEY: 35, bridge.HEIGHT_SCALE_KEY: 100})
            side = 'left'
            if flip:
                path.nodes.reverse()
                side = 'right'
            path.attributes[bridge.STROKE_COMPONENTS_KEY] = [
                {'node': node, 'side': side, 'name': '_corner.serif',
                 'alignment': bridge.CUT_ALIGNMENT} for node in (1, 2)]
            Layer([path])
            outlines = bridge.generated_paths(path, defaults)
            attachments = bridge._component_attachments(path, outlines, defaults)
            self.assertEqual(len(attachments), 2)
            top = [x for x, y in (bridge.xy(node) for node in outlines[0].nodes) if y > 809]
            for spec, outline, first, _ in attachments:
                with patch.object(bridge, '_square_corner_part', return_value=part), \
                        patch.object(bridge, '_set_splice_handle', side_effect=place):
                    self.assertTrue(bridge._attach_on_cut(None, spec, outline, first))
            points = [bridge.xy(node) for node in outlines[0].nodes]
            self.assertAlmostEqual(max(y for _, y in points), 810)
            # Each slab is level: its tip is 10 below the top on both sides.
            tips = sorted(x for x, y in points if abs(y - 800) < 1e-6)
            self.assertEqual(len(tips), 2)
            self.assertAlmostEqual(min(top) - tips[0], tips[1] - max(top), places=5)
            self.assertGreater(min(top) - tips[0], 15)

    def test_cut_snap_is_only_for_line_ends_and_flat_apexes(self):
        cut = bridge.CUT_ALIGNMENT
        self.assertEqual(bridge.stroke_component_options({'alignment': cut}, 'left'), (cut, False))
        self.assertEqual(bridge.stroke_component_options({'alignment': cut}, 'cap')[0], 0)
        path = Path([Node(0, 0), Node(0, 200), Node(100, 200)])
        self.assertEqual([bridge.stroke_component_can_cut(path, i) for i in range(3)],
                         [True, False, True])
        path.closed = True
        self.assertFalse(bridge.stroke_component_can_cut(path, 0))
        apex = [(0, 0), (200, 600), (220, 600), (420, 0)]
        for points, inner in ((apex, True),
                              (apex[:3] + [(420, 1200)], False),  # a jog, not an apex
                              ([(0, 0), (200, 600), (600, 600), (800, 0)], False)):
            path = Path([Node(*point) for point in points])
            self.assertEqual([bridge.stroke_component_can_cut(path, i) for i in range(4)],
                             [True, inner, inner, True])

    def test_cap_tangent_turns_the_side_handle_and_keeps_its_length(self):
        path = self.falling_stroke()
        before = self.cap_controls(path)
        self.assertEqual(set(before), {(False, 'left'), (False, 'right'),
                                       (True, 'left'), (True, 'right')})
        widget = before[(False, 'right')]
        self.assertIsNone(widget['angle'])
        self.assertEqual(widget['node'], path.nodes[0])
        reach = math.dist(widget['corner'], widget['control'])
        kinds = [[kind for kind, _ in contour] for contour in bridge.curves_for_path(path)]
        path.attributes[bridge.CAP_TANGENT_KEYS[(False, 'right')]] = 90
        after = self.cap_controls(path)[(False, 'right')]
        self.assertEqual(after['angle'], 90.0)
        self.assertEqual(after['corner'], widget['corner'])
        self.assertAlmostEqual(after['control'][0], after['corner'][0])
        self.assertLess(after['control'][1], after['corner'][1])  # into the stroke
        self.assertAlmostEqual(math.dist(after['corner'], after['control']), reach)
        self.assertEqual([[kind for kind, _ in contour]
                          for contour in bridge.curves_for_path(path)], kinds)
        # The other side and the other end keep the handles the stroke makes.
        self.assertEqual(self.cap_controls(path)[(False, 'left')]['control'],
                         before[(False, 'left')]['control'])

    def test_cap_tangent_holds_its_angle_when_the_centerline_changes(self):
        path = self.falling_stroke()
        path.nodes[1].position = types.SimpleNamespace(x=230, y=420)
        plain = self.cap_controls(path)[(False, 'right')]
        path.attributes[bridge.CAP_TANGENT_KEYS[(False, 'right')]] = '90'
        widget = self.cap_controls(path)[(False, 'right')]
        # Toward vertical, and no further than the nib can absorb: this edit
        # takes the edge off the stroke, so the handle does not arrive there.
        self.assertLess(abs(widget['control'][0] - widget['corner'][0]),
                        abs(plain['control'][0] - plain['corner'][0]))
        self.assertLess(widget['control'][1], widget['corner'][1])

    def test_cap_tangent_at_the_end_points_back_into_the_stroke(self):
        path = self.falling_stroke()
        plain = self.cap_controls(path)[(True, 'left')]
        path.attributes[bridge.CAP_TANGENT_KEYS[(True, 'left')]] = 0
        widget = self.cap_controls(path)[(True, 'left')]
        # The thin end cannot take the whole turn. The handle moves toward the
        # horizontal and still points back into the stroke.
        self.assertLess(abs(widget['control'][1] - widget['corner'][1]),
                        abs(plain['control'][1] - plain['corner'][1]))
        self.assertGreater(widget['control'][0], widget['corner'][0])

    def test_thin_hook_keeps_its_nib_when_the_cap_angle_belongs_to_a_wider_curve(self):
        nodes = [Node(40, 429), Node(176, 429), Node(176, 130),
                 Node(176, 21, 'offcurve'), Node(130, -50, 'offcurve'),
                 Node(51, -120, 'curve')]
        for node in nodes:
            node.userData.clear()
        path = Path(nodes)
        path.attributes[bridge.CAP_END_KEY] = 'horizontal'
        path.attributes[bridge.CAP_START_KEY] = 'flat'
        path.attributes[bridge.CAP_TANGENT_KEYS[(True, 'right')]] = 56.2
        from variable_stroke_core import cubic
        centre = ((176.0, 130.0), (176.0, 21.0), (130.0, -50.0), (51.0, -120.0))
        samples = [cubic(*centre, i / 80.0) for i in range(81)]
        for contour in bridge.curves_for_path(path, bridge.StrokeDefaults(14, 13)):
            for kind, points in contour:
                if kind != 'cubic':
                    continue
                for i in range(1, 24):
                    point = cubic(*points, i / 24.0)
                    self.assertLess(min(math.dist(point, sample) for sample in samples), 9)

    def test_cap_tangent_with_a_curved_cap_and_a_moved_corner(self):
        path = self.falling_stroke()
        path.attributes[bridge.CAP_START_CURVE_ON_KEY] = True
        path.nodes[0].userData[bridge.CORNER_OFFSET_RIGHT_KEY] = [-10, 0]
        path.attributes[bridge.CAP_TANGENT_KEYS[(False, 'right')]] = 90
        widget = self.cap_controls(path)[(False, 'right')]
        self.assertAlmostEqual(widget['control'][0], widget['corner'][0])
        self.assertLess(widget['control'][1], widget['corner'][1])
        # The turned handle is the outline's own.
        outline = bridge.curves_for_path(path)
        self.assertTrue(any(points[0] == widget['corner'] or points[-1] == widget['corner']
                            for contour in outline for kind, points in contour
                            if kind == 'cubic' and widget['control'] in points))

    def test_no_cap_tangent_handles_on_straight_sides_or_round_caps(self):
        path = Path([Node(0, 0), Node(0, 300)])
        self.assertEqual(bridge.cap_tangent_controls(path), [])
        path = self.falling_stroke()
        path.attributes[bridge.CAP_START_KEY] = 'round'
        path.attributes[bridge.CAP_TANGENT_KEYS[(False, 'right')]] = 90
        self.assertEqual({(item['at_end'], item['side'])
                          for item in bridge.cap_tangent_controls(path)},
                         {(True, 'left'), (True, 'right')})

    def test_cap_handle_shifts_freely_and_leaves_the_corner(self):
        path = self.falling_stroke()
        path.attributes[bridge.CAP_END_KEY] = 'vertical'
        before = self.cap_controls(path)
        self.assertIn((True, 'right'), before)
        widget = before[(True, 'right')]
        kinds = [[kind for kind, _ in contour] for contour in bridge.curves_for_path(path)]
        path.nodes[-1].userData[bridge.CAP_HANDLE_KEYS['right']] = [12, -7]
        after = self.cap_controls(path)[(True, 'right')]
        self.assertAlmostEqual(after['corner'][0], widget['corner'][0])
        self.assertAlmostEqual(after['corner'][1], widget['corner'][1])
        self.assertAlmostEqual(after['control'][0], widget['control'][0] + 12, places=4)
        self.assertAlmostEqual(after['control'][1], widget['control'][1] - 7, places=4)
        self.assertEqual([[kind for kind, _ in contour]
                          for contour in bridge.curves_for_path(path)], kinds)

    def _outline_points(self, path):
        return [point for contour in bridge.curves_for_path(path)
                for _, points in contour for point in points]

    def _nearest(self, points, target):
        return sum(min(math.hypot(point[0]-other[0], point[1]-other[1]) for other in target)
                   for point in points) / len(points)

    def _mirror(self, path, matrix):
        """Move nodes by the linear `matrix` about their box centre, as a flip does."""
        xs = [node.position.x for node in path.nodes]
        ys = [node.position.y for node in path.nodes]
        cx, cy = (min(xs)+max(xs))/2.0, (min(ys)+max(ys))/2.0
        m11, m12, m21, m22 = matrix
        for node in path.nodes:
            dx, dy = node.position.x-cx, node.position.y-cy
            node.position.x = cx + m11*dx + m21*dy
            node.position.y = cy + m12*dx + m22*dy
        bridge.transform_stroke_data(path, matrix)

    def test_flip_turns_handles_and_the_stroke_centre(self):
        # The shoulder of n: the centre sits off the path, and the outline
        # handles are page vectors. Flipping both ways is a half turn.
        path = Path([
            Node(142, 286), Node(142, 359, 'offcurve'), Node(195, 428, 'offcurve'),
            Node(282, 428, 'curve'), Node(353, 428, 'offcurve'),
            Node(412, 372, 'offcurve'), Node(412, 288, 'curve'), Node(412, 0)])
        for node in path.nodes:
            node.userData.clear()
        path.nodes[0].userData.update({
            bridge.CORNER_HANDLE_KEYS[1]: [19.15, 4.03, 0],
            bridge.CORNER_HANDLE_KEYS[2]: [-8.59, 0, 0],
            bridge.CORNER_OFFSET_LEFT_KEY: [-0.03, 0],
            bridge.CORNER_OFFSET_RIGHT_KEY: [0.19, 0],
            bridge.OFFSET_KEY: -28.7,
            bridge.SCALE_KEY: 38.8})
        path.nodes[3].userData.update({
            bridge.CORNER_HANDLE_KEYS[0]: [13.58, 0, 1],
            bridge.CORNER_HANDLE_KEYS[1]: [-12.56, 0, 1],
            bridge.CORNER_OFFSET_LEFT_KEY: [20.86, 0],
            bridge.CORNER_OFFSET_RIGHT_KEY: [-12.34, 0],
            bridge.HEIGHT_SCALE_KEY: 92.5,
            bridge.OFFSET_KEY: 8.1,
            bridge.SHEAR_KEY: 10})
        path.attributes[bridge.CAP_END_KEY] = 'horizontal'
        path.attributes[bridge.VIRTUAL_KEY] = [{
            'id': 'arch', 'segment': 1, 't': 0.4, 'mode': 'step', 'side': 'left',
            'linked': False, 'direction': 'angle', 'angle': 20.0,
            'before': {'left': 80.0, 'right': 130.0},
            'after': {'left': 90.0, 'right': 110.0}}]
        original = self._outline_points(path)
        self._mirror(path, (-1.0, 0.0, 0.0, -1.0))
        self.assertEqual(path.nodes[0].userData[bridge.OFFSET_KEY], -28.7)
        self.assertEqual(path.nodes[3].userData[bridge.SHEAR_KEY], 10)
        self.assertEqual(path.nodes[3].userData[bridge.CORNER_OFFSET_LEFT_KEY], [-20.86, 0])
        self.assertEqual(path.nodes[3].userData[bridge.CORNER_HANDLE_KEYS[0]][:2], [-13.58, 0])
        section = path.attributes[bridge.VIRTUAL_KEY][0]
        self.assertEqual(section['side'], 'left')
        self.assertEqual(section['before'], {'left': 80.0, 'right': 130.0})
        self.assertEqual(section['direction'], 'angle')
        self.assertAlmostEqual(section['angle'], 20.0)
        self.assertEqual(path.attributes[bridge.CAP_END_KEY], 'horizontal')
        xs = [142, 412]
        ys = [0, 428]
        cx, cy = (min(xs)+max(xs))/2.0, (min(ys)+max(ys))/2.0
        turned = [(2*cx-point[0], 2*cy-point[1]) for point in original]
        self.assertLess(self._nearest(self._outline_points(path), turned), 0.05)

        flat = Path([Node(0, 0), Node(100, 0)])
        for node in flat.nodes:
            node.userData.clear()
        flat.nodes[0].userData[bridge.OFFSET_KEY] = 40
        flat.attributes[bridge.VIRTUAL_KEY] = [self.virtual_spec(direction='angle')]
        flat.attributes[bridge.VIRTUAL_KEY][0]['angle'] = 30
        flat.attributes[bridge.CAP_START_KEY] = 'vertical'
        bridge.transform_stroke_data(flat, (-1.0, 0.0, 0.0, 1.0))
        self.assertEqual(flat.nodes[0].userData[bridge.OFFSET_KEY], -40)
        section = flat.attributes[bridge.VIRTUAL_KEY][0]
        self.assertEqual(section['side'], 'left')
        self.assertEqual(section['before'], {'left': 100.0, 'right': 100.0})
        self.assertEqual(section['after']['left'], 150)
        self.assertEqual(section['direction'], 'angle')
        self.assertAlmostEqual(section['angle'], 150.0)
        self.assertEqual(flat.attributes[bridge.CAP_START_KEY], 'vertical')

    def test_flip_buttons_reverse_the_path_and_the_centre(self):
        # Glyphs mirrors the positions, then reverses a path whose direction
        # changed. For this shoulder, vertical does and horizontal does not.
        path = Path([
            Node(142, 286), Node(142, 359, 'offcurve'), Node(195, 428, 'offcurve'),
            Node(282, 428, 'curve'), Node(353, 428, 'offcurve'),
            Node(412, 372, 'offcurve'), Node(412, 288, 'curve'), Node(412, 0)])
        for node in path.nodes:
            node.userData.clear()
        path.nodes[0].userData.update({
            bridge.OFFSET_KEY: -28.7,
            bridge.CORNER_OFFSET_LEFT_KEY: [-0.03, 0],
            bridge.CORNER_OFFSET_RIGHT_KEY: [0.19, 0],
            bridge.CORNER_HANDLE_KEYS[1]: [19.15, 4.03, 0],
            bridge.CORNER_HANDLE_KEYS[2]: [-8.59, 0, 0]})
        path.nodes[3].userData.update({
            bridge.OFFSET_KEY: 8.1, bridge.SHEAR_KEY: 10,
            bridge.CORNER_OFFSET_LEFT_KEY: [20.86, 0],
            bridge.CORNER_OFFSET_RIGHT_KEY: [-12.34, 0],
            bridge.CORNER_HANDLE_KEYS[0]: [13.58, 0, 1],
            bridge.CORNER_HANDLE_KEYS[1]: [-12.56, 0, 1]})
        original = self._outline_points(path)
        nib = bridge.StrokeDefaults(156, 132)
        heavy = [point for contour in bridge.curves_for_path(path, nib)
                 for _, points in contour for point in points]
        for node in path.nodes:
            node.position.y = 478 - node.position.y
        bridge.transform_stroke_data(path, (1.0, 0.0, 0.0, -1.0))
        path.nodes.reverse()
        for node, kind in zip(path.nodes, (
                'line', 'line', 'offcurve', 'offcurve', 'curve',
                'offcurve', 'offcurve', 'curve')):
            node.type = kind
        bridge.reverse_stroke_data(path)
        for node in path.nodes:
            node.position.x = 600 - node.position.x
        bridge.transform_stroke_data(path, (-1.0, 0.0, 0.0, 1.0))
        # The smooth node travelled with its data to the middle of the reversed path.
        smooth = path.nodes[4]
        self.assertEqual(smooth.userData[bridge.OFFSET_KEY], -8.1)
        self.assertEqual(smooth.userData[bridge.SHEAR_KEY], 10)
        self.assertEqual(smooth.userData[bridge.CORNER_OFFSET_LEFT_KEY][:2], [12.34, 0])
        self.assertEqual(smooth.userData[bridge.CORNER_HANDLE_KEYS[2]][:2], [-13.58, 0])
        target = [(600 - point[0], 478 - point[1]) for point in original]
        self.assertLess(self._nearest(self._outline_points(path), target), 0.05)
        heavy_after = [point for contour in bridge.curves_for_path(path, nib)
                       for _, points in contour for point in points]
        heavy_target = [(600 - point[0], 478 - point[1]) for point in heavy]
        self.assertLess(self._nearest(heavy_after, heavy_target), 0.05)

    def test_vertical_flip_mirrors_the_outline(self):
        # A vertical flip mirrors about the selection and then reverses the
        # path. The outline, including shear and corner handles, is that mirror.
        path = Path([
            Node(142, 286), Node(142, 359, 'offcurve'), Node(195, 428, 'offcurve'),
            Node(282, 428, 'curve'), Node(353, 428, 'offcurve'),
            Node(412, 372, 'offcurve'), Node(412, 288, 'curve'), Node(412, 0)])
        for node in path.nodes:
            node.userData.clear()
        path.nodes[0].userData.update({
            bridge.OFFSET_KEY: -28.7, bridge.SCALE_KEY: 38.8,
            bridge.CORNER_OFFSET_LEFT_KEY: [-0.03, 0],
            bridge.CORNER_OFFSET_RIGHT_KEY: [0.19, 0],
            bridge.CORNER_HANDLE_KEYS[1]: [19.15, 4.03, 0],
            bridge.CORNER_HANDLE_KEYS[2]: [-8.59, 0, 0]})
        path.nodes[3].userData.update({
            bridge.OFFSET_KEY: 8.1, bridge.SHEAR_KEY: 10,
            bridge.HEIGHT_SCALE_KEY: 92.5,
            bridge.CORNER_OFFSET_LEFT_KEY: [20.86, 0],
            bridge.CORNER_OFFSET_RIGHT_KEY: [-12.34, 0],
            bridge.CORNER_HANDLE_KEYS[0]: [13.58, 0, 1],
            bridge.CORNER_HANDLE_KEYS[1]: [-12.56, 0, 1]})
        nib = bridge.StrokeDefaults(156, 132)
        before = [point for contour in bridge.curves_for_path(path, nib)
                  for _, points in contour for point in points]
        low = min(node.position.y for node in path.nodes)
        high = max(node.position.y for node in path.nodes)
        for node in path.nodes:
            node.position.y = high + low - node.position.y
        bridge.transform_stroke_data(path, (1.0, 0.0, 0.0, -1.0))
        path.nodes.reverse()
        for node, kind in zip(path.nodes, (
                'line', 'line', 'offcurve', 'offcurve', 'curve',
                'offcurve', 'offcurve', 'curve')):
            node.type = kind
        bridge.reverse_stroke_data(path)
        smooth = path.nodes[4]
        self.assertEqual(smooth.userData[bridge.SHEAR_KEY], -10)
        self.assertEqual(smooth.userData[bridge.OFFSET_KEY], 8.1)
        self.assertEqual(smooth.userData[bridge.CORNER_HANDLE_KEYS[0]][:2], [-12.56, 0])
        self.assertEqual(smooth.userData[bridge.CORNER_HANDLE_KEYS[1]][:2], [13.58, 0])
        after = [point for contour in bridge.curves_for_path(path, nib)
                 for _, points in contour for point in points]
        target = [(point[0], high + low - point[1]) for point in before]
        self.assertLess(self._nearest(after, target), 0.05)

    def test_cap_tangent_is_copied_by_the_eyedropper(self):
        self.assertIn(bridge.CAP_TANGENT_KEYS[(False, 'left')], bridge._STROKE_ATTRIBUTES)

    def test_generated_corner_bezier_control_is_visible_and_editable(self):
        corner = Node(100, 0, 'curve')
        path = Path([Node(0, 0), Node(30, 30, 'offcurve'),
                     Node(70, 30, 'offcurve'), corner, Node(100, 100)])
        for node in path.nodes:
            node.userData.clear()
        corner.userData[bridge.CORNER_OFFSET_LEFT_KEY] = [-20, 0]
        before = [item for item in bridge.corner_bezier_controls(path)
                  if item['node'] == corner and item['side'] == 'left']
        self.assertTrue(before)
        widget = before[0]
        key = bridge.CORNER_HANDLE_KEYS[0 if widget['incoming'] else 1]
        corner.userData[key] = [0, 12]
        after = [item for item in bridge.corner_bezier_controls(path)
                 if item['node'] == corner and item['side'] == 'left' and
                 item['incoming'] == widget['incoming']][0]
        self.assertAlmostEqual(after['control'][0], widget['control'][0])
        self.assertAlmostEqual(after['control'][1], widget['control'][1]+12)
        self.assertEqual(after['corner'], widget['corner'])

    def test_corner_bezier_control_with_one_sided_virtual_node(self):
        corner = Node(100, 0, 'curve')
        path = Path([Node(0, 0), Node(30, 30, 'offcurve'),
                     Node(70, 30, 'offcurve'), corner, Node(100, 100)])
        for node in path.nodes:
            node.userData.clear()
        path.attributes[bridge.VIRTUAL_KEY] = [self.virtual_spec()]
        corner.userData[bridge.CORNER_OFFSET_LEFT_KEY] = [-15, 0]
        before = [item for item in bridge.corner_bezier_controls(path)
                  if item['node'] == corner and item['side'] == 'left']
        self.assertTrue(before)
        widget = before[0]
        key = bridge.CORNER_HANDLE_KEYS[0 if widget['incoming'] else 1]
        corner.userData[key] = [0, 7]
        after = [item for item in bridge.corner_bezier_controls(path)
                 if item['node'] == corner and item['side'] == 'left' and
                 item['incoming'] == widget['incoming']][0]
        self.assertAlmostEqual(after['control'][1], widget['control'][1]+7)

    def test_corner_offset_moves_only_selected_outline_side(self):
        path = Path([Node(0, 0), Node(100, 0), Node(100, 100)])
        for node in path.nodes:
            node.userData.clear()
        baseline = dict(bridge.edges_for_path(path))
        corner = path.nodes[1]
        direction = bridge.corner_slide_direction(path, corner, 'left')
        self.assertIsNotNone(direction)
        self.assertAlmostEqual(abs(direction[0]), 1.0)
        self.assertAlmostEqual(direction[1], 0.0)
        corner.userData[bridge.CORNER_OFFSET_LEFT_KEY] = [-25, -10]
        shifted = dict(bridge.edges_for_path(path))
        self.assertEqual(shifted[corner][0],
                         (baseline[corner][0][0]-25, baseline[corner][0][1]-10))
        self.assertEqual(shifted[corner][1], baseline[corner][1])
        self.assertEqual(shifted[path.nodes[0]], baseline[path.nodes[0]])

    @staticmethod
    def virtual_spec(mode='step', t=0.5, before=100, after=150,
                     direction='horizontal'):
        return {'id': 'section-a', 'segment': 0, 't': t, 'mode': mode,
                'side': 'right', 'linked': False, 'direction': direction, 'angle': 0.0,
                'before': {'left': 100.0, 'right': before},
                'after': {'left': 100.0, 'right': after}}

    def test_position_can_move_entire_stroke_past_centerline(self):
        from variable_stroke_core import nib_edges
        node = Node(0, 0)
        node.userData = {bridge.OFFSET_KEY: 150}
        self.assertEqual(bridge.offset(node), 150)
        self.assertEqual(bridge.nib_of(node.userData, 20, 20, 0)[2], 1.5)
        left, right = nib_edges((0, 0), (0, 1), (20, 20, 1.5, 0))
        self.assertEqual((left, right), ((-25.0, 0.0), (-5.0, 0.0)))

    def test_eyedropper_copies_stroke_settings_across_different_node_counts(self):
        source = Path([Node(0, 0), Node(0, 100)])
        target = Path([Node(100, 0), Node(100, 50), Node(100, 100)])
        for node in source.nodes + target.nodes:
            node.userData.clear()
        source.attributes.update({bridge.STROKE_WIDTH_KEY: 40,
                                  bridge.STROKE_HEIGHT_KEY: 20,
                                  bridge.CAP_END_KEY: 'horizontal',
                                  bridge.CAP_END_CURVE_ON_KEY: True,
                                  bridge.CAP_END_CURVE_KEY: [[0.6, -0.5], [-0.4, 0.2]],
                                  bridge.VIRTUAL_KEY: [self.virtual_spec(t=0.25)]})
        source.nodes[0].userData.update({bridge.SCALE_KEY: 100,
                                         bridge.HEIGHT_SCALE_KEY: 50,
                                         bridge.OFFSET_KEY: 150,
                                         bridge.ROTATION_KEY: 20,
                                         bridge.CORNER_ON_KEY: True,
                                         bridge.CORNER_KEY: 8})
        source.nodes[1].userData.update({bridge.SCALE_KEY: 200,
                                         bridge.HEIGHT_SCALE_KEY: 150,
                                         bridge.OFFSET_KEY: -50,
                                         bridge.ROTATION_KEY: 40})
        positions = [(node.position.x, node.position.y) for node in target.nodes]
        self.assertTrue(bridge.copy_stroke_settings(source, target))
        self.assertEqual(positions, [(node.position.x, node.position.y)
                                     for node in target.nodes])
        self.assertEqual(bridge.stroke_width(target), 40)
        self.assertEqual(bridge.stroke_height(target), 20)
        middle = target.nodes[1].userData
        self.assertEqual((middle[bridge.SCALE_KEY], middle[bridge.HEIGHT_SCALE_KEY],
                          middle[bridge.OFFSET_KEY], middle[bridge.ROTATION_KEY]),
                         (150, 100, 50, 30))
        self.assertEqual(target.nodes[0].userData[bridge.CORNER_KEY], 8)
        self.assertEqual(target.attributes[bridge.CAP_END_KEY], 'horizontal')
        self.assertTrue(bridge.cap_curve_enabled(target, True))
        self.assertEqual(bridge.cap_curve_of(target, True),
                         ((0.6, -0.5), (-0.4, 0.2)))
        virtual = bridge.virtual_nodes(target)[0]
        self.assertEqual((virtual['segment'], virtual['t']), (0, 0.5))
        self.assertNotEqual(virtual['id'], bridge.virtual_nodes(source)[0]['id'])

    def test_eyedropper_matches_nodes_by_index_when_structure_matches(self):
        source = Path([Node(0, 0), Node(0, 50), Node(0, 100)])
        target = Path([Node(100, 0), Node(100, 20), Node(100, 100)])
        for node in source.nodes + target.nodes:
            node.userData.clear()
        source.nodes[1].userData[bridge.SCALE_KEY] = 180
        source.nodes[1].userData[bridge.CORNER_KEY] = 7
        spec = self.virtual_spec(t=0.7)
        spec['segment'] = 1
        source.attributes[bridge.VIRTUAL_KEY] = [spec]
        self.assertTrue(bridge.copy_stroke_settings(source, target))
        self.assertEqual(target.nodes[1].userData[bridge.SCALE_KEY], 180)
        self.assertEqual(target.nodes[1].userData[bridge.CORNER_KEY], 7)
        self.assertEqual((bridge.virtual_nodes(target)[0]['segment'],
                          bridge.virtual_nodes(target)[0]['t']), (1, 0.7))

    def test_editable_cap_widget_matches_saved_outline_and_survives_rebuild(self):
        path = Path([Node(0, 0), Node(0, 100)])
        for node in path.nodes:
            node.userData.clear()
        path.attributes[bridge.STROKE_WIDTH_KEY] = 20
        path.attributes[bridge.CAP_END_KEY] = 'flat'
        path.attributes[bridge.CAP_END_CURVE_ON_KEY] = True
        path.attributes[bridge.CAP_END_CURVE_KEY] = [[0.6, -0.5], [-0.4, -0.3]]
        widget = bridge.cap_curve_widget(path, True)
        self.assertEqual(widget['points'], bridge.curves_for_path(path)[0][1][1])
        self.assertIs(widget['node'], path.nodes[-1])
        path.attributes[bridge.STROKE_WIDTH_KEY] = 40
        wider = bridge.cap_curve_widget(path, True)
        self.assertEqual(bridge.cap_curve_of(path, True),
                         ((0.6, -0.5), (-0.4, -0.3)))
        self.assertEqual(wider['points'], bridge.curves_for_path(path)[0][1][1])
        self.assertAlmostEqual(wider['points'][1][1]-100,
                               2*(widget['points'][1][1]-100))
        layer = Layer([path])
        self.assertEqual(bridge.expand_layer(layer, glyph_on=True), 1)
        outlines = [candidate for candidate in layer.paths if bridge.is_outline(candidate)]
        self.assertEqual(len(outlines), 1)
        self.assertEqual(sum(node.type == 'offcurve' for node in outlines[0].nodes), 2)

    def test_editable_cap_coordinates_interpolate_between_masters(self):
        def master(controls):
            path = Path([Node(0, 0), Node(0, 100)])
            path.attributes[bridge.CAP_END_KEY] = 'flat'
            path.attributes[bridge.CAP_END_CURVE_ON_KEY] = True
            path.attributes[bridge.CAP_END_CURVE_KEY] = controls
            return Layer([path])
        first = master([[0.5, -0.2], [-0.5, -0.2]])
        second = master([[0.7, -0.8], [-0.3, 0.2]])
        glyph = types.SimpleNamespace(layers={'a': first, 'b': second},
                                      userData={bridge.GLYPH_KEY: True})
        target = master([[0, 0], [0, 0]])
        self.assertTrue(bridge.interpolate_layer(target, glyph, {'a': 0.5, 'b': 0.5}))
        self.assertEqual(bridge.cap_curve_of(target.paths[0], True),
                         ((0.6, -0.5), (-0.4, 0.0)))
        self.assertEqual(bridge.curves_for_path(target.paths[0])[0][1][0], 'cubic')

    def test_editable_cap_keeps_one_cubic_with_one_sided_virtual_step(self):
        path = Path([Node(0, 0), Node(0, 100)])
        for node in path.nodes:
            node.userData.clear()
        path.attributes[bridge.STROKE_WIDTH_KEY] = 20
        path.attributes[bridge.CAP_END_KEY] = 'flat'
        path.attributes[bridge.CAP_END_CURVE_ON_KEY] = True
        path.attributes[bridge.VIRTUAL_KEY] = [self.virtual_spec()]
        contour = bridge.curves_for_path(path)[0]
        self.assertEqual([kind for kind, _ in contour].count('cubic'), 1)
        self.assertEqual(contour[1][0], 'cubic')
        self.assertEqual(contour[1][1], bridge.cap_curve_widget(path, True)['points'])

    def test_curve_mode_disables_on_round_and_ellipse_caps(self):
        path = Path([Node(0, 0), Node(0, 100)])
        path.attributes[bridge.CAP_END_CURVE_ON_KEY] = True
        for style in ('round', 'ellipse'):
            path.attributes[bridge.CAP_END_KEY] = style
            self.assertFalse(bridge.cap_curve_enabled(path, True))
            self.assertIsNone(bridge.cap_curve_widget(path, True))
            self.assertEqual([kind for kind, _ in bridge.curves_for_path(path)[0]].count('cubic'), 2)
        path.attributes[bridge.CAP_END_KEY] = 'horizontal'
        self.assertTrue(bridge.cap_curve_enabled(path, True))
        self.assertIsNotNone(bridge.cap_curve_widget(path, True))

    def test_curve_handles_follow_the_actual_cut_endpoints(self):
        path = Path([Node(0, 0), Node(100, 100)])
        for node in path.nodes:
            node.userData.clear()
        path.attributes[bridge.STROKE_WIDTH_KEY] = 20
        path.attributes[bridge.CAP_END_CURVE_ON_KEY] = True
        for style in ('square', 'horizontal', 'vertical', 'angle'):
            with self.subTest(style=style):
                path.attributes[bridge.CAP_END_KEY] = style
                widget = bridge.cap_curve_widget(path, True)
                self.assertEqual(widget['points'], bridge.curves_for_path(path)[0][1][1])

    def test_old_curve_cap_style_still_opens_as_editable_curve(self):
        path = Path([Node(0, 0), Node(0, 100)])
        path.attributes[bridge.CAP_END_KEY] = 'curve'
        self.assertTrue(bridge.cap_curve_enabled(path, True))
        self.assertIsNotNone(bridge.cap_curve_widget(path, True))

    def test_virtual_step_changes_only_right_side_and_keeps_centerline(self):
        path = Path([Node(0, 0), Node(0, 100)])
        for node in path.nodes:
            node.userData.clear()
        path.attributes[bridge.STROKE_WIDTH_KEY] = 20
        path.attributes[bridge.VIRTUAL_KEY] = [self.virtual_spec()]
        self.assertEqual(len(path.nodes), 2)
        contour = bridge.curves_for_path(path)[0]
        self.assertEqual(len(contour), 6)
        self.assertEqual(contour[0], ('line', ((-10.0, 0.0), (-10.0, 100.0))))
        self.assertIn(('line', ((15.0, 50.0), (10.0, 50.0))), contour)
        self.assertNotIn(('line', ((-10.0, 50.0), (-10.0, 50.0))), contour)
        for before, after in zip(contour, contour[1:] + contour[:1]):
            self.assertEqual(before[1][-1], after[1][0])

    def test_virtual_step_changes_only_left_side(self):
        path = Path([Node(0, 0), Node(0, 100)])
        for node in path.nodes:
            node.userData.clear()
        path.attributes[bridge.STROKE_WIDTH_KEY] = 20
        spec = self.virtual_spec()
        spec['side'] = 'left'
        spec['after'] = {'left': 150.0, 'right': 100.0}
        path.attributes[bridge.VIRTUAL_KEY] = [spec]
        contour = bridge.curves_for_path(path)[0]
        self.assertEqual(len(contour), 6)
        self.assertEqual(contour[4], ('line', ((10.0, 100.0), (10.0, 0.0))))
        self.assertIn(('line', ((-10.0, 50.0), (-15.0, 50.0))), contour)

    def test_virtual_node_stays_on_unchanged_segment_after_real_node_deletion(self):
        path = Path([Node(0, 0), Node(0, 100), Node(0, 200), Node(0, 300)])
        spec = self.virtual_spec(t=0.25)
        spec['segment'] = 2
        path.attributes[bridge.VIRTUAL_KEY] = [spec]
        original = bridge.virtual_nodes(path)[0]
        self.assertEqual(original['segment'], 2)
        self.assertEqual(bridge.virtual_point(bridge.segments_for_path(path)[2], 0.25),
                         (0.0, 225.0))

        removed = path.nodes.pop(1)
        shifted = bridge.virtual_nodes(path)[0]
        self.assertEqual((shifted['segment'], shifted['t']), (1, 0.25))
        self.assertEqual(bridge.virtual_point(bridge.segments_for_path(path)[1], 0.25),
                         (0.0, 225.0))
        self.assertEqual(len(bridge.virtual_widgets(path)), 1)
        self.assertEqual(path.attributes[bridge.VIRTUAL_KEY][0]['segment'], 1)

        path.nodes.insert(1, removed)  # Undo of the real-node deletion.
        self.assertEqual(bridge.virtual_nodes(path)[0]['segment'], 2)

    def test_virtual_node_is_hidden_only_when_its_own_segment_disappears(self):
        path = Path([Node(0, 0), Node(0, 100), Node(0, 200)])
        path.attributes[bridge.VIRTUAL_KEY] = [self.virtual_spec()]
        bridge.virtual_nodes(path)  # Bind the saved section to its two real endpoints.
        removed = path.nodes.pop(1)
        self.assertEqual(bridge.virtual_nodes(path), [])
        self.assertEqual(len(path.attributes[bridge.VIRTUAL_KEY]), 1)
        path.nodes.insert(1, removed)
        self.assertEqual(len(bridge.virtual_nodes(path)), 1)

    WIDE_BEFORE = {'left': 100.0, 'right': 100.0}
    WIDE_AFTER = {'left': 100.0, 'right': 150.0}

    def joinable_strokes(self):
        """Two open strokes meeting at (0, 100), each with a virtual node at t=0.25."""
        first = Path([Node(0, 0), Node(0, 100)])
        second = Path([Node(0, 100), Node(0, 200), Node(0, 300)])
        for path, name in ((first, 'first'), (second, 'second')):
            for node in path.nodes:
                node.userData.clear()
            spec = self.virtual_spec(t=0.25)
            spec['id'] = name
            path.attributes[bridge.VIRTUAL_KEY] = [spec]
        Layer([first, second])
        for path in (first, second):
            bridge.virtual_nodes(path, items=bridge.path_nodes(path))  # bind, keep on the layer
        return first, second

    @staticmethod
    def join(survivor, absorbed, nodes):
        survivor.nodes = nodes
        survivor.parent.shapes.remove(absorbed)

    def virtual_positions(self, path):
        segments = bridge.segments_for_path(path)
        return {spec['id']: (bridge.virtual_point(segments[spec['segment']], spec['t']),
                             spec['side'], spec['before'], spec['after'])
                for spec in bridge.virtual_nodes(path, items=bridge.path_nodes(path))}

    def test_virtual_nodes_survive_joining_two_strokes(self):
        for keep_second_node in (False, True):
            first, second = self.joinable_strokes()
            # Glyphs keeps one node where the ends met and only the first path's attributes.
            self.join(first, second, first.nodes[:1] + second.nodes if keep_second_node
                      else first.nodes + second.nodes[1:])
            self.assertEqual(self.virtual_positions(first), {
                'first': ((0.0, 25.0), 'right', self.WIDE_BEFORE, self.WIDE_AFTER),
                'second': ((0.0, 125.0), 'right', self.WIDE_BEFORE, self.WIDE_AFTER)})
            # Saved with the path; the joined stroke's copy is gone from the layer.
            first.parent.userData.clear()
            self.assertEqual(len(bridge.virtual_nodes(first)), 2)

    def test_virtual_nodes_follow_a_reversed_stroke_when_joining(self):
        first, second = self.joinable_strokes()
        # The joined stroke runs from the second stroke's end, which keeps its attributes.
        self.join(second, first, second.nodes[::-1] + first.nodes[::-1][1:])
        # Reversed, the right side is on the left and the step's sides swap.
        flipped = ('left', {'left': 150.0, 'right': 100.0}, {'left': 100.0, 'right': 100.0})
        self.assertEqual(self.virtual_positions(second), {
            'first': ((0.0, 25.0),) + flipped, 'second': ((0.0, 125.0),) + flipped})

    def test_virtual_nodes_survive_closing_a_stroke(self):
        path = Path([Node(0, 0), Node(100, 0), Node(100, 100), Node(0, 0)])
        for node in path.nodes:
            node.userData.clear()
        spec = self.virtual_spec(t=0.25)
        spec['segment'] = 2
        path.attributes[bridge.VIRTUAL_KEY] = [spec]
        Layer([path])
        bridge.virtual_nodes(path, items=bridge.path_nodes(path))
        path.nodes = path.nodes[:3]
        path.closed = True
        self.assertEqual(self.virtual_positions(path)['section-a'][0], (75.0, 75.0))

    def test_virtual_nodes_stay_off_node_user_data(self):
        # Glyphs writes node userData into a fixed-size buffer; long values crash it.
        first, second = self.joinable_strokes()
        for node in first.nodes + second.nodes:
            self.assertEqual(set(node.userData), {bridge.VIRTUAL_ANCHOR_KEY})

    def test_unjoined_duplicate_does_not_take_virtual_nodes(self):
        first, second = self.joinable_strokes()
        copy = Path(list(second.nodes))  # shares the anchors, has no sections
        first.parent.shapes.append(copy)
        copy.parent = first.parent
        self.assertEqual(bridge.virtual_nodes(copy, items=bridge.path_nodes(copy)), [])

    def test_virtual_nodes_are_reused_until_their_values_change(self):
        path = self.column(2)
        path.attributes[bridge.VIRTUAL_KEY] = [self.scaling_spec('whole', 50)]
        bridge.virtual_nodes(path)  # binds anchors, keeps a copy
        first = bridge.virtual_nodes(path)
        bridge.PROFILE.enabled = True
        bridge.PROFILE.reset()
        try:
            self.assertEqual(bridge.virtual_nodes(path), first)
            self.assertIn('    virtual nodes: reused', bridge.PROFILE.report())
        finally:
            bridge.PROFILE.enabled = False
        changed = [dict(path.attributes[bridge.VIRTUAL_KEY][0])]
        changed[0]['before'] = {'left': 70.0, 'right': 70.0}
        path.attributes[bridge.VIRTUAL_KEY] = changed
        self.assertEqual(bridge.virtual_nodes(path)[0]['before']['left'], 70.0)

    def test_outline_is_reused_until_its_inputs_change(self):
        path = self.column(2)
        first = bridge.curves_for_path(path)
        bridge.PROFILE.enabled = True
        bridge.PROFILE.reset()
        try:
            self.assertEqual(bridge.curves_for_path(path), first)
            self.assertIn('outline inputs: reused', bridge.PROFILE.report())
        finally:
            bridge.PROFILE.enabled = False
        # Each input changes the outline: node position, node data, attributes.
        path.nodes[1].position.y = 200
        self.assertEqual(self.half_widths(path).get(200.0), {10.0})
        path.nodes[1].userData[bridge.SCALE_KEY] = 50
        self.assertEqual(self.half_widths(path)[200.0], {5.0})
        path.attributes[bridge.STROKE_WIDTH_KEY] = 40
        self.assertEqual(self.half_widths(path)[0.0], {20.0})
        path.attributes[bridge.VIRTUAL_KEY] = [self.scaling_spec('whole', 50)]
        self.assertEqual(self.half_widths(path)[0.0], {10.0})

    def test_nested_undo_guard_unwinds_partial_failure(self):
        events = []
        first = types.SimpleNamespace(disableUndoRegistration=lambda: events.append('off'),
                                      enableUndoRegistration=lambda: events.append('on'))
        def fail():
            raise RuntimeError('manager unavailable')
        second = types.SimpleNamespace(disableUndoRegistration=fail)
        owner = types.SimpleNamespace(undoManager=lambda: first)
        with self.assertRaises(RuntimeError):
            with bridge.undo_disabled(owner, owner, types.SimpleNamespace(undoManager=lambda: second)):
                self.fail('must not start writing')
        self.assertEqual(events, ['off', 'on'])

    def test_virtual_bookkeeping_is_not_an_undo_step(self):
        recorded = []

        class UndoManager:
            enabled = True

            def disableUndoRegistration(self):
                self.enabled = False

            def enableUndoRegistration(self):
                self.enabled = True

        manager = UndoManager()

        class Recording(dict):
            def __setitem__(self, key, value):
                recorded.append((key, manager.enabled))
                super().__setitem__(key, value)

        path = Path([Node(0, 0), Node(0, 100)])
        for node in path.nodes:
            node.userData = Recording()
        path.attributes = Recording(path.attributes)
        path.attributes[bridge.VIRTUAL_KEY] = [self.virtual_spec()]
        layer = Layer([path])
        layer.userData = Recording()
        layer.parent = types.SimpleNamespace(undoManager=lambda: manager)
        del recorded[:]
        bridge.virtual_nodes(path, items=bridge.path_nodes(path))
        self.assertTrue(recorded)
        self.assertEqual([key for key, enabled in recorded if enabled], [])
        self.assertTrue(manager.enabled)

    def test_pasted_copy_of_a_stroke_gets_its_own_id(self):
        first, _ = self.joinable_strokes()
        copy = Path([Node(0, 0), Node(0, 100)])
        for source, node in zip(first.nodes, copy.nodes):
            node.userData = dict(source.userData)
        copy.attributes = {key: value for key, value in first.attributes.items()}
        copy.attributes[bridge.VIRTUAL_KEY] = [dict(spec, t=0.75) for spec in
                                               first.attributes[bridge.VIRTUAL_KEY]]
        first.parent.shapes.append(copy)
        copy.parent = first.parent
        for _ in range(2):  # both settle instead of overwriting each other
            for path in (first, copy):
                bridge.virtual_nodes(path, items=bridge.path_nodes(path))
        kept = dict(first.parent.userData[bridge.VIRTUAL_STORE_KEY])
        self.assertNotEqual(first.attributes[bridge.VIRTUAL_OWNER_KEY],
                            copy.attributes[bridge.VIRTUAL_OWNER_KEY])
        before = dict(kept)
        for path in (first, copy):
            bridge.virtual_nodes(path, items=bridge.path_nodes(path))
        self.assertEqual(dict(first.parent.userData[bridge.VIRTUAL_STORE_KEY]), before)

    def test_deleted_virtual_node_does_not_return_when_joining(self):
        first, second = self.joinable_strokes()
        second.attributes[bridge.VIRTUAL_KEY] = []
        bridge.virtual_nodes(second, items=bridge.path_nodes(second))
        self.join(first, second, first.nodes + second.nodes[1:])
        self.assertEqual(set(self.virtual_positions(first)), {'first'})

    def test_virtual_continuous_splits_a_cubic_without_extra_glyphs_nodes(self):
        path = Path([Node(0, 0), Node(0, 80, 'offcurve'),
                     Node(100, 80, 'offcurve'), Node(100, 0, 'curve')])
        for node in path.nodes:
            node.userData.clear()
        path.attributes[bridge.VIRTUAL_KEY] = [self.virtual_spec('continuous', before=160)]
        contour = bridge.curves_for_path(path)[0]
        self.assertEqual(len(path.nodes), 4)
        self.assertEqual(len(contour), 5)
        self.assertEqual([kind for kind, _ in contour],
                         ['cubic', 'line', 'cubic', 'cubic', 'line'])
        self.assertEqual(len(bridge.virtual_widgets(path)), 1)

    def test_virtual_continuous_line_has_matching_tangents(self):
        from variable_stroke_core import sub, unit
        path = Path([Node(0, 0), Node(0, 100)])
        for node in path.nodes:
            node.userData.clear()
        path.attributes[bridge.STROKE_WIDTH_KEY] = 20
        path.attributes[bridge.VIRTUAL_KEY] = [self.virtual_spec('continuous', before=150)]
        contour = bridge.curves_for_path(path)[0]
        self.assertEqual(contour[0][0], 'line')
        self.assertEqual(contour[2][0], 'cubic')
        self.assertEqual(contour[3][0], 'cubic')
        incoming = unit(sub(contour[2][1][3], contour[2][1][2]))
        outgoing = unit(sub(contour[3][1][1], contour[3][1][0]))
        self.assertAlmostEqual(sum(a*b for a, b in zip(incoming, outgoing)), 1.0)

    def test_virtual_direction_rejects_parallel_section(self):
        path = Path([Node(0, 0), Node(0, 100)])
        spec = self.virtual_spec(direction='vertical')
        path.attributes[bridge.VIRTUAL_KEY] = [spec]
        self.assertIsNone(bridge._virtual_section_angle(spec, (0, 1)))

    def test_virtual_angle_axis_and_closed_corner_structure(self):
        path = Path([Node(0, 0), Node(100, 0), Node(100, 100), Node(0, 100)], True)
        for node in path.nodes:
            node.userData = {bridge.CORNER_ON_KEY: True, bridge.CORNER_KEY: 5}
        path.attributes[bridge.STROKE_WIDTH_KEY] = 20
        first = self.virtual_spec(direction='angle')
        first['angle'] = 60
        second = dict(self.virtual_spec(t=0.5, after=175, direction='vertical'))
        second['id'] = 'section-b'
        second['segment'] = 2
        path.attributes[bridge.VIRTUAL_KEY] = [first, second]
        contours = bridge.curves_for_path(path)
        self.assertEqual(len(contours), 2)
        self.assertEqual([len(contour) for contour in contours], [8, 12])
        for contour in contours:
            for before, after in zip(contour, contour[1:] + contour[:1]):
                self.assertAlmostEqual(before[1][-1][0], after[1][0][0])
                self.assertAlmostEqual(before[1][-1][1], after[1][0][1])
        widget = bridge.virtual_widgets(path)[0]
        self.assertGreater(abs(widget['axis'][0]), 0.4)
        self.assertGreater(abs(widget['axis'][1]), 0.4)

    @staticmethod
    def column(count=3, closed=False):
        """A vertical stroke 20 wide with a node every 100 units."""
        path = Path([Node(0, 100*index) for index in range(count)], closed=closed)
        for node in path.nodes:
            node.userData.clear()
        path.attributes[bridge.STROKE_WIDTH_KEY] = 20
        Layer([path])
        return path

    @staticmethod
    def scaling_spec(mode, percent, segment=0, t=0.5, after=100.0, **extra):
        spec = {'id': mode, 'segment': segment, 't': t, 'mode': mode, 'side': 'both',
                'linked': True, 'direction': 'normal', 'angle': 0.0,
                'before': {'left': 100.0, 'right': 100.0},
                'after': {'left': 100.0, 'right': 100.0}}
        spec['before'] = {'left': float(percent), 'right': float(percent)}
        spec['after'] = {'left': float(after), 'right': float(after)}
        spec.update(extra)
        return spec

    @staticmethod
    def half_widths(path):
        """{y: set of |x|} over the outline's points of a vertical stroke."""
        found = {}
        for contour in bridge.curves_for_path(path):
            for _, points in contour:
                for x, y in points:
                    found.setdefault(round(y, 6), set()).add(round(abs(x), 6))
        return found

    def test_whole_step_scales_every_width_to_the_end(self):
        path = self.column()
        path.attributes[bridge.VIRTUAL_KEY] = [self.scaling_spec('whole', 100, after=50)]
        widths = self.half_widths(path)
        self.assertEqual(widths[0.0], {10.0})
        self.assertEqual(widths[50.0], {10.0, 5.0})
        self.assertEqual(widths[100.0], {5.0})
        self.assertEqual(widths[200.0], {5.0})

    def test_whole_step_scales_every_width_from_the_start(self):
        path = self.column()
        path.attributes[bridge.VIRTUAL_KEY] = [
            self.scaling_spec('whole', 50, segment=1)]
        widths = self.half_widths(path)
        self.assertEqual(widths[0.0], {5.0})
        self.assertEqual(widths[100.0], {5.0})
        self.assertEqual(widths[150.0], {10.0, 5.0})
        self.assertEqual(widths[200.0], {10.0})

    def test_section_thins_only_its_stretch(self):
        path = self.column(2)
        path.attributes[bridge.VIRTUAL_KEY] = [
            self.scaling_spec('section', 50, t=0.3, endSegment=0, endT=0.7)]
        widths = self.half_widths(path)
        self.assertEqual(widths[0.0], {10.0})
        self.assertEqual(widths[30.0], {10.0, 5.0})
        self.assertEqual(widths[70.0], {10.0, 5.0})
        self.assertEqual(widths[100.0], {10.0})
        self.assertEqual(len(bridge.virtual_widgets(path)), 2)

    def test_section_reaches_across_a_node(self):
        path = self.column()
        path.attributes[bridge.VIRTUAL_KEY] = [
            self.scaling_spec('section', 50, endSegment=1, endT=0.5)]
        widths = self.half_widths(path)
        self.assertEqual(widths[100.0], {5.0})
        self.assertEqual(widths[200.0], {10.0})

    def test_section_on_one_side_keeps_the_other(self):
        path = self.column(2)
        spec = self.scaling_spec('section', 50, t=0.3, endSegment=0, endT=0.7,
                                 side='right')
        spec['before'] = {'left': 100.0, 'right': 50.0}
        path.attributes[bridge.VIRTUAL_KEY] = [spec]
        xs = {round(x, 6) for contour in bridge.curves_for_path(path)
              for _, points in contour for x, _ in points}
        self.assertEqual(xs, {-10.0, 10.0, 5.0})

    def test_section_ends_are_put_in_path_order(self):
        path = self.column(2)
        path.attributes[bridge.VIRTUAL_KEY] = [
            self.scaling_spec('section', 50, t=0.7, endSegment=0, endT=0.3)]
        spec = bridge.virtual_nodes(path)[0]
        self.assertEqual((spec['t'], spec['endT']), (0.3, 0.7))

    def test_section_follows_a_reversed_stroke(self):
        path = self.column()
        path.attributes[bridge.VIRTUAL_KEY] = [
            self.scaling_spec('section', 50, t=0.25, endSegment=1, endT=0.5)]
        bridge.virtual_nodes(path)  # bind both ends to their real nodes
        path.nodes = path.nodes[::-1]
        spec = bridge.virtual_nodes(path)[0]
        segments = bridge.segments_for_path(path)
        self.assertEqual(bridge.virtual_point(segments[spec['segment']], spec['t']),
                         (0.0, 150.0))
        self.assertEqual(bridge.virtual_point(segments[spec['endSegment']], spec['endT']),
                         (0.0, 25.0))
        self.assertEqual(self.half_widths(path)[100.0], {5.0})

    def test_section_hides_while_its_end_segment_is_gone(self):
        path = self.column(4)
        path.attributes[bridge.VIRTUAL_KEY] = [
            self.scaling_spec('section', 50, endSegment=2, endT=0.5)]
        bridge.virtual_nodes(path)
        removed = path.nodes.pop(2)
        self.assertEqual(bridge.virtual_nodes(path), [])
        path.nodes.insert(2, removed)  # undo
        spec = bridge.virtual_nodes(path)[0]
        self.assertEqual((spec['endSegment'], spec['endT']), (2, 0.5))

    def test_section_start_moved_to_another_segment_binds_there(self):
        path = self.column(4)
        path.attributes[bridge.VIRTUAL_KEY] = [
            self.scaling_spec('section', 50, endSegment=2, endT=0.5)]
        spec = bridge.virtual_nodes(path)[0]
        for key in ('anchorStart', 'anchorEnd', 'anchorCount', 'startOpen', 'endOpen',
                    'anchorBefore', 'anchorAfter'):
            spec.pop(key)
        spec.update(segment=1, t=0.25)
        path.attributes[bridge.VIRTUAL_KEY] = [spec]
        spec = bridge.virtual_nodes(path)[0]
        self.assertEqual((spec['segment'], spec['endSegment']), (1, 2))
        self.assertEqual(self.half_widths(path)[100.0], {10.0})
        self.assertEqual(self.half_widths(path)[200.0], {5.0})

    def test_whole_step_scales_both_ways(self):
        path = self.column()
        path.attributes[bridge.VIRTUAL_KEY] = [self.scaling_spec('whole', 50, after=150)]
        widths = self.half_widths(path)
        self.assertEqual(widths[0.0], {5.0})
        self.assertEqual(widths[50.0], {5.0, 15.0})
        self.assertEqual(widths[200.0], {15.0})

    def test_whole_step_swaps_its_widths_on_a_reversed_stroke(self):
        path = self.column()
        path.attributes[bridge.VIRTUAL_KEY] = [self.scaling_spec('whole', 100, after=50)]
        bridge.virtual_nodes(path)
        path.nodes = path.nodes[::-1]
        spec = bridge.virtual_nodes(path)[0]
        self.assertEqual(spec['before'], {'left': 50.0, 'right': 50.0})
        self.assertEqual(spec['after'], {'left': 100.0, 'right': 100.0})
        widths = self.half_widths(path)  # the same stroke, drawn the other way
        self.assertEqual(widths[200.0], {5.0})
        self.assertEqual(widths[0.0], {10.0})

    def test_section_wraps_around_the_start_of_a_closed_stroke(self):
        path = Path([Node(0, 0), Node(100, 0), Node(100, 100), Node(0, 100)], closed=True)
        for node in path.nodes:
            node.userData.clear()
        path.attributes[bridge.STROKE_WIDTH_KEY] = 20
        Layer([path])
        path.attributes[bridge.VIRTUAL_KEY] = [
            self.scaling_spec('section', 50, segment=3, endSegment=0, endT=0.5)]
        events, scale = bridge._virtual_events(bridge.segments_for_path(path),
                                               bridge.virtual_nodes(path), True)
        self.assertEqual([event['role'] for event in events], ['end', 'start'])
        self.assertEqual(scale(0, 0.0), (0.5, 0.5))
        self.assertEqual(scale(1, 0.0), (1.0, 1.0))
        contours = bridge.curves_for_path(path)
        for contour in contours:
            for before, after in zip(contour, contour[1:] + contour[:1]):
                self.assertAlmostEqual(before[1][-1][0], after[1][0][0])
                self.assertAlmostEqual(before[1][-1][1], after[1][0][1])

    def test_scaling_on_a_closed_stroke_is_a_plain_step(self):
        path = Path([Node(0, 0), Node(100, 0), Node(100, 100)], closed=True)
        for node in path.nodes:
            node.userData.clear()
        Layer([path])
        path.attributes[bridge.VIRTUAL_KEY] = [self.scaling_spec('whole', 50)]
        events, scale = bridge._virtual_events(bridge.segments_for_path(path),
                                               bridge.virtual_nodes(path), True)
        self.assertEqual(events[0]['role'], 'step')
        self.assertEqual(scale(2, 0.5), (1.0, 1.0))

    def test_section_ends_are_part_of_master_compatibility(self):
        def entry(end_segment):
            path = self.column()
            path.attributes[bridge.VIRTUAL_KEY] = [
                self.scaling_spec('section', 50, endSegment=end_segment, endT=0.5)]
            return path, bridge.path_nodes(path)
        layouts = [bridge._virtual_layout(*entry(segment)) for segment in (0, 1)]
        self.assertNotEqual(layouts[0], layouts[1])
        self.assertEqual(layouts[1], [(('section', 'both'),), (('section end', 'both'),)])

    def test_interpolated_sections_blend_their_ends(self):
        def master(end_t, percent):
            path = self.column(2)
            path.attributes[bridge.VIRTUAL_KEY] = [
                self.scaling_spec('section', percent, t=0.2, endSegment=0, endT=end_t)]
            return path.parent
        first, second = master(0.6, 40), master(0.8, 60)
        glyph = types.SimpleNamespace(layers={'a': first, 'b': second},
                                      userData={bridge.GLYPH_KEY: True})
        target = master(0.6, 40)
        self.assertTrue(bridge.interpolate_layer(target, glyph, {'a': 0.5, 'b': 0.5}))
        spec = bridge.virtual_nodes(target.paths[0])[0]
        self.assertAlmostEqual(spec['endT'], 0.7)
        self.assertAlmostEqual(spec['before']['left'], 50)

    def test_interpolated_virtual_sections_blend_values_and_keep_piece_count(self):
        def master(t, after):
            path = Path([Node(0, 0), Node(0, 100)])
            for node in path.nodes:
                node.userData.clear()
            path.attributes[bridge.VIRTUAL_KEY] = [self.virtual_spec(t=t, after=after)]
            return Layer([path])
        first, second = master(0.4, 120), master(0.6, 180)
        glyph = types.SimpleNamespace(layers={'a': first, 'b': second},
                                      userData={bridge.GLYPH_KEY: True})
        target = master(0.4, 120)
        self.assertTrue(bridge.interpolate_layer(target, glyph, {'a': 0.5, 'b': 0.5}))
        spec = bridge.virtual_nodes(target.paths[0])[0]
        self.assertAlmostEqual(spec['t'], 0.5)
        self.assertAlmostEqual(spec['after']['right'], 150)
        self.assertEqual(len(bridge.curves_for_path(target.paths[0])[0]),
                         len(bridge.curves_for_path(first.paths[0])[0]))

    def test_interpolation_reads_alternate_layers_where_glyphs_uses_them(self):
        def layer(layer_id, master_id, strokes, rules=None):
            paths = []
            for points in strokes:
                path = Path([Node(x, y) for x, y in points])
                for node in path.nodes:
                    node.userData.clear()
                path.attributes[bridge.CAP_END_KEY] = 'round'
                paths.append(path)
            result = Layer(paths)
            result.layerId, result.associatedMasterId = layer_id, master_id
            result.attributes = {} if rules is None else {'axisRules': rules}
            return result
        master = [[(0, 0), (0, 100)], [(50, 0), (50, 100)]]
        alternate = [[(0, 0), (0, 100), (0, 200)], [(50, 0), (50, 100)]]
        rules = [{}, {'max': 70}]
        layers = {'a': layer('a', 'a', master), 'b': layer('b', 'b', master),
                  'a-alt': layer('a-alt', 'a', alternate, rules),
                  'b-alt': layer('b-alt', 'b', alternate, rules)}
        glyph = types.SimpleNamespace(layers=layers, userData={bridge.GLYPH_KEY: True},
                                      parent=types.SimpleNamespace(masters=[
                                          types.SimpleNamespace(id='a', axes=[200, 50]),
                                          types.SimpleNamespace(id='b', axes=[700, 50])]))
        # Glyphs interpolated the alternates but names the masters.
        target = layer('t', None, alternate)
        for path in target.paths:
            path.attributes.clear()
        self.assertTrue(bridge.interpolate_layer(target, glyph, {'a': 0.5, 'b': 0.5}))
        self.assertTrue(all(bridge.enabled(path) for path in target.paths))
        self.assertTrue(all(path.attributes.get(bridge.CAP_END_KEY) == 'round'
                            for path in target.paths))

    def test_interpolation_rereads_sources_whose_design_was_swapped(self):
        # Variable Font Preview keeps one glyph and swaps its master layers between
        # the master and the alternate design as the preview moves.
        def design(strokes, cap):
            paths = []
            for points in strokes:
                path = Path([Node(x, y) for x, y in points])
                for node in path.nodes:
                    node.userData.clear()
                path.attributes[bridge.CAP_END_KEY] = cap
                paths.append(path)
            return Layer(paths)
        first = [[(0, 0), (0, 100)], [(50, 0), (50, 100)]]
        second = [[(0, 0), (0, 100)], [(50, 0), (50, 100), (50, 200)]]
        glyph = types.SimpleNamespace(userData={bridge.GLYPH_KEY: True},
                                      layers={'a': design(first, 'round'),
                                              'b': design(first, 'round')})
        key = ('proxy', 'same change')
        target = design(first, 'flat')
        bridge.interpolate_layer(target, glyph, {'a': 0.5, 'b': 0.5}, glyph_key=key)
        self.assertEqual(target.paths[0].attributes[bridge.CAP_END_KEY], 'round')
        glyph.layers = {'a': design(second, 'square'), 'b': design(second, 'square')}
        target = design(second, 'flat')
        bridge.interpolate_layer(target, glyph, {'a': 0.5, 'b': 0.5}, glyph_key=key)
        self.assertEqual([path.attributes[bridge.CAP_END_KEY] for path in target.paths],
                         ['square', 'square'])

    def test_joined_hole_in_one_master_joins_the_others_with_no_rounding(self):
        def layer():
            path = Path([Node(0, 400), Node(0, 100), Node(-150, 100), Node(-150, 250),
                         Node(150, 250)])
            for node in path.nodes:
                node.userData.clear()
            path.attributes[bridge.STROKE_WIDTH_KEY] = 20
            path.attributes[bridge.STROKE_HEIGHT_KEY] = 20
            return Layer([path])
        rounded, plain = layer(), layer()
        glyph = types.SimpleNamespace(layers=[rounded, plain], userData={})
        for item in glyph.layers:
            item.parent = glyph
        self.assertEqual(len(bridge.curves_for_path(plain.paths[0])), 1)  # nothing joined
        hole = bridge.crossing_hole_widgets(rounded.paths[0])[0]
        bridge.set_crossing_hole(rounded.paths[0], hole['corners'], True,
                                 {'before': 15, 'after': 10})
        self.assertEqual(bridge.crossing_spec(rounded.paths[0]), (
            (hole['corners'], (('after', 10.0), ('before', 15.0), ('tension', 100.0))),))
        self.assertEqual(bridge.crossing_spec(plain.paths[0]), (
            (hole['corners'], (('after', 0.0), ('before', 0.0), ('tension', 100.0))),))
        round_contours = bridge.curves_for_path(rounded.paths[0])
        plain_contours = bridge.curves_for_path(plain.paths[0])
        self.assertEqual(len(round_contours), 2)  # the outline and the hole
        self.assertEqual([[kind for kind, _ in c] for c in round_contours],
                         [[kind for kind, _ in c] for c in plain_contours])
        # Without the glyph's note, a master on its own stays as it was.
        glyph.userData.clear()
        self.assertIsNone(bridge.crossing_spec(plain.paths[0]))

    def test_holes_are_found_and_switched_one_by_one(self):
        path = Path([Node(0, 400), Node(0, 100), Node(-150, 100), Node(-150, 250),
                     Node(150, 250)])
        for node in path.nodes:
            node.userData.clear()
        path.attributes[bridge.STROKE_WIDTH_KEY] = 20
        path.attributes[bridge.STROKE_HEIGHT_KEY] = 20
        layer = Layer([path])
        layer.parent = types.SimpleNamespace(layers=[layer], userData={})
        holes = bridge.crossing_hole_widgets(path)
        self.assertEqual(len(holes), 1)
        self.assertFalse(holes[0]['on'])
        xs = [p[0] for p in holes[0]['points']]
        ys = [p[1] for p in holes[0]['points']]
        self.assertEqual((round(min(xs)), round(max(xs)), round(min(ys)), round(max(ys))),
                         (-140, -10, 110, 240))  # the square inside the loop
        self.assertEqual(holes[0]['rounded'], [])
        bridge.set_crossing_hole(path, holes[0]['corners'], True)
        hole = bridge.crossing_hole_widgets(path)[0]
        self.assertTrue(hole['on'])
        self.assertEqual(hole['values'], bridge.HOLE_DEFAULTS)
        corner = hole['rounded'][0]
        self.assertEqual(corner['corner'], (-10.0, 240.0))
        for end in ('start', 'end'):  # each end 20 along its edge from the corner
            self.assertAlmostEqual(math.dist(corner[end], corner['corner']), 20.0, places=3)
        bridge.set_hole_values(path, hole['corners'], before=40, tension=80)
        hole = bridge.crossing_hole_widgets(path)[0]
        self.assertEqual(hole['values'], {'before': 40.0, 'after': 20.0, 'tension': 80.0})
        self.assertAlmostEqual(hole['rounded'][0]['before'], 40.0)
        # An older entry with a radius keeps its shape until a value is changed.
        path.attributes[bridge.CROSSING_HOLES_KEY] = [{'corners': list(hole['corners']),
                                                       'radius': 10}]
        old = bridge.crossing_hole_widgets(path)[0]
        self.assertAlmostEqual(old['rounded'][0]['before'], 10.0)  # a 90° corner
        bridge.set_hole_values(path, old['corners'], old['rounded'][0], after=5)
        self.assertEqual(bridge.hole_settings(path)[old['corners']],
                         {'before': 10.0, 'after': 5.0, 'tension': 100.0})
        self.assertEqual(len(bridge.curves_for_path(path)), 2)
        before = bridge.hole_settings(path)[hole['corners']]
        bridge.set_crossing_hole(path, hole['corners'], False)
        self.assertFalse(bridge.crossing_hole_widgets(path)[0]['on'])
        self.assertEqual(bridge.hole_settings(path), {})
        self.assertEqual(len(bridge.curves_for_path(path)), 1)
        # Switched on again, the hole comes back as it was.
        bridge.set_crossing_hole(path, hole['corners'], True)
        self.assertEqual(bridge.hole_settings(path)[hole['corners']], before)

    def test_crossing_on_another_outline_piece_in_one_master_keeps_one_structure(self):
        # The loop of す: in the bold master the loop runs back across the
        # straight stroke past an outline node, onto the next piece.
        def master(width, tail):
            nodes = [Node(400, 800), Node(400, 470),
                     Node(400, 380, 'offcurve'), Node(360, 330, 'offcurve'),
                     Node(310, 330, 'curve'),
                     Node(250, 330, 'offcurve'), Node(230, 400, 'offcurve'),
                     Node(240, 440, 'curve'),
                     Node(255, 510, 'offcurve'), Node(330, 540, 'offcurve'),
                     Node(380, 520, 'curve'),
                     Node(430, 500, 'offcurve'), Node(tail, 450, 'offcurve'),
                     Node(tail, 400, 'curve'),
                     Node(tail, 250, 'offcurve'), Node(400, 150, 'offcurve'),
                     Node(330, 80, 'curve')]
            path = Path(nodes)
            for node in nodes:
                node.userData.clear()
            path.attributes[bridge.STROKE_WIDTH_KEY] = width
            path.attributes[bridge.STROKE_HEIGHT_KEY] = width
            return Layer([path])
        light, bold = master(30, 440), master(70, 470)
        glyph = types.SimpleNamespace(layers=[light, bold], userData={})
        for item in glyph.layers:
            item.parent = glyph
        hole = bridge.crossing_hole_widgets(light.paths[0])[0]
        for item in glyph.layers:
            bridge.set_crossing_hole(item.paths[0], hole['corners'], True, {'before': 25, 'after': 25})
        layouts = [bridge.crossing_layout(item.paths[0]) for item in glyph.layers]
        self.assertEqual(len(layouts[0]), len(layouts[1]))
        self.assertNotEqual(layouts[0], layouts[1])  # a crossing moved to the next piece
        kinds = [[[kind for kind, _ in contour]
                  for contour in bridge.curves_for_path(item.paths[0])]
                 for item in glyph.layers]
        self.assertEqual(len(kinds[0]), 2)
        self.assertEqual(kinds[0], kinds[1])

    def test_level_edge_a_hair_off_a_half_unit_stays_on_that_unit(self):
        """Glyphs rounds to whole units, and the two sides of a half round apart."""
        source = Path([Node(0, 0)])
        contour = [('line', ((202.0, 790.5), (601.6, 790.499999591683))),
                   ('line', ((601.6, 790.499999591683), (202.0, 777.5000000542776))),
                   ('line', ((202.0, 777.5000000542776), (202.0, 790.5)))]
        nodes = bridge.generated_paths(source, contours=[contour], upright=False)[0].nodes
        self.assertEqual([bridge.xy(node)[1] for node in nodes], [790.5, 790.5, 777.5])
        self.assertEqual(bridge.xy(nodes[1])[0], 601.6)

    def test_contour_ending_a_hair_off_its_start_gets_no_extra_node(self):
        source = Path([Node(0, 0)])
        contour = [('line', ((0, 0), (100, 0))), ('line', ((100, 0), (100, 100))),
                   ('line', ((100, 100), (1e-13, -1e-13)))]
        path = bridge.generated_paths(source, contours=[contour], upright=False)[0]
        self.assertEqual(len(path.nodes), 3)

    def test_static_instances_drop_segments_of_no_length(self):
        source = Path([Node(0, 0)])
        contour = [('line', ((0, 0), (100, 0))), ('line', ((100, 0), (100, 0))),
                   ('cubic', ((100, 0), (100, 0), (100, 0), (100, 0))),
                   ('line', ((100, 0), (100, 100))), ('line', ((100, 100), (0, 0)))]
        layer = Layer(bridge.generated_paths(source, contours=[contour], upright=False))
        self.assertEqual(bridge.drop_empty_segments(layer), 2)
        self.assertEqual([bridge.xy(node) for node in layer.paths[0].nodes],
                         [(0, 0), (100, 0), (100, 100)])
        self.assertTrue(bridge.is_outline(layer.paths[0]))
        self.assertEqual(bridge.drop_empty_segments(layer), 0)

    def test_outlines_run_clockwise_with_counterclockwise_counters(self):
        def area(path):
            points = [(node.position.x, node.position.y) for node in path.nodes]
            return sum(x0*y1 - x1*y0 for (x0, y0), (x1, y1) in
                       zip(points, points[1:] + points[:1])) / 2.0
        def stroke(nodes, closed):
            path = Path([Node(x, y) for x, y in nodes], closed=closed)
            for node in path.nodes:
                node.userData.clear()
            path.attributes[bridge.STROKE_WIDTH_KEY] = 20
            path.attributes[bridge.STROKE_HEIGHT_KEY] = 20
            Layer([path])
            return path
        for nodes in ([(0, 0), (0, 100)], [(0, 100), (0, 0)], [(0, 0), (100, 50)]):
            outline = bridge.generated_paths(stroke(nodes, False))
            self.assertLess(area(outline[0]), 0)
        # The preview keeps the outline as built: Glyphs would draw counter-
        # clockwise overlaps merged while editing.
        preview = Layer([stroke([(0, 0), (0, 100)], False)])
        bridge.expand_layer(preview, glyph_on=True)
        self.assertLess(area(preview.paths[0]), 0)
        converted = Layer([stroke([(0, 0), (0, 100)], False)])
        bridge.expand_layer(converted, glyph_on=True, upright=True)
        self.assertLess(area(converted.paths[0]), 0)
        square = [(0, 0), (100, 0), (100, 100), (0, 100)]
        for nodes in (square, list(reversed(square))):
            areas = sorted(area(p) for p in bridge.generated_paths(stroke(nodes, True)))
            self.assertLess(areas[0], 0)  # the outer contour
            self.assertGreater(areas[1], 0)  # the counter
            self.assertGreater(abs(areas[0]), abs(areas[1]))

    def test_size_after_a_cut_corner_has_handles(self):
        path = Path([Node(0, 100), Node(0, 0), Node(200, 0)])
        for node in path.nodes:
            node.userData.clear()
        path.attributes[bridge.STROKE_WIDTH_KEY] = 40
        path.attributes[bridge.STROKE_HEIGHT_KEY] = 20
        Layer([path])
        corner = path.nodes[1]
        # A plain miter has them once it is selected or has a size after it.
        self.assertEqual(bridge.after_handles(path), [])
        self.assertEqual(len(bridge.after_handles(path, selected=[corner])), 1)
        corner.userData[bridge.JOIN_KEY] = 'bevel'
        corner.userData[bridge.SCALE_KEY] = 50
        corner.userData[bridge.HEIGHT_SCALE_KEY] = 150
        handle, = bridge.after_handles(path)
        self.assertIs(handle['node'], corner)
        # The stroke goes on to the right as thick as before the corner: 150 % of 20.
        self.assertEqual(handle['center'], (0, 0))
        self.assertEqual(sorted((handle['left'][1], handle['right'][1])), [-15.0, 15.0])
        self.assertEqual((handle['scale'], handle['height_scale']), (50.0, 150.0))
        # Dragging its height keeps the width it has now.
        bridge.set_after_size(corner, bridge.AFTER_HEIGHT_SCALE_KEY, 100, handle)
        self.assertEqual(corner.userData[bridge.AFTER_SCALE_KEY], 50.0)
        handle, = bridge.after_handles(path)
        self.assertEqual(sorted((handle['left'][1], handle['right'][1])), [-10.0, 10.0])

    def test_miter_limit_in_one_master_gives_the_others_a_cut_of_no_size(self):
        def layer(limit):
            path = Path([Node(0, 0), Node(200, 60), Node(0, 120)])
            for node in path.nodes:
                node.userData.clear()
            if limit is not None:
                path.nodes[1].userData[bridge.MITER_LIMIT_KEY] = limit
            path.attributes[bridge.STROKE_WIDTH_KEY] = 30
            path.attributes[bridge.STROKE_HEIGHT_KEY] = 30
            return Layer([path])
        limited, plain = layer(2), layer(None)
        glyph = types.SimpleNamespace(layers=[limited, plain],
                                      userData={bridge.GLYPH_BEVELS_KEY: True})
        for item in glyph.layers:
            item.parent = glyph
        self.assertEqual(bridge.join_of(limited.paths[0].nodes[1].userData), 'clip')
        self.assertEqual(bridge.bevel_specs(limited.paths[0]), [None, ('clip', 2.0), None])
        self.assertEqual(bridge.bevel_specs(plain.paths[0]), [None, 'zero', None])
        kinds = [[[kind for kind, _ in c] for c in bridge.curves_for_path(item.paths[0])]
                 for item in glyph.layers]
        self.assertEqual(kinds[0], kinds[1])

    def _hook(self, shear=None, reverse=False):
        # A stem turning at its foot (smooth node 4) into a rising exit.
        points = [(115, 700, 'line'), (115, 400, 'line'), (115, 330, 'offcurve'),
                  (180, 285, 'offcurve'), (310, 285, 'curve'), (410, 285, 'offcurve'),
                  (510, 300, 'offcurve'), (600, 345, 'curve')]
        if reverse:
            points = points[::-1]
            kinds = [kind for _, _, kind in points]
            # On-curve types belong to the segment arriving at the node.
            points = [(x, y, 'line' if i == 0 else
                       ('curve' if kinds[i-1] == 'offcurve' and kind != 'offcurve' else
                        kind if kind == 'offcurve' else 'line'))
                      for i, (x, y, kind) in enumerate(points)]
        path = Path([Node(x, y, kind) for x, y, kind in points])
        for node in path.nodes:
            node.userData.clear()
        if shear is not None:
            path.nodes[4 if not reverse else 3].userData[bridge.SHEAR_KEY] = shear
        path.attributes[bridge.STROKE_WIDTH_KEY] = 110
        path.attributes[bridge.STROKE_HEIGHT_KEY] = 30
        Layer([path])
        return path

    def test_shear_leans_the_cross_section_along_the_tangents(self):
        def foot(path, index=2):
            edges = bridge._outline(path, bridge._resolve(None, path),
                                    bridge.path_nodes(path))[1][2]
            return sorted(edges[index], key=lambda point: -point[1])
        plain = foot(self._hook())
        top, bottom = foot(self._hook(20))
        # Clockwise: the top (inside) node goes right, the bottom one left, each
        # along its horizontal tangent by tan(20°) x its distance from the centerline.
        self.assertAlmostEqual(top[1], plain[0][1])
        self.assertAlmostEqual(bottom[1], plain[1][1])
        self.assertAlmostEqual(top[0] - plain[0][0], math.tan(math.radians(20)) * 15)
        self.assertAlmostEqual(bottom[0] - plain[1][0], -math.tan(math.radians(20)) * 15)
        # Whatever way the path runs, the same lean on the page.
        self.assertEqual([tuple(round(v, 6) for v in point) for point in foot(
            self._hook(20, reverse=True), 1)], [tuple(round(v, 6) for v in point)
                                             for point in (top, bottom)])

    def test_shear_keeps_the_outline_structure_and_smoothness(self):
        plain = bridge.curves_for_path(self._hook())
        sheared = bridge.curves_for_path(self._hook(-25))
        self.assertEqual([[kind for kind, _ in contour] for contour in plain],
                         [[kind for kind, _ in contour] for contour in sheared])
        for contour in sheared:
            for (kind, points), (next_kind, following) in zip(contour, contour[1:] + contour[:1]):
                if kind == 'cubic' and next_kind == 'cubic':
                    a = (points[3][0] - points[2][0], points[3][1] - points[2][1])
                    b = (following[1][0] - following[0][0], following[1][1] - following[0][1])
                    self.assertAlmostEqual(a[0]*b[1] - a[1]*b[0], 0, places=6)
        # The stem above the bend is not redrawn with the sheared node.
        self.assertEqual([piece for piece in plain[0] if piece[0] == 'line'],
                         [piece for piece in sheared[0] if piece[0] == 'line'])

    @staticmethod
    def _thicknesses(path, segments=(1, 2)):
        """The stroke's thickness across the centerline at points along
        `segments`: from the centerline to the outline on either side."""
        import variable_stroke_core as core
        points = []
        for kind, p in bridge.curves_for_path(path)[0]:
            for i in range(64):
                u = i / 64.0
                points.append(core.cubic(*p, u) if kind == 'cubic' else
                              core.add(core.mul(p[0], 1 - u), core.mul(p[1], u)))

        def ray(origin, direction):
            best = None
            for a, b in zip(points, points[1:] + points[:1]):
                r = core.sub(b, a)
                c = direction[0]*r[1] - direction[1]*r[0]
                if abs(c) < 1e-12:
                    continue
                w = core.sub(a, origin)
                s = (w[0]*r[1] - w[1]*r[0]) / c
                u = (w[0]*direction[1] - w[1]*direction[0]) / c
                if s > 0 and 0 <= u <= 1 and (best is None or s < best):
                    best = s
            return best
        result = []
        for kind, p, _, _ in bridge.segments_for_path(path)[segments[0]:segments[1] + 1]:
            for i in range(1, 16):
                o = core.cubic(*p, i / 16.0)
                n = core.normal(core.unit(core.cubic_derivative(*p, i / 16.0)))
                result.append(ray(o, n) + ray(o, core.mul(n, -1)))
        return result

    def test_shear_keeps_the_thickness_between_the_nodes(self):
        import variable_stroke_core as core
        plain = bridge.curves_for_path(self._hook())[0]
        sheared = bridge.curves_for_path(self._hook(40))[0]
        # The curves are redrawn onto the stroke as its widths make it, not
        # dragged along with the nodes: the thickness between the nodes
        # stays close to what it was.
        for before, after in zip(self._thicknesses(self._hook()),
                                 self._thicknesses(self._hook(40))):
            self.assertAlmostEqual(before, after, delta=max(2.0, 0.06 * before))
        # At the foot itself the curvature is (about) the same on both sides:
        # no flat spot or bump where the redrawn curves meet. A side whose
        # handles already lie on the tangent has no curvature to compare.
        joins = 0
        for index in range(len(sheared) - 1):
            arriving, leaving = sheared[index], sheared[index + 1]
            if arriving[0] != 'cubic' or leaving[0] != 'cubic':
                continue
            self.assertEqual(arriving[1][3][1], arriving[1][2][1])  # level
            curves = core._end_curvatures(arriving, leaving)
            if curves is None:
                continue
            joins += 1
            self.assertAlmostEqual(curves[0] / curves[1], 1.0, delta=0.15)
        self.assertGreater(joins, 0)
        # A slight lean changes the curves only slightly.
        slight = bridge.curves_for_path(self._hook(1))[0]
        for kind, points in slight:
            if kind != 'cubic':
                continue
            end = points[-1]
            other = min(plain, key=lambda piece: math.hypot(
                piece[1][-1][0] - end[0], piece[1][-1][1] - end[1]))
            self.assertLess(core._curve_distance(other[1], points), 15 * 0.5**2)

    def test_inflected_spine_comes_back_to_the_nib(self):
        """Thin s: the spine, and only the spine, is redrawn onto the nib.
        A corner placed by hand is left where it was put."""
        import variable_stroke_core as core
        points = [(39, 35, 'line'), (79, 9, 'offcurve'), (120, -4, 'offcurve'),
                  (152, -4, 'curve'), (223, -4, 'offcurve'), (267, 58, 'offcurve'),
                  (267, 113, 'curve'), (267, 231, 'offcurve'), (60, 253, 'offcurve'),
                  (60, 380, 'curve'), (60, 435, 'offcurve'), (98, 481, 'offcurve'),
                  (156, 481, 'curve'), (184, 481, 'offcurve'), (221, 470, 'offcurve'),
                  (254, 449, 'curve')]
        path = Path([Node(x, y, kind) for x, y, kind in points])
        for node in path.nodes:
            node.userData.clear()
        path.attributes[bridge.STROKE_WIDTH_KEY] = 14
        path.attributes[bridge.STROKE_HEIGHT_KEY] = 13
        path.attributes[bridge.CAP_START_KEY] = 'vertical'
        path.attributes[bridge.CAP_END_KEY] = 'vertical'
        on_curve = [node for node in path.nodes if node.type != 'offcurve']
        on_curve[1].userData[bridge.SHEAR_KEY] = -10
        on_curve[2].userData[bridge.SCALE_KEY] = 102.9
        on_curve[2].userData[bridge.OFFSET_KEY] = 3.4
        on_curve[3].userData[bridge.SCALE_KEY] = 101.8
        on_curve[3].userData[bridge.OFFSET_KEY] = -1.8
        on_curve[4].userData[bridge.SHEAR_KEY] = -6
        Layer([path])
        middle = self._thicknesses(path, (2, 2))[7]
        self.assertAlmostEqual(middle, 13.65, delta=0.4)
        # A hand-placed corner, however small, keeps the drawn stroke.
        on_curve[2].userData[bridge.CORNER_OFFSET_LEFT_KEY] = (0.01, 0.0)
        bridge._CACHE.clear()
        self.assertGreater(self._thicknesses(path, (2, 2))[7], 14.4)

    def test_shear_does_not_swell_the_stroke_past_its_node(self):
        # g's link (Wide ExtraLight Low-Contrast): sheared at its left side,
        # the stroke beyond the node swelled thicker than either end.
        def link(shear):
            points = [(146, 107, 'line', {bridge.HEIGHT_SCALE_KEY: 81.7,
                                          bridge.ROTATION_KEY: 33.2}),
                      (113, 89, 'offcurve'), (91, 70, 'offcurve'),
                      (91, 49, 'curve', {bridge.ROTATION_KEY: 28.3}),
                      (91, 12, 'offcurve'), (147, -6, 'offcurve'),
                      (305, -8, 'curve', {bridge.ROTATION_KEY: 37.1}),
                      (463, -10, 'offcurve'), (531, -40, 'offcurve'), (531, -102, 'curve')]
            path = Path([Node(x, y, kind) for x, y, kind, *_ in points])
            for node, item in zip(path.nodes, points):
                node.userData = dict(item[3]) if len(item) > 3 else {}
            if shear:
                path.nodes[3].userData[bridge.SHEAR_KEY] = shear
            path.attributes[bridge.STROKE_WIDTH_KEY] = 38
            path.attributes[bridge.STROKE_HEIGHT_KEY] = 28
            Layer([path])
            return path
        plain, sheared = self._thicknesses(link(None), (1, 1)), \
            self._thicknesses(link(-16), (1, 1))
        ends = (36.0, 32.1)
        self.assertLess(max(sheared), max(ends + tuple(plain)) + 2.5)

    def test_handle_move_along_a_smooth_node_follows_the_tangent(self):
        # A handle lengthened along the tangent of the foot (Shift-drag) stays
        # on it after the centerline there turns; a free move (Option) stays
        # as it was made.
        import variable_stroke_core as core

        def bend(move):
            path = self._hook()
            path.nodes[5].position.y += 12  # the centerline turns at the foot
            path.nodes[3].position.y -= 12
            path.nodes[4].userData[bridge.CORNER_HANDLE_KEYS[0]] = move
            contour = bridge.curves_for_path(path)[0]
            incoming, outgoing = contour[1][1], contour[2][1]
            a = core.unit(core.sub(incoming[3], incoming[2]))
            b = core.unit(core.sub(outgoing[1], outgoing[0]))
            return a[0]*b[1] - a[1]*b[0]
        self.assertAlmostEqual(bend([-40.0, 0.0, 1]), 0.0, places=6)
        self.assertAlmostEqual(bend([-40.0, 0.0]), 0.0, places=6)  # older, nearly along
        self.assertNotAlmostEqual(bend([-40.0, 0.0, 0]), 0.0, places=3)

    def test_shear_blends_between_masters(self):
        glyph = types.SimpleNamespace(layers={'a': Layer([self._hook(30)]),
                                              'b': Layer([self._hook()])},
                                      userData={bridge.GLYPH_KEY: True})
        target = Layer([self._hook()])
        self.assertTrue(bridge.interpolate_layer(target, glyph, {'a': 0.5, 'b': 0.5}))
        self.assertAlmostEqual(target.paths[0].nodes[4].userData[bridge.SHEAR_KEY], 15)

    def test_fold_rounding_of_a_node_reaches_the_outline(self):
        # れ: the inside of the smooth top node folds; its rounding is a node value.
        def outline(rounding):
            path = Path([Node(112, 630), Node(143, 649, 'offcurve'), Node(186, 668, 'offcurve'),
                         Node(218, 668, 'curve'), Node(245, 668, 'offcurve'),
                         Node(265, 645, 'offcurve'), Node(265, 607, 'curve'),
                         Node(265, 558, 'offcurve'), Node(249, 461, 'offcurve'),
                         Node(89, 79, 'curve')])
            for node in path.nodes:
                node.userData.clear()
            if rounding is not None:
                path.nodes[3].userData[bridge.FOLD_ROUND_KEY] = rounding
            path.attributes[bridge.STROKE_WIDTH_KEY] = 120
            path.attributes[bridge.STROKE_HEIGHT_KEY] = 90
            Layer([path])
            return bridge.curves_for_path(path)[0]

        from variable_stroke_core import cubic

        def ink(contour):
            # The more it rounds the inside off, the thicker the stroke there.
            points = [cubic(*p, i / 32.0) if kind == 'cubic' else
                      tuple(p[0][j] + (p[1][j] - p[0][j]) * i / 32.0 for j in (0, 1))
                      for kind, p in contour for i in range(32)]
            return abs(sum(a[0]*b[1] - b[0]*a[1]
                           for a, b in zip(points, points[1:] + points[:1]))) / 2.0
        default, sharper, rounder = outline(None), outline('20'), outline(200)
        self.assertEqual(outline(100), default)
        self.assertLess(ink(sharper), ink(default))
        self.assertLess(ink(default), ink(rounder))
        self.assertEqual([k for k, _ in default], [k for k, _ in rounder])

    def test_bevelled_corner_can_go_on_thicker_or_thinner(self):
        path = Path([Node(0, 100), Node(0, 0), Node(200, 0)])
        for node in path.nodes:
            node.userData.clear()
        path.attributes[bridge.STROKE_WIDTH_KEY] = 40
        path.attributes[bridge.STROKE_HEIGHT_KEY] = 40
        corner = path.nodes[1].userData
        corner[bridge.SCALE_KEY] = 50
        corner[bridge.AFTER_SCALE_KEY] = 100
        Layer([path])
        segments = bridge.segments_for_path(path)  # a plain miter does too
        self.assertEqual(segments[0][3][0], 20.0)
        self.assertEqual(segments[1][2][0], 40.0)
        corner[bridge.JOIN_KEY] = 'bevel'
        segments = bridge.segments_for_path(path)
        self.assertEqual(segments[0][3][0], 20.0)  # before the corner: 50 %
        self.assertEqual(segments[1][2][0], 40.0)  # after it: 100 %
        self.assertEqual(segments[1][2][1], 40.0)  # its height shares the width's percent
        corner[bridge.AFTER_HEIGHT_SCALE_KEY] = 25
        self.assertEqual(bridge.segments_for_path(path)[1][2][1], 10.0)

    @staticmethod
    def _sized_path(points, sizes, closed=False):
        """A path with (percent, percent after or None) at each node."""
        path = Path([Node(*point) for point in points], closed)
        for node, (size, after) in zip(path.nodes, sizes):
            node.userData.clear()
            node.userData[bridge.SCALE_KEY] = size
            if after is not None:
                node.userData[bridge.AFTER_SCALE_KEY] = after
        path.attributes[bridge.STROKE_WIDTH_KEY] = 100
        path.attributes[bridge.STROKE_HEIGHT_KEY] = 100
        Layer([path])
        return path

    def _edges(self, path):
        return [pair for _, pair in bridge.edges_for_path(path)]

    def _assert_points(self, actual, expected):
        for a, b in zip(actual, expected):
            self.assertAlmostEqual(a[0], b[0], places=1)
            self.assertAlmostEqual(a[1], b[1], places=1)

    def test_pointed_apex_joins_a_thin_and_a_thick_stem_from_either_side(self):
        points = [(0, 0), (300, 700), (600, 0)]
        for sizes, outer, inner in (
                (((30, None), (30, 100), (100, None)), (319.0, 782.5), (281.0, 617.5)),
                (((100, None), (100, 30), (30, None)), (281.0, 782.5), (319.0, 617.5))):
            path = self._sized_path(points, sizes)
            self._assert_points(self._edges(path)[1], (outer, inner))

    def test_flat_apex_stays_level_between_unequal_stems(self):
        points = [(0, 0), (200, 660), (220, 660), (420, 0)]
        for thin, thick, left, right, inner in (
                (30, 100, 190.4, 266.2, (191.7, 580.9)),
                (100, 30, 153.8, 229.6, (228.3, 580.9))):
            path = self._sized_path(points, ((thin, None), (thin, 40), (40, thick), (thick, None)))
            edges = self._edges(path)
            self._assert_points(edges[1], ((left, 680.0), inner))
            self._assert_points(edges[2], ((right, 680.0), inner))

    def test_size_after_counts_only_at_a_corner(self):
        straight = self._sized_path([(0, 0), (0, 100), (1, 200)],
                                    ((50, 100), (50, 100), (50, None)))
        for segment in bridge.segments_for_path(straight):  # an end and a straight node
            self.assertEqual(segment[2][0], 50.0)
        self.assertEqual(bridge.after_handles(straight), [])
        self.assertEqual(bridge.after_handles(straight, selected=straight.nodes), [])

    def test_reversed_path_exchanges_the_sizes_around_a_corner(self):
        path = self._sized_path([(0, 0), (200, 660), (220, 660), (420, 0)],
                                ((30, None), (30, 40), (40, 100), (100, None)))
        def sizes():
            return [(s[2][0], s[3][0]) for s in bridge.segments_for_path(path)]
        before = sizes()
        self.assertEqual(before, [(30.0, 30.0), (40.0, 40.0), (100.0, 100.0)])
        path.nodes.reverse()
        bridge.reverse_stroke_data(path)
        self.assertEqual(sizes(), before[::-1])
        path.nodes.reverse()
        bridge.reverse_stroke_data(path)
        self.assertEqual(sizes(), before)

    def test_sizes_around_a_plain_corner_interpolate(self):
        points = [(0, 0), (200, 660), (220, 660), (420, 0)]
        light = self._sized_path(points, ((20, None), (20, 30), (30, 60), (60, None))).parent
        bold = self._sized_path(points, ((40, None), (40, 50), (50, 140), (140, None))).parent
        target = self._sized_path(points, ((100, None),) * 4).parent
        glyph = types.SimpleNamespace(layers={'a': light, 'b': bold},
                                      userData={bridge.GLYPH_KEY: True})
        self.assertTrue(bridge.interpolate_layer(target, glyph, {'a': 0.5, 'b': 0.5}))
        self.assertEqual([(round(s[2][0], 3), round(s[3][0], 3))
                          for s in bridge.segments_for_path(target.paths[0])],
                         [(30.0, 30.0), (40.0, 40.0), (100.0, 100.0)])

    def test_bevel_cuts_the_outer_corner_and_other_masters_keep_the_structure(self):
        def layer(bevel):
            path = Path([Node(0, 0), Node(0, 100), Node(100, 100)])
            for node in path.nodes:
                node.userData.clear()
            if bevel:
                path.nodes[1].userData[bridge.JOIN_KEY] = 'bevel'
            path.attributes[bridge.STROKE_WIDTH_KEY] = 20
            path.attributes[bridge.STROKE_HEIGHT_KEY] = 20
            return Layer([path])
        bevelled, mitered = layer(True), layer(False)
        glyph = types.SimpleNamespace(layers=[bevelled, mitered],
                                      userData={bridge.GLYPH_BEVELS_KEY: True})
        for item in glyph.layers:
            item.parent = glyph
        cut = bridge.curves_for_path(bevelled.paths[0])[0]
        self.assertIn(('line', ((-10.0, 100.0), (0.0, 110.0))), cut)  # outside the turn
        # inside folded in a little past the crossing at (10, 90)
        self.assertTrue(any(kind == 'line' and abs(p[0][1] - 90) < 1e-6 and 0 <= p[0][0] < 10 and
                            abs(p[1][0] - 10) < 1e-6 and 90 < p[1][1] <= 100
                            for kind, p in cut))
        sharp = bridge.curves_for_path(mitered.paths[0])[0]
        self.assertEqual([kind for kind, _ in sharp], [kind for kind, _ in cut])
        self.assertIn(('line', ((-10.0, 110.0), (-10.0, 110.0))), sharp)
        # Without the glyph's note, a master on its own stays plain.
        glyph.userData.clear()
        bridge._BEVELLED_ELSEWHERE.clear()
        self.assertEqual(len(bridge.curves_for_path(mitered.paths[0])[0]), 6)

    def test_stored_switches_read_as_glyphs_hands_them_back(self):
        # After copy and paste Glyphs gives numbers and booleans back as strings.
        path = Path([Node(0, 0), Node(0, 100)])
        path.attributes[bridge.CAP_END_KEY] = 'angle'
        for stored, on in (('0', False), ('1', True), (0, False), (True, True),
                           ('false', False), ('', False)):
            path.attributes[bridge.CAP_END_CURVE_ON_KEY] = stored
            self.assertEqual(bridge.cap_curve_enabled(path, True), on, stored)
        path.attributes[bridge.PATH_KEY] = '0'
        self.assertFalse(bridge.enabled(path))
        self.assertFalse(bridge.corner_on_of({bridge.CORNER_ON_KEY: '0', bridge.CORNER_KEY: 20}))
        self.assertFalse(bridge.glyph_enabled(types.SimpleNamespace(
            userData={bridge.GLYPH_KEY: '0'})))

    def test_interpolated_layer_takes_switches_from_the_nearest_master_only(self):
        def master(curve):
            path = Path([Node(0, 0), Node(0, 100)])
            for node in path.nodes:
                node.userData.clear()
            path.attributes[bridge.CAP_END_KEY] = 'angle'
            if curve:
                path.attributes[bridge.CAP_END_CURVE_ON_KEY] = True
            return Layer([path])
        light, wide = master(True), master(False)
        glyph = types.SimpleNamespace(layers={'light': light, 'wide': wide},
                                      userData={bridge.GLYPH_KEY: True})
        for weights in ({'light': 0.0, 'wide': 1.0}, {'light': 0.3, 'wide': 0.7}):
            target = master(True)  # Glyphs copies a source's attributes onto it
            self.assertTrue(bridge.interpolate_layer(target, glyph, weights))
            self.assertFalse(bridge.cap_curve_enabled(target.paths[0], True), weights)
        target = master(False)
        bridge.interpolate_layer(target, glyph, {'light': 0.8, 'wide': 0.2})
        self.assertTrue(bridge.cap_curve_enabled(target.paths[0], True))
        # A master's own layer handed over (Variable Font Preview) is left alone.
        self.assertFalse(bridge.interpolate_layer(wide, glyph, {'light': 0.0, 'wide': 1.0}))
        self.assertNotIn(bridge.CAP_END_CURVE_ON_KEY, wide.paths[0].attributes)
        self.assertNotIn(bridge.LAYER_STATE_KEY, wide.userData)

    def test_interpolated_bevel_blends_the_cut(self):
        def master(bevel):
            path = Path([Node(0, 0), Node(0, 100), Node(100, 100)])
            for node in path.nodes:
                node.userData.clear()
            if bevel:
                path.nodes[1].userData[bridge.JOIN_KEY] = 'bevel'
            return Layer([path])
        first, second = master(True), master(False)
        glyph = types.SimpleNamespace(layers={'a': first, 'b': second},
                                      userData={bridge.GLYPH_KEY: True,
                                                bridge.GLYPH_BEVELS_KEY: True})
        target = master(False)
        self.assertTrue(bridge.interpolate_layer(target, glyph, {'a': 0.5, 'b': 0.5}))
        self.assertEqual(target.paths[0].nodes[1].userData.get(bridge.JOIN_KEY), 'bevel')

    def test_bevel_angle_is_read_from_the_node_and_blended(self):
        def master(angle):
            path = Path([Node(0, 0), Node(0, 100), Node(100, 100)])
            for node in path.nodes:
                node.userData.clear()
            path.nodes[1].userData[bridge.JOIN_KEY] = 'bevel'
            if angle is not None:
                path.nodes[1].userData[bridge.BEVEL_ANGLE_KEY] = angle
            return Layer([path])
        self.assertEqual(bridge.bevel_specs(master(60).paths[0]), [None, ('bevel', 60.0), None])
        self.assertEqual(bridge.bevel_specs(master(None).paths[0]), [None, 'bevel', None])
        first, second = master(40), master(80)
        glyph = types.SimpleNamespace(layers={'a': first, 'b': second},
                                      userData={bridge.GLYPH_KEY: True})
        target = master(None)
        bridge.interpolate_layer(target, glyph, {'a': 0.5, 'b': 0.5})
        self.assertAlmostEqual(target.paths[0].nodes[1].userData[bridge.BEVEL_ANGLE_KEY], 60)
        automatic = master(None)
        glyph.layers = {'a': first, 'b': automatic}
        target = master(None)
        bridge.interpolate_layer(target, glyph, {'a': 0.5, 'b': 0.5})
        self.assertNotIn(bridge.BEVEL_ANGLE_KEY, target.paths[0].nodes[1].userData)

    def test_live_corners_line_up_only_with_layers_of_the_same_design(self):
        def layer(strokes, corner_at=None):
            paths = []
            for points in strokes:
                path = Path([Node(x, y) for x, y in points])
                for node in path.nodes:
                    node.userData.clear()
                paths.append(path)
            if corner_at is not None:
                data = paths[corner_at[0]].nodes[corner_at[1]].userData
                data[bridge.CORNER_ON_KEY] = True
                data[bridge.CORNER_KEY] = 20
            return Layer(paths)
        bent = [(0, 0), (100, 0), (100, 100)]
        rounded = layer([bent, bent], corner_at=(0, 1))
        plain = layer([bent, bent])
        # An alternate design: the same number of paths, the second one longer,
        # its first path happens to have as many nodes as the masters'.
        alternate = layer([bent, bent + [(0, 100)]])
        glyph = types.SimpleNamespace(layers=[rounded, plain, alternate],
                                      userData={bridge.GLYPH_CORNERS_KEY: True})
        for item in glyph.layers:
            item.parent = glyph
        specs = bridge.corner_specs(plain.paths[0])
        self.assertIsNotNone(specs[1])  # a zero arc, as the corner is on elsewhere
        self.assertEqual(bridge.corner_specs(alternate.paths[0]), [None, None, None])

    def test_layer_expansion_uses_virtual_step_without_editing_source_nodes(self):
        path = Path([Node(0, 0), Node(0, 100)])
        for node in path.nodes:
            node.userData.clear()
        path.attributes[bridge.VIRTUAL_KEY] = [self.virtual_spec()]
        layer = Layer([path])
        self.assertEqual(bridge.expand_layer(layer, glyph_on=True), 1)
        self.assertEqual(len(path.nodes), 2)
        outlines = [candidate for candidate in layer.paths if bridge.is_outline(candidate)]
        self.assertEqual(len(outlines), 1)
        self.assertEqual(len(outlines[0].nodes), 6)

    def test_selected_bezier_handles_preview_their_owning_nodes(self):
        start = Node(0, 0)
        outgoing = Node(30, 20, 'offcurve')
        incoming = Node(70, 20, 'offcurve')
        end = Node(100, 0, 'curve')
        path = Path([start, outgoing, incoming, end])
        self.assertEqual(bridge.selected_nib_nodes(path, {outgoing}), [start])
        self.assertEqual(bridge.selected_nib_nodes(path, {incoming}), [end])
        self.assertEqual(bridge.selected_nib_nodes(path, {outgoing, incoming}),
                         [start, end])

    def test_closed_path_handle_wraps_to_its_owning_node(self):
        incoming = Node(0, 20, 'offcurve')
        end = Node(0, 0, 'curve')
        outgoing = Node(20, 0, 'offcurve')
        next_handle = Node(40, 0, 'offcurve')
        next_node = Node(60, 0, 'curve')
        closing_outgoing = Node(80, 20, 'offcurve')
        path = Path([incoming, end, outgoing, next_handle, next_node,
                     closing_outgoing], True)
        self.assertEqual(bridge.selected_nib_nodes(path, {incoming}), [end])
        self.assertEqual(bridge.selected_nib_nodes(path, {outgoing}), [end])

    def test_ellipse_cap_width_handles_follow_rotated_nib_contact(self):
        from variable_stroke_core import ellipse_nib_edges
        start, end = Node(0, 0), Node(100, 0)
        path = Path([start, end])
        path.attributes[bridge.STROKE_WIDTH_KEY] = 165
        path.attributes[bridge.STROKE_HEIGHT_KEY] = 70
        path.attributes[bridge.CAP_END_KEY] = 'ellipse'
        for node in path.nodes:
            node.userData.clear()
            node.userData[bridge.ROTATION_KEY] = 30
        actual = dict(bridge.edges_for_path(path))[end]
        expected = ellipse_nib_edges((100, 0), (100, 0), (165, 70, 0, 30))
        for point, target in zip(actual, expected):
            self.assertAlmostEqual(point[0], target[0])
            self.assertAlmostEqual(point[1], target[1])

    def test_outline_reads_each_node_once_through_the_glyphs_proxy(self):
        reads = []

        class Methods:
            def __init__(self, node):
                self.node = node

            def userData(self):
                reads.append(self.node)
                return dict(self.node.userData)

        class CountedNode(Node):
            @property
            def pyobjc_instanceMethods(self):
                return Methods(self)

        nodes = [CountedNode(0, 0), CountedNode(30, 60, 'offcurve'),
                 CountedNode(70, 60, 'offcurve'), CountedNode(100, 0, 'curve'),
                 CountedNode(200, 0)]
        for node in nodes:
            node.userData = {bridge.SCALE_KEY: 120.0, bridge.CORNER_ON_KEY: True}
        path = Path(nodes)
        Layer([path])
        bridge.curves_for_path(path, 40.0)
        self.assertEqual(sorted(map(id, reads)),
                         sorted(id(node) for node in nodes if node.type != 'offcurve'))

    def test_preview_builds_each_unchanged_outline_once(self):
        built = []

        class CopyablePath(Path):
            def __init__(self, *args, **kwargs):
                super().__init__(*args, **kwargs)
                built.append(self)

            def copy(self):
                twin = Path(list(self.nodes), self.closed)
                twin.attributes = dict(self.attributes)
                return twin

        original = bridge.GSPath
        bridge.GSPath = CopyablePath
        try:
            def layer():  # coordinates no other test uses, so nothing is cached yet
                nodes = [Node(17, 0), Node(17, 311), Node(219, 311)]
                return Layer([CopyablePath(nodes)])
            first, second = layer(), layer()
            del built[:]
            bridge.expand_layer(first, True, 40.0)
            count = len(built)
            bridge.expand_layer(second, True, 40.0)
        finally:
            bridge.GSPath = original
        self.assertGreater(count, 0)
        self.assertEqual(len(built), count)  # the second layer got copies
        self.assertTrue(all(bridge.is_outline(path) for path in second.paths))
        self.assertEqual([len(path.nodes) for path in first.paths],
                         [len(path.nodes) for path in second.paths])

    def test_width_handles_come_from_the_outline_joins(self):
        from variable_stroke_core import node_edges
        nodes = [Node(0, 0), Node(0, 300), Node(300, 300), Node(300, 0)]
        for node in nodes:
            node.userData.clear()
        nodes[1].userData[bridge.CORNER_ON_KEY] = True
        path = Path(nodes, closed=True)
        Layer([path])
        expected = node_edges(bridge.segments_for_path(path, 40.0), True)
        actual = bridge.edges_for_path(path, 40.0)
        self.assertEqual([node for node, _ in actual], nodes)
        self.assertEqual([pair for _, pair in actual], [expected[i] for i in range(4)])

    def test_ellipse_cap_preview_targets_only_configured_open_ends(self):
        start, middle, end = Node(0, 0), Node(50, 50), Node(100, 0)
        path = Path([start, middle, end])
        self.assertEqual(bridge.ellipse_cap_nodes(path), [])
        path.attributes[bridge.CAP_END_KEY] = 'ellipse'
        self.assertEqual(bridge.ellipse_cap_nodes(path), [end])
        path.attributes[bridge.CAP_START_KEY] = 'ellipse'
        self.assertEqual(bridge.ellipse_cap_nodes(path), [start, end])
        path.closed = True
        self.assertEqual(bridge.ellipse_cap_nodes(path), [])

    def test_nib_axis_handles_keep_the_other_axis_size(self):
        node = Node(0, 0)
        node.userData.clear()
        bridge.set_node_nib_size(node, 'width', 150, 100, 80)
        self.assertEqual(bridge.scale(node), 150)
        self.assertEqual(bridge.height_scale(node), 100)
        bridge.set_node_nib_size(node, 'height', 120, 100, 80)
        self.assertEqual(bridge.scale(node), 150)
        self.assertEqual(bridge.height_scale(node), 150)

        other = Node(0, 0)
        other.userData.clear()
        other.userData[bridge.SCALE_KEY] = 125
        bridge.set_node_nib_size(other, 'height', 120, 100, 80)
        self.assertEqual(bridge.scale(other), 125)
        self.assertEqual(bridge.height_scale(other), 150)

    def test_export_union_follows_glyphs_overlap_checkbox(self):
        from export_settings import remove_overlap_enabled
        class Defaults:
            def __init__(self, value):
                self.value = value

            def objectForKey_(self, key):
                self.key = key
                return self.value

        for value, expected in ((None, True), (True, True), (False, False)):
            defaults = Defaults(value)
            self.assertEqual(remove_overlap_enabled(defaults), expected)
            self.assertEqual(defaults.key, 'OTFExportRemoveOverlap')

    def test_export_unions_overlapping_stroke_outlines(self):
        from outline_union import _pathops, union_layer_outlines
        try:
            _pathops()
        except ImportError:
            self.skipTest('Skia PathOps binary is unavailable on this platform')
        def rectangle(x0, y0, x1, y1):
            points = ((x0, y0), (x1, y0), (x1, y1), (x0, y1))
            return [('line', (points[i], points[(i+1) % 4])) for i in range(4)]
        source = Path()
        outlines = bridge.generated_paths(source, contours=[rectangle(0, 0, 100, 100)])
        outlines += bridge.generated_paths(source, contours=[rectangle(50, 50, 150, 150)])
        layer = Layer(outlines)
        self.assertEqual(union_layer_outlines(layer), 1)
        self.assertEqual(len(layer.paths), 1)
        self.assertTrue(layer.paths[0].attributes.get(bridge.OUTLINE_KEY))

    def test_static_export_turns_outlines_as_postscript_expects(self):
        from outline_union import orient_for_font

        def box(x0, y0, x1, y1, clockwise=True):
            points = [(x0, y0), (x0, y1), (x1, y1), (x1, y0)]
            return Path([Node(x, y) for x, y in (points if clockwise else points[::-1])],
                        closed=True)
        signs = lambda layer: [bridge._path_area(path) > 0 for path in layer.paths]
        # A stroke with a counter, beside a part that already runs the right way.
        layer = Layer([box(0, 0, 100, 100), box(20, 20, 80, 80, False), box(200, 0, 300, 100, False)])
        self.assertEqual(orient_for_font(layer), 2)
        self.assertEqual(signs(layer), [True, False, True])
        self.assertEqual(orient_for_font(layer), 0)
        # Ink left overlapping turns with what it meets: it must not become a hole.
        for over in (box(20, 20, 80, 80), box(50, 50, 150, 80), box(-20, 40, 120, 60)):
            layer = Layer([box(0, 0, 100, 100), over, box(5, 5, 10, 10, False)])
            self.assertEqual(orient_for_font(layer), 3)
            self.assertEqual(signs(layer), [True, True, False])
        # A cross: neither holds a corner of the other.
        layer = Layer([box(0, 40, 100, 60), box(40, 0, 60, 90, False)])
        self.assertIn(orient_for_font(layer), (0, 2))
        # Open paths are not outlines.
        line = Path([Node(0, 0), Node(0, 9), Node(9, 9)])
        self.assertEqual(orient_for_font(Layer([line])), 0)

    def test_finished_outlines_are_reused_until_an_outline_changes(self):
        from unittest.mock import patch
        import outline_union

        def rectangle(x0, y0, x1, y1):
            points = ((x0, y0), (x1, y0), (x1, y1), (x0, y1))
            return [('line', (points[i], points[(i+1) % 4])) for i in range(4)]

        class Copyable(Path):
            def copy(self):
                copied = Copyable([Node(*bridge.xy(node), node.type) for node in self.nodes],
                                  closed=True)
                copied.attributes = dict(self.attributes)
                return copied

        def outline(*corners):
            path = bridge.generated_paths(Path(), contours=[rectangle(*corners)])[0]
            return Copyable.copy(path)
        points = lambda layer: [[bridge.xy(node) for node in path.nodes] for path in layer.shapes]
        plain = Path([Node(0, 0), Node(5, 0), Node(5, 5)], closed=True)
        plain.attributes = {}
        united = []

        def union(layer, everything=False):
            # As union_layer_outlines: the outlines go, their union comes last.
            united.append(layer)
            xs, ys = zip(*(bridge.xy(node) for path in layer.shapes if path is not plain
                           for node in path.nodes))
            layer.shapes[:] = [plain, outline(min(xs), min(ys), max(xs), max(ys))]
        outline_union._FINISHED.clear()
        self.addCleanup(outline_union._FINISHED.clear)
        with patch.object(outline_union, 'union_layer_outlines', side_effect=union), \
                patch.object(Path, 'copy', Copyable.copy, create=True), \
                patch.object(outline_union, '_outline_key', lambda path: repr(
                    [(bridge.xy(node), node.type) for node in path.nodes])):
            def finish(right, order=(0, 1, 2)):
                shapes = [outline(0, 0, 100, 100), plain, outline(50, 50, right, 150)]
                layer = Layer([shapes[i] for i in order])
                return outline_union.finish_layer_outlines(layer), points(layer)
            first = finish(150)
            self.assertFalse(first[0])
            self.assertEqual(finish(150), (True, first[1]))
            self.assertEqual(finish(150, (1, 0, 2)), (True, first[1]))
            self.assertEqual(len(united), 1)
            self.assertEqual(finish(170)[0], False)
            self.assertEqual(len(united), 2)
            # Empty segments are dropped in place, wherever the outline stands.
            for reused, index in ((False, 0), (True, 1)):
                path = outline(0, 0, 100, 100)
                path.nodes.insert(2, Node(*bridge.xy(path.nodes[1]), 'line'))
                layer = Layer([plain])
                layer.shapes.insert(index, path)
                self.assertEqual(outline_union.finish_layer_outlines(
                    layer, drop_empty=True, merge=False), reused)
                self.assertIs(layer.shapes[1 - index], plain)
                self.assertEqual(len(layer.shapes[index].nodes), 4)

    def test_preview_unions_fill_and_stroke_without_filling_counter(self):
        from outline_union import _pathops
        from variable_stroke_core import _winding
        try:
            _pathops()
        except ImportError:
            self.skipTest('Skia PathOps binary is unavailable on this platform')
        def fill(points):
            path = Path([Node(x, y) for x, y in points], closed=True)
            path.attributes = {bridge.PLAIN_FILL_KEY: True, 'fill': True}
            return path
        # The outer fill and stroke have opposite winding. The inner contour is
        # its counter, which must stay open away from the crossing stroke.
        outer = fill([(0, 0), (120, 0), (120, 120), (0, 120)])
        counter = fill([(30, 30), (30, 90), (90, 90), (90, 30)])
        stroke = Path([Node(-20, 60), Node(60, 60)], closed=False)
        for node in stroke.nodes:
            node.userData.clear()
        stroke.attributes[bridge.STROKE_WIDTH_KEY] = 20
        stroke.attributes[bridge.STROKE_HEIGHT_KEY] = 20
        layer = Layer([outer, counter, stroke])
        from unittest.mock import patch
        stroke.attributes[bridge.STROKE_COMPONENTS_KEY] = [
            {'node': 0, 'side': 'left', 'name': '_corner.test'}]

        def extend_stroke(_layer, attachments):
            [(spec, outline, _, _)] = attachments
            self.assertEqual(spec['name'], '_corner.test')
            for node in outline.nodes:
                if node.position.x > 0:
                    node.position.x = 80

        with patch.object(bridge, '_apply_stroke_components', side_effect=extend_stroke):
            self.assertEqual(bridge.expand_layer(layer, glyph_on=True, merge_fills=True), 1)
        def ink(point):
            polygons = [[bridge.xy(node) for node in path.nodes] for path in layer.paths]
            return _winding(polygons, point) != 0
        self.assertTrue(ink((10, 60)))  # overlapping fill and stroke
        self.assertTrue(ink((-10, 60)))  # stroke outside the fill
        self.assertTrue(ink((75, 60)))  # component extends the stroke into the counter
        self.assertFalse(ink((50, 80)))  # rest of the counter
        self.assertFalse(ink((140, 60)))

    def test_conversion_matches_fill_direction(self):
        for reverse in (False, True):
            points = [(0, 0), (120, 0), (120, 120), (0, 120)]
            if reverse:
                points.reverse()
            fill = Path([Node(x, y) for x, y in points], closed=True)
            fill.attributes = {bridge.PLAIN_FILL_KEY: True}
            stroke = Path([Node(20, 60), Node(100, 60)])
            layer = Layer([fill, stroke])
            self.assertEqual(bridge.convert_layer(layer), 1)
            outline = next(path for path in layer.paths if path is not fill)
            fill_area = bridge._ink_area([bridge.node_contour(fill)])
            stroke_area = bridge._ink_area([bridge.node_contour(outline)])
            self.assertGreater(fill_area * stroke_area, 0)

    def test_preview_keeps_individual_stroke_contours_when_fills_are_present(self):
        from outline_union import _pathops
        try:
            _pathops()
        except ImportError:
            self.skipTest('Skia PathOps binary is unavailable on this platform')
        fill = Path([Node(0, 0), Node(100, 0), Node(100, 100), Node(0, 100)], closed=True)
        fill.attributes = {bridge.PLAIN_FILL_KEY: True, 'fill': True}
        first = Path([Node(-20, 50), Node(120, 50)], closed=False)
        second = Path([Node(50, -20), Node(50, 120)], closed=False)
        for path in (first, second):
            for node in path.nodes:
                node.userData.clear()
            path.attributes[bridge.STROKE_WIDTH_KEY] = 20
            path.attributes[bridge.STROKE_HEIGHT_KEY] = 20
        layer = Layer([fill, first, second])
        plan = bridge._expansion_plan(layer, glyph_on=True)
        contours = [outline for _, outlines in plan for outline in outlines]
        from outline_union import union_preview_fills
        self.assertTrue(union_preview_fills(layer, plan))
        for contour in contours:
            self.assertIn(contour, layer.paths)
        self.assertEqual(len(contours), 2)

    def test_self_crossing_stroke_keeps_clockwise_outline(self):
        from variable_stroke_core import _winding
        points = [(112, -120), (112, 730), (306, 730), (290, 643),
                  (259, 534), (231, 466), (334, 415), (342, 266), (242, 124)]
        nodes = [Node(x, y, kind='offcurve' if i in (3, 4, 6, 7) else
                      'curve' if i in (5, 8) else 'line')
                 for i, (x, y) in enumerate(points)]
        for node in nodes:
            node.userData.clear()
        source = Path(nodes)
        layer = Layer([source])
        layer.master = types.SimpleNamespace(userData={bridge.MASTER_WIDTH_KEY: 165,
                                                        bridge.MASTER_HEIGHT_KEY: 140})
        source.attributes[bridge.STROKE_WIDTH_KEY] = 145
        source.attributes[bridge.CAP_END_KEY] = 'horizontal'
        contours = bridge.curves_for_path(source)
        oriented = bridge._ink_clockwise(contours)
        polygons = [[p for piece in c for _, p in bridge._flat_piece(piece, 30)[:-1]]
                    for c in oriented]
        self.assertLess(sum(bridge._area(polygon) for polygon in polygons), 0)
        self.assertEqual(_winding(polygons, (195, 640)), 0)
        self.assertNotEqual(_winding(polygons, (100, 600)), 0)
        self.assertEqual(len(bridge.generated_paths(source, contours=contours)), 1)
        self.assertEqual(len(layer.paths), 1)

    def test_export_union_converts_quadratic_segments(self):
        from outline_union import _ContourPen
        pen = _ContourPen()
        pen.moveTo((0, 0))
        pen.qCurveTo((30, 60), (90, 0))
        pen.closePath()
        kind, points = pen.contours[0][0]
        self.assertEqual(kind, 'cubic')
        self.assertEqual(points, ((0, 0), (20, 40), (50, 40), (90, 0)))

    def test_export_union_preserves_counter(self):
        from outline_union import _pathops, union_layer_outlines
        try:
            _pathops()
        except ImportError:
            self.skipTest('Skia PathOps binary is unavailable on this platform')
        def rectangle(points):
            return [('line', (points[i], points[(i + 1) % len(points)]))
                    for i in range(len(points))]
        outer = rectangle([(0, 0), (200, 0), (200, 200), (0, 200)])
        inner = rectangle([(50, 50), (50, 150), (150, 150), (150, 50)])
        other = rectangle([(175, 75), (225, 75), (225, 125), (175, 125)])
        source = Path()
        paths = bridge.generated_paths(source, contours=[outer, inner])
        paths += bridge.generated_paths(source, contours=[other])
        layer = Layer(paths)
        union_layer_outlines(layer)
        self.assertEqual(len(layer.paths), 2)
        areas = [bridge._path_area(path) for path in layer.paths]
        self.assertTrue(any(area > 0 for area in areas))
        self.assertTrue(any(area < 0 for area in areas))

    def test_counter_stays_open_when_its_stroke_lost_the_mark(self):
        # Glyphs merged the stroke around the counter with a component: only the
        # counter is still marked as this plugin's outline.
        from outline_union import _pathops, finish_layer_outlines, orient_for_font
        try:
            _pathops()
        except ImportError:
            self.skipTest('Skia PathOps binary is unavailable on this platform')

        def box(x0, y0, x1, y1, marked, clockwise=True):
            points = [(x0, y0), (x0, y1), (x1, y1), (x1, y0)]
            path = Path([Node(x, y) for x, y in (points if clockwise else points[::-1])],
                        closed=True)
            path.attributes = {bridge.OUTLINE_KEY: True} if marked else {}
            return path
        scrap = box(190, 90, 200, 110, False)  # left over inside the stroke
        layer = Layer([scrap, box(0, 0, 200, 200, False), box(50, 50, 150, 150, True, False),
                       box(300, 0, 400, 200, True)])
        finish_layer_outlines(layer, drop_empty=True, everything=True)
        orient_for_font(layer)
        self.assertEqual(sorted(round(bridge._path_area(path)) for path in layer.paths),
                         [-10000, 20000, 40000])
        # A glyph without strokes is left alone.
        plain = [box(0, 0, 100, 100, False), box(50, 50, 150, 150, False)]
        layer = Layer(list(plain))
        self.assertFalse(finish_layer_outlines(layer, drop_empty=True, everything=True))
        self.assertEqual(list(layer.shapes), plain)

    def test_open_cubic(self):
        path = Path([Node(0, 0), Node(0, 50, 'offcurve'),
                     Node(100, 50, 'offcurve'), Node(100, 0, 'curve', 40)])
        segs = bridge.segments_for_path(path)
        self.assertEqual(len(segs), 1)
        self.assertEqual(segs[0][0], 'cubic')
        self.assertEqual((segs[0][2][0], segs[0][3][0]), (20.0, 40.0))

    def test_closed_line_segments(self):
        path = Path([Node(0, 0), Node(100, 0), Node(100, 100), Node(0, 100)], True)
        self.assertEqual(len(bridge.segments_for_path(path)), 4)
        self.assertEqual(len(bridge.curves_for_path(path, 20)), 2)

    def test_glyph_switch_works_without_selected_path(self):
        first = Path([Node(0, 0), Node(100, 0)])
        second = Path([Node(0, 0), Node(0, 100)])
        first.attributes.clear()
        second.attributes.clear()
        glyph = types.SimpleNamespace(userData={}, layers=[Layer([first]), Layer([second])])
        bridge.set_glyph_enabled(glyph, True)
        self.assertTrue(bridge.glyph_enabled(glyph))
        self.assertTrue(bridge.enabled(first))
        self.assertTrue(bridge.enabled(second))
        bridge.set_glyph_enabled(glyph, False)
        self.assertFalse(bridge.glyph_enabled(glyph))
        empty = types.SimpleNamespace(userData={}, layers=[Layer([])])
        bridge.set_glyph_enabled(empty, True)
        self.assertTrue(bridge.glyph_enabled(empty))

    def test_conversion_creates_bezier_without_cached_paths(self):
        source = Path([Node(0, 0), Node(0, 50, 'offcurve'),
                       Node(100, 50, 'offcurve'), Node(100, 0, 'curve', 40)])
        layer = Layer([source])
        self.assertEqual(len(layer.paths), 1)
        self.assertEqual(bridge.convert_layer(layer), 1)
        self.assertEqual(len(layer.paths), 1)
        self.assertIn('offcurve', [node.type for node in layer.paths[0].nodes])
        self.assertFalse(bridge.enabled(layer.paths[0]))

    def test_expand_replaces_centerlines_only(self):
        stroke = Path([Node(0, 0), Node(100, 0)])
        plain = Path([Node(0, 0), Node(10, 0), Node(10, 10)], True)
        plain.attributes.clear()
        layer = Layer([stroke, plain])
        self.assertEqual(bridge.expand_layer(layer), 1)
        self.assertNotIn(stroke, layer.paths)
        self.assertIn(plain, layer.paths)
        self.assertEqual(len(layer.paths), 2)

    def test_closed_centerline_expands_to_two_contours(self):
        ring = Path([Node(0, 0), Node(100, 0), Node(100, 100), Node(0, 100)], True)
        layer = Layer([ring])
        bridge.expand_layer(layer)
        self.assertEqual(len(layer.paths), 2)

    def test_off_disables_paths_and_removes_legacy_outlines(self):
        source = Path([Node(0, 0), Node(100, 0)])
        stale = Path([Node(0, 0), Node(1, 0)])
        stale.attributes = {bridge.GENERATED_KEY: 'abc'}
        glyph = types.SimpleNamespace(userData={}, layers=[Layer([source, stale])])
        bridge.set_glyph_enabled(glyph, True)
        self.assertEqual(glyph.layers[0].paths, [source])
        bridge.set_glyph_enabled(glyph, False)
        self.assertFalse(bridge.enabled(source))
        self.assertEqual(bridge.expand_layer(glyph.layers[0]), 0)
    def test_node_width_is_percent_of_path_width(self):
        path = Path([Node(0, 0), Node(100, 0)])
        for node in path.nodes:
            node.userData = {}
        path.attributes[bridge.STROKE_WIDTH_KEY] = 60
        path.nodes[1].userData[bridge.SCALE_KEY] = 50
        segs = bridge.segments_for_path(path)
        self.assertEqual((segs[0][2][0], segs[0][3][0]), (60.0, 30.0))
        path.attributes[bridge.STROKE_WIDTH_KEY] = 100
        segs = bridge.segments_for_path(path)
        self.assertEqual((segs[0][2][0], segs[0][3][0]), (100.0, 50.0))

    def test_node_width_and_height_percentages_share_only_when_unset(self):
        path = Path([Node(0, 0), Node(100, 0)])
        for node in path.nodes:
            node.userData = {}
        path.attributes[bridge.STROKE_WIDTH_KEY] = 80
        path.attributes[bridge.STROKE_HEIGHT_KEY] = 120
        node = path.nodes[0]
        self.assertEqual(bridge.node_nib(node, path, 80, 120)[:2], (80, 120))
        node.userData[bridge.SCALE_KEY] = 50
        self.assertEqual(bridge.node_nib(node, path, 80, 120)[:2], (40, 60))
        node.userData[bridge.HEIGHT_SCALE_KEY] = 150
        self.assertEqual(bridge.node_nib(node, path, 80, 120)[:2], (40, 180))
        del node.userData[bridge.SCALE_KEY]
        self.assertEqual(bridge.node_nib(node, path, 80, 120)[:2], (120, 180))

    def test_node_percentages_accept_saved_string_values(self):
        node = Node(0, 0)
        node.userData = {bridge.SCALE_KEY: '75', bridge.HEIGHT_SCALE_KEY: '125'}
        self.assertEqual(bridge.scale(node), 75.0)
        self.assertEqual(bridge.height_scale(node), 125.0)

    def test_interpolation_blends_node_width_and_height_separately(self):
        def master(width_percent, height_percent):
            path = Path([Node(0, 0), Node(100, 0)])
            path.nodes[0].userData = {bridge.SCALE_KEY: width_percent,
                                      bridge.HEIGHT_SCALE_KEY: height_percent}
            path.nodes[1].userData = {}
            path.attributes[bridge.STROKE_WIDTH_KEY] = 80
            path.attributes[bridge.STROKE_HEIGHT_KEY] = 120
            return Layer([path])
        glyph = types.SimpleNamespace(
            layers={'a': master(50, 100), 'b': master(100, 50)},
            userData={bridge.GLYPH_KEY: True})
        target = master(50, 100)
        bridge.interpolate_layer(target, glyph, {'a': 0.5, 'b': 0.5})
        node = target.paths[0].nodes[0]
        self.assertEqual(node.userData[bridge.SCALE_KEY], 75)
        self.assertEqual(node.userData[bridge.HEIGHT_SCALE_KEY], 75)
        self.assertEqual(bridge.node_nib(node, target.paths[0], 80, 120)[:2], (60, 90))

    def test_legacy_absolute_widths_migrate(self):
        path = Path([Node(0, 0, width=20), Node(100, 0, width=40)])
        before = bridge.segments_for_path(path)
        self.assertTrue(bridge.migrate_path(path))
        self.assertEqual(path.attributes[bridge.STROKE_WIDTH_KEY], 40)  # widest legacy node
        self.assertEqual(path.nodes[0].userData[bridge.SCALE_KEY], 50.0)
        self.assertNotIn(bridge.WIDTH_KEY, path.nodes[0].userData)
        self.assertEqual(bridge.segments_for_path(path), before)
        self.assertFalse(bridge.migrate_path(path))

    def test_interpolated_layer_blends_widths(self):
        def master(base, scales):
            path = Path([Node(0, 0), Node(100, 0)])
            for node, value in zip(path.nodes, scales):
                node.userData = {bridge.SCALE_KEY: value}
            path.attributes[bridge.STROKE_WIDTH_KEY] = base
            return Layer([path])
        glyph = types.SimpleNamespace(layers={'a': master(40, (100, 50)), 'b': master(100, (100, 100))},
                                      userData={bridge.GLYPH_KEY: True})
        target = master(40, (100, 50))
        self.assertTrue(bridge.interpolate_widths(target, glyph, {'a': 0.5, 'b': 0.5}))
        self.assertTrue(target.userData[bridge.LAYER_STATE_KEY])
        segs = bridge.segments_for_path(target.paths[0])
        self.assertAlmostEqual(segs[0][2][0], 70.0)  # (40 + 100) / 2
        self.assertAlmostEqual(segs[0][3][0], 60.0)  # (20 + 100) / 2

    def test_interpolated_layer_blends_section_rotation(self):
        def master(angle):
            path = Path([Node(0, 0), Node(100, 0)])
            path.nodes[1].userData = {bridge.ROTATION_KEY: angle}
            return Layer([path])
        glyph = types.SimpleNamespace(layers={'a': master(-30), 'b': master(30)},
                                      userData={bridge.GLYPH_KEY: True})
        target = master(0)
        self.assertTrue(bridge.interpolate_layer(target, glyph, {'a': 0.25, 'b': 0.75}))
        self.assertAlmostEqual(bridge.segments_for_path(target.paths[0])[0][3][3], 15)

    def test_master_angle_applies_without_node_override(self):
        master = types.SimpleNamespace(userData={bridge.MASTER_ANGLE_KEY: '45'},
                                       italicAngle=0)
        defaults = bridge.master_defaults(master)
        path = Path([Node(0, 0), Node(100, 0)])
        for node in path.nodes:
            node.userData = {}
        self.assertEqual(bridge.segments_for_path(path, defaults)[0][2][3], 45)
        path.nodes[0].userData[bridge.ROTATION_KEY] = 90
        self.assertEqual(bridge.segments_for_path(path, defaults)[0][2][3], 90)

    def test_ellipse_angles_interpolate_across_180_boundary(self):
        self.assertAlmostEqual(bridge._blend_angles([(170, 0.5), (10, 0.5)]), 0)

    def test_outline_node_count_is_stable_across_designs(self):
        from variable_stroke_core import outline_curves
        def count(width, bend):
            segments = [('cubic', ((0, 0), (0, bend), (300, bend), (300, 400)), width, width),
                        ('line', ((300, 400), (600, 400)), width, width * 0.5)]
            return [len(contour) for contour in outline_curves(segments, False, 'round', 'horizontal')]
        self.assertEqual(len({tuple(count(w, b)) for w in (10, 80, 200) for b in (50, 300, 700)}), 1)

    def test_glyph_state_wins_over_path_flag(self):
        drawn_later = Path([Node(0, 0), Node(100, 0)])
        drawn_later.attributes.clear()
        layer = Layer([drawn_later])
        self.assertEqual(bridge.expand_layer(layer, glyph_on=True), 1)
        pasted = Path([Node(0, 0), Node(100, 0)])  # carries the ON flag
        layer = Layer([pasted])
        self.assertEqual(bridge.expand_layer(layer, glyph_on=False), 0)
        self.assertEqual(layer.paths, [pasted])

    def test_normalize_follows_glyph_state(self):
        new = Path([Node(0, 0), Node(100, 0)])
        new.attributes.clear()
        layer = Layer([new])
        self.assertTrue(bridge.normalize_layer(layer, True))
        self.assertTrue(bridge.enabled(new))
        self.assertFalse(bridge.normalize_layer(layer, True))
        self.assertTrue(bridge.normalize_layer(layer, False))
        self.assertFalse(bridge.enabled(new))
        self.assertFalse(bridge.normalize_layer(layer, False))

    def test_plain_fill_stays_filled_while_the_glyph_is_on(self):
        stroke = Path([Node(0, 0), Node(100, 0)])
        blob = Path([Node(0, 0), Node(40, 0), Node(40, 40)], True)
        stroke.attributes.clear()
        blob.attributes.clear()
        blob.attributes[bridge.STROKE_WIDTH_KEY] = 80
        layer = Layer([stroke, blob])
        glyph = types.SimpleNamespace(userData={}, layers=[layer])
        bridge.set_glyph_enabled(glyph, True)
        self.assertTrue(bridge.enabled(blob))
        self.assertTrue(bridge.set_plain_fill(blob, True))
        self.assertTrue(bridge.plain_fill(blob))
        self.assertFalse(bridge.enabled(blob))
        self.assertTrue(bridge.flag(blob.attributes.get('fill')))
        self.assertEqual(blob.attributes[bridge.STROKE_WIDTH_KEY], 80)
        self.assertFalse(bridge.normalize_layer(layer, True))
        self.assertTrue(bridge.plain_fill(blob))
        self.assertEqual(bridge.expand_layer(layer, glyph_on=True), 1)
        self.assertIn(blob, layer.paths)
        self.assertNotIn(stroke, layer.paths)
        self.assertTrue(bridge.set_plain_fill(blob, False))
        self.assertFalse(bridge.plain_fill(blob))
        self.assertTrue(bridge.enabled(blob))
        self.assertFalse(bridge.flag(blob.attributes.get('fill')))
        self.assertEqual(blob.attributes[bridge.STROKE_WIDTH_KEY], 80)
        self.assertFalse(bridge.set_plain_fill(blob, False))

    def test_plain_fill_survives_switching_the_glyph_off(self):
        stroke = Path([Node(0, 0), Node(100, 0)])
        blob = Path([Node(0, 0), Node(40, 0), Node(40, 40)], True)
        for path in (stroke, blob):
            path.attributes.clear()
        layer = Layer([stroke, blob])
        glyph = types.SimpleNamespace(userData={}, layers=[layer])
        bridge.set_glyph_enabled(glyph, True)
        bridge.set_plain_fill(blob, True)
        bridge.set_glyph_enabled(glyph, False)
        self.assertTrue(bridge.plain_fill(blob))
        self.assertTrue(bridge.flag(blob.attributes.get('fill')))
        self.assertFalse(bridge.enabled(stroke))
        bridge.set_glyph_enabled(glyph, True)
        self.assertTrue(bridge.plain_fill(blob))
        self.assertFalse(bridge.enabled(blob))
        self.assertTrue(bridge.enabled(stroke))

    def test_interpolated_fill_follows_the_nearest_master(self):
        def master(fill):
            path = Path([Node(0, 0), Node(30, 0), Node(30, 30)], True)
            if fill:
                path.attributes[bridge.PLAIN_FILL_KEY] = True
                path.attributes[bridge.PATH_KEY] = False
                path.attributes['fill'] = True
            return Layer([path])
        glyph = types.SimpleNamespace(
            layers={'a': master(True), 'b': master(False)},
            userData={bridge.GLYPH_KEY: True})
        target = master(False)
        target.paths[0].attributes.clear()
        bridge.interpolate_layer(target, glyph, {'a': 0.8, 'b': 0.2})
        self.assertTrue(bridge.plain_fill(target.paths[0]))
        self.assertEqual(bridge.expand_layer(target, glyph_on=True), 0)
        self.assertEqual(len(target.paths), 1)
        target = master(False)
        target.paths[0].attributes.clear()
        bridge.interpolate_layer(target, glyph, {'a': 0.2, 'b': 0.8})
        self.assertFalse(bridge.plain_fill(target.paths[0]))
        self.assertTrue(bridge.enabled(target.paths[0]))

    def test_paths_follow_master_default_until_overridden(self):
        master = types.SimpleNamespace(userData={bridge.MASTER_WIDTH_KEY: 80})
        path = Path([Node(0, 0), Node(100, 0)])
        for node in path.nodes:
            node.userData = {}
        layer = Layer([path])
        layer.master = master
        path.parent = layer
        self.assertEqual(bridge.stroke_width(path), 80)
        self.assertEqual(bridge.segments_for_path(path)[0][2][0], 80)
        self.assertEqual(bridge.segments_for_path(path, 30)[0][2][0], 30)  # detached copy
        path.attributes[bridge.STROKE_WIDTH_KEY] = 50
        self.assertEqual(bridge.stroke_width(path), 50)
        self.assertEqual(bridge.reset_width_overrides([layer]), 1)
        self.assertEqual(bridge.stroke_width(path), 80)
        master.userData[bridge.MASTER_WIDTH_KEY] = 120
        self.assertEqual(bridge.stroke_width(path), 120)
        self.assertFalse(bridge.normalize_layer(layer, True) and bridge.has_width_override(path))

    def test_intermediate_reset_interpolates_each_source_path(self):
        a = Layer([Path([Node(0, 0), Node(1, 0)])])
        b = Layer([Path([Node(0, 0), Node(1, 0)])])
        # Intermediate outlines may have different node counts; path widths
        # still correspond by path index.
        target = Layer([Path([Node(0, 0), Node(0.5, 0), Node(1, 0)])])
        a.master = types.SimpleNamespace(userData={bridge.MASTER_WIDTH_KEY: 40,
                                                   bridge.MASTER_HEIGHT_KEY: 20})
        b.master = types.SimpleNamespace(userData={bridge.MASTER_WIDTH_KEY: 100,
                                                   bridge.MASTER_HEIGHT_KEY: 60})
        b.paths[0].attributes[bridge.STROKE_WIDTH_KEY] = 120
        target.master = types.SimpleNamespace(axes=[0])
        target.attributes = {'coordinates': {'axis': 50}}
        target.paths[0].attributes[bridge.STROKE_WIDTH_KEY] = 200
        font = types.SimpleNamespace(axes=[types.SimpleNamespace(axisId='axis')],
                                     masters={'a': a.master, 'b': b.master})
        target.parent = types.SimpleNamespace(parent=font, layers={'a': a, 'b': b})
        class Instance:
            def setFont_(self, value):
                self.font = value
            instanceInterpolations = {'a': 0.5, 'b': 0.5}
        fake.GSInstance = Instance
        try:
            self.assertEqual(bridge.reset_width_overrides([target]), 1)
            self.assertEqual(bridge.stroke_width(target.paths[0]), 70)
            self.assertEqual(bridge.stroke_height(target.paths[0]), 40)
        finally:
            del fake.GSInstance

    def test_lowercase_glyphs_use_lowercase_defaults(self):
        master = types.SimpleNamespace(userData={bridge.MASTER_WIDTH_KEY: 80,
                                                 bridge.MASTER_HEIGHT_KEY: 20,
                                                 bridge.MASTER_LC_WIDTH_KEY: 60})
        path = Path([Node(0, 0), Node(100, 0)])
        for node in path.nodes:
            node.userData = {}
        layer = Layer([path])
        layer.master = master
        layer.parent = types.SimpleNamespace(case=bridge.GS_LOWERCASE, userData={})
        self.assertEqual((bridge.stroke_width(path), bridge.stroke_height(path)), (60, 20))
        master.userData[bridge.MASTER_LC_HEIGHT_KEY] = 15
        self.assertEqual(bridge.stroke_height(path), 15)
        layer.parent = types.SimpleNamespace(case=1, subCategory=None, userData={})
        self.assertEqual((bridge.stroke_width(path), bridge.stroke_height(path)), (80, 20))
        layer.parent = types.SimpleNamespace(subCategory='Lowercase', userData={})
        self.assertEqual(bridge.stroke_width(path), 60)
        path.attributes[bridge.STROKE_WIDTH_KEY] = 50
        self.assertEqual(bridge.stroke_width(path), 50)

    def test_height_and_offset_per_node(self):
        master = types.SimpleNamespace(userData={bridge.MASTER_WIDTH_KEY: 80,
                                                 bridge.MASTER_HEIGHT_KEY: 20}, italicAngle=10)
        path = Path([Node(0, 0), Node(100, 0)])
        for node in path.nodes:
            node.userData = {}
        path.nodes[1].userData = {bridge.SCALE_KEY: 50, bridge.OFFSET_KEY: -100}
        layer = Layer([path])
        layer.master = master
        path.parent = layer
        segs = bridge.segments_for_path(path)
        self.assertEqual(segs[0][2], (80.0, 20.0, 0.0, 0.0))
        self.assertEqual(segs[0][3], (40.0, 10.0, -1.0, 0.0))
        self.assertEqual(bridge.layer_defaults(layer).italic_angle, 10.0)
        path.attributes[bridge.STROKE_WIDTH_KEY] = 160
        self.assertEqual(bridge.stroke_height(path), 20.0)
        self.assertEqual(bridge.segments_for_path(path)[0][2][:2], (160.0, 20.0))

    def test_width_does_not_change_unspecified_height(self):
        path = Path([Node(0, 0), Node(100, 0)])
        for node in path.nodes:
            node.userData = {}
        path.attributes[bridge.STROKE_WIDTH_KEY] = 80
        self.assertEqual(bridge.stroke_height(path), 40.0)
        path.attributes[bridge.STROKE_WIDTH_KEY] = 160
        self.assertEqual(bridge.stroke_height(path), 40.0)

    def test_corner_radius_rounds_only_marked_nodes(self):
        path = Path([Node(0, 0), Node(0, 300), Node(300, 300)])
        for node in path.nodes:
            node.userData = {}
        sharp = [len(c) for c in bridge.curves_for_path(path, 60)]
        path.nodes[1].userData[bridge.CORNER_KEY] = 20
        rounded = bridge.curves_for_path(path, 60)
        self.assertEqual([len(c) for c in rounded], [sharp[0] + 2])  # outer + inner arc
        path.nodes[1].userData[bridge.CORNER_KEY] = 0  # still compatible
        self.assertEqual([len(c) for c in bridge.curves_for_path(path, 60)], [sharp[0] + 2])
        path.nodes[1].userData[bridge.CORNER_ON_KEY] = False  # switched off, values kept
        self.assertEqual([len(c) for c in bridge.curves_for_path(path, 60)], sharp)
        path.nodes[1].userData.update({bridge.CORNER_ON_KEY: True, bridge.CORNER_KEY: 30,
                                       bridge.CORNER_INNER_KEY: 5})
        widgets = bridge.corner_widgets(path, 60)
        self.assertEqual(sorted(w['which'] for w in widgets), ['inner', 'outer'])
        self.assertTrue(all(w['node'] is path.nodes[1] for w in widgets))
        outer = next(w for w in widgets if w['which'] == 'outer')
        # 90 degree turn, circular: the arc starts one radius before the corner.
        self.assertAlmostEqual(outer['first'], 30.0, places=3)
        self.assertAlmostEqual(outer['second'], 30.0, places=3)

    def test_corner_sides_default_linked_and_can_be_independent(self):
        node = Node(0, 0)
        node.userData = {bridge.CORNER_ON_KEY: True, bridge.CORNER_KEY: 30,
                         bridge.CORNER_TENSION_KEY: 125,
                         bridge.CORNER_RATIO_KEY: 140}
        for kind in ('radius', 'tension', 'ratio'):
            self.assertTrue(bridge.corner_linked(node, kind))
            self.assertEqual(bridge.corner_side_key(node, kind, 'inner'),
                             bridge.corner_side_key(node, kind, 'outer'))
            bridge.set_corner_linked(node, kind, False)
            self.assertFalse(bridge.corner_linked(node, kind))
            self.assertNotEqual(bridge.corner_side_key(node, kind, 'inner'),
                                bridge.corner_side_key(node, kind, 'outer'))
        spec = bridge.corner_spec(node)
        self.assertEqual((spec['inner'], spec['inner_tension'], spec['inner_ratio']),
                         (30, 125, 140))
        node.userData[bridge.CORNER_INNER_KEY] = 12
        node.userData[bridge.CORNER_INNER_TENSION_KEY] = 75
        node.userData[bridge.CORNER_INNER_RATIO_KEY] = 80
        spec = bridge.corner_spec(node)
        self.assertEqual((spec['inner'], spec['inner_tension'], spec['inner_ratio']),
                         (12, 75, 80))
        for kind in ('radius', 'tension', 'ratio'):
            bridge.set_corner_linked(node, kind, True)
            self.assertTrue(bridge.corner_linked(node, kind))
        spec = bridge.corner_spec(node)
        self.assertEqual((spec['inner'], spec['inner_tension'], spec['inner_ratio']),
                         (30, 125, 140))

    def test_cap_corner_widgets_use_left_and_right_values(self):
        path = Path([Node(0, 0), Node(150, 0)])
        for node in path.nodes:
            node.userData = {}
        end = path.nodes[-1]
        end.userData.update({bridge.CORNER_ON_KEY: True, bridge.CORNER_KEY: 30,
                             bridge.CORNER_INNER_KEY: 12,
                             bridge.CORNER_TENSION_KEY: 120,
                             bridge.CORNER_INNER_TENSION_KEY: 65,
                             bridge.CORNER_RATIO_KEY: 130,
                             bridge.CORNER_INNER_RATIO_KEY: 75})
        widgets = [w for w in bridge.corner_widgets(path, 60) if w['node'] is end]
        self.assertEqual({w['which'] for w in widgets}, {'outer', 'inner'})
        left = next(w for w in widgets if w['which'] == 'outer')
        right = next(w for w in widgets if w['which'] == 'inner')
        self.assertNotEqual(left['first'], right['first'])

    def test_interpolation_keeps_independent_corner_strength_and_ratio(self):
        def master(inner_tension, inner_ratio):
            path = Path([Node(0, 0), Node(0, 300), Node(300, 300)])
            for node in path.nodes:
                node.userData = {}
            path.nodes[1].userData.update({bridge.CORNER_ON_KEY: True,
                                           bridge.CORNER_KEY: 20,
                                           bridge.CORNER_TENSION_KEY: 100,
                                           bridge.CORNER_INNER_TENSION_KEY: inner_tension,
                                           bridge.CORNER_RATIO_KEY: 100,
                                           bridge.CORNER_INNER_RATIO_KEY: inner_ratio})
            return Layer([path])
        glyph = types.SimpleNamespace(layers={'a': master(50, 80),
                                               'b': master(150, 140)},
                                      userData={bridge.GLYPH_KEY: True})
        target = master(100, 100)
        bridge.interpolate_layer(target, glyph, {'a': 0.5, 'b': 0.5})
        spec = bridge.corner_spec(target.paths[0].nodes[1])
        self.assertEqual(spec['inner_tension'], 100)
        self.assertEqual(spec['inner_ratio'], 110)
        self.assertEqual(spec['tension'], 100)
        self.assertEqual(spec['ratio'], 100)

    def test_corner_on_in_one_master_keeps_masters_compatible(self):
        def master():
            path = Path([Node(0, 0), Node(0, 300), Node(300, 300)])
            for node in path.nodes:
                node.userData = {}
            return Layer([path])
        bold, light = master(), master()
        glyph = types.SimpleNamespace(layers=[bold, light], userData={bridge.GLYPH_KEY: True})
        bold.parent = light.parent = glyph
        bold.paths[0].nodes[1].userData[bridge.CORNER_ON_KEY] = True
        bold.paths[0].nodes[1].userData[bridge.CORNER_KEY] = 30
        # Not yet known to use corners: other masters are not consulted...
        self.assertIsNone(bridge.corner_specs(light.paths[0])[1])
        # ...until an edit of the layer (normalize) notices the corner.
        bridge.normalize_layer(bold, True)
        self.assertTrue(glyph.userData[bridge.GLYPH_CORNERS_KEY])
        counts = [[len(c) for c in bridge.curves_for_path(layer.paths[0], 60)]
                  for layer in (bold, light)]
        self.assertEqual(counts[0], counts[1])
        self.assertEqual(bridge.corner_specs(light.paths[0])[1], bridge.ZERO_CORNER)
        self.assertIsNone(bridge.corner_specs(light.paths[0])[0])

    def test_cap_curve_in_one_master_reports_masters_incompatible(self):
        def master(name, y):
            layer = Layer([Path([Node(0, y), Node(300, y)]), Path([Node(0, 50), Node(0, 250)])])
            layer.name = name
            return layer
        curved, plain = master('Bold', 0), master('Light', 100)
        glyph = types.SimpleNamespace(layers=[curved, plain],
                                      userData={bridge.GLYPH_KEY: True})
        curved.parent = plain.parent = glyph
        self.assertEqual(bridge.master_incompatibilities(glyph), {})
        self.assertEqual(bridge.compare_string_suffix(curved),
                         bridge.compare_string_suffix(plain))
        curved.paths[0].attributes.update({bridge.CAP_END_KEY: 'angle',
                                           bridge.CAP_END_CURVE_ON_KEY: 1})
        # Glyphs' compare strings now differ, so Glyphs reports the masters.
        self.assertNotEqual(bridge.compare_string_suffix(curved),
                            bridge.compare_string_suffix(plain))
        found = bridge.master_incompatibilities(glyph)
        self.assertEqual(list(found), [0])
        self.assertEqual(found[0]['reasons'],
                         [('cap curve', 'end', [(True, ['Bold']), (False, ['Light'])])])
        self.assertIn('Cap curve (end) – ON: Bold; OFF: Light',
                      bridge.describe_incompatibility(found[0]))
        self.assertIn('キャップカーブ（終点）：ON: Bold／OFF: Light',
                      bridge.describe_incompatibility(found[0], True))

    def test_incompatibility_names_cap_shape_and_virtual_nodes_per_master(self):
        def master(name, y):
            layer = Layer([Path([Node(0, y), Node(300, y), Node(300, 300)])])
            layer.name = name
            return layer
        layers = [master('Light', 0), master('Regular', 10), master('Bold', 20)]
        glyph = types.SimpleNamespace(layers=layers, userData={bridge.GLYPH_KEY: True})
        for layer in layers:
            layer.parent = glyph
        layers[2].paths[0].attributes[bridge.CAP_START_KEY] = 'round'
        layers[2].paths[0].attributes[bridge.VIRTUAL_KEY] = [self.virtual_spec()]
        found = bridge.master_incompatibilities(glyph)
        self.assertEqual(found[0]['layers'], ['Bold'])
        self.assertEqual(found[0]['reasons'], [
            ('cap shape', 'start', [('flat', ['Light', 'Regular']), ('round', ['Bold'])]),
            ('virtual', 1, [((), ['Light', 'Regular']), ((('step', 'right'),), ['Bold'])])])
        text = bridge.describe_incompatibility(found[0], True)
        self.assertIn('線端の形（始点）：フラット: Light, Regular／丸: Bold', text)
        self.assertIn('仮想ノード（区間 1）：なし: Light, Regular／段差・右: Bold', text)

    def test_compare_string_suffix_is_empty_without_strokes(self):
        layer = Layer([Path([Node(0, 0), Node(100, 0)])])
        layer.parent = types.SimpleNamespace(userData={})
        self.assertEqual(bridge.compare_string_suffix(layer), '')
        plain = Path([Node(0, 0), Node(100, 0), Node(100, 100)], True)
        plain.attributes = {}
        layer = Layer([plain])
        layer.parent = types.SimpleNamespace(userData={bridge.GLYPH_KEY: True})
        self.assertEqual(bridge.compare_string_suffix(layer), '')

    def test_interpolation_is_reused_for_the_same_key(self):
        def master(width):
            path = Path([Node(0, 0, width=width), Node(0, 300, width=width)])
            return Layer([path])
        glyph = types.SimpleNamespace(layers={'a': master(20), 'b': master(60)},
                                      userData={bridge.GLYPH_KEY: True})
        first = master(20)
        bridge.interpolate_layer(first, glyph, {'a': 0.5, 'b': 0.5}, cache_key='k')
        # The sources are gone: a hit writes the recorded result without them.
        glyph.layers = {}
        again = master(20)
        self.assertTrue(bridge.interpolate_layer(again, glyph, {'a': 0.5, 'b': 0.5},
                                                 cache_key='k'))
        self.assertEqual([node.userData for node in again.paths[0].nodes],
                         [node.userData for node in first.paths[0].nodes])
        self.assertEqual(again.userData, first.userData)
        bridge.forget_interpolations()
        self.assertFalse(bridge.interpolate_layer(master(20), glyph, {'a': 1.0},
                                                  cache_key='k'))

    def test_slider_resets_old_node_adjustments_on_plain_strokes(self):
        def master(width):
            return Layer([Path([Node(0, 0, width=width), Node(100, 0, width=width)])])
        glyph = types.SimpleNamespace(layers={'a': master(20), 'b': master(60)},
                                      userData={bridge.GLYPH_KEY: True})
        layer = master(20)
        node = layer.paths[0].nodes[0]
        node.userData[bridge.CORNER_OFFSET_LEFT_KEY] = [12, 8]
        node.userData[bridge.SHEAR_KEY] = 15
        layer.paths[0].attributes[bridge.CROSSING_HOLES_KEY] = [{'corners': [1, 2]}]
        bridge.interpolate_layer(layer, glyph, {'a': .7, 'b': .3})
        self.assertEqual(node.userData[bridge.CORNER_OFFSET_LEFT_KEY], [0, 0])
        self.assertNotIn(bridge.SHEAR_KEY, node.userData)
        self.assertNotIn(bridge.CROSSING_HOLES_KEY, layer.paths[0].attributes)

    def test_two_master_slider_matches_general_blend_and_rejects_mismatch(self):
        a = [[('line', ((2, 3),)), ('curve', ((1, 2), (4, 5), (7, 8)))]]
        b = [[('line', ((5, 9),)), ('curve', ((3, 8), (6, 2), (9, 1)))]]
        for x in (-.25, 0, .23, .5, 1, 1.25):
            pair = [(a, 1-x), (b, x)]
            self.assertEqual(bridge._blend_contours(pair),
                             bridge._blend_contours(pair + [(a, 0)]))
        self.assertIsNone(bridge._blend_contours([(a, .5), ([b[0][:-1]], .5)]))

    def test_instance_outline_is_the_blend_of_master_outlines(self):
        def master(x, width):
            return Layer([Path([Node(0, 0, width=width), Node(x, 0, width=width),
                                Node(x, 300, width=width)])])
        a, b = master(100, 20), master(200, 80)
        glyph = types.SimpleNamespace(layers={'a': a, 'b': b},
                                      userData={bridge.GLYPH_KEY: True})
        instance = master(125, 20)
        bridge.interpolate_layer(instance, glyph, {'a': 0.75, 'b': 0.25}, cache_key='blend',
                                 glyph_key=('glyph', 1))
        defaults = bridge.StrokeDefaults(italic_angle=instance.userData[bridge.LAYER_ITALIC_KEY],
                                         nib_angle=instance.userData[bridge.LAYER_NIB_ANGLE_KEY])
        self.assertIsNotNone(bridge._blended_outline(
            instance.paths[0], bridge.path_nodes(instance.paths[0])))
        bridge.expand_layer(instance, True, defaults, blends=True)
        expected = []
        for pa, pb in zip(bridge.generated_paths(a.paths[0], upright=False),
                          bridge.generated_paths(b.paths[0], upright=False)):
            expected.append([(0.75*na.position.x + 0.25*nb.position.x,
                              0.75*na.position.y + 0.25*nb.position.y)
                             for na, nb in zip(pa.nodes, pb.nodes)])
        result = [[bridge.xy(node) for node in path.nodes] for path in instance.paths]
        self.assertEqual(len(result), len(expected))
        for got, want in zip(result, expected):
            for p, q in zip(got, want):
                self.assertAlmostEqual(p[0], q[0])
                self.assertAlmostEqual(p[1], q[1])
        # A layer whose values differ from the interpolation computes its own.
        other = master(125, 20)
        bridge.interpolate_layer(other, glyph, {'a': 0.75, 'b': 0.25}, cache_key='blend')
        other.paths[0].nodes[1].userData[bridge.SCALE_KEY] = 200.0
        self.assertIsNone(bridge._blended_outline(
            other.paths[0], bridge.path_nodes(other.paths[0])))
        moved = master(125, 20)
        bridge.interpolate_layer(moved, glyph, {'a': 0.75, 'b': 0.25}, cache_key='blend')
        moved.paths[0].nodes[2].position.x += 5
        self.assertIsNone(bridge._blended_outline(
            moved.paths[0], bridge.path_nodes(moved.paths[0])))
        bridge.forget_interpolations()

    def test_interpolated_layer_gets_strokes_and_blended_corner(self):
        def master(radius):
            path = Path([Node(0, 0), Node(0, 300), Node(300, 300)])
            path.attributes[bridge.CAP_END_KEY] = 'round'
            for node in path.nodes:
                node.userData = {}
            if radius is not None:
                path.nodes[1].userData.update({bridge.CORNER_ON_KEY: True,
                                               bridge.CORNER_KEY: radius})
            return Layer([path])
        glyph = types.SimpleNamespace(layers={'a': master(40), 'b': master(None)},
                                      userData={bridge.GLYPH_KEY: True})
        target = master(None)
        target.paths[0].attributes.clear()  # Glyphs' interpolated copy lacks our attributes
        bridge.interpolate_layer(target, glyph, {'a': 0.5, 'b': 0.5})
        self.assertTrue(bridge.enabled(target.paths[0]))
        self.assertEqual(target.paths[0].attributes[bridge.CAP_END_KEY], 'round')
        self.assertEqual(bridge.corner_spec(target.paths[0].nodes[1])['outer'], 20.0)
        off = types.SimpleNamespace(layers=glyph.layers, userData={})
        other = master(None)
        bridge.interpolate_layer(other, off, {'a': 1.0})
        self.assertFalse(other.userData[bridge.LAYER_STATE_KEY])

    def test_generated_outlines_are_never_expanded_again(self):
        stroke = Path([Node(0, 0), Node(0, 300), Node(300, 300)])
        layer = Layer([stroke])
        bridge.expand_layer(layer, glyph_on=True)
        once = [len(path.nodes) for path in layer.paths]
        self.assertTrue(all(bridge.is_outline(path) for path in layer.paths))
        self.assertEqual(bridge.expand_layer(layer, glyph_on=True), 0)  # prepared twice
        self.assertEqual([len(path.nodes) for path in layer.paths], once)
        self.assertFalse(bridge.normalize_layer(layer, True))  # not flagged as strokes

    def test_user_conversion_leaves_plain_paths(self):
        layer = Layer([Path([Node(0, 0), Node(100, 0)])])
        bridge.convert_layer(layer, keep_marks=False)
        self.assertFalse(any(bridge.is_outline(path) for path in layer.paths))
        self.assertFalse(bridge.layer_state(layer))

    def test_glyph_conversion_turns_variable_stroke_off(self):
        layers = [Layer([Path([Node(0, 0), Node(100, 0)])]) for _ in range(2)]
        glyph = types.SimpleNamespace(layers=layers, userData={bridge.GLYPH_KEY: True})
        for layer in layers:
            layer.parent = glyph
        self.assertEqual(bridge.convert_glyph(glyph, keep_marks=False), 2)
        self.assertFalse(bridge.glyph_enabled(glyph))
        self.assertTrue(all(bridge.layer_state(layer) is False for layer in layers))
        self.assertTrue(all(not bridge.enabled(path) and not bridge.is_outline(path)
                            for layer in layers for path in layer.paths))
        self.assertEqual(sum(bridge.expand_layer(layer) for layer in layers), 0)

    def test_export_conversion_keeps_editable_glyph_state(self):
        layer = Layer([Path([Node(0, 0), Node(100, 0)])])
        glyph = types.SimpleNamespace(layers=[layer], userData={bridge.GLYPH_KEY: True})
        layer.parent = glyph
        self.assertEqual(bridge.convert_glyph(glyph), 1)
        self.assertTrue(bridge.glyph_enabled(glyph))
        self.assertTrue(bridge.is_outline(layer.paths[0]))

    def test_quick_structure_check_matches_segments(self):
        import itertools
        kinds = ['line', 'curve', 'offcurve']
        for count in range(1, 6):
            for combo in itertools.product(kinds, repeat=count):
                for closed in (False, True):
                    path = Path([Node(i*10, i*5, kind) for i, kind in enumerate(combo)], closed)
                    try:
                        bridge.segments_for_path(path, 40)
                        expected = any(kind != 'offcurve' for kind in combo)
                    except ValueError:
                        expected = False
                    with self.subTest(combo=combo, closed=closed):
                        self.assertEqual(bridge._valid_structure(path), expected)


    def test_copy_outlines_touched_strokes_and_keeps_selected_plain_paths(self):
        stroke = Path([Node(0, 0), Node(100, 0)])
        plain = Path([Node(0, 200), Node(50, 250), Node(100, 200)], True)
        plain.attributes = {}
        untouched = Path([Node(0, 400), Node(100, 400)])
        layer = Layer([stroke, plain, untouched])
        contours = bridge.copied_contours(layer, {stroke.nodes[0]} | set(plain.nodes))
        self.assertEqual(len(contours), 2)
        outline, kept = contours
        self.assertTrue(outline[0])
        self.assertEqual(outline[1], bridge.curves_for_path(stroke, None)[0])
        self.assertEqual(kept, (True, [('line', ((0.0, 200.0), (50.0, 250.0))),
                                       ('line', ((50.0, 250.0), (100.0, 200.0))),
                                       ('line', ((100.0, 200.0), (0.0, 200.0)))]))

    def test_copy_without_live_strokes_is_left_to_glyphs(self):
        stroke = Path([Node(0, 0), Node(100, 0)])
        plain = Path([Node(0, 200), Node(100, 200)])
        plain.attributes = {}
        layer = Layer([stroke, plain])
        self.assertIsNone(bridge.copied_contours(layer, set(plain.nodes)))
        self.assertIsNone(bridge.copied_contours(layer, set()))
        layer.userData[bridge.LAYER_STATE_KEY] = False
        self.assertIsNone(bridge.copied_contours(layer, set(stroke.nodes)))

    def test_node_contour_starts_on_curve_and_closes_through_handles(self):
        path = Path([Node(0, 50, 'offcurve'), Node(0, 0, 'curve'), Node(100, 0),
                     Node(100, 50, 'offcurve')], True)
        self.assertEqual(bridge.node_contour(path), [
            ('line', ((0.0, 0.0), (100.0, 0.0))),
            ('cubic', ((100.0, 0.0), (100.0, 50.0), (0.0, 50.0), (0.0, 0.0)))])

def _copied_path(path):
    copy = Path([Node(node.position.x, node.position.y, node.type) for node in path.nodes],
                path.closed)
    for new, old in zip(copy.nodes, path.nodes):
        new.userData = dict(old.userData)
    copy.attributes = dict(path.attributes)
    return copy


class KeptStrokesTests(unittest.TestCase):
    """The preview and Stem Thickness share each stroke's finished outline."""

    def setUp(self):
        from unittest.mock import patch

        class Array:
            alloc = classmethod(lambda cls: cls())

            def initWithArray_copyItems_(self, items, copy):
                return [Kept(item.made) for item in items]

        class Kept:
            def __init__(self, made):
                self.made = made

        class Stroke(Path):
            @property
            def pyobjc_instanceMethods(self):
                return types.SimpleNamespace(propertyListValueFormat_=lambda _: repr(
                    [(vars(node.position), node.userData) for node in self.nodes]
                    + [self.attributes]))

        self.made = []

        def outlines(path, defaults, items, upright):
            self.made.append(path)
            return [Kept(len(self.made))]
        self.first, self.second = (Stroke([Node(x, 0), Node(x, 500)]) for x in (0, 200))
        self.layer = Layer([self.first, self.second])
        self.layer.layerId = 'm1'
        self.glyph = self.layer.parent = types.SimpleNamespace(
            name='a', id='g1', userData={}, lastChange=1, parent=None)
        self.flags = set()
        for patcher in (
                patch.dict(sys.modules, Foundation=types.SimpleNamespace(NSArray=Array)),
                patch.object(bridge, '_outline_paths', side_effect=outlines),
                patch.object(bridge, '_font_key', lambda glyph: glyph.id),
                patch.object(bridge, 'font_of', lambda item: None),
                patch.object(bridge, 'profiles', lambda font: {}),
                patch.object(bridge, '_kept_store', lambda layer: None),
                patch.object(bridge, '_glyph_flag', lambda glyph, key: key in self.flags)):
            patcher.start()
            self.addCleanup(patcher.stop)
        bridge._KEPT_STROKES.clear()
        self.addCleanup(bridge._KEPT_STROKES.clear)

    def plan(self, **options):
        return [kept.made for _, outlines in bridge._expansion_plan(self.layer, True, **options)
                for kept in outlines]

    def test_only_the_changed_stroke_is_made_again(self):
        self.assertEqual(self.plan(), [1, 2])
        self.assertEqual(self.plan(), [1, 2])
        self.second.nodes[1].position.x += 1
        self.assertEqual(self.plan(), [1, 3])
        self.second.nodes[1].userData[bridge.SCALE_KEY] = 80
        self.assertEqual(self.plan(), [1, 4])

    def test_each_caller_gets_its_own_copies(self):
        first = bridge._expansion_plan(self.layer, True)
        first[0][1][0].made = 'changed by the caller'
        self.assertEqual(self.plan(), [1, 2])

    def test_another_layer_name_or_corner_edit_starts_over(self):
        self.plan()
        self.layer.layerId = 'm2'
        self.assertEqual(self.plan(), [3, 4])
        self.glyph.name = 'b'
        self.assertEqual(self.plan(), [5, 6])
        self.flags.add(bridge.GLYPH_CORNERS_KEY)
        self.assertEqual(self.plan(), [7, 8])
        self.glyph.lastChange = 2  # a corner in another master
        self.assertEqual(self.plan(), [9, 10])

    def test_joined_crossings_are_always_made_again(self):
        self.flags.add(bridge.GLYPH_CROSSINGS_KEY)
        self.assertEqual(self.plan(), [1, 2])
        self.assertEqual(self.plan(), [3, 4])


class ExportCopyTests(unittest.TestCase):
    """What the export filters do to the copies Glyphs hands over."""

    def glyph(self, paths):
        layer = Layer(paths)
        layer.layerId = layer.associatedMasterId = layer.name = 'm1'
        glyph = types.SimpleNamespace(name='a', userData={bridge.GLYPH_KEY: True},
                                      layers=[layer], parent=None)
        layer.parent = glyph
        return glyph, layer

    def test_a_component_of_a_plain_glyph_gets_no_stroke(self):
        glyph, layer = self.glyph([Path([Node(0, 0), Node(0, 500)])])
        bridge.convert_glyph_cached(glyph)
        self.assertEqual([bridge.is_outline(path) for path in layer.paths], [True])
        # Glyphs decomposes the component, then runs the last filter.
        part = Path([Node(0, 0), Node(90, 0), Node(90, 90)], closed=True)
        part.attributes = {}
        layer.shapes.append(part)
        before = list(layer.shapes)
        self.assertEqual(bridge.convert_layer(layer), 0)
        self.assertEqual(bridge.convert_glyph(glyph), 0)
        self.assertEqual(layer.shapes, before)

    def test_the_last_filter_leaves_component_paths_in_a_glyph_still_on(self):
        # The glyph Glyphs builds for a style is ON like the original, with the
        # components already decomposed among the converted strokes.
        def shapes():
            outline, part, stroke = (Path([Node(0, 0), Node(90, 0), Node(90, 90)], closed=True)
                                     for _ in range(3))
            outline.attributes = {bridge.OUTLINE_KEY: True}
            part.attributes = {}
            return outline, part, stroke
        for convert in (lambda glyph, layer: bridge.convert_layer(layer),
                        lambda glyph, layer: bridge.convert_glyph(glyph, own_strokes=True)):
            outline, part, stroke = shapes()
            glyph, layer = self.glyph([outline, part, stroke])
            self.assertEqual(convert(glyph, layer), 1)  # a stroke left over still counts
            self.assertEqual(layer.shapes[:2], [outline, part])
            self.assertNotIn(stroke, layer.shapes)

    def test_an_interpolated_copy_is_told_to_hold_no_strokes(self):
        glyph, layer = self.glyph([Path([Node(0, 0), Node(0, 500)])])
        bridge.convert_glyph_cached(glyph)
        part = Path([Node(0, 0), Node(90, 0), Node(90, 90)], closed=True)
        part.attributes = {}
        instance = Layer([part])
        instance.parent = None
        bridge.interpolate_layer(instance, glyph, {'m1': 1.0})
        self.assertIs(bridge.layer_state(instance), False)
        self.assertEqual(bridge.convert_layer(instance), 0)

    def test_steps_replace_strokes_and_keep_the_rest(self):
        stroke, other, part, outline = Path(), object(), Path(), Path()
        outline.copy = lambda: 'copy'
        steps = bridge._conversion_steps
        self.assertEqual(steps([stroke, other], [other, outline], [(stroke, [outline])]),
                         ((0, ('copy',)),))
        self.assertEqual(steps([other], [other], []), ())
        # A conversion that moved or changed other shapes is not kept.
        self.assertIsNone(steps([stroke, other], [outline, other], [(stroke, [outline])]))
        self.assertIsNone(steps([other], [other, outline], []))

    def test_a_kept_stroke_is_reused_only_where_it_stands(self):
        cache = {}

        class Copyable(Path):
            def copy(self):
                return Copyable()

            def applyTransform(self, matrix):
                self.moved = matrix[4:]
        stroke = Path([Node(0, 0), Node(0, 500)])
        defaults = bridge.StrokeDefaults()
        for exact in (False, True):
            cache.clear()
            first = bridge._MovingOutlines(cache, exact)
            items = bridge.path_nodes(stroke)
            self.assertIsNone(first.copy_at(0, stroke, items, defaults))
            first.remember([(stroke, [Copyable()])])
            again = bridge._MovingOutlines(cache, exact)
            self.assertEqual(len(again.copy_at(0, stroke, items, defaults)), 1)
            moved = Path([Node(7, 0), Node(7, 500)])
            found = bridge._MovingOutlines(cache, exact).copy_at(
                0, moved, bridge.path_nodes(moved), defaults)
            self.assertEqual(found is None, exact)


class CachedConversionTests(unittest.TestCase):
    """convert_glyph_cached: the export's PreInterpolationFilter in every style."""

    def setUp(self):
        bridge._CONVERSIONS.clear()
        Path.copy = _copied_path  # GSPath.copy; plain Paths elsewhere have none

    def tearDown(self):
        del Path.copy
        bridge._CONVERSIONS.clear()

    def glyph(self, x=100, extra=()):
        layers = [Layer(list(extra) + [Path([Node(0, 0), Node(x, 0), Node(x, 200)])]),
                  Layer(list(extra) + [Path([Node(0, 0), Node(x + 50, 0), Node(x + 50, 200)])])]
        glyph = types.SimpleNamespace(name='a', layers=layers,
                                      userData={bridge.GLYPH_KEY: True})
        for index, layer in enumerate(layers):
            layer.parent = glyph
            layer.layerId = 'm%d' % index
        return glyph

    @staticmethod
    def outlines(glyph):
        return [[(type(shape).__name__, bridge.is_outline(shape) if isinstance(shape, Path)
                  else None,
                  [(node.type, node.position.x, node.position.y) for node in shape.nodes]
                  if isinstance(shape, Path) else None)
                 for shape in layer.shapes] for layer in glyph.layers]

    def test_an_alike_glyph_takes_the_same_outlines(self):
        expected = self.glyph()
        bridge.convert_glyph(expected)
        first, second = self.glyph(), self.glyph()
        self.assertEqual(bridge.convert_glyph_cached(first), (2, False))
        self.assertEqual(bridge.convert_glyph_cached(second), (2, True))
        self.assertEqual(self.outlines(first), self.outlines(expected))
        self.assertEqual(self.outlines(second), self.outlines(expected))
        # copies, not the kept templates or the first glyph's paths
        self.assertIsNot(second.layers[0].shapes[0], first.layers[0].shapes[0])

    def test_conversions_are_kept_by_a_short_digest(self):
        bridge.convert_glyph_cached(self.glyph())
        self.assertEqual([(type(key), len(key)) for key in bridge._CONVERSIONS],
                         [(bytes, 20)])

    def test_any_change_computes_again(self):
        bridge.convert_glyph_cached(self.glyph())
        moved = self.glyph(x=120)
        self.assertEqual(bridge.convert_glyph_cached(moved)[1], False)
        wider = self.glyph()
        wider.layers[1].shapes[0].nodes[1].userData[bridge.SCALE_KEY] = 200
        self.assertEqual(bridge.convert_glyph_cached(wider)[1], False)
        capped = self.glyph()
        capped.layers[0].shapes[0].attributes[bridge.CAP_END_KEY] = 'round'
        self.assertEqual(bridge.convert_glyph_cached(capped)[1], False)
        nib = self.glyph()
        nib.layers[0].userData[bridge.LAYER_NIB_ANGLE_KEY] = 30
        self.assertEqual(bridge.convert_glyph_cached(nib)[1], False)
        expected = self.glyph()
        expected.layers[0].shapes[0].attributes[bridge.CAP_END_KEY] = 'round'
        bridge.convert_glyph(expected)
        self.assertEqual(self.outlines(capped), self.outlines(expected))

    def test_other_shapes_keep_their_place(self):
        class Other(object):
            pass
        marker = Other()
        expected = self.glyph(extra=[marker])
        bridge.convert_glyph(expected)
        bridge.convert_glyph_cached(self.glyph(extra=[marker]))
        second = self.glyph(extra=[marker])
        self.assertTrue(bridge.convert_glyph_cached(second)[1])
        self.assertEqual(self.outlines(second), self.outlines(expected))
        self.assertIs(second.layers[0].shapes[0], marker)

    def test_reports_run_once_and_glyphs_without_strokes_stay(self):
        seen = []
        bridge.convert_glyph_cached(self.glyph(), seen.append)
        bridge.convert_glyph_cached(self.glyph(), seen.append)
        self.assertEqual(len(seen), 1)
        off = self.glyph()
        off.userData[bridge.GLYPH_KEY] = False
        before = self.outlines(off)
        self.assertEqual(bridge.convert_glyph_cached(off, seen.append), (0, False))
        self.assertEqual(self.outlines(off), before)
        self.assertEqual(len(seen), 1)

    def test_styles_meeting_at_a_glyph_compute_it_once(self):
        import threading
        import time
        calls = []
        original = bridge._expansion_plan

        def slow_plan(*args, **kwargs):
            calls.append(1)
            time.sleep(0.05)  # the other styles arrive meanwhile
            return original(*args, **kwargs)
        glyphs = [self.glyph() for _ in range(6)]
        results = [None] * len(glyphs)

        def convert(index):
            results[index] = bridge.convert_glyph_cached(glyphs[index])
        bridge._expansion_plan = slow_plan
        try:
            threads = [threading.Thread(target=convert, args=(i,)) for i in range(6)]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join(5)
        finally:
            bridge._expansion_plan = original
        self.assertEqual(len(calls), 2)  # one glyph's two layers
        self.assertEqual(sorted(reused for _, reused in results), [False] + [True] * 5)
        self.assertTrue(all(self.outlines(glyph) == self.outlines(glyphs[0])
                            for glyph in glyphs))
        self.assertEqual(bridge._CONVERTING, {})

    def test_a_failed_conversion_lets_the_waiting_styles_compute(self):
        import threading
        original = bridge._expansion_plan
        started, release = threading.Event(), threading.Event()

        def failing_plan(*args, **kwargs):
            started.set()
            release.wait(5)
            raise RuntimeError('broken glyph')
        failed = []

        def first():
            try:
                bridge.convert_glyph_cached(self.glyph())
            except RuntimeError:
                failed.append(True)
        bridge._expansion_plan = failing_plan
        thread = threading.Thread(target=first)
        thread.start()
        started.wait(5)
        bridge._expansion_plan = original  # the next style's own computation works
        second_result = []
        second = threading.Thread(
            target=lambda: second_result.append(bridge.convert_glyph_cached(self.glyph())))
        second.start()
        release.set()
        thread.join(5)
        second.join(5)
        self.assertEqual(failed, [True])
        self.assertEqual(second_result, [(2, False)])
        self.assertEqual(bridge._CONVERTING, {})


class ExportHoldTests(unittest.TestCase):
    """hold_export_caches: an export keeps every master outline it read."""

    def setUp(self):
        self.size = bridge._SOURCE_OUTLINES_SIZE
        bridge._SOURCE_OUTLINES_SIZE = 3
        bridge._SOURCE_OUTLINES.clear()
        bridge._EXPORT_HOLDS.clear()

    def tearDown(self):
        bridge._SOURCE_OUTLINES_SIZE = self.size
        bridge._SOURCE_OUTLINES.clear()
        bridge._EXPORT_HOLDS.clear()

    def remember(self, count):
        for index in range(count):
            bridge._remember(bridge._SOURCE_OUTLINES, bridge._SOURCE_OUTLINES_SIZE,
                             ('k', index), index)

    def test_nothing_leaves_while_held_and_the_latest_stay_after(self):
        self.remember(5)
        self.assertEqual(len(bridge._SOURCE_OUTLINES), 3)  # not held: the usual size
        bridge._SOURCE_OUTLINES.clear()
        bridge.hold_export_caches('style 1')
        bridge.hold_export_caches('style 2')
        self.remember(10)
        self.assertEqual(len(bridge._SOURCE_OUTLINES), 10)
        bridge.release_export_caches('style 1')
        self.assertEqual(len(bridge._SOURCE_OUTLINES), 10)  # style 2 still exports
        bridge.release_export_caches('style 2')
        self.assertEqual(list(bridge._SOURCE_OUTLINES), [('k', 7), ('k', 8), ('k', 9)])
        bridge.release_export_caches('never held')  # harmless

    def test_other_tables_keep_their_size(self):
        bridge.hold_export_caches('style')
        table = collections.OrderedDict()
        for index in range(5):
            bridge._remember(table, 3, index, index)
        self.assertEqual(list(table), [2, 3, 4])

    def test_a_hold_never_released_lapses(self):
        bridge.hold_export_caches('failed style')
        bridge._EXPORT_HOLDS['failed style'] -= bridge._EXPORT_HOLD_LIMIT + 1
        bridge.hold_export_caches('next export')
        self.assertEqual(list(bridge._EXPORT_HOLDS), ['next export'])
        self.remember(5)
        bridge.release_export_caches('next export')
        self.assertEqual(len(bridge._SOURCE_OUTLINES), 3)


if __name__ == '__main__':
    unittest.main()

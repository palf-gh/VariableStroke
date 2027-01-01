"""Catch PyObjC selector/argument mismatches before Glyphs loads the class."""
import ast
import math
import os
import tempfile
import types
import uuid
import unittest
from pathlib import Path

PLUGIN = Path(__file__).resolve().parents[1] / 'VariableStrokeTool.glyphsTool/Contents/Resources/plugin.py'


class SelectorTests(unittest.TestCase):
    def test_shape_order_groups_outlines_by_original_index(self):
        method = next(n for n in ast.parse(PLUGIN.read_text()).body
                      if isinstance(n, ast.FunctionDef) and n.name == '_order_paths')

        class Bezier(list):
            appendBezierPath_ = list.append

        class Component:
            bezierPath = 'component'

        stroke = object()
        line = types.SimpleNamespace(closed=False, openBezierPath=lambda: 'line')
        layer = types.SimpleNamespace(parent=True, shapes=[line, stroke, Component()])
        outlines = [types.SimpleNamespace(closed=True, bezierPath=name)
                    for name in ('outside', 'counter')]
        ns = dict(objc=types.SimpleNamespace(pyobjc_id=id), glyph_enabled=bool,
                  NSBezierPath=types.SimpleNamespace(bezierPath=Bezier), GSComponent=Component,
                  _expansion_plan=lambda layer, state, upright: [(stroke, outlines)] if state else [])
        exec(compile(ast.Module(body=[method], type_ignores=[]), str(PLUGIN), 'exec'), ns)
        self.assertEqual(ns['_order_paths'](layer),
                         [([], ['line']), (['outside', 'counter'], []), (['component'], [])])
        self.assertIs(layer.shapes[1], stroke)
        layer.parent = False
        self.assertIsNone(ns['_order_paths'](layer))

    def test_native_file_previews_are_left_alone(self):
        source = PLUGIN.read_text()
        for module in ('start_thumbnails', 'file_preview', 'file_icon'):
            self.assertNotIn(module, source)
        saved = next(node for node in ast.walk(ast.parse(source))
                     if isinstance(node, ast.FunctionDef) and node.name == '_on_document_saved')
        self.assertEqual([call.func.attr for call in ast.walk(saved)
                          if isinstance(call, ast.Call) and isinstance(call.func, ast.Attribute)],
                         ['_sync_export_filters'])

    def test_modern_stroke_font_opening_skips_node_migration(self):
        tool = next(n for n in ast.parse(PLUGIN.read_text()).body
                    if isinstance(n, ast.ClassDef) and n.name == 'VariableStrokeTool')
        method = next(n for n in tool.body if isinstance(n, ast.FunctionDef)
                      and n.name == '_cleanup_font')
        method.decorator_list = []
        ns = dict(GLYPH_KEY='enabled', glyph_enabled=lambda glyph: True,
                  _migration_checks=lambda path: (False, False, False))
        exec(compile(ast.Module(body=[method], type_ignores=[]), str(PLUGIN), 'exec'), ns)
        # Any layer access fails, even for the last glyph.
        glyphs = [types.SimpleNamespace(userData={'enabled': True}) for _ in range(10000)]
        ns['_cleanup_font'](None, types.SimpleNamespace(filepath='test.glyphs', glyphs=glyphs),
                            from_disk=True)

    def test_export_filters_follow_new_and_replaced_instances(self):
        module = ast.parse(PLUGIN.read_text())
        ensure = next(n for n in module.body if isinstance(n, ast.FunctionDef)
                      and n.name == '_ensure_export_filter')
        plugin = next(n for n in module.body if isinstance(n, ast.ClassDef)
                      and n.name == 'VariableStrokeTool')
        sync = next(n for n in plugin.body if isinstance(n, ast.FunctionDef)
                    and n.name == '_sync_export_filters')
        sync.decorator_list = []
        namespace = {'_STROKE_FONTS': {}, 'EXPORT_FILTER': 'VariableStrokeExport',
                     '_MAY_STROKE_FONTS': {}, '_PREPARE_SKIPPED': [],
                     'objc': types.SimpleNamespace(pyobjc_id=id),
                     '_font_may_have_strokes': lambda font: False,
                     'GSCustomParameter': lambda name, value: types.SimpleNamespace(
                         name=name, value=value)}
        exec(compile(ast.fix_missing_locations(ast.Module(body=[ensure, sync], type_ignores=[])),
                     str(PLUGIN), 'exec'), namespace)
        instance = lambda: types.SimpleNamespace(customParameters=[])
        font = types.SimpleNamespace(instances=[instance()])
        namespace['Glyphs'] = types.SimpleNamespace(fonts=[font])
        owner = types.SimpleNamespace(_syncing_export=False, _font_has_strokes=lambda f: True)
        run = lambda: namespace['_sync_export_filters'](owner)
        run()
        font.instances.append(instance())
        run()
        font.instances[-1] = instance()  # the count has not changed
        run()
        font.instances[0].customParameters.pop()
        run()
        run()  # no duplicates
        for style in font.instances:
            self.assertEqual([p.name for p in style.customParameters],
                             ['PreInterpolationFilter', 'Filter'])

    def test_virtual_add_skips_incompatible_masters(self):
        module = ast.parse(PLUGIN.read_text())
        plugin = next(node for node in module.body if isinstance(node, ast.ClassDef)
                      and node.name == 'VariableStrokeTool')
        methods = [node for node in plugin.body if isinstance(node, ast.FunctionDef)
                   and node.name in ('_virtual_siblings', '_add_virtual_at')]
        methods = [ast.FunctionDef(name=node.name, args=node.args, body=node.body,
                                   decorator_list=[], returns=None) for node in methods]
        namespace = {'uuid': uuid, 'VIRTUAL_KEY': 'virtual',
                     'segments_for_path': lambda path: path.segments,
                     'virtual_nodes': lambda path: path.attributes.get('virtual', []),
                     '_invalidate': lambda layer, paths: None}
        exec(compile(ast.fix_missing_locations(ast.Module(body=methods, type_ignores=[])),
                     str(PLUGIN), 'exec'), namespace)

        class Layer:
            def __init__(self, segments):
                self.paths = [types.SimpleNamespace(segments=segments, attributes={},
                                                   closed=False)]
                self.paths[0].parent = self
                self.changes = 0

            def beginChanges(self): self.changes += 1
            def endChanges(self): self.changes -= 1

        segment = ('line', ((0, 0), (0, 100)), None, None)
        current, different, compatible = (Layer([segment]), Layer([segment, segment]),
                                          Layer([segment]))
        glyph = types.SimpleNamespace(layers=[current, different, compatible])
        for layer in glyph.layers:
            layer.parent = glyph

        class Owner:
            _virtual_siblings = namespace['_virtual_siblings']
            _virtual_adding = True
            _virtual_error = ''

            def _nearest_virtual_position(self, path, point, defaults):
                return (0, 0, 0.5)
            def _select_tab(self, tab): pass
            def _refresh_ui(self): pass
            def _redraw(self): pass

        owner = Owner()
        self.assertTrue(namespace['_add_virtual_at'](
            owner, current, (0, 50), [(current.paths[0], None)], None, 8))
        self.assertEqual(len(current.paths[0].attributes['virtual']), 1)
        self.assertNotIn('virtual', different.paths[0].attributes)
        self.assertEqual(len(compatible.paths[0].attributes['virtual']), 1)
        self.assertEqual([layer.changes for layer in glyph.layers], [0, 0, 0])

    def test_refresh_dispatches_to_each_inspector_tab(self):
        module = ast.parse(PLUGIN.read_text())
        plugin = next(node for node in module.body if isinstance(node, ast.ClassDef)
                      and node.name == 'VariableStrokeTool')
        method = next(node for node in plugin.body if isinstance(node, ast.FunctionDef)
                      and node.name == '_refresh_ui')
        method = ast.FunctionDef(name=method.name, args=method.args, body=method.body,
                                 decorator_list=[], returns=None)
        namespace = {'profiles': lambda font: {}, 'sorted_profiles': lambda library: [],
                     'profile_id': lambda path: None, '_SELECTED_HOLE': [None],
                     '_hole_values': lambda path: None,
                     '_selected_component_node': lambda layer, selected: None}
        exec(compile(ast.fix_missing_locations(ast.Module(body=[method], type_ignores=[])),
                     str(PLUGIN), 'exec'), namespace)

        class Inspector:
            _component_selection = None
            _updating_ui = False
            _live = None
            _last_ui_state = None
            _virtual_adding = False
            _virtual_error = ''
            _sampling = False
            _sample_error = ''
            _hole_path = None
            _fields = {}
            infoBoxWindow = types.SimpleNamespace(group=types.SimpleNamespace(
                virtualTab='virtual', nodeTab='node', capsTab='caps', cornerTab='corner',
                profileTab='profile', componentTab='component'))

            def __init__(self, tab):
                self._tab = tab
                self.called = []

            def _is_current(self): return True
            def _layer(self): return None
            def _virtual_current(self, layer): return None, None
            def _show_stroke_row(self, *args): pass
            def _show_path_kind(self, *args): pass
            def _show_curve(self, *args): pass
            def _show_virtual_tab(self, *args): self.called.append(('virtual', len(args)))
            def _show_node_tab(self, *args): self.called.append(('node', len(args)))
            def _show_caps_tab(self, *args): self.called.append(('caps', len(args)))
            def _show_corner_tab(self, *args): self.called.append(('corner', len(args)))
            def _show_profile_tab(self, *args): self.called.append(('profile', len(args)))

            def _show_component_tab(self, *args): self.called.append(('component', len(args)))

        for tab, argc in (('virtual', 3), ('node', 3), ('caps', 3), ('corner', 5),
                          ('profile', 4), ('component', 5)):
            with self.subTest(tab=tab):
                inspector = Inspector(tab)
                namespace['_refresh_ui'](inspector)
                self.assertEqual(inspector.called, [(tab, argc)])

    def test_stem_thickness_reuses_prepared_layer_until_an_edit(self):
        from contextlib import nullcontext

        module = ast.parse(PLUGIN.read_text())
        processor = next(node for node in module.body if isinstance(node, ast.ClassDef)
                         and node.name == 'VariableStrokeLayerProcessor')
        methods = [node for node in processor.body if isinstance(node, ast.FunctionDef)
                   and node.name in ('_stem_thickness_outline', '_invalidate_stem_thickness_outline')]
        for method in methods:
            method.decorator_list = []
        prepared = []
        namespace = {
            '_glyph_state': lambda layer: True, '_master_for': lambda layer: None,
            'layer_is_lowercase': lambda layer: False, 'master_defaults': lambda *args: None,
            'undo_disabled': lambda glyph: nullcontext(),
            'outline_content': lambda layer, defaults: content[0],
            'part_outline_cache': lambda layer: None,
            'NSEvent': types.SimpleNamespace(pressedMouseButtons=lambda: buttons[0]),
            'expand_layer': lambda layer, *args, **kwargs: prepared.append(layer) or True,
        }
        buttons = [0]
        content = [None]  # cannot be told: every update prepares again
        exec(compile(ast.Module(body=methods, type_ignores=[]), str(PLUGIN), 'exec'), namespace)
        glyph = types.SimpleNamespace(lastChange='same timestamp')
        source = types.SimpleNamespace(
            parent=glyph, paths=[], copy=lambda: types.SimpleNamespace(setParent_=lambda owner: None))
        owner = types.SimpleNamespace()

        def request_outline():
            response = {}
            request = types.SimpleNamespace(objectForKey_=lambda key: source,
                                            setObject_forKey_=lambda value, key: response.update({key: value}))
            namespace['_stem_thickness_outline'](owner, request)
            return response['outlineLayer']

        self.assertIs(request_outline(), request_outline())
        self.assertEqual(len(prepared), 1)
        namespace['_invalidate_stem_thickness_outline'](owner)
        self.assertIsNot(request_outline(), prepared[0])
        self.assertEqual(len(prepared), 2)
        content[0] = 'shape 1'
        namespace['_invalidate_stem_thickness_outline'](owner)
        first = request_outline()
        self.assertEqual(len(prepared), 3)
        # An update that edits nothing, then a new time stamp on the same shape.
        namespace['_invalidate_stem_thickness_outline'](owner)
        self.assertIs(request_outline(), first)
        glyph.lastChange = 'later'
        self.assertIs(request_outline(), first)
        self.assertEqual(len(prepared), 3)
        # A drag changes the shape within one time stamp.
        content[0] = 'shape 2'
        namespace['_invalidate_stem_thickness_outline'](owner)
        self.assertIsNot(request_outline(), first)
        self.assertEqual(len(prepared), 4)
        # While the button is down nothing is compared, and the first request
        # after the release prepares the layer once more.
        for buttons[0], count in ((1, 5), (1, 6), (0, 7), (0, 7)):
            namespace['_invalidate_stem_thickness_outline'](owner)
            request_outline()
            self.assertEqual(len(prepared), count)

    def test_component_inspector_preserves_settings_and_rejects_stale_edits(self):
        module = ast.parse(PLUGIN.read_text())
        plugin = next(node for node in module.body if isinstance(node, ast.ClassDef)
                      and node.name == 'VariableStrokeTool')
        method = next(node for node in plugin.body if isinstance(node, ast.FunctionDef)
                      and node.name == '_edit_inspector_component')
        method.decorator_list = []
        path = object()
        layer = types.SimpleNamespace(selection=[object()])
        target = (path, 2)
        writes = []
        namespace = {'math': math, '_selected_component_node': lambda layer, selected: target}
        exec(compile(ast.Module(body=[method], type_ignores=[]), str(PLUGIN), 'exec'), namespace)
        inspector = types.SimpleNamespace(
            _updating_ui=False, _tab='component', _component_selection=(layer, path, 2),
            _component_rows={'left': (['', '_corner.A'], [(None, 'Default'), (1, 'Right')],
                                      '_corner.A', 1, (100, 125), False, False)},
            _layer=lambda: layer, _refresh_ui=lambda: None,
            _menu_callback=types.SimpleNamespace(_set_stroke_component=lambda *args: writes.append(args)))
        sender = types.SimpleNamespace(get=lambda: '-100%', set=lambda value: None)
        namespace[method.name](inspector, 'left', 'x', sender)
        self.assertEqual(writes, [(layer, path, 2, 'left', '_corner.A',
                                   {'alignment': 1, 'scale': [-100, 125], 'fit': False, 'smooth': False})])

        target = (path, 3)
        namespace[method.name](inspector, 'left', 'x', sender)
        self.assertEqual(len(writes), 1)

    def test_new_corner_parts_at_line_ends_stand_on_the_cut(self):
        names = ('_stroke_component_modes', '_new_component_settings')
        body = [node for node in ast.parse(PLUGIN.read_text()).body
                if isinstance(node, ast.FunctionDef) and node.name in names]
        namespace = {'_loc': lambda en, ja: ja, 'CUT_ALIGNMENT': 16,
                     'stroke_component_can_cut': lambda path, index: index == 0}
        exec(compile(ast.Module(body=body, type_ignores=[]), str(PLUGIN), 'exec'), namespace)
        settings = namespace['_new_component_settings']
        self.assertEqual(settings(None, 0, 'right'), {'alignment': 16})
        self.assertEqual(settings(None, 0, 'cap'), {})
        self.assertEqual(settings(None, 1, 'left'), {})
        modes = namespace['_stroke_component_modes']
        self.assertEqual(modes(True)[0], (16, '線端'))
        self.assertEqual(modes(True)[1:], modes())
        self.assertNotIn(16, [mode for mode, _ in modes()])

    def test_refresh_updates_reset_button_when_switching_to_intermediate(self):
        module = ast.parse(PLUGIN.read_text())
        plugin = next(node for node in module.body if isinstance(node, ast.ClassDef)
                      and node.name == 'VariableStrokeTool')
        names = {'_refresh_ui', '_show_stroke_row'}
        methods = [ast.FunctionDef(name=node.name, args=node.args, body=node.body,
                                   decorator_list=[], returns=None)
                   for node in plugin.body if isinstance(node, ast.FunctionDef)
                   and node.name in names]
        namespace = {'glyph_enabled': lambda glyph: True, 'plain_fill': lambda path: False,
                     'stroke_width': lambda path: 40, 'stroke_height': lambda path: 40,
                     'layer_defaults': lambda layer: None, 'arc_of': lambda path, defaults: None,
                     'curve_override': lambda path: None, 'ARC_KEYS': (),
                     'has_width_override': lambda path: False,
                     'has_height_override': lambda path: False,
                     '_same': lambda values: True, 'enabled': lambda path: True,
                     'NSColor': types.SimpleNamespace(labelColor=lambda: None,
                                                      secondaryLabelColor=lambda: None),
                     '_loc': lambda en, ja: en,
                     '_selected_component_node': lambda layer, selected: None}
        exec(compile(ast.fix_missing_locations(ast.Module(body=methods, type_ignores=[])),
                     str(PLUGIN), 'exec'), namespace)

        class Control:
            def enable(self, value): self.enabled = value
            def set(self, value): pass
            def getNSButton(self): return self
            def getNSTextField(self): return self
            def setState_(self, value): pass
            def setTextColor_(self, value): pass
        group = types.SimpleNamespace(**{name: Control() for name in
            ('enableStroke', 'widthField', 'heightField', 'widthReset',
             'eyedropper', 'sampleStatus')})
        group.virtualTab = object()
        path = object()
        glyph = object()
        master = types.SimpleNamespace(parent=glyph, selection=[], attributes={})
        intermediate = types.SimpleNamespace(parent=glyph, selection=[],
                                             attributes={'coordinates': {'a01': 50}})
        class Inspector:
            _component_selection = None
            _updating_ui = False
            _live = None
            _last_ui_state = None
            _tab = 'virtual'
            _virtual_adding = False
            _virtual_error = ''
            _sampling = False
            _sample_error = ''
            _fields = {}
            infoBoxWindow = types.SimpleNamespace(group=group)
            layer = master
            _show_stroke_row = namespace['_show_stroke_row']
            def _is_current(self): return True
            def _layer(self): return self.layer
            def _target_paths(self, layer, selected): return [path]
            def _selected_paths(self, layer, selected=None): return []
            def _virtual_current(self, layer): return None, None
            def _show_path_kind(self, *args): pass
            def _show_curve(self, *args): pass
            def _show_virtual_tab(self, *args): pass
        inspector = Inspector()
        namespace['_refresh_ui'](inspector)
        self.assertTrue(group.widthReset.enabled)
        inspector.layer = intermediate
        namespace['_refresh_ui'](inspector)
        self.assertTrue(group.widthReset.enabled)

    def test_position_field_accepts_overlap_values(self):
        module = ast.parse(PLUGIN.read_text())
        parser = next(node for node in module.body if isinstance(node, ast.FunctionDef)
                      and node.name == '_parse_field')
        namespace = {'math': math}
        exec(compile(ast.fix_missing_locations(ast.Module(body=[parser], type_ignores=[])),
                     str(PLUGIN), 'exec'), namespace)
        self.assertEqual(namespace['_parse_field']('offset', '175'), 175)
        self.assertEqual(namespace['_parse_field']('offset', '-225'), -225)
        self.assertIsNone(namespace['_parse_field']('offset', 'inf'))

    def test_option_width_drag_can_cross_centerline(self):
        module = ast.parse(PLUGIN.read_text())
        helper = next(node for node in module.body if isinstance(node, ast.FunctionDef)
                      and node.name == '_one_sided_drag_values')
        namespace = {}
        exec(compile(ast.fix_missing_locations(ast.Module(body=[helper], type_ignores=[])),
                     str(PLUGIN), 'exec'), namespace)
        values = namespace['_one_sided_drag_values'](-5, 10, 10, 100, 0, 1)
        self.assertEqual(values, (25.0, -300.0))
        # The opposite edge stays at its original distance from the centerline.
        scale, offset = values
        self.assertAlmostEqual((1 - offset/100) * scale, 100)

    def test_objective_c_selectors_have_matching_arguments(self):
        module = ast.parse(PLUGIN.read_text())
        plugin = next(node for node in module.body if isinstance(node, ast.ClassDef)
                      and node.name == 'VariableStrokeTool')
        for method in plugin.body:
            if not isinstance(method, ast.FunctionDef):
                continue
            decorators = {ast.unparse(item) for item in method.decorator_list}
            if 'objc.python_method' in decorators or not method.name.endswith('_'):
                continue
            with self.subTest(method=method.name):
                self.assertEqual(method.name.count('_'), len(method.args.args) - 1)

    def test_context_callback_selector_signature(self):
        module = ast.parse(PLUGIN.read_text())
        context = next(node for node in module.body if isinstance(node, ast.ClassDef)
                       and node.name == 'VariableStrokeContextMenu')
        callback = next(node for node in context.body if isinstance(node, ast.FunctionDef)
                        and node.name == 'contextMenuCallback_forSelectedLayers_event_')
        self.assertEqual(len(callback.args.args) - 1, 3)

    def test_inspector_actions_exist(self):
        module = ast.parse(PLUGIN.read_text())
        plugin = next(node for node in module.body if isinstance(node, ast.ClassDef)
                      and node.name == 'VariableStrokeTool')
        methods = {method.name for method in plugin.body if isinstance(method, ast.FunctionDef)}
        for name in ('activate', 'deactivate', 'toggleFromInspector_',
                     'resetWidthFromInspector_', 'showSettingsFromInspector_',
                     'startCapFromInspector_', 'endCapFromInspector_', '_field_edit',
                     '_apply_field'):
            self.assertIn(name, methods)

    def test_context_menu_is_global_submenu(self):
        source = PLUGIN.read_text()
        self.assertIn('contextMenuCallback_forSelectedLayers_event_', source)
        self.assertIn('parent.setSubmenu_(submenu)', source)
        self.assertIn('getattr(self, action)', source)
        self.assertIn('submenu.setAutoenablesItems_(False)', source)
        self.assertIn('GSCallbackHandler.addCallback_forOperation_', source)
        self.assertIn('for item in menu.itemArray()', source)
        self.assertIn('parent.setRepresentedObject_(self._menu_marker)', source)
        self.assertIn('class VariableStrokeMenuMarker', source)
        self.assertNotIn('item.representedObject() ==', source)

    def test_second_context_callback_does_not_add_another_menu(self):
        module = ast.parse(PLUGIN.read_text())
        context = next(node for node in module.body if isinstance(node, ast.ClassDef)
                       and node.name == 'VariableStrokeContextMenu')
        helper = next(node for node in context.body if isinstance(node, ast.FunctionDef)
                      and node.name == '_already_has_menu')
        helper = ast.FunctionDef(name=helper.name, args=helper.args, body=helper.body,
                                 decorator_list=[], returns=None)
        namespace = {}
        exec(compile(ast.fix_missing_locations(ast.Module(body=[helper], type_ignores=[])),
                     str(PLUGIN), 'exec'), namespace)

        class Marker:
            pass

        class Item:
            def representedObject(self):
                return Marker()

        class Menu:
            def itemArray(self):
                return [Item()]

        class Owner:
            _menu_marker = Marker()

        self.assertTrue(namespace['_already_has_menu'](Owner(), Menu()))

        class OtherItem:
            def representedObject(self):
                return object()

        class OtherMenu:
            def itemArray(self):
                return [OtherItem()]

        self.assertFalse(namespace['_already_has_menu'](Owner(), OtherMenu()))

    def test_settings_menu_is_reused_when_tool_starts_again(self):
        source = PLUGIN.read_text()
        self.assertIn('for item in menu.submenu().itemArray()', source)
        self.assertIn('existing_items[0].setTarget_(self._inspector_provider)', source)
        self.assertIn('duplicate.menu().removeItem_(duplicate)', source)

    def test_closed_settings_window_is_recreated_before_reload(self):
        module = ast.parse(PLUGIN.read_text())
        plugin = next(node for node in module.body if isinstance(node, ast.ClassDef)
                      and node.name == 'VariableStrokeTool')
        method = next(node for node in plugin.body if isinstance(node, ast.FunctionDef)
                      and node.name == '_show_settings')
        method = ast.FunctionDef(name=method.name, args=method.args, body=method.body,
                                 decorator_list=[], returns=None)

        class Settings:
            def __init__(self):
                self.visible = False
                self.opens = 0

            def is_open(self): return self.visible

            def open(self):
                self.opens += 1
                self.visible = True

        namespace = {'VariableStrokeSettings': Settings}
        exec(compile(ast.fix_missing_locations(ast.Module(body=[method], type_ignores=[])),
                     str(PLUGIN), 'exec'), namespace)
        owner = types.SimpleNamespace(_settings=None)
        namespace['_show_settings'](owner)
        first = owner._settings
        namespace['_show_settings'](owner)
        self.assertIs(owner._settings, first)
        first.visible = False
        namespace['_show_settings'](owner)
        self.assertIsNot(owner._settings, first)
        self.assertEqual((first.opens, owner._settings.opens), (2, 1))

    def test_curve_cap_mode_skips_round_and_ellipse_paths(self):
        module = ast.parse(PLUGIN.read_text())
        plugin = next(node for node in module.body if isinstance(node, ast.ClassDef)
                      and node.name == 'VariableStrokeTool')
        method = next(node for node in plugin.body if isinstance(node, ast.FunctionDef)
                      and node.name == '_set_curve_cap')
        method = ast.FunctionDef(name=method.name, args=method.args, body=method.body,
                                 decorator_list=[], returns=None)
        namespace = {'CAP_START_KEY': 'start', 'CAP_END_KEY': 'end',
                     'CAP_START_CURVE_ON_KEY': 'start_curve',
                     'CAP_END_CURVE_ON_KEY': 'end_curve',
                     '_invalidate': lambda layer, paths: None}
        exec(compile(ast.fix_missing_locations(ast.Module(body=[method], type_ignores=[])),
                     str(PLUGIN), 'exec'), namespace)
        paths = [types.SimpleNamespace(attributes={'end': style}, closed=False)
                 for style in ('flat', 'horizontal', 'round', 'ellipse')]

        class Owner:
            _last_ui_state = None
            def _layer(self): return layer
            def _edit_paths(self, layer): return paths
            def _refresh_ui(self): pass
            def _redraw(self): pass

        layer = types.SimpleNamespace(beginChanges=lambda: None, endChanges=lambda: None)
        namespace['_set_curve_cap'](Owner(), 'end', True)
        self.assertEqual([path.attributes.get('end_curve') for path in paths],
                         [True, True, None, None])

    def test_caps_tab_disables_curve_mode_for_round_and_ellipse(self):
        module = ast.parse(PLUGIN.read_text())
        plugin = next(node for node in module.body if isinstance(node, ast.ClassDef)
                      and node.name == 'VariableStrokeTool')
        method = next(node for node in plugin.body if isinstance(node, ast.FunctionDef)
                      and node.name == '_show_caps_tab')
        method = ast.FunctionDef(name=method.name, args=method.args, body=method.body,
                                 decorator_list=[], returns=None)

        class Control:
            def __init__(self):
                self.enabled = None
                self.value = None
            def enable(self, value): self.enabled = value
            def set(self, value): self.value = value
            def show(self, value): self.value = value
            def getNSSegmentedButton(self): return self
            def getNSTextField(self): return self
            def setSelectedSegment_(self, value): self.value = value
            def setTextColor_(self, value): pass

        tab = types.SimpleNamespace(**{name: Control() for name in (
            'curveHint', 'startCap', 'endCap', 'startAngle', 'endAngle',
            'startCurveMode', 'endCurveMode', 'startLeftTangent', 'startRightTangent',
            'endLeftTangent', 'endRightTangent')})
        namespace = {'CAP_VALUES': ['flat', 'round', 'ellipse', 'square',
                                    'horizontal', 'vertical', 'angle'],
                     'TANGENT_FIELDS': {'startLeftTangent': (False, 'left'),
                                        'startRightTangent': (False, 'right'),
                                        'endLeftTangent': (True, 'left'),
                                        'endRightTangent': (True, 'right')},
                     'NSColor': types.SimpleNamespace(labelColor=lambda: None,
                                                      secondaryLabelColor=lambda: None),
                     '_same': lambda values: len(set(values)) == 1}
        exec(compile(ast.fix_missing_locations(ast.Module(body=[method], type_ignores=[])),
                     str(PLUGIN), 'exec'), namespace)
        namespace['_show_caps_tab'](None, tab, True,
                                    (('round', 'ellipse', 45, 45, False, False,
                                      None, None, None, None),))
        self.assertFalse(tab.startCurveMode.enabled)
        self.assertFalse(tab.endCurveMode.enabled)
        self.assertFalse(tab.startRightTangent.enabled)
        self.assertFalse(tab.endLeftTangent.enabled)
        namespace['_show_caps_tab'](None, tab, True,
                                    (('flat', 'horizontal', 45, 45, True, False,
                                      None, 90.0, None, None),))
        self.assertTrue(tab.startCurveMode.enabled)
        self.assertTrue(tab.endCurveMode.enabled)
        self.assertEqual((tab.startCurveMode.value, tab.endCurveMode.value), (1, 0))
        self.assertTrue(tab.startRightTangent.enabled)
        self.assertEqual((tab.startLeftTangent.value, tab.startRightTangent.value), ('', '90'))

    def test_eyedropper_applies_clicked_source_to_selected_destination(self):
        module = ast.parse(PLUGIN.read_text())
        plugin = next(node for node in module.body if isinstance(node, ast.ClassDef)
                      and node.name == 'VariableStrokeTool')
        method = next(node for node in plugin.body if isinstance(node, ast.FunctionDef)
                      and node.name == '_sample_at')
        method = ast.FunctionDef(name=method.name, args=method.args, body=method.body,
                                 decorator_list=[], returns=None)
        copied = []
        namespace = {'copy_stroke_settings': lambda source, target:
                     copied.append((source, target)) or True,
                     '_invalidate': lambda layer, paths: None,
                     '_loc': lambda english, japanese: english}
        exec(compile(ast.fix_missing_locations(ast.Module(body=[method], type_ignores=[])),
                     str(PLUGIN), 'exec'), namespace)
        target, source = object(), object()
        changes = []
        layer = types.SimpleNamespace(paths=[target, source],
                                      beginChanges=lambda: changes.append('begin'),
                                      endChanges=lambda: changes.append('end'))

        class Owner:
            _sampling = True
            _sample_targets = (target,)
            _sample_error = ''
            _tab = 'node'
            _last_ui_state = None
            def _nearest_virtual_position(self, path, point, defaults):
                return (0, 0, 0.5)
            def _show_tab(self, tab): pass
            def _refresh_ui(self): pass
            def _redraw(self): pass

        owner = Owner()
        self.assertTrue(namespace['_sample_at'](
            owner, layer, (0, 0), [(target, None), (source, None)], None, 10))
        self.assertEqual(copied, [(source, target)])
        self.assertEqual(changes, ['begin', 'end'])
        self.assertFalse(owner._sampling)

    def test_inspector_uses_glyphs_callback(self):
        source = PLUGIN.read_text()
        module = ast.parse(source)
        provider = next(node for node in module.body if isinstance(node, ast.ClassDef)
                        and node.name == 'VariableStrokeInspectorProvider')
        self.assertIn('inspectorViewControllersForLayer_',
                      {item.name for item in provider.body if isinstance(item, ast.FunctionDef)})
        self.assertIn("'GSInspectorViewControllersCallback'", source)
        # Kept as a fallback (INSPECTOR_MODE_KEY = 'callback'); the SDK hook is the default.
        self.assertIn('addCallback_forOperation_(self._inspector_provider,', source)
        self.assertIn('self.inspectorDialogView = None if _inspector_via_callback() else view',
                      source)

    def test_outline_is_built_in_glyphs_prepared_layer(self):
        source = PLUGIN.read_text()
        module = ast.parse(source)
        processor = next(node for node in module.body if isinstance(node, ast.ClassDef)
                         and node.name == 'VariableStrokeLayerProcessor')
        method = next(item for item in processor.body if isinstance(item, ast.FunctionDef)
                      and item.name == 'processLayer_extraHandles_error_')
        self.assertEqual(len(method.args.args) - 1, 3)
        self.assertIn("objc.signature(b'Z@:@@o^@')", source)
        self.assertIn("'GSPrepareLayerCallback'", source)
        self.assertIn('addCallback_forOperation_(self._layer_processor, PREPARE_LAYER_CALLBACK)', source)

    def test_fields_preview_live_and_tab_between_each_other(self):
        source = PLUGIN.read_text()
        module = ast.parse(source)
        delegate = next(node for node in module.body if isinstance(node, ast.ClassDef)
                        and node.name == 'VariableStrokeFieldDelegate')
        methods = {item.name: len(item.args.args) - 1 for item in delegate.body
                   if isinstance(item, ast.FunctionDef)}
        self.assertEqual(methods['controlTextDidChange_'], 1)
        self.assertEqual(methods['controlTextDidEndEditing_'], 1)
        self.assertEqual(methods['stepped_'], 1)
        self.assertIn('setNextKeyView_', source)
        self.assertIn('disableUndoRegistration', source)
        # Passing through a field (focus only) must not apply anything.
        self.assertIn("if commit and str(text) == self._shown.get(name):", source)

    def test_flip_forwards_the_layer_block_without_pyobjc(self):
        source = PLUGIN.read_text()
        self.assertIn("b'transform:checkForSelection:doComponent:'", source)
        self.assertNotIn('original(self, transform, check, callback)', source)
        self.assertIn('layer_pointer(callback)', source)

    def test_panel_has_distinct_on_off_controls(self):
        source = PLUGIN.read_text()
        self.assertIn('InspectorGroup(', source)
        self.assertIn('PANEL_SIZE = (600, 129)', source)
        self.assertIn('group.pathKind = SegmentedButton(', source)
        self.assertIn('group.curveType = SegmentedButton((208', source)
        self.assertIn('def curveFromInspector_(self, sender):', source)
        for control in ('radiusLink', 'tensionLink', 'ratioLink'):
            self.assertIn('corner.' + control + ' = ImageButton(', source)
        self.assertIn('setTranslatesAutoresizingMaskIntoConstraints_(False)', source)
        self.assertIn("{'title': 'ON'}, {'title': 'OFF'}", source)
        self.assertIn('cap.startCap = SegmentedButton(', source)
        self.assertIn('cap.endCap = SegmentedButton(', source)
        self.assertIn("{'imageObject': _cap_icon(value)", source)

    def test_inspector_builds_every_cap_control_it_uses(self):
        module = ast.parse(PLUGIN.read_text())
        plugin = next(node for node in module.body if isinstance(node, ast.ClassDef)
                      and node.name == 'VariableStrokeTool')
        method = next(node for node in plugin.body if isinstance(node, ast.FunctionDef)
                      and node.name == '_build_inspector')
        attributes = [node for node in ast.walk(method)
                      if isinstance(node, ast.Attribute) and
                      isinstance(node.value, ast.Name) and node.value.id == 'cap']
        assigned = {node.attr for node in attributes if isinstance(node.ctx, ast.Store)}
        used = {node.attr for node in attributes if isinstance(node.ctx, ast.Load)}
        self.assertFalse(used - assigned, used - assigned)

    def test_settings_window_sets_the_curve_type_of_every_master(self):
        module = ast.parse(PLUGIN.read_text())
        window = next(node for node in module.body if isinstance(node, ast.ClassDef)
                      and node.name == 'VariableStrokeSettings')
        methods = [node for node in window.body if isinstance(node, ast.FunctionDef)
                   and node.name in ('_show_curve', 'curveEdited')]
        namespace = {'CURVE_TYPES': ('pen', 'arc'), 'FULLNESS_RANGE': (50.0, 400.0),
                     'MASTER_CURVE_KEY': 'curve', 'MASTER_ARC_KEYS': ('outer', 'inner'),
                     'master_curve': lambda master: master.userData.get('curve', 'pen'),
                     'master_fullness': lambda master: (master.userData.get('outer', 110.0),
                                                        master.userData.get('inner', 140.0)),
                     'Glyphs': types.SimpleNamespace(redraw=lambda: None)}
        exec(compile(ast.Module(body=methods, type_ignores=[]), str(PLUGIN), 'exec'), namespace)

        class Control:
            def __init__(self, value): self.value = value
            def get(self): return self.value
            def set(self, value): self.value = value
            def enable(self, value): self.enabled = value
        masters = [types.SimpleNamespace(id=name, userData={}) for name in 'ab']
        touched = []
        window = types.SimpleNamespace(
            _loading=False, font=types.SimpleNamespace(masters=masters),
            _invalidate_master=touched.append,
            w=types.SimpleNamespace(curve=Control(1), outer=Control('110'),
                                    inner=Control('140')))
        window._show_curve = lambda: namespace['_show_curve'](window)
        edit = namespace['curveEdited']
        edit(window, None)
        self.assertEqual([master.userData for master in masters], [{'curve': 'arc'}] * 2)
        self.assertEqual(touched, ['a', 'b'])
        self.assertTrue(window.w.inner.enabled)
        window.w.inner.value = '900%'
        edit(window, None)
        self.assertEqual(masters[1].userData, {'curve': 'arc', 'inner': 400.0})
        window.w.inner.value = ''
        edit(window, None)
        self.assertEqual(masters[1].userData, {'curve': 'arc'})
        self.assertEqual(window.w.inner.value, '140')
        window.w.outer.value, window.w.curve.value = 'x', 0
        edit(window, None)
        self.assertEqual(masters[0].userData, {'curve': 'pen'})
        self.assertFalse(window.w.outer.enabled)

    def test_panel_shows_one_tab_below_the_stroke_row(self):
        source = PLUGIN.read_text()
        self.assertIn('group.tabs = SegmentedButton(', source)
        self.assertIn('group.cornerTab = Group((0, TAB_TOP, -0, 48))', source)
        for tab in ('nodeTab', 'virtualTab', 'capsTab'):
            self.assertIn('group.' + tab + ' = Group((0, TAB_TOP, -0, 72))', source)
        self.assertIn("('virtual', 'Virtual', '仮想')", source)
        self.assertIn('group.profileTab = Group((0, TAB_TOP, -0, 48))', source)
        self.assertIn("('profile', 'Profile', 'プロファイル')", source)


class VirtualModeHelperTests(unittest.TestCase):
    def setUp(self):
        module = ast.parse(PLUGIN.read_text())
        wanted = ('_virtual_handle_ends', '_moved_section', '_set_virtual_mode',
                  '_SEGMENT_KEYS', '_END_KEYS')
        body = [node for node in module.body
                if (isinstance(node, ast.FunctionDef) and node.name in wanted) or
                (isinstance(node, ast.Assign) and
                 any(getattr(target, 'id', None) in wanted for target in node.targets))]
        self.namespace = {}
        exec(compile(ast.Module(body=body, type_ignores=[]), str(PLUGIN), 'exec'),
             self.namespace)

    def test_section_handles_sit_inside_the_section(self):
        ends = self.namespace['_virtual_handle_ends']
        self.assertEqual(ends({'role': 'start'}), (('before', 5.0),))
        self.assertEqual(ends({'role': 'end'}), (('before', -5.0),))
        self.assertEqual(ends({'role': 'whole'}), (('before', -5.0), ('after', 5.0)))
        self.assertEqual(ends({'role': 'continuous'}), (('before', 0.0),))

    def test_new_section_gets_an_end_after_its_start(self):
        set_mode = self.namespace['_set_virtual_mode']
        spec = {'mode': 'section', 'segment': 1, 't': 0.3,
                'before': {'left': 80.0, 'right': 80.0}, 'after': {'left': 120.0, 'right': 120.0}}
        set_mode(None, spec)
        self.assertEqual((spec['endSegment'], spec['endT']), (1, 0.55))
        self.assertEqual(spec['after'], spec['before'])
        late = {'mode': 'section', 'segment': 0, 't': 0.9,
                'before': {'left': 80.0, 'right': 80.0}, 'after': {}}
        set_mode(None, late)
        self.assertAlmostEqual(late['t'], 0.65)
        self.assertEqual(late['endT'], 0.9)
        late['mode'] = 'step'
        set_mode(None, late)
        self.assertNotIn('endT', late)

    def test_moving_a_section_end_to_another_segment_unbinds_only_that_end(self):
        moved = self.namespace['_moved_section']
        spec = {'segment': 0, 't': 0.2, 'endSegment': 0, 'endT': 0.6,
                'anchorStart': 'a', 'anchorEnd': 'b', 'endAnchorStart': 'a',
                'endAnchorEnd': 'b'}
        changed = moved(spec, (0, 0.2), (1, 0.4))
        self.assertEqual(changed['anchorStart'], 'a')
        self.assertNotIn('endAnchorStart', changed)
        self.assertEqual((changed['endSegment'], changed['endT']), (1, 0.4))
        changed = moved(spec, (1, 0.1), (1, 0.4))
        self.assertNotIn('anchorStart', changed)


class OutlineHandleResetTests(unittest.TestCase):
    def setUp(self):
        module = ast.parse(PLUGIN.read_text())
        wanted = ('_OUTLINE_HANDLE_KEYS', '_outline_handles_shifted', '_clear_outline_handles',
                  '_cap_end_keys', '_cap_handles_shifted', '_clear_cap_handles')
        body = [node for node in module.body
                if (isinstance(node, ast.FunctionDef) and node.name in wanted) or
                (isinstance(node, ast.Assign) and
                 any(getattr(target, 'id', None) in wanted for target in node.targets))]
        self.namespace = {
            'CORNER_OFFSET_LEFT_KEY': 'corner-left',
            'CORNER_OFFSET_RIGHT_KEY': 'corner-right',
            'CORNER_HANDLE_KEYS': ('handle-left-in', 'handle-left-out',
                                   'handle-right-in', 'handle-right-out'),
            'CAP_HANDLE_KEYS': {'left': 'cap-left', 'right': 'cap-right'},
            'CAP_START_CURVE_KEY': 'cap-start-curve',
            'CAP_END_CURVE_KEY': 'cap-end-curve',
            'CAP_TANGENT_KEYS': {(False, 'left'): 'start-left', (False, 'right'): 'start-right',
                                 (True, 'left'): 'end-left', (True, 'right'): 'end-right'},
            'OFFCURVE': 'offcurve'}
        exec(compile(ast.Module(body=body, type_ignores=[]), str(PLUGIN), 'exec'),
             self.namespace)

    def test_clearing_a_shift_drag_drops_the_corner_and_its_curve_handles(self):
        shifted = self.namespace['_outline_handles_shifted']
        clear = self.namespace['_clear_outline_handles']
        node = types.SimpleNamespace(userData={
            'corner-left': [12.0, 0.0], 'handle-left-out': [4.0, 1.0, 1],
            'cap-left': [3.0, -1.0], 'scale': 80.0})
        self.assertTrue(shifted(node.userData))
        clear(node)
        self.assertEqual(node.userData, {'scale': 80.0})
        self.assertFalse(shifted(node.userData))
        self.assertFalse(shifted({}))

    def test_clearing_a_cap_drops_its_direction_and_curve_only(self):
        shifted = self.namespace['_cap_handles_shifted']
        clear = self.namespace['_clear_cap_handles']
        end = types.SimpleNamespace(type='line')
        start = types.SimpleNamespace(type='line')
        path = types.SimpleNamespace(closed=False, nodes=[start, end], attributes={
            'end-left': 90.0, 'cap-end-curve': ((0, 1), (1, 0)),
            'start-right': 0.0, 'cap-style': 'flat'})
        self.assertTrue(shifted(path, end))
        clear(path, end)
        self.assertEqual(path.attributes, {'start-right': 0.0, 'cap-style': 'flat'})
        self.assertFalse(shifted(path, end))
        self.assertTrue(shifted(path, start))


class ElementStringTests(unittest.TestCase):
    """The text -[GSNode elementString] would write, built without its stack buffer."""

    @classmethod
    def setUpClass(cls):
        module = ast.parse(PLUGIN.read_text())
        names = {'_round_ties_away', '_element_coordinates', '_flatten_described',
                 '_node_element_string', '_element_text_from_fields', '_copy_element_text'}
        needed = {'_FRAC_LO', '_FRAC_HI', '_SMOOTH_CONNECTION', '_ELEMENT_TYPE_BYTES'}
        body = []
        for node in module.body:
            if isinstance(node, ast.Assign) and any(
                    isinstance(target, ast.Name) and target.id in needed for target in node.targets):
                body.append(node)
            elif isinstance(node, ast.FunctionDef) and node.name in names:
                body.append(node)
        cls.namespace = {'math': math}
        exec(compile(ast.fix_missing_locations(ast.Module(body=body, type_ignores=[])),
                     str(PLUGIN), 'exec'), cls.namespace)

    def test_coordinates_follow_element_string(self):
        coordinates = self.namespace['_element_coordinates']
        self.assertEqual(coordinates(552, 317), '552 317')
        self.assertEqual(coordinates(552.25, 317), '552.250 317')
        self.assertEqual(coordinates(1.0001, 2.9995), '1 3')
        self.assertEqual(coordinates(-1.5, 0), '-1.500 0')

    def test_smooth_and_orientation_match_the_type_suffix(self):
        element = self.namespace['_node_element_string']
        self.assertEqual(element(10, 20, 'LINE', 100, 0, None), '10 20 LINE SMOOTH')
        self.assertEqual(element(10, 20, 'OFFCURVE', 100, 1, None), '|10 20 OFFCURVE')
        self.assertEqual(element(10, 20, 'CURVE', 0, -1, None), '|10 20 CURVE')

    def test_user_data_is_flattened_the_way_element_string_does(self):
        element = self.namespace['_node_element_string']
        described = '{\n    key =     (\n        1\n    );\n}'
        self.assertEqual(element(1, 2, 'LINE', 0, 0, described),
                         r'1 2 LINE {\nkey = (\n1\n);\n}')

    def test_e_hira_corner_node_does_not_fit_the_buffer(self):
        # The on-curve node of え at (552, 317): ten stroke keys. Foundation's
        # description of that dictionary, newlines and indents included.
        described = (
            '{\n'
            '    "com.codex.VariableStroke.cornerHandleLeftIn" =     (\n'
            '        "7.69",\n'
            '        0,\n'
            '        1\n'
            '    );\n'
            '    "com.codex.VariableStroke.cornerHandleLeftOut" =     (\n'
            '        "-24.36",\n'
            '        0,\n'
            '        1\n'
            '    );\n'
            '    "com.codex.VariableStroke.cornerHandleRightIn" =     (\n'
            '        "-17.23",\n'
            '        0,\n'
            '        1\n'
            '    );\n'
            '    "com.codex.VariableStroke.cornerHandleRightOut" =     (\n'
            '        "-29.55",\n'
            '        0,\n'
            '        1\n'
            '    );\n'
            '    "com.codex.VariableStroke.cornerOffsetLeft" =     (\n'
            '        "27.57",\n'
            '        0\n'
            '    );\n'
            '    "com.codex.VariableStroke.cornerOffsetRight" =     (\n'
            '        "-7.17",\n'
            '        "-0.03"\n'
            '    );\n'
            '    "com.codex.VariableStroke.heightScale" = "85.5";\n'
            '    "com.codex.VariableStroke.offset" = "-7.7";\n'
            '    "com.codex.VariableStroke.scale" = 90;\n'
            '    "com.codex.VariableStroke.shear" = 20;\n'
            '}'
        )
        text = self.namespace['_node_element_string'](552, 317, 'CURVE', 100, 0, described)
        self.assertGreater(len(text.encode('utf-8')), 551)
        self.assertTrue(text.startswith('552 317 CURVE SMOOTH '))
        for key in ('cornerHandleLeftIn', 'cornerHandleRightOut', 'heightScale', 'shear'):
            self.assertIn(key, text)

    def test_user_data_is_never_handed_back_to_glyphs(self):
        decide = self.namespace['_copy_element_text']
        fields = self.namespace['_element_text_from_fields']
        self.assertIsNone(decide(0, None))
        self.assertIsNone(decide(0, '10 20 LINE'))
        short = fields(10, 20, 0x01, 0, 0, '{\n    key = 1;\n}')
        self.assertEqual(decide(1, short), short)
        self.assertLess(len(short.encode('utf-8')), 551)
        missing = decide(3, None)
        self.assertIsNotNone(missing)
        self.assertNotIn('SMOOTH', missing)
        curve = fields(552, 317, 0x23, 100, 0, '{\n    shear = 20;\n}')
        self.assertEqual(decide(10, curve), curve)
        self.assertTrue(curve.startswith('552 317 CURVE SMOOTH '))


class StrokeResetTests(unittest.TestCase):
    def setUp(self):
        module = ast.parse(PLUGIN.read_text())
        wanted = ('_RESET_GROUPS', '_RESET_PATH_KEYS', '_RESET_NODE_KEYS',
                  '_stored', '_send_remove', '_drop', '_clear_stroke_groups',
                  '_keeps_stroke_settings', '_reset_paths', '_reset_snapshot',
                  '_restore')
        body = [node for node in module.body
                if (isinstance(node, ast.FunctionDef) and node.name in wanted) or
                (isinstance(node, ast.Assign) and
                 any(getattr(target, 'id', None) in wanted for target in node.targets))]
        names = (
            'STROKE_WIDTH_KEY', 'STROKE_HEIGHT_KEY', 'SCALE_KEY', 'HEIGHT_SCALE_KEY',
            'WIDTH_KEY', 'AFTER_SCALE_KEY', 'AFTER_HEIGHT_SCALE_KEY', 'OFFSET_KEY',
            'ROTATION_KEY', 'CORNER_OFFSET_LEFT_KEY', 'CORNER_OFFSET_RIGHT_KEY',
            'CAP_START_KEY', 'CAP_END_KEY', 'CAP_START_ANGLE_KEY', 'CAP_END_ANGLE_KEY',
            'CAP_START_CURVE_KEY', 'CAP_END_CURVE_KEY', 'CAP_START_CURVE_ON_KEY',
            'CAP_END_CURVE_ON_KEY', 'JOIN_KEY', 'BEVEL_ANGLE_KEY', 'MITER_LIMIT_KEY',
            'FOLD_ROUND_KEY', 'SHEAR_KEY', 'CORNER_ON_KEY', 'CORNER_KEY', 'CORNER_INNER_KEY',
            'CORNER_TENSION_KEY', 'CORNER_INNER_TENSION_KEY', 'CORNER_RATIO_KEY',
            'CORNER_INNER_RATIO_KEY', 'VIRTUAL_KEY', 'PATH_PROFILE_KEY', 'PROFILE_DATA_KEY',
            'CROSSING_HOLES_KEY', 'CURVE_KEY')
        self.calls = []
        self.namespace = {name: name for name in names}
        self.namespace.update({
            'CORNER_HANDLE_KEYS': ('handle-in', 'handle-out'),
            'ARC_KEYS': ('arc-outer', 'arc-inner'),
            'CAP_HANDLE_KEYS': {'left': 'cap-handle'},
            'CAP_TANGENT_KEYS': {(False, 'left'): 'tangent'},
            '_MISSING': object(),
            'enabled': lambda path: path.attributes.get('on'),
            'plain_fill': lambda path: path.attributes.get('filled'),
            'generated': lambda path: path.attributes.get('generated'),
            'path_nodes': lambda path: path.nodes,
            'virtual_nodes': lambda path, items=None: self.calls.append(path)})
        exec(compile(ast.Module(body=body, type_ignores=[]), str(PLUGIN), 'exec'),
             self.namespace)

    def _path(self, **extra):
        node = types.SimpleNamespace(userData={
            'SCALE_KEY': 80, 'OFFSET_KEY': 12, 'handle-out': (1, 2),
            'cap-handle': (3, 4), 'SHEAR_KEY': -6, 'kept': 1})
        attributes = {'on': True, 'STROKE_WIDTH_KEY': 14, 'CAP_START_KEY': 'vertical',
                      'tangent': 90, 'VIRTUAL_KEY': [{'id': 'a'}], 'PATH_PROFILE_KEY': 'p'}
        attributes.update(extra)
        return types.SimpleNamespace(attributes=attributes, nodes=[node], closed=False)

    def test_an_attribute_proxy_is_removed_by_its_owner(self):
        """Glyphs' attribute proxy ignores del, so the owner must be asked."""
        class Proxy(object):
            def __init__(self):
                self.data = {'STROKE_WIDTH_KEY': 14, 'kept': 1}
                self._owner = self
                self.removed = []

            def get(self, key, default=None):
                return self.data.get(key, default)

            def respondsToSelector_(self, selector):
                return selector == 'removeAttributeForKey:'

            def removeAttributeForKey_(self, key):
                self.removed.append(key)
                self.data.pop(key, None)

            def __delitem__(self, key):
                raise TypeError('del leaves the attribute in place')

        store = Proxy()
        self.namespace['_drop'](store, ['STROKE_WIDTH_KEY', 'missing'])
        self.assertEqual(store.removed, ['STROKE_WIDTH_KEY'])
        self.assertEqual(store.data, {'kept': 1})

    def test_one_group_leaves_the_others(self):
        clear = self.namespace['_clear_stroke_groups']
        path = self._path()
        clear([path], {'caps'})
        self.assertNotIn('CAP_START_KEY', path.attributes)
        self.assertNotIn('tangent', path.attributes)
        self.assertEqual(path.attributes['STROKE_WIDTH_KEY'], 14)
        self.assertEqual(path.attributes['VIRTUAL_KEY'], [{'id': 'a'}])
        self.assertEqual(path.nodes[0].userData['SCALE_KEY'], 80)
        self.assertIn('cap-handle', path.nodes[0].userData)
        clear([self._path()], {'outline'})
        # the first path still has its width; a fresh path loses only the handles
        fresh = self._path()
        clear([fresh], {'nodeWidth', 'outline'})
        self.assertEqual(fresh.attributes['STROKE_WIDTH_KEY'], 14)
        self.assertEqual(fresh.attributes['CAP_START_KEY'], 'vertical')
        self.assertNotIn('SCALE_KEY', fresh.nodes[0].userData)
        self.assertEqual(fresh.nodes[0].userData['OFFSET_KEY'], 12)
        path_width = self._path()
        clear([path_width], {'pathWidth'})
        self.assertNotIn('STROKE_WIDTH_KEY', path_width.attributes)
        self.assertEqual(path_width.nodes[0].userData['SCALE_KEY'], 80)

    def test_virtual_nodes_are_emptied_and_the_copy_is_refreshed(self):
        path = self._path()
        self.namespace['_clear_stroke_groups']([path], {'virtual'})
        self.assertEqual(path.attributes['VIRTUAL_KEY'], [])
        self.assertEqual(path.attributes['STROKE_WIDTH_KEY'], 14)
        self.assertEqual(self.calls, [path])

    def test_preview_can_be_put_back(self):
        path = self._path()
        snapshot = self.namespace['_reset_snapshot']([path])
        self.namespace['_clear_stroke_groups']([path], {'caps', 'shear', 'profile'})
        self.assertNotIn('CAP_START_KEY', path.attributes)
        self.assertNotIn('SHEAR_KEY', path.nodes[0].userData)
        self.namespace['_restore'](snapshot)
        self.assertEqual(path.attributes['CAP_START_KEY'], 'vertical')
        self.assertEqual(path.attributes['PATH_PROFILE_KEY'], 'p')
        self.assertEqual(path.nodes[0].userData['SHEAR_KEY'], -6)

    def test_only_strokes_on_this_layer_are_reset(self):
        stroke, filled = self._path(), self._path(on=False, filled=True)
        outline = self._path(generated=True)
        bare = types.SimpleNamespace(attributes={'on': False},
                                    nodes=[types.SimpleNamespace(userData={})])
        kept = self._path(on=False)
        layer = types.SimpleNamespace(paths=[stroke, filled, bare, outline])
        self.assertEqual(self.namespace['_reset_paths'](layer), [stroke, filled])
        self.assertEqual(self.namespace['_reset_paths'](
            types.SimpleNamespace(paths=[bare, kept])), [kept])
        self.assertEqual(self.namespace['_reset_paths'](None), [])

    def test_the_menu_opens_a_live_reset_for_this_master(self):
        source = PLUGIN.read_text()
        self.assertNotIn('group.resetItems', source)
        self.assertNotIn('resetSettingsFromInspector_', source)
        self.assertIn("'Reset Stroke Settings…', 'ストローク設定を戻す…'", source)
        self.assertIn("reset_title, 'resetSettings:', ''", source)
        self.assertIn('class VariableStrokeReset', source)
        self.assertIn('NSApp.runModalForWindow_', source)
        self.assertIn('self.w = Window((380, 460)', source)
        self.assertIn('def _ensure_window(self):', source)
        self.assertIn('stay as they are.', source)
        self.assertIn('このダイアログを閉じると元に戻ります。', source)
        self.assertIn('現在のマスターだけです。', source)
        self.assertIn("('caps', 'Cap shape', '線端の形'", source)
        self.assertIn("('virtual', 'Virtual nodes', '仮想ノード'", source)
        self.assertIn("('outline', 'Outline points', '輪郭ポイント'", source)
        self.assertIn("('pathWidth', 'Stroke width', '線の幅・高さ'", source)
        self.assertIn("('nodeWidth', 'Node percent', 'ノードの％'", source)

    def test_a_batch_uses_each_glyphs_current_master(self):
        module = ast.parse(PLUGIN.read_text())
        names = ('_same_glyph', '_layer_for_master', '_master_layers',
                 '_choose_reset_layers')
        body = [node for node in module.body if isinstance(node, ast.FunctionDef)
                and node.name in names]
        namespace = {}
        exec(compile(ast.Module(body=body, type_ignores=[]), str(PLUGIN), 'exec'),
             namespace)
        layers = namespace['_master_layers']
        choose = namespace['_choose_reset_layers']

        class Glyph(object):
            def __init__(self, name):
                self.name = name
                self.id = name
                self.layers = {'thin': name + '-thin', 'bold': name + '-bold'}

        one, two, three = Glyph('a'), Glyph('b'), Glyph('c')
        self.assertEqual(layers([one, two], 'thin'), ['a-thin', 'b-thin'])
        self.assertEqual(layers([one], 'bold'), ['a-bold'])
        one.layers = {}
        self.assertEqual(layers([one, two], 'thin'), ['b-thin'])
        # The font list, not the one glyph the caret is in.
        self.assertEqual(choose([one, two, three], ['caret'], 'caret',
                                lambda glyph: glyph.name + '-master', True),
                         ['a-master', 'b-master', 'c-master'])
        shown = [types.SimpleNamespace(parent=glyph) for glyph in (two, three)]
        # The edit view's text highlight, not a selection left in the font list.
        self.assertEqual(choose([one], shown, 'caret', lambda glyph: 'nope', False), shown)
        self.assertEqual(choose([], [], 'open-layer', lambda glyph: None, False), ['open-layer'])


class CompareStringHookTests(unittest.TestCase):
    """-[GSLayer compareString] runs for every layer of every interpolation."""

    def setUp(self):
        module = ast.parse(PLUGIN.read_text())
        functions = [node for node in module.body if isinstance(node, ast.FunctionDef)
                     and node.name in ('_stroke_suffix', '_hook_compare_string')]
        self.enabled_calls = []
        installed = {}

        def original(layer):
            return 'native'
        original.signature = b'@16@0:8'
        layer_class = types.SimpleNamespace(instanceMethodForSelector_=lambda name: original)

        def glyph_enabled(glyph):
            self.enabled_calls.append(glyph)
            return True

        self.namespace = {
            '_hooked_compare': [], '_STROKE_FONTS': {}, '_SUFFIXES': {},
            '_SUFFIX_CACHE_SIZE': 10, 'traceback': None,
            'glyph_enabled': glyph_enabled,
            'NSThread': types.SimpleNamespace(isMainThread=lambda: True),
            'objc': types.SimpleNamespace(
                lookUpClass=lambda name: layer_class,
                selector=lambda function, selector, signature: function,
                classAddMethod=lambda cls, name, method: installed.update({name: method})),
        }
        exec(compile(ast.fix_missing_locations(ast.Module(body=functions, type_ignores=[])),
                     str(PLUGIN), 'exec'), self.namespace)
        self.namespace['_hook_compare_string']()
        self.compare = installed[b'compareString']

    def test_touches_nothing_without_a_stroke_font(self):
        reads = []

        class Watched:
            def __getattr__(self, name):
                reads.append(name)
                return None

        self.namespace['_STROKE_FONTS'].update({1: False})
        self.assertEqual(self.compare(Watched()), 'native')
        self.assertEqual(reads, [])

    def test_alternate_layers_skip_the_glyph_lookup(self):
        self.namespace['_STROKE_FONTS'].update({1: True})
        smart_layer = types.SimpleNamespace(isMasterLayer=False, isSpecialLayer=False,
                                            parent=object())
        self.assertEqual(self.compare(smart_layer), 'native')
        self.assertEqual(self.enabled_calls, [])


class StrokeFontGateTests(unittest.TestCase):
    """The layer processor runs for every layer Glyphs prepares, smart component
    interpolations included."""

    def setUp(self):
        module = ast.parse(PLUGIN.read_text())
        functions = [node for node in module.body if isinstance(node, ast.FunctionDef)
                     and node.name in ('_strokes_possible', '_font_may_have_strokes',
                                       '_file_mentions_strokes', '_known_without_strokes')]
        classes = {node.name: node for node in module.body if isinstance(node, ast.ClassDef)}
        methods = [node for node in classes['VariableStrokeLayerProcessor'].body
                   if isinstance(node, ast.FunctionDef)
                   and node.name in ('processLayer_extraHandles_error_',
                                     'interpolateLayer_glyph_interpolation_error_')]
        methods += [node for node in classes['VariableStrokeTool'].body
                    if isinstance(node, ast.FunctionDef) and node.name == '_sync_export_filters']
        for node in methods:
            node.decorator_list = []
        self.prepared = []
        self.namespace = {
            '_STROKE_FONTS': {}, '_MAY_STROKE_FONTS': {}, '_PREPARE_SKIPPED': [],
            'GLYPH_KEY': 'glyph', 'objc': types.SimpleNamespace(pyobjc_id=id),
            'os': os, '_STROKE_KEY_PREFIX': b'com.codex.VariableStroke',
            'enabled': lambda path: path.get('stroke', False),
            '_prepare_skipped_strokes': self.prepared.append,
            '_ensure_export_filter': lambda font: None,
        }
        exec(compile(ast.fix_missing_locations(
            ast.Module(body=functions + methods, type_ignores=[])), str(PLUGIN), 'exec'),
            self.namespace)

    def font(self, glyph_key=None, stroke_path=False):
        layer = types.SimpleNamespace(paths=[{'stroke': stroke_path}])
        glyph = types.SimpleNamespace(userData={'glyph': glyph_key} if glyph_key is not None
                                      else {}, layers=[layer])
        return types.SimpleNamespace(glyphs=[glyph], filepath=None)

    def sync(self, *fonts):
        self.namespace['Glyphs'] = types.SimpleNamespace(fonts=list(fonts))
        owner = types.SimpleNamespace(_syncing_export=False, _font_has_strokes=lambda f: False)
        self.namespace['_sync_export_filters'](owner)

    def test_prepared_outline_balances_undo_even_on_failure(self):
        import contextlib
        bridge = PLUGIN.with_name('glyphs_bridge.py')
        guard = next(n for n in ast.parse(bridge.read_text()).body
                     if isinstance(n, ast.FunctionDef) and n.name == 'undo_disabled')
        self.namespace['contextlib'] = contextlib
        exec(compile(ast.Module(body=[guard], type_ignores=[]), str(bridge), 'exec'),
             self.namespace)
        ns = types.SimpleNamespace
        events = []
        manager = ns(disableUndoRegistration=lambda: events.append('disable'),
                     enableUndoRegistration=lambda: events.append('enable'))
        layer = ns(parent=ns(undoManager=lambda: manager), paths=[{}], userData={})
        owner = ns(_move_cache_for=lambda layer: None)

        def expand(*args, **kwargs):
            events.append('expand')
            if fail:
                raise RuntimeError('outline failure')

        self.namespace.update(
            _strokes_possible=lambda: True, _known_without_strokes=lambda g: False,
            NSThread=ns(isMainThread=lambda: True), PROFILE=ns(enabled=False),
            _glyph_state=lambda l: True, _master_for=lambda l: None,
            part_outline_cache=lambda l: None,
            layer_is_lowercase=lambda l: False, master_defaults=lambda *args: ns(),
            LAYER_ITALIC_KEY='italic', LAYER_NIB_ANGLE_KEY='angle',
            _is_instance=lambda l: False, expand_layer=expand,
            traceback=ns(format_exc=lambda: events.append('caught')), print=lambda msg: None)
        for fail in (False, True):
            events.clear()
            self.namespace['processLayer_extraHandles_error_'](owner, layer, None, None)
            self.assertEqual(events, ['disable', 'expand', 'enable'] +
                             (['caught'] if fail else []))

    def test_interpolation_guards_both_owners_only_on_main_thread(self):
        import contextlib
        ns = types.SimpleNamespace
        events = []
        glyph, parent = object(), object()

        @contextlib.contextmanager
        def guard(*owners):
            events.append(owners)
            try:
                yield
            finally:
                events.append('restore')

        self.namespace.update(
            _strokes_possible=lambda: True, _known_without_strokes=lambda g: False,
            NSThread=ns(isMainThread=lambda: main),
            PROFILE=ns(section=lambda name: contextlib.nullcontext()),
            undo_disabled=guard, interpolate_layer=lambda *a, **kw: events.append('write'))
        interpolate = self.namespace['interpolateLayer_glyph_interpolation_error_']
        for main in (True, False):
            events.clear()
            interpolate(None, ns(parent=parent, paths=[object()]), glyph, {}, None)
            self.assertEqual(events, [(glyph, parent), 'write', 'restore'] if main else ['write'])

    def test_component_only_interpolation_never_builds_an_outline(self):
        self.namespace.update(_strokes_possible=lambda: True,
                              _known_without_strokes=lambda glyph: False)
        self.assertEqual(self.namespace['interpolateLayer_glyph_interpolation_error_'](
            None, types.SimpleNamespace(paths=[]), object(), {}, None), (True, None))

    def test_migration_checks_skip_modern_nodes_and_preserve_old_data(self):
        module = ast.parse(PLUGIN.read_text())
        check = next(n for n in module.body if isinstance(n, ast.FunctionDef)
                     and n.name == '_migration_checks')
        self.namespace.update(GENERATED_KEY='generated', LEGACY_HAIRLINE_KEY='hairline',
                              LEGACY_KEYS=('legacy',), WIDTH_KEY='oldWidth',
                              STROKE_COMPONENTS_KEY='components')
        exec(compile(ast.Module(body=[check], type_ignores=[]), str(PLUGIN), 'exec'),
             self.namespace)
        checks = self.namespace['_migration_checks']
        with tempfile.TemporaryDirectory() as folder:
            source = Path(folder, 'font.glyphs')
            self.assertEqual(checks(source), (True, True, True))
            source.write_text('strokeWidth')
            self.assertEqual(checks(source), (False, False, False))
            source.write_text('oldWidth')
            self.assertEqual(checks(source), (False, True, False))
            package = Path(folder, 'font.glyphspackage', 'glyphs')
            package.mkdir(parents=True)
            (package / 'a.glyph').write_text('components')
            (package / 'b.glyph').write_text('legacy')
            self.assertEqual(checks(package.parent), (True, False, True))

    def test_processor_touches_nothing_without_a_stroke_font(self):
        reads = []

        class Watched:
            def __getattr__(self, name):
                reads.append(name)
                return None

        process = self.namespace['processLayer_extraHandles_error_']
        self.assertEqual(process(None, Watched(), None, None), (True, None))
        self.assertEqual(reads, [])
        self.assertEqual(self.namespace['_PREPARE_SKIPPED'], [True])

    def test_interpolation_touches_nothing_without_a_stroke_font(self):
        reads = []

        class Watched:
            def __getattr__(self, name):
                reads.append(name)
                return None

        interpolate = self.namespace['interpolateLayer_glyph_interpolation_error_']
        self.assertEqual(interpolate(None, Watched(), Watched(), Watched(), None), (True, None))
        self.assertEqual(reads, [])
        self.assertEqual(self.namespace['_PREPARE_SKIPPED'], [True])

    def test_a_scanned_font_without_strokes_is_skipped_beside_a_stroke_font(self):
        plain, strokes = self.font(), self.font(glyph_key=True)
        known = self.namespace['_known_without_strokes']
        glyph = lambda font: types.SimpleNamespace(parent=font)
        self.assertFalse(known(glyph(plain)))  # not scanned yet: unknown
        self.namespace['_font_may_have_strokes'](plain)
        self.namespace['_font_may_have_strokes'](strokes)
        self.assertTrue(self.namespace['_strokes_possible']())
        self.assertTrue(known(glyph(plain)))
        self.assertFalse(known(glyph(strokes)))
        self.assertFalse(known(None))
        self.namespace['_STROKE_FONTS'][id(plain)] = True  # a glyph switched ON
        self.assertFalse(known(glyph(plain)))

    def test_stroke_paths_without_the_glyph_key_count(self):
        may = self.namespace['_font_may_have_strokes']
        fonts = [self.font(), self.font(stroke_path=True), self.font(glyph_key=False)]
        self.assertEqual([may(font) for font in fonts], [False, True, True])
        self.assertTrue(self.namespace['_strokes_possible']())

    def test_a_saved_font_is_judged_by_its_file(self):
        may = self.namespace['_font_may_have_strokes']
        with tempfile.TemporaryDirectory() as folder:
            plain = Path(folder, 'plain.glyphs')
            plain.write_bytes(b'{\nglyphs = ();\n}')
            strokes = Path(folder, 'strokes.glyphspackage', 'glyphs')
            strokes.mkdir(parents=True)
            (strokes / 'a.glyph').write_bytes(b'"com.codex.VariableStroke.enabled" = 1;')
            # The file wins over the glyphs: they are not read at all.
            fonts = [types.SimpleNamespace(filepath=str(plain), glyphs=None),
                     types.SimpleNamespace(filepath=str(strokes.parent), glyphs=None),
                     types.SimpleNamespace(filepath=str(Path(folder, 'gone.glyphs')),
                                           glyphs=self.font(glyph_key=True).glyphs)]
            self.assertEqual([may(font) for font in fonts], [False, True, True])

    def test_a_stroke_font_opened_while_skipping_is_prepared_again(self):
        plain, strokes = self.font(), self.font(glyph_key=True)
        self.namespace['_PREPARE_SKIPPED'].append(True)
        self.sync(plain, strokes)
        self.assertEqual(self.prepared, [strokes])
        self.assertEqual(self.namespace['_PREPARE_SKIPPED'], [])
        self.sync(plain, strokes)  # scanned once, prepared once
        self.assertEqual(self.prepared, [strokes])

    def test_nothing_is_prepared_again_when_nothing_was_skipped(self):
        self.sync(self.font(glyph_key=True))
        self.assertEqual(self.prepared, [])


if __name__ == '__main__':
    unittest.main()

import json
import os
import tempfile
import unittest
from pathlib import Path

from openroad_agent.config import AgentError, Project, STAGES, file_hash
from openroad_agent.graph import Graph
from openroad_agent.native import NativeFlow, artifacts, verify_artifacts
from openroad_agent.process import run_process
from openroad_agent.relocation import layout_context
from tests.test_core import ROOT
from tests.test_relocation import relocation


@unittest.skipUnless(os.environ.get("OPENROAD_AGENT_NATIVE_TESTS") == "1", "Set OPENROAD_AGENT_NATIVE_TESTS=1 to run installed tools")
class NativeRelocationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory(prefix="relocation-native-", dir=ROOT / ".dv-platform")
        cls.state = Path(cls.temp.name)
        config = json.loads((ROOT / 'fixtures/counter/project.json').read_text())
        config['relocatable_macros'] = ['macro_alpha', 'macro_no_rot', 'macro_dont_touch', 'macro_power_bad']
        path = cls.state / 'project.json'
        path.write_text(json.dumps(config))
        cls.project = Project(ROOT, path)
        cls.graph = Graph(cls.state / 'truth.sqlite3')
        cls.project_id = cls.graph.register(cls.project, NativeFlow.tools(cls.project, cls.state))
        cls.flow = NativeFlow(cls.project, cls.graph, cls.project_id, cls.state, 'baseline')
        cls.flow.synthesize()
        for stage in STAGES:
            report = cls.flow.execute(stage, {})
            if not report['success']:
                raise AssertionError(Path(report['folder'], 'tool.log').read_text())
            cls.flow.accept(report)
        cls.baseline = cls.flow.finish('completed')
        cls.macros = cls.macro_fixture('macro-seed')

    @classmethod
    def tearDownClass(cls):
        cls.graph.close()
        cls.temp.cleanup()

    @classmethod
    def tool(cls, script, folder):
        path = folder / 'fixture.tcl'
        path.write_text(script)
        result = run_process(['rtk', 'proxy', str(cls.project.path(cls.project.data['runner'])),
                              'openroad', '-no_init', '-exit', str(path)], ROOT, folder / 'fixture.log', 60)
        if result['returncode'] != 0:
            raise AssertionError((folder / 'fixture.log').read_text())
        return result

    @classmethod
    def macro_fixture(cls, name, bad_power=False, blockage=False):
        folder = cls.state / name
        folder.mkdir()
        source = cls.baseline['checkpoints']['floorplan']
        q = lambda value: json.dumps(str(value))
        extra = '''
set power_master [odb::dbMaster_create $lib RELOCATION_POWER]
$power_master setType BLOCK
$power_master setWidth [expr {4 * $dbu}]
$power_master setHeight [expr {3 * $dbu}]
odb::dbMTerm_create $power_master VDD INOUT POWER
odb::dbMTerm_create $power_master VSS INOUT GROUND
$power_master setFrozen
set bad [odb::dbInst_create $block $power_master macro_power_bad]
$bad setLocation [expr {40 * $dbu}] [expr {15 * $dbu}]
$bad setPlacementStatus LOCKED
''' if bad_power else ''
        if blockage:
            extra += '''
odb::dbBlockage_create $block [expr {20 * $dbu}] [expr {15 * $dbu}] [expr {24 * $dbu}] [expr {20 * $dbu}]
'''
        script = f'''
read_liberty {q(cls.project.path(cls.project.data['platform']) / 'Nangate45_typ.lib')}
read_db {q(Path(source['folder']) / 'design.odb')}
read_sdc {q(Path(source['folder']) / 'design.sdc')}
set block [ord::get_db_block]
set dbu [$block getDbUnitsPerMicron]
set lib [lindex [[ord::get_db] getLibs] 0]
set master [odb::dbMaster_create $lib RELOCATION_BLOCK]
$master setType BLOCK
$master setWidth [expr {{4 * $dbu}}]
$master setHeight [expr {{3 * $dbu}}]
$master setSymmetryX
$master setSymmetryY
$master setSymmetryR90
$master setFrozen
foreach name {{macro_alpha macro_beta macro_fixed macro_dont_touch}} xy {{{{15 15}} {{30 30}} {{40 40}} {{30 15}}}} {{
  set inst [odb::dbInst_create $block $master $name]
  $inst setLocation [expr {{[lindex $xy 0] * $dbu}}] [expr {{[lindex $xy 1] * $dbu}}]
  $inst setPlacementStatus LOCKED
  $inst setHalo [expr {{$dbu / 2}}] [expr {{$dbu / 2}}] [expr {{$dbu / 2}}] [expr {{$dbu / 2}}] 0
}}
$inst setDoNotTouch true
set plain [odb::dbMaster_create $lib RELOCATION_NO_ROTATION]
$plain setType BLOCK
$plain setWidth [expr {{4 * $dbu}}]
$plain setHeight [expr {{3 * $dbu}}]
$plain setFrozen
set inst [odb::dbInst_create $block $plain macro_no_rot]
$inst setLocation [expr {{20 * $dbu}}] [expr {{40 * $dbu}}]
$inst setPlacementStatus LOCKED
{extra}
write_db {q(folder / 'design.odb')}
write_sdc {q(folder / 'design.sdc')}
source {q(ROOT / 'native/layout.tcl')}
set handle [open {q(folder / 'fixture-count.txt')} w]
puts $handle [llength [$block getInsts]]
close $handle
layout::catalog floorplan {q(folder)}
'''
        process = cls.tool(script, folder)
        metrics = {**source['metrics'], 'instances': int((folder / 'fixture-count.txt').read_text())}
        data = {key: value for key, value in source.items() if key != 'node_id'}
        data.update(folder=str(folder), metrics=metrics, process=process, artifacts=artifacts(folder),
                    reason='Synthetic physical macro fixture; not a functional macro or ASIC signoff result')
        node = cls.graph.put('stage_report', data)
        return {'node_id': node, **data}

    def trial(self, stage, source, spec):
        before = file_hash(Path(source['folder']) / 'design.odb')
        branch = self.flow.fork(stage, source)
        report = branch.execute(stage, {}, operation='relocate', relocation=spec)
        self.assertEqual(file_hash(Path(source['folder']) / 'design.odb'), before)
        verify_artifacts(source)
        return report

    def assert_success(self, report):
        self.assertTrue(report['success'], Path(report['folder'], 'tool.log').read_text())
        self.assertTrue(report['metrics']['complete'])
        verify_artifacts(report)

    def check_cell_move(self, stage):
        source = self.baseline['checkpoints'][stage]
        folder = self.state / f'free-cell-site-{stage}'
        folder.mkdir()
        q = lambda value: json.dumps(str(value))
        self.tool(f'''
read_liberty {q(self.project.path(self.project.data['platform']) / 'Nangate45_typ.lib')}
read_db {q(Path(source['folder']) / 'design.odb')}
source {q(ROOT / 'native/layout.tcl')}
set block [ord::get_db_block]
set core [$block getCoreArea]
set dbu [$block getDbUnitsPerMicron]
set site [[lindex [$block getRows] 0] getSite]
set found 0
foreach inst [$block getInsts] {{
  if {{![layout::movable $inst {stage}] || ![[$inst getMaster] isCore]}} {{continue}}
  set box [$inst getBBox]
  foreach count {{1 -1 2 -2 3 -3 4 -4 5 -5 8 -8}} {{
    set shift [expr {{$count * [$site getWidth]}}]
    set x [expr {{[$box xMin] + $shift}}]
    set right [expr {{[$box xMax] + $shift}}]
    if {{$x < [$core xMin] || $right > [$core xMax]}} {{continue}}
    set clear 1
    foreach other [$block getInsts] {{
      if {{$other eq $inst || ![$other isPlaced]}} {{continue}}
      set b [$other getBBox]
      if {{$x < [$b xMax] && $right > [$b xMin] && [$box yMin] < [$b yMax] && [$box yMax] > [$b yMin]}} {{set clear 0; break}}
    }}
    if {{$clear}} {{
      set handle [open {q(folder / 'target.tsv')} w]
      puts $handle [join [list [layout::hex [$inst getName]] [expr {{$x / double($dbu)}}] [expr {{[$box yMin] / double($dbu)}}] [$inst getOrient]] "\t"]
      close $handle
      set found 1
      break
    }}
  }}
  if {{$found}} {{break}}
}}
if {{!$found}} {{error "No free neighboring cell site for relocation regression"}}
''', folder)
        name, x, y, orientation = (folder / 'target.tsv').read_text().strip().split('\t')
        spec = relocation(bytes.fromhex(name).decode(), float(x), float(y), limit=5.5, orientation=orientation)
        first = self.trial(stage, source, spec)
        second = self.trial(stage, source, spec)
        self.assert_success(first)
        self.assert_success(second)
        self.assertEqual(first['metrics'], second['metrics'])
        self.assertEqual(file_hash(Path(first['folder']) / 'design.odb'), file_hash(Path(second['folder']) / 'design.odb'))
        self.assertEqual(first['relocation_result']['changed'], 1)
        self.assertNotEqual(first['relocation_result']['moves'][0]['before'], first['relocation_result']['moves'][0]['after'])
        self.assertEqual((Path(first['folder']) / 'design.sdc').read_text(), (Path(source['folder']) / 'design.sdc').read_text())

    def test_cell_move_is_real_repeatable_and_preserves_the_seed(self):
        self.check_cell_move('placement')

    def test_cts_data_cell_move_preserves_clocks_and_is_repeatable(self):
        self.check_cell_move('cts')

    def test_macro_translation_rotation_halo_and_power_grid_rebuild(self):
        spec = relocation('macro_alpha', 20, 15, limit=5, kind='macro', orientation='R90')
        report = self.trial('floorplan', self.macros, spec)
        self.assert_success(report)
        repeat = self.trial('floorplan', self.macros, spec)
        self.assert_success(repeat)
        self.assertEqual(file_hash(Path(report['folder']) / 'design.odb'), file_hash(Path(repeat['folder']) / 'design.odb'))
        self.assertEqual(report['relocation_result']['moves'][0]['after'], [20.0, 15.0, 'R90'])
        macro = next(item for item in layout_context(report)['instances'] if item['instance'] == 'macro_alpha')
        self.assertEqual((macro['width_um'], macro['height_um']), (3.0, 4.0))
        self.assertGreaterEqual(macro['halo_um'], 0.5)
        self.assertIn('PDN-', Path(report['folder'], 'tool.log').read_text())
        self.assertNotIn('setup_slack_ns', report['metrics'])

    def test_illegal_macro_moves_fail_without_mutating_the_seed(self):
        cases = [('overlap', relocation('macro_alpha', 30, 30, limit=20, kind='macro')),
                 ('halo', relocation('macro_alpha', 25.5, 30, limit=20, kind='macro')),
                 ('outside', relocation('macro_alpha', 0, 15, limit=20, kind='macro')),
                 ('scope', relocation('macro_alpha', 25, 15, limit=5, kind='macro')),
                 ('no_op', relocation('macro_alpha', 15, 15, kind='macro')),
                 ('off_grid', relocation('macro_alpha', 20.001, 15, limit=6, kind='macro')),
                 ('symmetry', relocation('macro_no_rot', 21, 40, kind='macro', orientation='R90')),
                 ('protected', relocation('macro_dont_touch', 31, 15, kind='macro'))]
        for label, spec in cases:
            with self.subTest(label=label):
                report = self.trial('floorplan', self.macros, spec)
                self.assertFalse(report['success'])
                self.assertIsNone(report['metrics'])
        with self.assertRaisesRegex(AgentError, 'relocatable_macros'):
            self.trial('floorplan', self.macros, relocation('macro_fixed', 41, 40, kind='macro'))

    def test_macro_with_missing_power_pin_geometry_is_rejected(self):
        source = self.macro_fixture('bad-power-seed', bad_power=True)
        report = self.trial('floorplan', source, relocation('macro_power_bad', 41, 15, kind='macro'))
        self.assertFalse(report['success'])
        self.assertIn('power terminal', Path(report['folder'], 'tool.log').read_text())

    def test_existing_placement_blockage_is_preserved_and_enforced(self):
        source = self.macro_fixture('blocked-seed', blockage=True)
        report = self.trial('floorplan', source, relocation('macro_alpha', 20, 15, kind='macro'))
        self.assertFalse(report['success'])
        self.assertIn('intersects placement blockage', Path(report['folder'], 'tool.log').read_text())

    def test_unknown_instance_and_tcl_text_cannot_execute_commands(self):
        sentinel = self.state / 'injected'
        name = f'u;[exec touch {sentinel}]'
        report = self.trial('placement', self.baseline['checkpoints']['placement'], relocation(name))
        self.assertFalse(report['success'])
        self.assertFalse(sentinel.exists())

    def test_cts_clock_connected_cell_is_protected(self):
        source = self.baseline['checkpoints']['cts']
        folder = self.state / 'clock-target'
        folder.mkdir()
        q = lambda value: json.dumps(str(value))
        self.tool(f'''
read_liberty {q(self.project.path(self.project.data['platform']) / 'Nangate45_typ.lib')}
read_db {q(Path(source['folder']) / 'design.odb')}
source {q(ROOT / 'native/layout.tcl')}
foreach inst [[ord::get_db_block] getInsts] {{
  if {{[layout::clock_connected $inst] && [[$inst getMaster] isCore]}} {{
    set box [$inst getBBox]
    set dbu [[ord::get_db_block] getDbUnitsPerMicron]
    set handle [open {q(folder / 'target.tsv')} w]
    puts $handle [join [list [layout::hex [$inst getName]] [expr {{[$box xMin] / double($dbu)}}] [expr {{[$box yMin] / double($dbu)}}] [$inst getOrient]] "\t"]
    close $handle
    break
  }}
}}
''', folder)
        name, x, y, orient = (folder / 'target.tsv').read_text().strip().split('\t')
        report = self.trial('cts', source, relocation(bytes.fromhex(name).decode(), float(x), float(y), orientation=orient))
        self.assertFalse(report['success'])
        self.assertIn('clock-connected', Path(report['folder'], 'tool.log').read_text())


if __name__ == '__main__':
    unittest.main()

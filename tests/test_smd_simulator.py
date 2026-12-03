import pathlib
import unittest

from statemachine_designer import smd_parser, smd_simulator

ROOT = pathlib.Path(__file__).resolve().parent.parent


class TestSmdSimulator(unittest.TestCase):
    def test_minimal_simulation(self):
        doc = smd_parser.parse((ROOT / 'examples' / 'Minimal.smd').read_text())
        sim = smd_simulator.SmdSimulator(doc)
        self.assertEqual(sim.current_state, 'Off')
        self.assertEqual(sim.available_events(), ['powerOn'])

        res = sim.step('powerOn')
        self.assertEqual(res.to_state, 'On')
        self.assertIn('onEntry', res.actions)

        res2 = sim.step('powerOff')
        self.assertEqual(res2.to_state, 'Off')
        self.assertIn('onExit', res2.actions)

    def test_mydevice_check_and_arm(self):
        doc = smd_parser.parse((ROOT / 'examples' / 'MyDevice.smd').read_text())
        sim = smd_simulator.SmdSimulator(doc)
        self.assertEqual(sim.current_state, 'NotReady')

        sim.step('check', {'isReady': True})
        self.assertEqual(sim.current_state, 'Ready_Idle')

        res = sim.step('transfer', {'isReady': True, 'canTransfer': True})
        self.assertEqual(res.to_state, 'Ready_WaitingTray')
        self.assertIn('^arm(transferTimeout)', res.actions)

    def test_guard_cycle_detected(self):
        smd_text = """{
          "$schema": "foundation-smd-5",
          "machine": "Cycle",
          "genopt": { "namespace": "n" },
          "initial": "A",
          "states": [
            { "name": "A", "events": [{ "event": "^entry", "action": "^check" }], "guards": [{ "guard": "go", "to": "B" }] },
            { "name": "B", "events": [{ "event": "^entry", "action": "^check" }], "guards": [{ "guard": "go", "to": "A" }] }
          ]
        }"""
        doc = smd_parser.parse(smd_text)
        sim = smd_simulator.SmdSimulator(doc)
        with self.assertRaises(smd_simulator.SimulationError):
            sim.step('check', {'go': True})


if __name__ == '__main__':
    unittest.main()

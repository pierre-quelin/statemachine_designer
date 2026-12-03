import json
import pathlib
import unittest

import jsonschema

from statemachine_designer import smd_mermaid, smd_parser

ROOT = pathlib.Path(__file__).resolve().parent.parent
SCHEMA = json.loads((ROOT / 'schemas' / 'foundation-smd-5.schema.json').read_text())


class TestSmdParser(unittest.TestCase):
    def test_valid_examples(self):
        for name in ('Minimal.smd', 'MyDevice.smd', 'GuardianAngel.smd'):
            text = (ROOT / 'examples' / name).read_text()
            jsonschema.validate(json.loads(text), SCHEMA)
            doc = smd_parser.parse(text)
            self.assertTrue(doc.machine)

    def test_errors_example_raises(self):
        text = (ROOT / 'examples' / 'Errors.smd').read_text()
        jsonschema.validate(json.loads(text), SCHEMA)
        with self.assertRaises(smd_parser.SmdError):
            smd_parser.parse(text)

    def test_arm_cancel_in_uml_actions(self):
        text = (ROOT / 'examples' / 'MyDevice.smd').read_text()
        doc = smd_parser.parse(text)
        sm = smd_parser.document_to_uml(doc)
        waiting = next(s for s in sm.region[0].subVertex if s.name == 'Ready')
        wt = next(s for s in waiting.region[0].subVertex if s.name == 'WaitingTray')
        self.assertIn('^arm(transferTimeout)', str(wt.entry))
        self.assertIn('^cancel(transferTimeout)', str(wt.exit))

    def test_entry_with_to_rejected_by_schema(self):
        invalid = {
            '$schema': 'foundation-smd-5',
            'machine': 'Bad',
            'genopt': {'namespace': 'n'},
            'initial': 'A',
            'states': [
                {
                    'name': 'A',
                    'events': [{'event': '^entry', 'to': 'A'}],
                }
            ],
        }
        with self.assertRaises(jsonschema.ValidationError):
            jsonschema.validate(invalid, SCHEMA)

    def test_mermaid_export(self):
        text = (ROOT / 'examples' / 'MyDevice.smd').read_text()
        mmd = smd_mermaid.emit_mermaid_from_smd_text(text)
        self.assertTrue(mmd.startswith('stateDiagram-v2\n'))
        self.assertIn('state Ready {', mmd)
        self.assertIn('^arm(transferTimeout)', mmd)
        self.assertNotIn('Trigger object at', mmd)


if __name__ == '__main__':
    unittest.main()

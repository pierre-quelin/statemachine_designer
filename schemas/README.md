**:gb: English** · [:fr: Français](README.fr.md)

# Foundation `.smd` JSON Schema

| File | Role |
|------|------|
| [`foundation-smd-5.schema.json`](foundation-smd-5.schema.json) | JSON Schema for `$schema: "foundation-smd-5"` designs |

## Source and license

The canonical schema is maintained in the Foundation repository, under
[`src/tools/design/statemachine/_schemas`](https://github.com/pierre-quelin/Foundation/tree/main/src/tools/design/statemachine/_schemas).

This repository includes a local copy for design-time validation. Keep it
synchronized with the Foundation version.

The schema is licensed under the MIT License, as declared by its
`SPDX-License-Identifier` in the schema file. This file-specific license does
not change the license of the rest of the Foundation project.

## Notes

- Instance documents use `"$schema": "foundation-smd-5"` as the Foundation format version identifier.
- The schema file's own `$schema` identifies the JSON Schema meta-schema (Draft 2020-12).
- The document root is a synthetic state group: it has `initial` and `states`, but is not a UML state. Composite states use `initial` to name one of their direct children; leaf states have no `initial`.
- Parallel regions are not part of this format.
- `SmdParser` performs semantic checks such as initial-child existence, known targets, check-phase sequencing, and timers; JSON Schema validates structure and keywords.

## Validation

```bash
pip install jsonschema
python -c "import json,jsonschema; jsonschema.validate(json.load(open('examples/MyDevice.smd')), json.load(open('schemas/foundation-smd-5.schema.json')))"
```

Statemachine Designer also validates designs against this schema during editing.

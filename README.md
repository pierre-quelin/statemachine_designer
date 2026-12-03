**:gb: English** · [:fr: Français](README.fr.md)

# Statemachine Designer

Statemachine Designer is a desktop tool that helps design and visualize state
machines for the [Foundation framework](https://github.com/pierre-quelin/Foundation).
It provides a graphical view of a state machine and lets you edit its design
description. The project repository is
[pierre-quelin/statemachine-designer](https://github.com/pierre-quelin/statemachine-designer).

## Design format and Foundation schema

The design is stored as JSON in a `.smd` file. Statemachine Designer is intended
to validate designs against the Foundation schema named
`foundation-smd-X.schema.json`, where `X` identifies the schema version. This
repository includes a local copy of the schema maintained in the
[Foundation repository](https://github.com/pierre-quelin/Foundation):
[`schemas/foundation-smd-5.schema.json`](schemas/foundation-smd-5.schema.json).

The `.smv` file stores diagram layout and view settings. Opening or saving a
design uses the matching `.smd` and `.smv` files.

## Import and export

- Import a compatible PlantUML state diagram (`.puml` or `.plantuml`) into a
  design.
- Export a design as PlantUML (`.puml`) or Mermaid (`.mmd`).
- Export the current diagram view as PDF, SVG, or PNG.
- Copy the diagram image (`Ctrl+C` or right-click) or Mermaid/PlantUML text to the clipboard.

Code generation is provided by Foundation's
[`statemachine_gen`](https://github.com/pierre-quelin/Foundation/tree/main/src/tools/statemachine_gen)
tool, not by Statemachine Designer.

## Installation and launch

Python 3.10 or later is required.

```sh
python3 -m venv .venv
source .venv/bin/activate
pip install -e .
python -m statemachine_designer
```

Alternatively, after installation, launch the application with:

```sh
statemachine-designer
```

## License

This project is licensed under the [MIT License](LICENSE).

[:gb: English](README.md) · **:fr: Français**

# Statemachine Designer

Statemachine Designer est un outil bureautique permettant de concevoir et visualiser des machines à états pour le [framework Foundation](https://github.com/pierre-quelin/Foundation).
Il offre une vue graphique de la machine à états et permet d'éditer sa description. Le dépôt du projet est [pierre-quelin/statemachine-designer](https://github.com/pierre-quelin/statemachine-designer).

## Format de conception et schéma Foundation

La conception est enregistrée au format JSON dans un fichier `.smd`. Statemachine Designer valide les conceptions à l'aide du schéma Foundation nommé `foundation-smd-X.schema.json`, où `X` identifie la version du schéma. Ce dépôt inclut une copie locale du schéma maintenu dans le [dépôt Foundation](https://github.com/pierre-quelin/Foundation) :
[`schemas/foundation-smd-5.schema.json`](schemas/foundation-smd-5.schema.json).

Le fichier `.smv` stocke la mise en page du diagramme et les paramètres d'affichage. L'ouverture ou l'enregistrement d'une conception utilise la paire de fichiers `.smd` et `.smv` correspondante.

## Import et export

- Importer un diagramme d'états PlantUML compatible (`.puml` ou `.plantuml`) dans une conception.
- Exporter une conception au format PlantUML (`.puml`) ou Mermaid (`.mmd`).
- Exporter la vue du diagramme actuelle en PDF, SVG ou PNG.
- Copier l'image du diagramme (`Ctrl+C` ou clic droit) ou le texte Mermaid/PlantUML dans le presse-papiers.

La génération de code est assurée par l'outil [`statemachine_gen`](https://github.com/pierre-quelin/Foundation/tree/main/src/tools/statemachine_gen) de Foundation, et non par Statemachine Designer.

## Installation et lancement

Python 3.10 ou supérieur est requis.

```sh
python3 -m venv .venv
source .venv/bin/activate
pip install -e .
python -m statemachine_designer
```

Après installation, vous pouvez également lancer l'application avec :

```sh
statemachine-designer
```

## Licence

Ce projet est sous licence [MIT](LICENSE).

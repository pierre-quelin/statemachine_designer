[:gb: English](README.md) · **:fr: Français**

# Schéma JSON `.smd` de Foundation

| Fichier | Rôle |
|---------|------|
| [`foundation-smd-5.schema.json`](foundation-smd-5.schema.json) | Schéma JSON pour les conceptions `$schema: "foundation-smd-5"` |

## Source et licence

Le schéma de référence est maintenu dans le dépôt Foundation, sous
[`src/tools/design/statemachine/_schemas`](https://github.com/pierre-quelin/Foundation/tree/main/src/tools/design/statemachine/_schemas).

Ce dépôt inclut une copie locale pour la validation lors de la conception. Gardez-la
synchronisée avec la version de Foundation.

Le schéma est sous licence MIT, comme indiqué par son
`SPDX-License-Identifier` dans le fichier de schéma. Cette licence spécifique à ce fichier
ne modifie pas la licence du reste du projet Foundation.

## Notes

- Les documents utilisent `"$schema": "foundation-smd-5"` comme identifiant de version du format Foundation.
- Le propre `$schema` du fichier de schéma identifie le méta-schéma JSON Schema (Draft 2020-12).
- La racine du document est un groupe d'états synthétique : elle possède `initial` et `states`, mais n'est pas un état UML. Les états composites utilisent `initial` pour nommer l'un de leurs enfants directs ; les états feuilles n'ont pas de champ `initial`.
- Les régions parallèles ne font pas partie de ce format.
- `SmdParser` effectue les vérifications sémantiques (existence de l'enfant initial, cibles connues, séquencement de la phase `^check`, timers) ; le schéma JSON valide la structure et les mots-clés.

## Validation

```bash
pip install jsonschema
python -c "import json,jsonschema; jsonschema.validate(json.load(open('examples/MyDevice.smd')), json.load(open('schemas/foundation-smd-5.schema.json')))"
```

Statemachine Designer valide également les conceptions avec ce schéma pendant l'édition.

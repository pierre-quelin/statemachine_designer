- [x] Reprendre la syntaxe des statemachine en particulier entry/exit et check ou ^check. Manque de cohérence.
Faire une rupture de compatibilité

    "events" et "guards" remplaceraient "transitions".
    entry et exit pourraient être des events particuliers.
    ^ serait utilisé comme caracère d'échappement pour les valeurs spécifiques (mots clés). ex. ^check ^handler ^entry ^exit
    "action" pour contenir plusieurs actiosn qui seraient séparées par un espace. ^handler et ^check pourraient ainsi être réalisés tous les deux.

    exmple:

    "events" : [
        { "event": "^entry", "action": "^handler" },  -> stateOnEntry()
        { "event": "^entry", "action": "^handler ^check" },  -> stateOnEntry() and after check
        { "event": "^exit", "action": "^handler" },  -> stateOnExit()
        { "event": "^exit", "action": "myHandler ^check" },  -> myHandler() and after check. A voir si réaliste de faire un check sur un exit mais à priori rien ne l'empèche.
        { "event": "eventName", "action": "^handler" },  -> stateOnEventName()
        { "event": "heartbeat", "action": "expliciteMethodeName" }, -> expliciteMethodeName()
        { "event": "heartbeat", "action": "^check" }, -> check all guards
        { "event": "heartbeat", "action": "^ĥandler ^check" }, -> stateOnHeartbeat() and after check all guards

        { "event": "trayPresent", "to": "Tray" }, -> Transition
        { "event": "blocked", "guard": "isBlocked", "to": "Jam", "action": "^handler" }, -> Transition si isBlocked==true vers Jam avec action stateOnBlocked()
    ],
    "guards" : [
        { "guard": "canTransfer", "to": "WaitingTray", "else": "NoTray" }
        { "guard": "!canTransfer", "to": "NoTray" }
        Comment mettre plusieurs guards ? && ? || ?
    ]



Clarifier
    Je ne vois pas à quoi sert "bound" / "async". A clarifier
    Le arm et le cancel ne sont pas représentés dans l'onglet vue
        "arm": ["transferTimeout"], A qui s'applique ce arm ?
    "cancel": ["transferTimeout"], A qui s'applique ce cancel ?
    Quelle différence entre "name" et "fires"
    Est-ce que l'on ne peut pas conserver la logique "action": "^check" sur entry et exit ?
    "entry": {"action": ["^handler ^check"], "arm": ["transferTimeout"]},
    "exit": {"action": ["^handler"], "cancel": ["transferTimeout", "anotherTimeout"]},

- [ ] Faire le point sur la notation de la réévalution des conditions ^check. Est-ce dans la norme ?
- [ ] Voir si Qt via QLayout ne permet pas de positionner les éléments au mieux. En particulier séparer les transitions et ne pas superposer des textes.
- [ ] L'historique des fichiers ouverts présente n'importe quoi
- [x] Reprendre la saisie des couleurs

Dans Foundation
- [ ] Le fichier foundation-smd-5.schema.json doit être géré par Foundation et sa copie du Designer doit rester synchronisée
- [ ] Voir si statemachine_designer peut être intégré à la foundation comme statemachine_generator
  Clarifier les problèmes de licences en particulier avec le fichier partagé foundation-smd-5.schema.json

## Validation du pilote C++
- [ ] Décider si le Designer doit valider le fichier `{machine}_mh.cpp` associé au `.smd`. Foundation ne lance actuellement cette validation que si le fichier existe; définir le comportement attendu s'il est absent et le moment où afficher les erreurs.
- [ ] Si cette validation est retenue, comparer la liste des méthodes requises avec `SmdPilotValidator` : handlers d'entrée/sortie des états et composites, chaque prédicat référencé par les expressions de garde (`bool`), handlers d'action des transitions et callbacks de timers (`void`). Vérifier aussi la déduplication et les cas où un nom est utilisé comme garde et handler.
- [ ] Ne pas recopier sans vérification la recherche textuelle de Foundation (`"bool Class::method"` / `"void Class::method"`). Elle peut accepter un commentaire, une déclaration sans définition ou un nom de méthode préfixe, et dépend de la mise en forme. Définir les formes C++ supportées ou choisir une validation plus fiable.
- [ ] Ajouter des tests couvrant méthodes manquantes, types de retour incorrects, signatures formatées différemment, commentaires/déclarations seuls, noms proches, méthodes répétées et fichier pilote absent.

## Validation dynamique & traces C++
- [ ] Phase 1 — Moteur de simulation Python (`smd_simulator.py`) : initialisation sur `initial`, évaluation des gardes (`!`, `&&`, `||`), `step(event, guards)` avec détection de boucle sur `guards`, et tests unitaires.
- [ ] Phase 2 — Mode « Simuler » dans l'interface : surbrillance de l'état actif, déclenchement des événements disponibles, cases à cocher pour les gardes, historique des pas.
- [ ] Phase 3 — Rejeu de traces C++ (Foundation `genopt.trace`) : format JSON Lines, lecteur pas à pas sur le diagramme et vérification de conformité avec le `.smd`.

## Parité SMD5 avec le générateur Foundation
- [ ] Corriger la double inversion des gardes négatives dans `SmdSimulator._find_event_transition` et ajouter un test pour `!guard`.
- [ ] Après une transition directe vers un état dont l'entrée déclenche `^check`, lancer automatiquement la chaîne de gardes, comme le fait le code C++ généré; couvrir aussi les entrées dans des composites si applicable.
- [x] Harmoniser l'évaluation des expressions de garde : le générateur Foundation conserve l'ordre gauche-droite et le court-circuit de `&&` / `||`, vérifiés par des tests d'exécution.
- [ ] Ajouter au générateur Foundation une protection contre les cycles de transitions de complétion, ou documenter une limite commune avec le simulateur qui les détecte déjà.
- [ ] Corriger l'expansion des transitions de bord des composites imbriqués : `_expand_composite_border_transitions` ne considère que les états feuilles enfants directs et peut ne pas trouver les feuilles descendantes.
- [ ] Clarifier et aligner la prise en charge des actions timer : l'aide indique que `^arm` / `^cancel` sont utilisables partout dans `action`, mais le parseur ne les applique qu'aux événements `^entry` / `^exit`. Soit les prendre en charge sur toutes les actions permises, soit restreindre le schéma et l'aide.
- [ ] Mettre à jour `smd_plantuml.py` et ses tests pour SMD5 : le module documente encore SMD4. Vérifier l'import/export PlantUML et décider si cet export reste spécifique au Designer ou doit correspondre à celui de Foundation.

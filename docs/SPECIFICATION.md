# cli-agentic-society — Spécification logicielle CAS v0.1

**Type :** cahier des charges exécutable par un agent de développement (Claude Code, Kiro ou équivalent)  
**Projet :** Distributed Cognitive Society (DCS) / Cognitive Architecture Search (CAS)  
**Date :** 27 décembre 2026  
**Dépôt cible :** `Sam9682/cli-agentic-society`  
**Statut :** proposition de développement ; architecture et contrats internes à implémenter.

---

## 0. Mission du LLM coding

Tu es l'ingénieur chargé de créer un laboratoire expérimental CAS, sous forme d'un projet Git autonome nommé `cli-agentic-society`. Tu dois livrer du code fonctionnel, documenté, testé et reproductible, et non une simple maquette.

Le laboratoire doit composer des sociétés d'agents, exécuter leurs agents via les infrastructures existantes, installer leurs skills, mesurer objectivement leurs activités et leurs résultats, puis rechercher automatiquement des organisations plus efficaces.

**Réutiliser impérativement les deux projets suivants :**

- `https://github.com/Sam9682/cli-agent-orchestrator` (CAO) : lancement, cycle de vie, profils, skills, communication et orchestration des agents selon les capacités effectivement disponibles.
- `https://github.com/Sam9682/agentic-ai-plateform` (AAP ; conserver exactement cette orthographe) : plateforme de gestion/exécution des agents, intégration MCP, gouvernance, observabilité et services existants selon les capacités réellement disponibles.

Le modèle d'intégration visé est **CAS décide, CAO orchestre, AAP fournit les services de plateforme**. Lorsque AAP encapsule déjà CAO, appeler ce chemin existant plutôt que lancer une seconde session CAO en parallèle.

Ne pas réimplémenter une plateforme d'agents, un serveur d'authentification, un système de permissions, un runtime LLM ou une couche d'observabilité complète si la fonctionnalité est déjà exposée par CAO/AAP. CAS apporte exclusivement la recherche d'architectures, le protocole expérimental, les politiques cognitives, l'instrumentation spécifique aux expériences et leur restitution.

### Règles d'exécution pour le développeur

1. Inspecter le répertoire courant, les règles locales (`AGENTS.md`, etc.) et les deux dépôts réels avant toute implémentation d'intégration.
2. Créer `cli-agentic-society/` comme dépôt distinct si nécessaire ; ne pas écraser un projet existant. Initialiser Git localement si nécessaire. Ne pas créer/pousser de dépôt distant ni modifier les projets amont sans autorisation explicite.
3. Produire un plan, puis implémenter par incréments testables. Ne pas s'arrêter au plan.
4. Ne jamais inventer de commandes, noms de skills, schémas d'authentification, champs de télémétrie ou endpoints amont. Les interfaces indiquées dans ce document sont des **interfaces CAS à créer**, pas des déclarations sur l'existence d'API amont.
5. En cas d'absence d'accès aux dépôts, produire le noyau testable avec adaptateurs factices clairement identifiés, consigner le blocage, et ne pas déclarer l'intégration réelle terminée. Aucun fallback silencieux vers le mode factice.
6. À chaque étape, exécuter les tests, expliquer les hypothèses et consigner les problèmes ouverts. À la fin, fournir les commandes de démarrage réellement vérifiées.

---

## 1. Objectifs et périmètre

### 1.1 Hypothèse

À modèle et budget de calcul comparables, une organisation cognitive composée de plusieurs processus LLM ou déterministes peut offrir un meilleur compromis réussite/coût/latence qu'un LLM isolé ou qu'une architecture conçue manuellement.

CAS explore les graphes d'agents, rôles, skills, mémoires, règles de communication et allocation de crédits. Il ne modifie pas les poids des modèles. Les LLM peuvent être identiques pour tous les agents ; la variable expérimentale principale est leur organisation.

### 1.2 Fonctionnalités obligatoires (MUST)

- Déclarer et versionner des architectures cognitives en YAML/JSON.
- Définir des rôles et skills réutilisables conformes aux formats CAO effectivement supportés.
- Exécuter un graphe de résolution via les agents CAO/AAP, en parallèle ou en séquence, sous budget strict.
- Collecter les événements d'activité, les consommations mesurées, les décisions de routage, les messages métadonnés et les résultats.
- Évaluer les sorties par un évaluateur indépendant des agents.
- Comparer des architectures à tâches, modèles, outils, limites et graines comparables.
- Découvrir de nouveaux graphes par recherche aléatoire et évolutionnaire.
- Disposer d'une CLI opérateur, d'un mode test hors ligne, d'une restitution HTML/CSV/JSON et d'un export de télémétrie vers AAP quand supporté.
- Réexécuter une expérience à partir d'un manifeste immuable, avec traçabilité des versions et des aléas.

### 1.3 Hors périmètre v0.1

Entraînement ou fine-tuning de modèles ; conscience artificielle ; auto-modification de l'orchestrateur ; agents autonomes en production ; accès non contrôlé à Internet ; clonage automatique de code amont ; application SaaS multi-tenant complète ; nouvelle authentification ; exécution de code produit par le méta-agent de recherche.

---

## 2. Phase 0 — Audit d'intégration obligatoire

### 2.1 Découverte

Chercher d'abord des clones locaux des deux projets (répertoires frères configurables), sinon utiliser les URL officielles du compte Sam9682 pour obtenir des copies de lecture, si autorisé et disponible.

Lire leurs README, AGENTS.md, exemples, manifestes, schémas, tests, documentation MCP, code de lancement d'agents et exports de logs. Examiner notamment, si présent dans la branche installée, `agent-plugin/cao/skills/` ainsi que les mécanismes de runtime et de gouvernance de AAP. Le dépôt upstream awslabs n'est pas la source de vérité pour le fork Sam9682.

Produire `docs/integration-audit.md` avec, pour chaque capacité :

| Capacité | Source de vérité à relever |
|---|---|
| Lancer / arrêter / annuler un agent | Commande, méthode HTTP/MCP ou appel de bibliothèque réellement exposé, schéma, version |
| Attendre et obtenir une sortie | État terminal, résultat structuré ou export fiable, erreurs, timeout |
| Affecter un rôle et ses skills | Formats, installation, résolution de noms, versions, activation |
| Communication | Transport, adressage, corrélation, limites et contrôle de topologie |
| Modèle et paramètres | Identification du modèle, backend, température, seed, limites ; capacité réelle de fixation |
| Télémétrie | Source des événements, token usage, timestamps, identifiants, appels d'outils, coût, export |
| Gouvernance AAP | Authentification, autorisations, quotas, isolation, politique des outils, statut runtime |
| Persistance et observabilité | API, exports, logs ou métriques déjà exposés ; réutilisation sans double comptage |
| Dépendances | Commit SHA, tags, licences applicables, prérequis système et tests d'intégration |

Pour chaque ligne indiquer : **vérifié / partiel / indisponible**, chemin de fichier ou documentation, commande de validation et stratégie retenue. Ne pas afficher de secrets. Documenter tout écart avec la présente spécification et sélectionner l'adaptateur le plus étroit.

### 2.2 Décision d'intégration

- Si AAP expose un service de lancement basé sur CAO, CAS appelle AAP pour la création de session puis CAO/AAP pour suivre le même identifiant.
- Si AAP ne fournit pas ce service, CAS lance les agents via CAO et utilise AAP pour les capacités vérifiées de gouvernance, suivi et services d'outils.
- Un seul composant est propriétaire du cycle de vie d'une session physique ; stocker la correspondance `cas_agent_id -> external_session_id`.
- En mode réel strict, si les mécanismes nécessaires de sécurité, livraison du résultat ou annulation ne sont pas vérifiables, refuser l'expérience et expliquer pourquoi.
- Si une fonctionnalité d'observabilité manque, ajouter un collecteur CAS local minimal ou solliciter un patch amont séparé. Ne pas modifier les dépôts amont automatiquement. Une estimation ne doit jamais apparaître comme une mesure réelle.

**Gate G0 :** compte rendu de l'audit, choix des adaptateurs et smoke test documenté (ou état BLOCKED explicite). Les travaux du noyau peuvent continuer hors ligne.

---

## 3. Architecture cible

```mermaid
flowchart TD
    U[Opérateur CLI] --> E[CAS Experiment Manager]
    E --> R[Registry: architectures / skills / tâches]
    E --> S[CAS Search Engine]
    S --> R
    E --> G[Graph Runner / Scheduler]
    R --> G
    G --> B[Budget & Policy Controller]
    B --> A[CAS Runtime Adapter]
    A --> C[CLI Agent Orchestrator]
    A --> P[Agentic AI Plateform]
    P -. chemin existant si disponible .-> C
    C --> W1[Agent solveur]
    C --> W2[Agent critique]
    C --> W3[Agent spécialiste]
    G --> M[State / Message / Memory Services]
    A --> T[Telemetry Collector]
    G --> T
    G --> O[Sortie candidate]
    O --> V[Évaluateur indépendant]
    V --> T
    T --> D[CAS Store / exports]
    D --> S
    D --> H[Rapport comparatif / dashboard]
    T -. export vérifié .-> P
```

Le diagramme est logique : les liens CAO/AAP sont à confirmer par G0. Le runner n'accède jamais aux réponses cachées. L'évaluateur n'appelle jamais les agents en leur révélant les verdicts cachés.

### 3.1 Composants CAS

| Composant | Responsabilité |
|---|---|
| ExperimentManager | Manifeste, reprise, sélection des tâches, exécution, statut final |
| ArchitectureRegistry | Validation, hash canonique, héritage, versionnement, lineage |
| SkillRegistry | Catalogue versionné, compilation/adaptation vers le format CAO, dépendances |
| CognitiveGraphRunner | États, edges, conditions, routage, déclenchements et agrégation |
| BudgetController | Réservation atomique, quotas, arrêt, redistribution bornée |
| RuntimeAdapter | Façade unifiée sur CAO/AAP ; implémentation réelle ou Mock explicitement choisi |
| CoordinationPolicies | Chaîne, vote, hiérarchie, stigmergie, tableau noir, marché, récursion |
| MemoryStore | État expérimental cloisonné ; utilise une mémoire amont vérifiée si compatible |
| Evaluator | Validation déterministe, tests cachés dans un processus isolé |
| TelemetryCollector | Normalisation, déduplication, horodatage, provenance et export |
| SearchEngine | Génération, mutations, Pareto, historique et sélection |
| ReportBuilder | Comparaisons, incertitude, activité agent par agent, coûts, graphiques |

### 3.2 Stack proposée

- Python 3.11+ ; utiliser un environnement virtuel et un fichier verrouillé des dépendances.
- Pydantic pour modèles et JSON Schema ; PyYAML pour lecture sûre ; Typer ou argparse pour CLI.
- SQLite par défaut, transactions et migrations versionnées ; abstraire la persistance pour PostgreSQL ultérieur. Un writer logique pour limiter la contention. JSONL append-only pour événements ; SQLite pour indexation et agrégats.
- Asyncio avec sémaphores et backpressure ; ne pas créer une boucle de concurrence non bornée.
- Pytest, ruff, mypy (ou équivalent) ; processus isolés pour évaluateurs. Dashboard HTML statique autonome, option service local ultérieur.
- Prometheus/Grafana et OpenTelemetry seulement si compatible avec AAP ou utile ; réutiliser ses collecteurs existants. Docker ou Podman pour sandbox ; ne pas imposer Kubernetes.
- Linux/macOS (selon prérequis CAO), conteneur Linux documenté. Ne jamais inclure de clés ou modèles lourds dans Git.

Ces choix sont proposés ; privilégier les dépendances et conventions compatibles avec les deux dépôts existants.

### 3.3 Arborescence à livrer

```text
cli-agentic-society/
├── README.md
├── AGENTS.md
├── SPECIFICATION.md
├── pyproject.toml
├── .env.example
├── .gitignore
├── config/
│   ├── local.example.yaml
│   └── policies/strict.yaml
├── experiments/
│   ├── smoke.yaml
│   ├── cas_pilot.yaml
│   └── ablations.yaml
├── benchmarks/
│   ├── logic/
│   ├── python/
│   ├── planning/
│   └── manifests/
├── src/cli_agentic_society/
│   ├── cli.py
│   ├── config.py
│   ├── domain/
│   ├── registry/
│   ├── runtime/{base,cao,aap,mock}.py
│   ├── engine/{runner,scheduler,budget}.py
│   ├── coordination/
│   ├── memory/
│   ├── telemetry/
│   ├── evaluator/
│   ├── search/
│   ├── reports/
│   ├── storage/
│   └── data/                  # packaged: {skills,architectures,schemas,benchmarks,
│                              #   experiments,config}/ et integration-audit.yaml
├── migrations/
├── tests/{unit,contract,integration,e2e}/
├── scripts/
├── docs/{integration-audit,architecture,operations}.md   # audit machine-lisible: src/cli_agentic_society/data/integration-audit.yaml
├── .github/workflows/ci.yml
└── runs/                      # ignoré par Git
```

Les fichiers `SKILL.md` constituent le catalogue source CAS ; le mécanisme d'installation vers CAO doit être découvert. Ne pas supposer que le format indiqué ici est directement accepté par toutes les versions.

---

## 4. Contrats de données CAS

Versionner les schémas avec `schema_version: 1`. Tous les identifiants sont opaques (UUID ou hash), toutes les dates UTC ISO 8601, toutes les durées en ms, coûts en unité monétaire explicitée. Les noms ci-dessous ne sont pas des API CAO/AAP.

### 4.1 Architecture déclarative

Exemple de manifeste interne à implémenter (A3). Les références à modèles, skills et outils doivent être résolues et validées avant lancement.

```yaml
schema_version: 1
id: a3_pipeline
version: "0.1.0"
family: pipeline
description: Planification, résolution et critique
model_ref: baseline-model
entrypoints: [plan]
outputs: [final]
limits:
  max_nodes: 8
  max_steps: 12
  max_revision_rounds: 3
  total_tokens: 8000
  max_llm_calls: 12
  timeout_ms: 120000
  max_parallel_agents: 2
memory:
  kind: session
  scope: task_run
nodes:
  - id: plan
    kind: agent
    role: planner
    skills: [planner]
    max_output_tokens: 400
  - id: solve
    kind: agent
    role: solver
    skills: [solver]
    max_output_tokens: 1000
  - id: review
    kind: agent
    role: critic
    skills: [critic]
    max_output_tokens: 400
  - id: final
    kind: agent
    role: aggregator
    skills: [aggregator]
    max_output_tokens: 600
edges:
  - {from: plan, to: solve, event: completed}
  - {from: solve, to: review, event: completed}
  - {from: review, to: final, event: completed}
coordination:
  kind: sequential
  termination: output_ready
```

Implémenter en plus les types de nœud `deterministic`, `memory`, `router`. Chaque type utilise un registre de fonctions internes autorisées. Les conditions sont un AST restreint (opérateurs autorisés, champs typés), jamais `eval` Python ni commande shell.

Validation : unicité, edges valides, accessibilité entrée/sortie, rôle/skill/version connus, budget positif, ordre d'activation documenté, cycles seulement bornés avec compteur d'itération, limite de profondeur, type des messages, et politiques d'outils compatibles. Les limites d'un candidat ne peuvent excéder celles de l'expérience.

### 4.2 Skills et profils

Exemple de contenu source CAS, à adapter au format CAO vérifié :

```markdown
---
name: solver
description: Résoudre une tâche en respectant le contrat de sortie et le budget.
version: "0.1.0"
---

# Mission

Proposer une solution vérifiable. Utiliser seulement les outils autorisés.
Lire l'entrée structurée et les messages autorisés. Ne pas déléguer hors des edges.
Si la tâche est impossible dans le budget, retourner un statut explicite.

# Sortie

Un objet JSON conforme au schéma de résultat transmis par CAS.
```

Catalogue de rôles :

| Skill / rôle | Entrée / sortie attendue | Politique |
|---|---|---|
| planner | tâche → plan de sous-problèmes | Aucun effet externe |
| solver | tâche, plan → proposition + références | Outils explicitement autorisés |
| critic | proposition → défauts structurés, demandes ciblées | Ne juge pas le score benchmark |
| verifier | proposition → contrôles publics et preuves | Tests publics uniquement |
| aggregator | propositions → résultat final unique | Sélection/vote selon politique |
| explorer | tâche et état local → nouvelle piste | Aucun accès à d'autres runs |
| pheromone | pistes et feedback public → signaux bornés | Mise à jour calculée côté CAS |
| meta-designer | archive de recherche → patch JSON déclaré | Aucune exécution de code |

Pour chaque skill, stocker le hash du contenu, sa version, rôles compatibles, schémas I/O, outils/permissions et commit source. Générer les profils/configs CAO dans un répertoire d'exécution dédié via le mécanisme officiel vérifié. Empêcher les collisions et les installations globales non nécessaires. Les skills donnent des instructions ; **leurs règles ne remplacent pas la politique appliquée par le runtime**.

### 4.3 Contrat d'exécution et messages

```python
# Interfaces de CAS à implémenter, signatures indicatives.
class RuntimeAdapter(Protocol):
    async def preflight(self, requirements: "RunRequirements") -> "Capabilities": ...
    async def prepare_skill(self, skill: "SkillSpec") -> "SkillHandle": ...
    async def launch(self, request: "AgentRequest") -> "AgentHandle": ...
    async def send(self, handle: "AgentHandle", message: "AgentMessage") -> None: ...
    async def wait(self, handle: "AgentHandle", timeout_ms: int) -> "AgentResult": ...
    async def cancel(self, handle: "AgentHandle", reason: str) -> None: ...
    async def reconcile(self, handle: "AgentHandle") -> "ExternalState": ...
    def events(self, handle: "AgentHandle") -> "AsyncIterator[RuntimeEvent]": ...
```

Mettre dans `AgentRequest` : experiment_id, run_id, node_id, agent_id, attempt_id, idempotency_key, profil/skill versionné, model_ref, tâche publique, contexte autorisé, tool_policy et budget réservé. Le runner appelle launch une seule fois par tentative. Si l'amont n'offre pas l'idempotence, journaliser l'intention avant lancement et réconcilier les sessions incertaines avant retry.

`AgentMessage` : message_id, sender, recipient, run_id, edge_id, sequence, type, payload, created_at, taille et hash. Ne jamais autoriser un agent à usurper son identité ou adresser un autre run. Couper les messages qui excèdent le budget après refus explicite, sans troncature silencieuse.

`AgentResult` : statut, output structuré, artifact_refs, external_session_id, usage (nullable si indisponible), provenance, erreur typée. Ne pas interpréter arbitrairement le texte d'un terminal comme une réponse finale ; exploiter le canal ou contrat fiable supporté. Si besoin, définir un artefact de sortie JSON contrôlé dans le sandbox.

États d'agent : `pending -> reserved -> launched -> running -> completed | failed | timed_out | cancelled`. États d'expérience : `draft -> validated -> running -> completed | failed | cancelled | blocked`. Transitions atomiques, événements de transition et nettoyage garantis. Reprise : ne relancer que les runs sûrs ; adoption/annulation des sessions externes résiduelles après réconciliation.

---

## 5. Politiques d'organisation cognitive

Toutes les variantes utilisent les mêmes contrats, runner, modèles et permissions. Une politique transforme un état public en décisions de lancement, routage, allocation, agrégation et arrêt. Ces décisions sont tracées avant application et validées par le contrôleur.

| ID | Famille | Fonctionnement et comportement observable |
|---|---|---|
| A0 | LLM isolé | Un solveur, une sortie ; plafond minimal ou palier commun |
| A1 | LLM avec révision | Agent unique avec phases plan/révision/validation, même enveloppe que CAS |
| A2 | Ensemble | N solveurs indépendants, agrégation déterministe ou agent sous budget ; N borné |
| A3 | Pipeline | Plan → solveur → critique → agrégateur |
| A4 | Société hiérarchique | Superviseur choisit sous-tâches et spécialistes dans catalogue borné |
| A5 | Essaim / stigmergie | Explorateurs locaux, pistes et phéromones numériques avec évaporation |
| A6 | Mycélium / tableau noir | Registre partagé avec publications typées, lecture sélective par pertinence, liens renforcés |
| A7 | Marché cognitif | Candidats soumettent des demandes de crédits, allocation selon valeur marginale publique |
| A8 | Fractale | Décomposition récursive contrôlée, fusion des résultats ; profondeur et largeur bornées |
| A9 | CAS évolutif | Graphe candidat généré par mutations valides des architectures précédentes |

### 5.1 Phéromones numériques (A5)

État : `trail_id, parent_id, hypothesis_hash, evidence_refs, strength, last_epoch, status, allocated_credits`. Les agents proposent des hypothèses ; la politique CAS applique le renforcement, sur des signaux vérifiables accessibles à tous les candidats de cette tâche (ex. tests publics, contraintes satisfaites), jamais sur le score caché.

À chaque époque discrète :

```text
strength_i(t+1) = clip((1-rho) * strength_i(t) + alpha * public_reward_i, 0, max_strength)
weight_i = epsilon + strength_i(t+1)
allocation_i = distribute(remaining_credits, weight_i, per_trail_cap)
```

Paramètres par défaut proposés : rho=0,15 ; alpha=1 ; epsilon=0,1 ; récompense normalisée [0,1]. L'allocation conserve une petite part d'exploration, respecte le minimum/maximum par piste et ne crée jamais de crédits. Si aucune récompense publique fiable, allouer uniformément et le signaler. Les déclarations de confiance des agents ne constituent pas une preuve.

Événements : trail_created, trail_reinforced, pheromone_decayed, credits_allocated, trail_pruned. Expériences d'ablation : allocation uniforme, sans évaporation, sans mémoire partagée. Toutes à plafond identique.

### 5.2 Autres politiques expérimentales

- **A6 :** éléments de mémoire typés, TTL, provenance, score public, lectures tracées ; sélectionner selon pertinence déterministe configurable ; éviter la pollution entre tasks et architectures.
- **A7 :** offres structurées (demande, bénéfice estimé, preuve), crédits fictifs seulement ; règle d'allocation bornée et auditée. Aucune dépense financière réelle par les agents.
- **A8 :** subdivision en sous-tâches ; compteur global de nœuds exécutés et profondeur maximale par run ; le runner recompose les résultats.
- Toute communication directe via CAO doit être contrôlable pour respecter le graphe. Sinon interdire ce canal aux profils expérimentaux et utiliser la boîte aux lettres contrôlée CAS, via le transport amont vérifié.

---

## 6. Budget, gouvernance et sécurité

### 6.1 Budget global par run

Le budget couvre tout appel LLM facturable : superviseur, workers, critique, vérification LLM, agrégateur, messages répétés en contexte, retries. Réserver avant l'appel ; réconcilier avec l'usage observé ou la borne réservée. Ne pas consommer deux fois l'usage d'une même request.

Contabiliser séparément tokens input, output, cached, éventuels tokens de raisonnement facturés selon le contrat fournisseur, appels d'outils, GPU-ms si disponible, temps mur, coût réel et coût estimé. Ne pas additionner des champs imbriqués (ex. cached déjà inclus dans input). Les tokens de messages transmis hors LLM sont un indicateur distinct.

Pour une CLI agente qui peut faire plusieurs appels internes, la simple limite des lancements CAO n'est pas un vrai plafond d'appels LLM. Vérifier les limites de fournisseur ou gateway et leur application. Si l'arrêt strict sur tokens n'est pas possible, autoriser uniquement un mode `observational` explicite, incompatible avec la conclusion "à budget strict égal" ; mode strict doit refuser de démarrer avec un budget non vérifiable. Même principe pour modèle réel et utilisation.

Le budget de recherche global (nombre de candidats, tokens, temps et coût) est distinct de celui par tâche. Refuser les nouvelles réservations lorsque le total est atteint ; annuler les sessions restantes selon la politique d'arrêt et tracer la consommation.

### 6.2 Gouvernance

- Isoler les workers (conteneur ou sandbox amont réellement appliqué), répertoires temporaires par run, pas d'accès aux secrets de l'opérateur ni à des volumes partagés sensibles.
- Les seules connexions réseau permises sont celles nécessaires aux services CAO/AAP, fournisseurs autorisés et MCP allowlistés, via une frontière contrôlée. Pas de réseau arbitraire ; pas de shell général en profil standard.
- Séparer le service de contrôle et son identité de l'agent. Secrets référencés par variables ou gestionnaire existant, injectés au service qui en a besoin, jamais reproduits dans les prompts ou les logs.
- Aucun `--yolo`, mode non sécurisé, élévation de privilège ou contournement des restrictions pour rendre un test vert. Ne jamais supposer une politique appliquée si le provider ne l'applique pas.
- Le méta-agent ne peut modifier ni le code CAS/CAO/AAP, ni l'évaluateur, ni la politique, ni les outils autorisés, ni le plafond ; ses propositions sont des données validées.
- Les évaluateurs isolés exécutent les solutions de code sans secrets ni réseau, limites CPU/mémoire/temps/processus et système de fichiers minimal ; tests privés hors du volume des agents.
- Arrêt d'urgence, cleanup après interruption, budgets de concurrence, redaction des journaux, rétention configurable et sécurité par défaut.

---

## 7. Observabilité et résultats

### 7.1 Événement normalisé CAS

```json
{
  "schema_version": 1,
  "event_id": "unique",
  "event_type": "agent.completed",
  "timestamp": "2026-12-27T10:00:00Z",
  "experiment_id": "exp-001",
  "run_id": "run-001",
  "architecture_hash": "sha256:...",
  "task_id": "logic-001",
  "seed": 42,
  "agent_id": "agent-01",
  "node_id": "solve",
  "external_session_id": "provider-reference",
  "attempt_id": "attempt-01",
  "trace_id": "trace-01",
  "source": "cao",
  "usage": {
    "input_tokens": 820,
    "output_tokens": 160,
    "cost": null,
    "currency": null,
    "usage_provenance": "reported"
  },
  "duration_ms": 2400,
  "payload": {"status": "completed"}
}
```

Exemple fictif. Les champs mesurés non disponibles valent null + raison ; `usage_provenance` ∈ measured, reported, estimated, unavailable. Ajouter request_id, source_event_id et parent_span_id quand existants, dédupliquer à partir d'identifiants stables. Stocker les erreurs brutes expurgées, pas de chaîne de pensée privée ; conserver uniquement outputs utiles, décisions structurées, métadonnées et preuves autorisées.

Événements minimum : experiment.started/completed, task.started/completed, architecture.registered/mutated, agent.launched/running/completed/failed/cancelled, llm.usage, tool.called/completed, message.sent/rejected, budget.reserved/consumed/exhausted/released, policy.violation, memory.write/read, coordination.decision, evaluation.completed, search.candidate_scored. Le collecteur attribue source et qualité de mesure. Si un événement amont ne peut pas être observé, le documenter ; ne pas en fabriquer un.

### 7.2 Persistance

Tables logiques : experiments, architecture_versions, skills, tasks (métadonnées publiques), runs, agent_runs, messages (métadonnées), usage_records, events, evaluations, search_candidates, artifacts, budget_ledger, integration_sessions.

Clés : `run_id` relie tout ; contrainte d'unicité (experiment, architecture_hash, task_id, seed, replicate) ; version des datasets, modèles, policies et runner ; index sur timestamps, experiment_id, architecture_hash, agent_id. Export JSONL, CSV, manifest.json, lineage.json et rapport HTML. Garder les tests/answers cachés dans un emplacement sécurisé distinct.

### 7.3 KPI / dashboard

Dashboard local ou rapport HTML : filtres expérience, famille, domaine, modèle, statut. Afficher impérativement :

- **Performance :** succès / nombre de tâches, score moyen, échecs et timeouts inclus, résultats par domaine et par graine, IC95 %.
- **Coûts :** tokens réels entrée/sortie, coût par run, coût par succès, coût de recherche séparé, part de mesures manquantes ; ne pas agréger monnaies incompatibles.
- **Activité :** agents démarrés/actifs/terminés, durée par rôle, appels et outils, graphe des communications (volume et fréquence), chronologie Gantt, traces par run.
- **Comparaison :** nuage qualité/coût, front de Pareto, latence p50/p95, architectures versionnées et différences de topologie.
- **Essaim :** évolution des scores de pistes et des allocations au cours du temps.
- **CAS :** générations, meilleurs candidats, diversité des hash, filiation et motifs de rejet.
- **Gouvernance :** annulations, violations et limites, qualité/disponibilité des mesures, synchronisation AAP.

Calcul : taux de succès = tâches réussies / tâches lancées attendues, avec tous statuts terminaux et tâches manquantes explicitement indiqués ; coûts par succès = coût total/all successes, null si zéro succès ; latence p95 inclut les timeouts (durée réelle). Rapporter aussi coût global et couverture des observations. Respecter le niveau de mesure réellement disponible ; ne pas afficher un agrégat de coûts incomplets comme un total exact.

---

## 8. Benchmark et expérimentation

### 8.1 Trois familles de tâches

1. Logique/mathématiques générées : réponse numérique ou symbolique exacte, vérification déterministe, aucune fuite de solution.
2. Fonction Python / correction de bug : entrée, description et tests publics ; validation dans sandbox indépendant sur tests cachés.
3. Planification sous contraintes : graphe de dépendances, capacités, contraintes ; vérifier faisabilité puis objectif par solveur ou solution de référence. Seuil de succès figé avant test.
4. Extension : diagnostic de pannes cloud sur traces synthétiques, cause et remédiation simulée.

#### Textes des tâches (`tasks/`)

Le libellé des tâches est stocké dans des fichiers `.txt` UTF-8 (un paragraphe par fichier, un seul saut de ligne final retiré), dans `src/cli_agentic_society/data/tasks/`. `cas init` les copie dans `<workspace>/tasks/` ; `store.tasks_dir` (défaut : données packagées) désigne le dossier lu par les générateurs et par le moteur d'expérience. Les paramètres, réponses cachées, clés de structure, identifiants de tâche et l'enveloppe `TASK:` du runtime CAO restent dans le code.

Syntaxe : `{nom}` pour un paramètre, `{{` et `}}` pour des accolades littérales. Tous les paramètres d'un fichier sont obligatoires et aucun autre nom n'est admis ; accès d'attribut, indexation, spécificateur de format et accolades déséquilibrées sont rejetés. Seules des valeurs publiques sont exposées.

| Fichier | Paramètres | Usage |
|---|---|---|
| `logic.txt` | `expression` | logique, toutes difficultés |
| `logic_modulo_note.txt` | aucun | logique, difficulté 3, ajouté après une espace |
| `python_multiples.txt` | `k` | python `multiples` |
| `python_digit.txt` | `d` | python `digit` |
| `python_clamp.txt` | `lo`, `hi` | python `clamp` |
| `python_affine.txt` | `s`, `m`, `c`, `mod` | python `affine` |
| `python_bugfix_prefix.txt` | aucun | python `bugfix`, préfixé suivi d'une espace |
| `planning.txt` | `workers` | planification |
| `cloud.txt` | `fault_types`, `remediations` | diagnostic cloud |

Avec les fichiers packagés inchangés, tâches, `task_id` et `public_hash` sont identiques à ceux d'avant. `cas benchmark build` enregistre `task_templates_hash` dans le manifeste ; le dossier est choisi par `--tasks-dir`, sinon `--config`, sinon `./tasks`, sinon les données packagées. **Contrôle de dérive** : avant un run, le moteur reconstruit chaque tâche et compare son `public_hash` à celui du manifeste (aussi sans `task_templates_hash`). En cas d'écart, il s'arrête avant tout run avec le code `INVALID_CONFIG` et l'identifiant de la tâche : les textes ont changé depuis la construction du manifeste.

Versionner générateurs et seeds. Dédupliquer par structure, pas seulement texte. Split par famille et difficulté ; pas de recouvrement recherche/validation/test. Le score caché de recherche peut alimenter le SearchEngine **entre les runs**, mais ne doit jamais être renvoyé aux workers d'une tâche. Les résultats de validation servent à sélectionner ; le test final ne sert jamais à optimiser.

### 8.2 Manifeste pilote interne

```yaml
schema_version: 1
id: cas-pilot
runtime: real
strict_budget: true
model_ref: baseline-model
dataset_ref: cas-benchmark-v1
architectures: [a0, a1, a2, a3, a4, a5, a6, a7, a8]
splits:
  search: 150
  validation: 75
  test: 75
budget:
  max_tokens_per_run: 8000
  max_llm_calls_per_run: 12
  timeout_ms_per_run: 120000
  max_parallel_agents: 2
  max_nodes: 8
  max_revision_rounds: 3
search:
  methods: [random, evolutionary]
  candidates_per_method: 12
  shortlist_total: 6
  seed: 42
  max_candidate_evaluations: 24
evaluation:
  validation_seeds: [11]
  test_seeds: [11, 22, 33]
  min_gain_percentage_points: 5
  max_mean_cost_increase_ratio: 0.10
  confidence_level: 0.95
```

Les IDs courts sont des alias du registre. Le budget global de lancement doit être calculé et approuvé, jamais lancé automatiquement depuis CI ou installation. Une expérience de 300 tâches, 24 candidats de recherche, 6 candidats CAS et 9 références en validation et 2 gagnants au test final représente 3 600 + 1 125 + 450 = 5 175 runs au palier 8 000, soit un plafond théorique de 41,4 M tokens. Calibration, vérifications, ablations et autres paliers sont additionnels. Prévoir un smoke test 3 tâches, puis un lot 30 avant le pilote.

Les paliers secondaires 2 000 et 16 000 tokens sont des expériences séparées dont les autres limites sont fixées au préalable et les coûts additionnés. Fixer modèle/version/provider, paramètres, outils, prompts initiaux, limite, version de benchmark et seeds. Si le backend ne garantit pas la seed, tracer non-déterminisme, sans revendiquer une reproductibilité bit-à-bit.

### 8.3 Réussite scientifique

Gain cible : +5 points de pourcentage contre la meilleure référence manuelle sélectionnée sur validation, au même plafond et coût moyen observé au plus +10 %. Calculer un bootstrap apparié par tâche (regrouper les réplicats/seed par tâche, stratifier si nécessaire), IC95 % du différentiel. Gain robuste uniquement si l'IC exclut zéro, mesures strictement comparables et couverture suffisante. Sinon résultat exploratoire ou inconclusif ; ne pas masquer les architectures perdantes.

Tester H2 (allocation dynamique) par ablation et H3 (généralisation) sur tâches inédites puis, ultérieurement, autre modèle avec budget séparé. Le score de la planification doit conserver faisabilité et qualité, pas seulement un jugement LLM. Un LLM juge est optionnel uniquement pour une métrique secondaire et doit être clairement identifié.

---

## 9. CAS Search Engine

### 9.1 Représentation et candidats

Le génome contient uniquement : graphes valides, rôles/skills du catalogue, edges, politiques, règles d'arrêt, allocation et mémoire autorisée. Pas de code arbitraire. Canonicaliser le JSON normalisé avant SHA256 ; enregistrer parents, mutation, seed, génération, versions de skills et politiques.

Opérateurs : ajouter/supprimer un nœud dans les limites, ajouter/supprimer un arc, changer rôle parmi rôles compatibles, modifier la politique de coordination, redistribuer crédits, changer seuil ou profondeur dans un domaine autorisé. Réparer uniquement par règles déterministes documentées ou rejeter.

### 9.2 Algorithme

```text
Pour chaque méthode de recherche, avec le même budget global :
    initialiser population ou générateur à partir du catalogue
    tant que budget et nombre de candidats restent disponibles :
        proposer un génome (tirage aléatoire ou mutation d'un parent)
        valider règles / sécurité / bornes ; dédupliquer par hash
        enregistrer candidat et exécuter sur le split recherche
        agréger réussite, coût observé, latence et violations
        exclure les violations et les mesures incompatibles
        mettre à jour le front de Pareto et le lineage
    sélectionner les meilleurs candidats selon règle préenregistrée

Comparer les méthodes sur validation ; sélectionner un unique CAS et une
unique référence manuelle au palier donné, geler toutes les configurations.
Évaluer le test final une fois ; publier les résultats et l'incertitude.
```

Maximiser réussite ; minimiser coût moyen et p95. En cas d'égalité, privilégier la simplicité du graphe (nombre de nœuds/edges), puis hash lexicographique. Fixer la règle de shortlist (3 candidats par méthode) et de sélection finale avant accès au test : écarter non conformes, priorité au taux de réussite, puis coût, p95, simplicité. L'archive Pareto ne doit pas utiliser les résultats du test final. Les effets de recherche elle-même sont comptabilisés. Pour éviter une boucle infinie de candidats invalides/doublons, fixer un plafond de propositions et journaliser les rejets.

Option P2 : méta-agent via CAO/AAP utilisant le skill meta-designer pour proposer des JSON Patch restreints. Ne jamais lancer un patch invalide, ni donner accès aux solutions cachées, ni modifier les limites de sécurité. Cette extension dispose de son propre budget, à comparer à random et evolutionary.

---

## 10. Interface opérateur

Implémenter les **commandes CAS suivantes** (cible CLI, pas syntaxe CAO). Nom de l'exécutable : `cas`.

```bash
# Installation locale après création du projet
uv sync
uv sync --extra dev
uv run cas --help

# Installation de l'outil puis espace de travail (commandes lancées depuis ce dossier)
uv tool install git+https://github.com/Sam9682/agentic-ai-society.git
cas init <dir> && cd <dir> && cp config/local.example.yaml config/local.yaml
cas doctor --runtime mock

# Diagnostic des dépendances et capacités réelles ; sans agent
cas doctor --config config/local.yaml
cas skills list
cas skills sync --config config/local.yaml --dry-run
cas architectures validate    # défaut: architectures packagées
cas benchmark build --manifest benchmarks/manifests/pilot.yaml --seed 42

# Smoke test simulé et non facturé
cas experiment plan experiments/smoke.yaml --runtime mock
cas experiment run experiments/smoke.yaml --runtime mock

# Prévol, installation contrôlée des skills puis réel : config + accord opérateur
cas skills sync --config config/local.yaml
cas experiment plan experiments/cas_pilot.yaml --runtime real
cas experiment run experiments/cas_pilot.yaml --runtime real --confirm

# Opérations
cas experiment status EXPERIMENT_ID
cas experiment cancel EXPERIMENT_ID
cas experiment resume EXPERIMENT_ID --confirm
cas experiment report EXPERIMENT_ID --format html
cas experiment export EXPERIMENT_ID --format jsonl
cas architectures show ARCHITECTURE_ID
cas search status EXPERIMENT_ID
```

`plan` ne lance aucun agent : liste versions, tâches, nombre de sessions maximal, plafond de tokens et coûts éventuels, capacités manquantes, isolation, dossier d'artefacts. `run --confirm` explicite autorise uniquement le montant/plafond du plan immuable ; option non interactive seulement sur plan approuvé. Le mode réel nécessite une config explicite, ne doit jamais démarrer à l'import / installation / test standard.

Codes de retour proposés : 0 succès commande, 2 config invalide, 3 préflight bloqué, 4 budget / sécurité, 5 erreur runtime, 6 expérience interrompue ; un benchmark à faible performance peut tout de même être une expérience valide accomplie. Documenter les différences entre état d'exécution et score scientifique.

Config exemple interne :

```yaml
runtime:
  mode: real
  cao:
    repo_path: "../cli-agent-orchestrator"
    # autres paramètres définis après audit, pas d'endpoint supposé
  aap:
    repo_path: "../agentic-ai-plateform"
    # services, auth et référence de secrets selon audit
model_catalog:
  baseline-model:
    provider: "<à configurer après audit>"
    model_id: "<identifiant réellement supporté>"
    temperature: 0.2
policy:
  name: strict
  require_enforced_tool_policy: true
  require_enforced_token_limit: true
store:
  root: "./runs"
  database: "./runs/cas.sqlite"
```

Ne jamais mettre d'URL privée, token ni mot de passe réel dans les exemples. Documenter installation, lancement, récupération d'erreurs et nettoyage pour les backends réellement supportés.

---

## 11. Tests et critères d'acceptation

| ID | Critère vérifiable |
|---|---|
| AC01 | Un clone propre installe le projet, valide manifestes et exécute le smoke mock avec commandes documentées, sans réseau/API. |
| AC02 | Audit G0 couvre les deux dépôts, commits, contrats, blocages et responsabilités. Aucun endpoint inventé. |
| AC03 | Une expérience réelle minimale lance au moins deux rôles avec skills versionnés via le chemin CAO/AAP vérifié, récupère le résultat et termine les sessions. Si accès impossible, état BLOCKED documenté : AC03 non validé. |
| AC04 | Deux architectures manuelles A0/A3 exécutent exactement les mêmes tâches et graines, sous budget commun ; le rapport les compare. |
| AC05 | Les neuf familles A0–A8 ont au moins un manifeste et un test de comportement ; graphes invalides et cycles non bornés sont rejetés. |
| AC06 | A5 renforce une piste sur un signal public, évapore, redistribue les crédits sans création, garde une exploration bornée. A6/A7/A8 respectent leur politique et les limites. |
| AC07 | Seules les architectures valides peuvent être candidates ; random et evolutionary ont le même plafond, logs de lineage reproductibles avec seed et archive Pareto. |
| AC08 | Les événements CAO/AAP vérifiés et CAS sont corrélés à un run ; aucun double comptage de request/événement ; coûts manquants affichés comme indisponibles. |
| AC09 | Budget et concurrence refusent une réservation concurrente excédentaire ; dépassement/timeout entraîne annulation et nettoyage. En réel strict, capacité non garantie => refus. |
| AC10 | Tests cachés et secrets inaccessibles aux workers ; tentative de communication hors topologie ou d'outil interdit rejetée et tracée ; méta-agent incapable de modifier politiques/évaluateur. |
| AC11 | Crash puis reprise : corrélation des sessions existantes, aucun double lancement silencieux, état terminal et ressources libérées. |
| AC12 | Rapport HTML/CSV/JSON inclut qualité, coûts, latence, couverture, statuts, activité par agent, événements, topologie, Pareto et lineage. |
| AC13 | Génération reproductible des splits, évaluateur déterministe, test final bloqué avant gel, analyse du bootstrap apparié vérifiée sur petits exemples. |
| AC14 | CI passe en mode mock et ne déclenche aucune dépense ; tests contractuels réels opt-in ; README précise commandes, limites et statut exact. |

Tests unitaires : canonicalisation, validation de graphe, réservations atomiques, agrégation et coûts, phéromones, score et IC, Pareto, mutations, redaction, choix de split. Tests de contrat : fixtures expurgées tirées des vrais schémas, lancement, message, résultat, annulation et usage manquant. Tests d'intégration : backend réel opt-in, profils et skills, erreur de connexion, timeout, cleanup, permissions. E2E mock : marche de 3 tâches, pipeline vs isolé, mutation et export ; données fictives marquées. Test E2E réel sur budget faible préapprouvé avant pilote.

---

## 12. Plan d'implémentation et gates

| Milestone | Implémentation | Gate |
|---|---|---|
| M0 Préflight | Audit réel CAO/AAP, architecture de l'intégration et inventaire des risques | G0 documenté |
| M1 Noyau | Repo, schémas, registre, config, storage, CLI, mock, budgets | AC01, début AC09 |
| M2 Exécution réelle | Adaptateurs, profils/skills, sécurité, corrélation, annulation | AC02, AC03 ou BLOCKED, AC08–AC11 partiels |
| M3 Architectures | A0–A8, politiques, messages, état isolé, 3 domaines de tâches | AC04–AC06, AC10 |
| M4 CAS | Random, évolutionnaire, Pareto, archive, benchmark/splits | AC07, AC13 |
| M5 Observabilité | Rapport HTML, export AAP vérifié, KPI, replay, ablations | AC08, AC12 |
| M6 Qualité | CI, documentation, tests de robustesse, smoke, calibration 30 tâches | AC01–AC14 vérifiés ou écart explicite |

Ne pas prétendre que le pilote scientifique de 5 175 runs a été exécuté : livrer le plan et l'environnement prêts à le lancer. L'opérateur décide ensuite des dépenses. Priorité : faire fonctionner A0/A3 avec des agents réels avant d'implémenter les variantes complexes ; en parallèle, le noyau mock teste la logique sans coût.

### Definition of Done

- Projet indépendant créé localement sous le nom demandé ; code installable, README et instructions pour Claude/Kiro.
- Deux adaptateurs d'intégration avec audit sourcé et versions épinglées, aucune implémentation fictive présentée comme réelle.
- Manifeste, schéma, catalogue de skills, règles de coordination, évaluateurs et tests présents.
- CLI et rapports générés par les commandes testées ; preuve de smoke test et résultats mock clairement labellisés.
- Tableau AC01–AC14 (PASS/FAIL/BLOCKED) dans `docs/acceptance-report.md`, commandes et sorties pertinentes, aucune clé secrète.
- Les fichiers nécessaires sont commitables, `runs/`, clones amont, caches, fichiers .env réels et tests cachés non destinés à Git sont exclus.
- À la fin : résumer les choix, les capacités amont vérifiées, les limites, le statut réel de chaque gate et les prochaines commandes recommandées. Ne jamais annoncer une intégration complète si elle demeure bloquée.

---

## 13. Références scientifiques et techniques

- Hu, Lu et Clune, *Automated Design of Agentic Systems*, 2024 : https://arxiv.org/abs/2408.08435
- Khattab et al., *DSPy*, 2023 : https://arxiv.org/abs/2310.03714
- Yao et al., *Tree of Thoughts*, 2023 : https://arxiv.org/abs/2305.10601
- Zhang et al., *G-Designer*, 2024 : https://arxiv.org/abs/2410.11782
- Dépôt CAO du projet : https://github.com/Sam9682/cli-agent-orchestrator
- Dépôt AAP du projet : https://github.com/Sam9682/agentic-ai-plateform

Les deux dépôts Sam9682 n'ont pas pu être inspectés au moment de rédaction. Les fonctionnalités et interfaces exactes doivent être confirmées à la phase 0, avec tests et versions épinglées. Le présent document est un contrat de développement proposé, non une documentation de ces dépôts existants.

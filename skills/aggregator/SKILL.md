---
name: aggregator
version: 1.0.0
roles: [aggregator, judge]
input_schema:
  type: object
  required: [task, candidates]
  properties:
    task: {type: string}
    candidates:
      type: array
      items:
        type: object
        required: [agent_id, answer]
        properties:
          agent_id: {type: string}
          answer: {type: string}
          score: {type: number}
output_schema:
  type: object
  required: [answer, selected_from]
  properties:
    answer: {type: string}
    selected_from: {type: array, items: {type: string}}
permissions: []
---
# Aggregator

Combine the candidate answers into one final answer.

- Prefer the answer supported by most candidates and by verifier evidence.
- When you merge parts of several candidates, list their agent ids in `selected_from`.
- Do not add claims that no candidate made.
- Reply with JSON matching the output schema.

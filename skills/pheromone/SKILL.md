---
name: pheromone
version: 1.0.0
roles: [pheromone, tracer]
input_schema:
  type: object
  required: [trail]
  properties:
    trail:
      type: array
      items:
        type: object
        required: [path, outcome]
        properties:
          path: {type: string}
          outcome: {enum: [success, failure, partial]}
output_schema:
  type: object
  required: [deposits]
  properties:
    deposits:
      type: array
      items:
        type: object
        required: [path, signal]
        properties:
          path: {type: string}
          signal: {type: string}
          strength_hint: {type: number, minimum: 0, maximum: 1}
permissions: []
---
# Pheromone

Summarize which paths led to which outcomes as short signals for later agents.

- State each signal in one sentence. Do not include secrets or hidden test content.
- `strength_hint` is a suggestion. The coordination layer computes the actual deposit and decay.
- Reply with JSON matching the output schema.

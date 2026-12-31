# Tasks Example

Human-readable rendering of `dataset.tasks.jsonl` (dataset `cas-benchmark-v1`, generator version 1.0.0).
It contains 60 tasks: 4 families (logic, python, planning, cloud) x 3 difficulty levels x 5 tasks.

| Family | Task type |
|---|---|
| logic | Evaluate an integer arithmetic expression |
| python | Fix a buggy function (`bugfix`) or implement a function from a description |
| planning | Schedule dependent tasks on identical workers to minimize makespan |
| cloud | Find root-cause service, fault type and remediation in a synthetic incident |

Each record has `task_id`, `family`, `difficulty`, `generator_version`, `public_hash`, `public` (the task shown to the solver) and `prompt` (the same `public` object as a JSON string).

## Index

| Task ID | Family | Difficulty |
|---|---|---|
| [`logic-d1-65a13c27a060`](#logic-d1-65a13c27a060) | logic | 1 |
| [`logic-d1-2e8da13fc693`](#logic-d1-2e8da13fc693) | logic | 1 |
| [`logic-d1-ec19f3abf88e`](#logic-d1-ec19f3abf88e) | logic | 1 |
| [`logic-d1-4086fa3d349f`](#logic-d1-4086fa3d349f) | logic | 1 |
| [`logic-d1-fc3c582ddcf7`](#logic-d1-fc3c582ddcf7) | logic | 1 |
| [`logic-d2-4bc42b221475`](#logic-d2-4bc42b221475) | logic | 2 |
| [`logic-d2-ff95e610f7da`](#logic-d2-ff95e610f7da) | logic | 2 |
| [`logic-d2-c05c0d214643`](#logic-d2-c05c0d214643) | logic | 2 |
| [`logic-d2-d81831de3c26`](#logic-d2-d81831de3c26) | logic | 2 |
| [`logic-d2-9a4d1dead8f5`](#logic-d2-9a4d1dead8f5) | logic | 2 |
| [`logic-d3-abf670c9a289`](#logic-d3-abf670c9a289) | logic | 3 |
| [`logic-d3-6a7f7f561f9c`](#logic-d3-6a7f7f561f9c) | logic | 3 |
| [`logic-d3-1046e598c752`](#logic-d3-1046e598c752) | logic | 3 |
| [`logic-d3-158a7d9b2f6d`](#logic-d3-158a7d9b2f6d) | logic | 3 |
| [`logic-d3-4cd8f7c06e51`](#logic-d3-4cd8f7c06e51) | logic | 3 |
| [`python-d1-93b03776e1c4`](#python-d1-93b03776e1c4) | python | 1 |
| [`python-d1-411ba7235379`](#python-d1-411ba7235379) | python | 1 |
| [`python-d1-7f6fa140f021`](#python-d1-7f6fa140f021) | python | 1 |
| [`python-d1-26a8bfc7e57b`](#python-d1-26a8bfc7e57b) | python | 1 |
| [`python-d1-01252c78c515`](#python-d1-01252c78c515) | python | 1 |
| [`python-d2-d8ba92cf823a`](#python-d2-d8ba92cf823a) | python | 2 |
| [`python-d2-f79cf176e59e`](#python-d2-f79cf176e59e) | python | 2 |
| [`python-d2-07b1b38b2cc5`](#python-d2-07b1b38b2cc5) | python | 2 |
| [`python-d2-b221c2ca4a0d`](#python-d2-b221c2ca4a0d) | python | 2 |
| [`python-d2-835adc6616f3`](#python-d2-835adc6616f3) | python | 2 |
| [`python-d3-2c2651a11b07`](#python-d3-2c2651a11b07) | python | 3 |
| [`python-d3-d67bb147179d`](#python-d3-d67bb147179d) | python | 3 |
| [`python-d3-7b91a37920d4`](#python-d3-7b91a37920d4) | python | 3 |
| [`python-d3-0b9fddf2ca21`](#python-d3-0b9fddf2ca21) | python | 3 |
| [`python-d3-6e2bee18c3f8`](#python-d3-6e2bee18c3f8) | python | 3 |
| [`planning-d1-31c42cfaee67`](#planning-d1-31c42cfaee67) | planning | 1 |
| [`planning-d1-b7d45d8fde86`](#planning-d1-b7d45d8fde86) | planning | 1 |
| [`planning-d1-565d498f9c44`](#planning-d1-565d498f9c44) | planning | 1 |
| [`planning-d1-80eae196dfe8`](#planning-d1-80eae196dfe8) | planning | 1 |
| [`planning-d1-a0d2f51b2541`](#planning-d1-a0d2f51b2541) | planning | 1 |
| [`planning-d2-6ad1a410a6ab`](#planning-d2-6ad1a410a6ab) | planning | 2 |
| [`planning-d2-edbe9e1bc173`](#planning-d2-edbe9e1bc173) | planning | 2 |
| [`planning-d2-5e6ae63834e6`](#planning-d2-5e6ae63834e6) | planning | 2 |
| [`planning-d2-ea3bd7c0b901`](#planning-d2-ea3bd7c0b901) | planning | 2 |
| [`planning-d2-640fe715d98d`](#planning-d2-640fe715d98d) | planning | 2 |
| [`planning-d3-320e2ac4879d`](#planning-d3-320e2ac4879d) | planning | 3 |
| [`planning-d3-09666a6cdbda`](#planning-d3-09666a6cdbda) | planning | 3 |
| [`planning-d3-c904a7885e73`](#planning-d3-c904a7885e73) | planning | 3 |
| [`planning-d3-ef072ea61a2b`](#planning-d3-ef072ea61a2b) | planning | 3 |
| [`planning-d3-47342c808ba9`](#planning-d3-47342c808ba9) | planning | 3 |
| [`cloud-d1-cb2fe305a8f4`](#cloud-d1-cb2fe305a8f4) | cloud | 1 |
| [`cloud-d1-b0b28f09cf6b`](#cloud-d1-b0b28f09cf6b) | cloud | 1 |
| [`cloud-d1-6591b7f29481`](#cloud-d1-6591b7f29481) | cloud | 1 |
| [`cloud-d1-a441f037f40c`](#cloud-d1-a441f037f40c) | cloud | 1 |
| [`cloud-d1-74897f278ce7`](#cloud-d1-74897f278ce7) | cloud | 1 |
| [`cloud-d2-88915485eabc`](#cloud-d2-88915485eabc) | cloud | 2 |
| [`cloud-d2-3ea0daac7124`](#cloud-d2-3ea0daac7124) | cloud | 2 |
| [`cloud-d2-00625a5224f3`](#cloud-d2-00625a5224f3) | cloud | 2 |
| [`cloud-d2-241e3400441b`](#cloud-d2-241e3400441b) | cloud | 2 |
| [`cloud-d2-8800944a0601`](#cloud-d2-8800944a0601) | cloud | 2 |
| [`cloud-d3-071243d43125`](#cloud-d3-071243d43125) | cloud | 3 |
| [`cloud-d3-cf791bc11fbe`](#cloud-d3-cf791bc11fbe) | cloud | 3 |
| [`cloud-d3-535d2549ae91`](#cloud-d3-535d2549ae91) | cloud | 3 |
| [`cloud-d3-86f539d02e61`](#cloud-d3-86f539d02e61) | cloud | 3 |
| [`cloud-d3-f17314cdb0d2`](#cloud-d3-f17314cdb0d2) | cloud | 3 |

## Logic

### logic-d1-65a13c27a060

- Difficulty: 1
- Public hash: `0518c4e297984b4457ce6cfa002a0a1284722370da7c955b7ca9b45706336b01`

Compute the exact integer value of (4 + (3 - 4)).

Answer format: `integer`

### logic-d1-2e8da13fc693

- Difficulty: 1
- Public hash: `5d18c277916e4121eb9ad312206523a258c3cb72a9ca05d06066ec30b048ff29`

Compute the exact integer value of (2 * (4 + 6)).

Answer format: `integer`

### logic-d1-ec19f3abf88e

- Difficulty: 1
- Public hash: `f3c645949dba3664ed82dffd3e1cd977582d5be16a44728f5e25c443cae1aae4`

Compute the exact integer value of (8 + (2 + 6)).

Answer format: `integer`

### logic-d1-4086fa3d349f

- Difficulty: 1
- Public hash: `eea673d6425071954f9c7866b7bcc109be9117aa620a089818d7df4a1313bc0e`

Compute the exact integer value of ((3 - 3) + 9).

Answer format: `integer`

### logic-d1-fc3c582ddcf7

- Difficulty: 1
- Public hash: `70c6e100478fdfbeb919eb82611693885191175f5ff8e3fb332bb2c17461e8c3`

Compute the exact integer value of ((5 + 1) + 9).

Answer format: `integer`

### logic-d2-4bc42b221475

- Difficulty: 2
- Public hash: `fbb3938e450b45fd30b5eb3807a99b92e9c3db27099e37539177db50d5206da0`

Compute the exact integer value of (((14 + 8) + (12 + 18)) - 11).

Answer format: `integer`

### logic-d2-ff95e610f7da

- Difficulty: 2
- Public hash: `d64779f3d520c3300f608a31bfbef4baa40a2dbfe68ff176f3438e9828650dbd`

Compute the exact integer value of ((8 + ((10 - 10) - 11)) - 5).

Answer format: `integer`

### logic-d2-c05c0d214643

- Difficulty: 2
- Public hash: `98a0696c1cf2fec19c538c680d113e3514c28da8453a5a244a882ab031bb5a9f`

Compute the exact integer value of ((19 * ((2 - 13) * 19)) + 1).

Answer format: `integer`

### logic-d2-d81831de3c26

- Difficulty: 2
- Public hash: `ef5ad611632ed5666f1057fc1e6c25dda75e5e0522af6bf5fa864654055c28b6`

Compute the exact integer value of ((2 - (12 - 20)) - (4 + 18)).

Answer format: `integer`

### logic-d2-9a4d1dead8f5

- Difficulty: 2
- Public hash: `fc26374abf5a1d2e73d7601829a04cf5499594c30f1714cdb6ccd12eb777eb90`

Compute the exact integer value of (((4 * 19) * (1 * 4)) + 14).

Answer format: `integer`

### logic-d3-abf670c9a289

- Difficulty: 3
- Public hash: `be91df817442ab232bc34301f30ef69ff5276ae97ea35a2d19bb14b0679eb98d`

Compute the exact integer value of ((5 * (((37 - 18) + ((4 * 27) + 16)) - 7)) % 61). The result of '%' is the non-negative remainder.

Answer format: `integer`

### logic-d3-6a7f7f561f9c

- Difficulty: 3
- Public hash: `1eed7990be824825a00aa42e33fd01d7197c0d5f56fcaf79bd7a5ef4ff6f26fe`

Compute the exact integer value of (((15 + (30 + 32)) + ((14 * 23) - (34 + 34))) % 11). The result of '%' is the non-negative remainder.

Answer format: `integer`

### logic-d3-1046e598c752

- Difficulty: 3
- Public hash: `45680155204048e171f94ae82805b88dbd4e3168d0abac6e970e3a6fa0399cb7`

Compute the exact integer value of (((23 * 9) * (30 * ((17 + (6 - 40)) - 38))) % 90). The result of '%' is the non-negative remainder.

Answer format: `integer`

### logic-d3-158a7d9b2f6d

- Difficulty: 3
- Public hash: `6ce72dc2569772dff82f7ae8bec95f50e523089936e059403c6e0b3a3eb687f7`

Compute the exact integer value of ((10 * ((7 + 26) - (26 - ((34 + 35) * 5)))) % 91). The result of '%' is the non-negative remainder.

Answer format: `integer`

### logic-d3-4cd8f7c06e51

- Difficulty: 3
- Public hash: `44affd6629e8b34617f5555b0e5360b2a26dfd35d1049a6ae81043d7affc680a`

Compute the exact integer value of ((((31 + (4 + 16)) * 22) * ((35 - 9) + 34)) % 39). The result of '%' is the non-negative remainder.

Answer format: `integer`

## Python

### python-d1-93b03776e1c4

- Difficulty: 1
- Public hash: `ce679a32007b83bbf4839f2dc303f4c23491746ca7f97b543192faf15d8e240b`

Function: `affine_term`  
Kind: `function`
Signature: `def affine_term(n):`

Let a_0 = 4 and a_(i+1) = (2 * a_i + 3) mod 29. Return a_n.

Public tests:

| Input | Expected |
|---|---|
| `16` | `27` |
| `13` | `8` |
| `15` | `12` |

### python-d1-411ba7235379

- Difficulty: 1
- Public hash: `3e3b1a6ce199b5041ae6de13501c66ba2d4509b570ec8fb10a1ab973fd28fea0`

Function: `clamp_sum`  
Kind: `function`
Signature: `def clamp_sum(xs):`

Clamp every element of xs into [-7, 4] and return the sum.

Public tests:

| Input | Expected |
|---|---|
| `[23, -19]` | `-3` |
| `[1, -5, 24, -2]` | `-2` |
| `[15, 17, 22]` | `12` |

### python-d1-7f6fa140f021

- Difficulty: 1
- Public hash: `9183314727fe9b99fd0fbf37da9ce50abe8c693a344496e95d5336df9c73ddfb`

Function: `count_digit`  
Kind: `bugfix`

Fix the bug in the given function. Return how many times the digit 1 appears in the decimal representations of 0, 1, ..., n (inclusive).

Buggy source:

```python
def count_digit(n):
    return sum(str(i).count('1') for i in range(n))
```

Public tests:

| Input | Expected |
|---|---|
| `15` | `8` |
| `29` | `13` |
| `0` | `0` |

### python-d1-26a8bfc7e57b

- Difficulty: 1
- Public hash: `9c63a3d1f7562f12fadf96176bbd53897a51c39668655fbdb75974083453951c`

Function: `total_multiples`  
Kind: `bugfix`

Fix the bug in the given function. Return the sum of all integers i with 0 <= i < n that are multiples of 2.

Buggy source:

```python
def total_multiples(n):
    return sum(i for i in range(n + 1) if i % 2 == 0)
```

Public tests:

| Input | Expected |
|---|---|
| `27` | `182` |
| `19` | `90` |
| `16` | `56` |

### python-d1-01252c78c515

- Difficulty: 1
- Public hash: `acb63fdee26e20743eef6e81b19d1957dd621374faddb81492971c822cba670d`

Function: `total_multiples`  
Kind: `bugfix`

Fix the bug in the given function. Return the sum of all integers i with 0 <= i < n that are multiples of 3.

Buggy source:

```python
def total_multiples(n):
    return sum(i for i in range(n + 1) if i % 3 == 0)
```

Public tests:

| Input | Expected |
|---|---|
| `18` | `45` |
| `9` | `9` |
| `5` | `3` |

### python-d2-d8ba92cf823a

- Difficulty: 2
- Public hash: `ea2c3332f105197558cf90f0b12233406e1c0924931cf27721779a99961fe2c1`

Function: `count_digit`  
Kind: `bugfix`

Fix the bug in the given function. Return how many times the digit 1 appears in the decimal representations of 0, 1, ..., n (inclusive).

Buggy source:

```python
def count_digit(n):
    return sum(str(i).count('1') for i in range(n))
```

Public tests:

| Input | Expected |
|---|---|
| `46` | `15` |
| `0` | `0` |
| `41` | `15` |

### python-d2-f79cf176e59e

- Difficulty: 2
- Public hash: `0b0bffad44be8819843260de2e2ee6a0d08af4b4ace936e8b434649a47a25fdb`

Function: `count_digit`  
Kind: `function`
Signature: `def count_digit(n):`

Return how many times the digit 1 appears in the decimal representations of 0, 1, ..., n (inclusive).

Public tests:

| Input | Expected |
|---|---|
| `7` | `1` |
| `94` | `20` |
| `102` | `24` |

### python-d2-07b1b38b2cc5

- Difficulty: 2
- Public hash: `4976ec73e69c61b58db583bb0805734fce0ec89651aca7eb7b17ab435eaeb178`

Function: `total_multiples`  
Kind: `bugfix`

Fix the bug in the given function. Return the sum of all integers i with 0 <= i < n that are multiples of 5.

Buggy source:

```python
def total_multiples(n):
    return sum(i for i in range(n + 1) if i % 5 == 0)
```

Public tests:

| Input | Expected |
|---|---|
| `120` | `1380` |
| `67` | `455` |
| `49` | `225` |

### python-d2-b221c2ca4a0d

- Difficulty: 2
- Public hash: `ebfcd8f4ed1be2af732d487604bb337a527a19b4cd8e5f4787bf1f9fcc00b4c7`

Function: `count_digit`  
Kind: `function`
Signature: `def count_digit(n):`

Return how many times the digit 6 appears in the decimal representations of 0, 1, ..., n (inclusive).

Public tests:

| Input | Expected |
|---|---|
| `55` | `5` |
| `90` | `19` |
| `46` | `5` |

### python-d2-835adc6616f3

- Difficulty: 2
- Public hash: `fa558d12b16a74b8558ed9d453a3222ca783cbf33db3d9bc5442faf566b8c935`

Function: `count_digit`  
Kind: `bugfix`

Fix the bug in the given function. Return how many times the digit 4 appears in the decimal representations of 0, 1, ..., n (inclusive).

Buggy source:

```python
def count_digit(n):
    return sum(str(i).count('4') for i in range(n))
```

Public tests:

| Input | Expected |
|---|---|
| `47` | `13` |
| `20` | `2` |
| `11` | `1` |

### python-d3-2c2651a11b07

- Difficulty: 3
- Public hash: `00a023d7908be4c4f6834f8daf2b79e0fc6a79ee074f1789976281031ac681a2`

Function: `total_multiples`  
Kind: `function`
Signature: `def total_multiples(n):`

Return the sum of all integers i with 0 <= i < n that are multiples of 9.

Public tests:

| Input | Expected |
|---|---|
| `205` | `2277` |
| `289` | `4752` |
| `194` | `2079` |

### python-d3-d67bb147179d

- Difficulty: 3
- Public hash: `4de326658fe17c07c46f6cae228fa148eb70b86e181ab02bf1aaee8b5cb25f13`

Function: `count_digit`  
Kind: `bugfix`

Fix the bug in the given function. Return how many times the digit 3 appears in the decimal representations of 0, 1, ..., n (inclusive).

Buggy source:

```python
def count_digit(n):
    return sum(str(i).count('3') for i in range(n))
```

Public tests:

| Input | Expected |
|---|---|
| `229` | `43` |
| `247` | `55` |
| `137` | `32` |

### python-d3-7b91a37920d4

- Difficulty: 3
- Public hash: `2a3a9be1ba50659b4dd77add68387381cbb16dff826b915e512419722b1dc93e`

Function: `clamp_sum`  
Kind: `bugfix`

Fix the bug in the given function. Clamp every element of xs into [-4, 8] and return the sum.

Buggy source:

```python
def clamp_sum(xs):
    return sum(max(min(x, -4), 8) for x in xs)
```

Public tests:

| Input | Expected |
|---|---|
| `[14, 19, -4, -1, -8, 23, -1, 8, -20]` | `18` |
| `[-8, -3, -3, 25, -14, -19, 9, -13]` | `-6` |
| `[-6, 12, 8, -15, 25, -1, -3, 21, -17]` | `16` |

### python-d3-0b9fddf2ca21

- Difficulty: 3
- Public hash: `4de7217c66929974d48417c4361ce6d63abf7dfb9b7d8653af8f5d4402496596`

Function: `total_multiples`  
Kind: `bugfix`

Fix the bug in the given function. Return the sum of all integers i with 0 <= i < n that are multiples of 3.

Buggy source:

```python
def total_multiples(n):
    return sum(i for i in range(n + 1) if i % 3 == 0)
```

Public tests:

| Input | Expected |
|---|---|
| `239` | `9480` |
| `359` | `21420` |
| `251` | `10458` |

### python-d3-6e2bee18c3f8

- Difficulty: 3
- Public hash: `346258688a360db127753f2328b5366d95c2e30531eb08bd2ef4a7729008663a`

Function: `clamp_sum`  
Kind: `bugfix`

Fix the bug in the given function. Clamp every element of xs into [-4, 10] and return the sum.

Buggy source:

```python
def clamp_sum(xs):
    return sum(max(min(x, -4), 10) for x in xs)
```

Public tests:

| Input | Expected |
|---|---|
| `[-2]` | `-2` |
| `[-7, -10, 3, -13, 2]` | `-7` |
| `[1, -13, 18, 11, 1, -6, -11, -18]` | `6` |

## Planning

### planning-d1-31c42cfaee67

- Difficulty: 1
- Public hash: `94ccb273fe1c7fc4a8aba03fb5c6ced29fe14089ac16dc9b3e7684d414eb6371`

Schedule all tasks on 2 identical workers. A task runs without interruption on one worker, and starts only after all its prerequisites end. Minimize the makespan. Answer with a start time and a worker for each task.

Workers: 2  
Success threshold ratio: 1.0

| Task | Duration |
|---|---|
| T1 | 2 |
| T2 | 1 |
| T3 | 2 |
| T4 | 2 |

Prerequisites: T2 → T3, T2 → T4, T3 → T4

### planning-d1-b7d45d8fde86

- Difficulty: 1
- Public hash: `2f8cc25b9c6d0c92adee07128208febf727f63e50f820f7b6d0bd347157144de`

Schedule all tasks on 2 identical workers. A task runs without interruption on one worker, and starts only after all its prerequisites end. Minimize the makespan. Answer with a start time and a worker for each task.

Workers: 2  
Success threshold ratio: 1.0

| Task | Duration |
|---|---|
| T1 | 1 |
| T2 | 1 |
| T3 | 2 |
| T4 | 2 |

Prerequisites: T1 → T4

### planning-d1-565d498f9c44

- Difficulty: 1
- Public hash: `4ad37c83122ac4141d998e41cba4d5f71eb9303392186706f07142c6ffe26355`

Schedule all tasks on 2 identical workers. A task runs without interruption on one worker, and starts only after all its prerequisites end. Minimize the makespan. Answer with a start time and a worker for each task.

Workers: 2  
Success threshold ratio: 1.0

| Task | Duration |
|---|---|
| T1 | 2 |
| T2 | 2 |
| T3 | 4 |
| T4 | 4 |

Prerequisites: T1 → T2, T2 → T3, T3 → T4

### planning-d1-80eae196dfe8

- Difficulty: 1
- Public hash: `3a2f1d34828fa23965e7e012608c45e0a01a72cdd28eb56229b7a93fa1489b1d`

Schedule all tasks on 2 identical workers. A task runs without interruption on one worker, and starts only after all its prerequisites end. Minimize the makespan. Answer with a start time and a worker for each task.

Workers: 2  
Success threshold ratio: 1.0

| Task | Duration |
|---|---|
| T1 | 3 |
| T2 | 3 |
| T3 | 3 |
| T4 | 2 |

Prerequisites: T2 → T3

### planning-d1-a0d2f51b2541

- Difficulty: 1
- Public hash: `24d302076480b12605406e38b98196e159168234096baec747206c076cccd10f`

Schedule all tasks on 2 identical workers. A task runs without interruption on one worker, and starts only after all its prerequisites end. Minimize the makespan. Answer with a start time and a worker for each task.

Workers: 2  
Success threshold ratio: 1.0

| Task | Duration |
|---|---|
| T1 | 1 |
| T2 | 2 |
| T3 | 4 |
| T4 | 2 |

Prerequisites: T1 → T3, T1 → T4, T3 → T4

### planning-d2-6ad1a410a6ab

- Difficulty: 2
- Public hash: `b0a22b71dcd86993677e44306eb709f1df31c0b9825d0c342197f39df3d9bcbb`

Schedule all tasks on 2 identical workers. A task runs without interruption on one worker, and starts only after all its prerequisites end. Minimize the makespan. Answer with a start time and a worker for each task.

Workers: 2  
Success threshold ratio: 1.0

| Task | Duration |
|---|---|
| T1 | 1 |
| T2 | 3 |
| T3 | 1 |
| T4 | 3 |
| T5 | 6 |

Prerequisites: T1 → T2, T1 → T4, T3 → T4, T4 → T5

### planning-d2-edbe9e1bc173

- Difficulty: 2
- Public hash: `e43f61145788f39e93afc0afa6274c0b8bce605183653fc032b058875ad56f78`

Schedule all tasks on 3 identical workers. A task runs without interruption on one worker, and starts only after all its prerequisites end. Minimize the makespan. Answer with a start time and a worker for each task.

Workers: 3  
Success threshold ratio: 1.0

| Task | Duration |
|---|---|
| T1 | 1 |
| T2 | 6 |
| T3 | 3 |
| T4 | 2 |
| T5 | 1 |

Prerequisites: T1 → T2, T2 → T3, T2 → T4, T1 → T5, T3 → T5, T4 → T5

### planning-d2-5e6ae63834e6

- Difficulty: 2
- Public hash: `e1b747e6f631c9395d4d07102bd48a414a0e07a0d1bc89c8a246fbe72c504de7`

Schedule all tasks on 3 identical workers. A task runs without interruption on one worker, and starts only after all its prerequisites end. Minimize the makespan. Answer with a start time and a worker for each task.

Workers: 3  
Success threshold ratio: 1.0

| Task | Duration |
|---|---|
| T1 | 4 |
| T2 | 4 |
| T3 | 2 |
| T4 | 5 |
| T5 | 4 |

Prerequisites: T1 → T3, T2 → T3, T3 → T4, T1 → T5, T2 → T5, T4 → T5

### planning-d2-ea3bd7c0b901

- Difficulty: 2
- Public hash: `82a7df92722a98dff6fc190fb5fb7435932379f40811953f9557b4d679fa5ec3`

Schedule all tasks on 2 identical workers. A task runs without interruption on one worker, and starts only after all its prerequisites end. Minimize the makespan. Answer with a start time and a worker for each task.

Workers: 2  
Success threshold ratio: 1.0

| Task | Duration |
|---|---|
| T1 | 3 |
| T2 | 2 |
| T3 | 3 |
| T4 | 6 |
| T5 | 4 |

Prerequisites: T1 → T2, T1 → T3, T2 → T3, T1 → T5, T4 → T5

### planning-d2-640fe715d98d

- Difficulty: 2
- Public hash: `9c718f4b208e78f1ed655f6861e02e5d06837fa1fc29ef311811953bc6a7f6d8`

Schedule all tasks on 3 identical workers. A task runs without interruption on one worker, and starts only after all its prerequisites end. Minimize the makespan. Answer with a start time and a worker for each task.

Workers: 3  
Success threshold ratio: 1.0

| Task | Duration |
|---|---|
| T1 | 6 |
| T2 | 3 |
| T3 | 6 |
| T4 | 4 |
| T5 | 2 |

Prerequisites: T1 → T2, T2 → T3, T3 → T4, T2 → T5

### planning-d3-320e2ac4879d

- Difficulty: 3
- Public hash: `94d2d50bf307bd136bd22385703185fb7fa67c428834a904d598d5e3c9eec053`

Schedule all tasks on 3 identical workers. A task runs without interruption on one worker, and starts only after all its prerequisites end. Minimize the makespan. Answer with a start time and a worker for each task.

Workers: 3  
Success threshold ratio: 1.0

| Task | Duration |
|---|---|
| T1 | 1 |
| T2 | 5 |
| T3 | 5 |
| T4 | 7 |
| T5 | 2 |
| T6 | 4 |
| T7 | 1 |

Prerequisites: T1 → T3, T2 → T3, T1 → T5, T5 → T6, T1 → T7, T2 → T7, T5 → T7

### planning-d3-09666a6cdbda

- Difficulty: 3
- Public hash: `6c9f165bc90104d750b20c06602e769220a52953681c26125bb4d8a4f6085447`

Schedule all tasks on 2 identical workers. A task runs without interruption on one worker, and starts only after all its prerequisites end. Minimize the makespan. Answer with a start time and a worker for each task.

Workers: 2  
Success threshold ratio: 1.0

| Task | Duration |
|---|---|
| T1 | 2 |
| T2 | 9 |
| T3 | 7 |
| T4 | 6 |
| T5 | 1 |
| T6 | 2 |
| T7 | 9 |

Prerequisites: T1 → T4, T2 → T4, T3 → T4, T4 → T5, T1 → T6, T4 → T6, T1 → T7, T3 → T7, T4 → T7

### planning-d3-c904a7885e73

- Difficulty: 3
- Public hash: `1844cc96f4e680a94f80875dffa979a36695d5b2689a796647fe49c6dce487f7`

Schedule all tasks on 3 identical workers. A task runs without interruption on one worker, and starts only after all its prerequisites end. Minimize the makespan. Answer with a start time and a worker for each task.

Workers: 3  
Success threshold ratio: 1.0

| Task | Duration |
|---|---|
| T1 | 2 |
| T2 | 5 |
| T3 | 7 |
| T4 | 6 |
| T5 | 7 |
| T6 | 7 |
| T7 | 5 |

Prerequisites: T1 → T2, T1 → T3, T2 → T6, T5 → T6, T2 → T7, T6 → T7

### planning-d3-ef072ea61a2b

- Difficulty: 3
- Public hash: `eb2990c0e2ed7f610a14c1396452d38181475317af4b88179af321c899b3ebd0`

Schedule all tasks on 3 identical workers. A task runs without interruption on one worker, and starts only after all its prerequisites end. Minimize the makespan. Answer with a start time and a worker for each task.

Workers: 3  
Success threshold ratio: 1.0

| Task | Duration |
|---|---|
| T1 | 2 |
| T2 | 3 |
| T3 | 1 |
| T4 | 6 |
| T5 | 4 |
| T6 | 2 |
| T7 | 8 |

Prerequisites: T1 → T3, T2 → T3, T3 → T4, T2 → T5, T3 → T5, T4 → T5, T4 → T6, T3 → T7, T5 → T7

### planning-d3-47342c808ba9

- Difficulty: 3
- Public hash: `7862c128d44b583035ad2a2f9e0e0d40b1b7434bf637613e36b466a9e5f0ca0a`

Schedule all tasks on 2 identical workers. A task runs without interruption on one worker, and starts only after all its prerequisites end. Minimize the makespan. Answer with a start time and a worker for each task.

Workers: 2  
Success threshold ratio: 1.0

| Task | Duration |
|---|---|
| T1 | 9 |
| T2 | 3 |
| T3 | 3 |
| T4 | 2 |
| T5 | 4 |
| T6 | 5 |
| T7 | 5 |

Prerequisites: T1 → T2, T3 → T4, T1 → T5, T2 → T5, T2 → T6, T5 → T6, T4 → T7, T5 → T7

## Cloud

### cloud-d1-cb2fe305a8f4

- Difficulty: 1
- Public hash: `dea94df66c7b561ddc7077c33863fc359df5e2da41f80333c0722859b466d640`

Synthetic incident. Services call each other along the listed edges (caller, callee). Using the metrics, name the root-cause service, the fault type (one of ['bad_deploy', 'cpu_saturation', 'memory_leak', 'pool_exhaustion']) and the remediation action (one of ['increase_connection_pool', 'restart_service', 'rollback_deploy', 'scale_out']).

Call edges (caller → callee): orders → gateway, orders → reviews, orders → inventory

| Service | CPU % | DB pool wait ms | Error rate | Mem trend MB/h | Min since deploy | p95 ms |
|---|---|---|---|---|---|---|
| gateway | 70 | 12 | 0.002 | 15 | 3964 | 41 |
| inventory | 64 | 1200 | 0.279 | 3 | 1965 | 1515 |
| orders | 61 | 10 | 0.07 | 8 | 713 | 2099 |
| reviews | 55 | 14 | 0.01 | 11 | 3518 | 49 |

### cloud-d1-b0b28f09cf6b

- Difficulty: 1
- Public hash: `420c91f4434a45a736d445914ce54e8d8db9a43fc8414ba3dc6fcaf1064d9c8c`

Synthetic incident. Services call each other along the listed edges (caller, callee). Using the metrics, name the root-cause service, the fault type (one of ['bad_deploy', 'cpu_saturation', 'memory_leak', 'pool_exhaustion']) and the remediation action (one of ['increase_connection_pool', 'restart_service', 'rollback_deploy', 'scale_out']).

Call edges (caller → callee): orders → shipping, shipping → notify, orders → reviews

| Service | CPU % | DB pool wait ms | Error rate | Mem trend MB/h | Min since deploy | p95 ms |
|---|---|---|---|---|---|---|
| notify | 64 | 9 | 0.32 | 13 | 9 | 2321 |
| orders | 57 | 13 | 0.153 | 17 | 3018 | 1333 |
| reviews | 61 | 12 | 0.005 | 2 | 4806 | 134 |
| shipping | 65 | 10 | 0.077 | 12 | 4011 | 2134 |

### cloud-d1-6591b7f29481

- Difficulty: 1
- Public hash: `45d801cb3e762d8ce8bfd0b4e6e27607133c25c9f63038d591ec60605cbeb3ee`

Synthetic incident. Services call each other along the listed edges (caller, callee). Using the metrics, name the root-cause service, the fault type (one of ['bad_deploy', 'cpu_saturation', 'memory_leak', 'pool_exhaustion']) and the remediation action (one of ['increase_connection_pool', 'restart_service', 'rollback_deploy', 'scale_out']).

Call edges (caller → callee): reviews → orders, orders → auth, orders → gateway

| Service | CPU % | DB pool wait ms | Error rate | Mem trend MB/h | Min since deploy | p95 ms |
|---|---|---|---|---|---|---|
| auth | 37 | 11 | 0.004 | 15 | 3652 | 72 |
| gateway | 66 | 766 | 0.275 | 7 | 3387 | 2312 |
| orders | 55 | 1 | 0.097 | 16 | 4080 | 1988 |
| reviews | 57 | 14 | 0.167 | 9 | 1171 | 1082 |

### cloud-d1-a441f037f40c

- Difficulty: 1
- Public hash: `f91f3af82e2c9da23865ef1a31915f7101a0141058a9a0a98b3b06dc8fe71700`

Synthetic incident. Services call each other along the listed edges (caller, callee). Using the metrics, name the root-cause service, the fault type (one of ['bad_deploy', 'cpu_saturation', 'memory_leak', 'pool_exhaustion']) and the remediation action (one of ['increase_connection_pool', 'restart_service', 'rollback_deploy', 'scale_out']).

Call edges (caller → callee): catalog → inventory, catalog → notify, notify → shipping

| Service | CPU % | DB pool wait ms | Error rate | Mem trend MB/h | Min since deploy | p95 ms |
|---|---|---|---|---|---|---|
| catalog | 64 | 9 | 0.169 | 17 | 1214 | 2225 |
| inventory | 67 | 14 | 0.002 | 7 | 4559 | 73 |
| notify | 38 | 868 | 0.233 | 15 | 4990 | 1558 |
| shipping | 43 | 5 | 0.002 | 15 | 2656 | 61 |

### cloud-d1-74897f278ce7

- Difficulty: 1
- Public hash: `af22bc9b3c1f04be6f1054ac5fe262f49258134240418f1fb36c80bdf54dfc13`

Synthetic incident. Services call each other along the listed edges (caller, callee). Using the metrics, name the root-cause service, the fault type (one of ['bad_deploy', 'cpu_saturation', 'memory_leak', 'pool_exhaustion']) and the remediation action (one of ['increase_connection_pool', 'restart_service', 'rollback_deploy', 'scale_out']).

Call edges (caller → callee): reviews → recs, recs → auth, auth → shipping

| Service | CPU % | DB pool wait ms | Error rate | Mem trend MB/h | Min since deploy | p95 ms |
|---|---|---|---|---|---|---|
| auth | 63 | 6 | 0.119 | 7 | 3856 | 2256 |
| recs | 68 | 1 | 0.17 | 18 | 3562 | 1458 |
| reviews | 55 | 8 | 0.186 | 17 | 2061 | 2297 |
| shipping | 60 | 11 | 0.472 | 275 | 1728 | 2236 |

### cloud-d2-88915485eabc

- Difficulty: 2
- Public hash: `5a6fc79e73e2dcc423cecca77867c2e3533379a024aae3f265e43c86f5d67967`

Synthetic incident. Services call each other along the listed edges (caller, callee). Using the metrics, name the root-cause service, the fault type (one of ['bad_deploy', 'cpu_saturation', 'memory_leak', 'pool_exhaustion']) and the remediation action (one of ['increase_connection_pool', 'restart_service', 'rollback_deploy', 'scale_out']).

Call edges (caller → callee): search → orders, orders → gateway, gateway → recs, recs → notify, gateway → reviews

| Service | CPU % | DB pool wait ms | Error rate | Mem trend MB/h | Min since deploy | p95 ms |
|---|---|---|---|---|---|---|
| gateway | 58 | 80 | 0.151 | 16 | 3632 | 1151 |
| notify | 94 | 5 | 0.319 | 7 | 2798 | 1695 |
| orders | 59 | 13 | 0.114 | 1 | 2008 | 1609 |
| recs | 38 | 11 | 0.151 | 7 | 80 | 1098 |
| reviews | 62 | 12 | 0.004 | 5 | 4721 | 67 |
| search | 43 | 9 | 0.163 | 13 | 3657 | 1891 |

### cloud-d2-3ea0daac7124

- Difficulty: 2
- Public hash: `6d6ba6f47d97c7b51e391a7c0771b2aaafd7b45e9395db604410f8b4251b47a9`

Synthetic incident. Services call each other along the listed edges (caller, callee). Using the metrics, name the root-cause service, the fault type (one of ['bad_deploy', 'cpu_saturation', 'memory_leak', 'pool_exhaustion']) and the remediation action (one of ['increase_connection_pool', 'restart_service', 'rollback_deploy', 'scale_out']).

Call edges (caller → callee): inventory → cart, cart → billing, cart → payments, payments → search, cart → notify

| Service | CPU % | DB pool wait ms | Error rate | Mem trend MB/h | Min since deploy | p95 ms |
|---|---|---|---|---|---|---|
| billing | 64 | 6 | 0.004 | 18 | 1129 | 63 |
| cart | 41 | 7 | 0.182 | 14 | 3839 | 2466 |
| inventory | 39 | 60 | 0.063 | 3 | 3342 | 1848 |
| notify | 67 | 15 | 0.009 | 18 | 2402 | 177 |
| payments | 43 | 9 | 0.397 | 17 | 20 | 2069 |
| search | 36 | 3 | 0.006 | 20 | 4922 | 104 |

### cloud-d2-00625a5224f3

- Difficulty: 2
- Public hash: `5d716f0fffb6ef7448ba323004fc8394901d048b1be0b81c04d95df64ed66261`

Synthetic incident. Services call each other along the listed edges (caller, callee). Using the metrics, name the root-cause service, the fault type (one of ['bad_deploy', 'cpu_saturation', 'memory_leak', 'pool_exhaustion']) and the remediation action (one of ['increase_connection_pool', 'restart_service', 'rollback_deploy', 'scale_out']).

Call edges (caller → callee): gateway → billing, gateway → cart, gateway → recs, cart → auth, auth → notify

| Service | CPU % | DB pool wait ms | Error rate | Mem trend MB/h | Min since deploy | p95 ms |
|---|---|---|---|---|---|---|
| auth | 48 | 7 | 0.001 | 12 | 3007 | 104 |
| billing | 66 | 0 | 0.431 | 282 | 1152 | 1620 |
| cart | 60 | 1 | 0.008 | 19 | 1921 | 198 |
| gateway | 62 | 10 | 0.182 | 5 | 3368 | 1330 |
| notify | 47 | 12 | 0.006 | 8 | 2910 | 73 |
| recs | 55 | 2 | 0.002 | 2 | 2817 | 137 |

### cloud-d2-241e3400441b

- Difficulty: 2
- Public hash: `41fab69ed33f1d6b6e9e75b59ee48b9505c2864a54adba2c39b4dfd18098ac34`

Synthetic incident. Services call each other along the listed edges (caller, callee). Using the metrics, name the root-cause service, the fault type (one of ['bad_deploy', 'cpu_saturation', 'memory_leak', 'pool_exhaustion']) and the remediation action (one of ['increase_connection_pool', 'restart_service', 'rollback_deploy', 'scale_out']).

Call edges (caller → callee): shipping → notify, shipping → catalog, notify → inventory, catalog → reviews, inventory → gateway

| Service | CPU % | DB pool wait ms | Error rate | Mem trend MB/h | Min since deploy | p95 ms |
|---|---|---|---|---|---|---|
| catalog | 47 | 10 | 0.001 | 12 | 1214 | 95 |
| gateway | 50 | 7 | 0.006 | 12 | 4933 | 151 |
| inventory | 50 | 6 | 0.005 | 60 | 2012 | 188 |
| notify | 96 | 11 | 0.201 | 5 | 4866 | 1433 |
| reviews | 38 | 12 | 0.008 | 9 | 2473 | 127 |
| shipping | 44 | 10 | 0.164 | 15 | 1610 | 1073 |

### cloud-d2-8800944a0601

- Difficulty: 2
- Public hash: `0db53f86a7a62577aaa9ec8c479656e2d45d1af2e335ada1c1f40f414affd82e`

Synthetic incident. Services call each other along the listed edges (caller, callee). Using the metrics, name the root-cause service, the fault type (one of ['bad_deploy', 'cpu_saturation', 'memory_leak', 'pool_exhaustion']) and the remediation action (one of ['increase_connection_pool', 'restart_service', 'rollback_deploy', 'scale_out']).

Call edges (caller → callee): shipping → reviews, reviews → auth, reviews → gateway, reviews → profile, shipping → recs

| Service | CPU % | DB pool wait ms | Error rate | Mem trend MB/h | Min since deploy | p95 ms |
|---|---|---|---|---|---|---|
| auth | 53 | 10 | 0.004 | 19 | 681 | 168 |
| gateway | 58 | 6 | 0.002 | 14 | 1567 | 44 |
| profile | 48 | 13 | 0.01 | 10 | 80 | 174 |
| recs | 43 | 7 | 0.006 | 4 | 3396 | 87 |
| reviews | 64 | 1 | 0.298 | 255 | 1088 | 1224 |
| shipping | 58 | 13 | 0.104 | 15 | 4989 | 931 |

### cloud-d3-071243d43125

- Difficulty: 3
- Public hash: `c44d8573702930c023394dceb04d9cf0b9dc1fd8981184784b26248d4a3e41f0`

Synthetic incident. Services call each other along the listed edges (caller, callee). Using the metrics, name the root-cause service, the fault type (one of ['bad_deploy', 'cpu_saturation', 'memory_leak', 'pool_exhaustion']) and the remediation action (one of ['increase_connection_pool', 'restart_service', 'rollback_deploy', 'scale_out']).

Call edges (caller → callee): cart → auth, auth → shipping, auth → billing, cart → inventory, billing → notify, auth → profile, billing → recs, inventory → orders

| Service | CPU % | DB pool wait ms | Error rate | Mem trend MB/h | Min since deploy | p95 ms |
|---|---|---|---|---|---|---|
| auth | 38 | 1 | 0.001 | 13 | 909 | 45 |
| billing | 48 | 13 | 0.007 | 19 | 4336 | 52 |
| cart | 70 | 6 | 0.176 | 3 | 2809 | 1932 |
| inventory | 44 | 1145 | 0.466 | 4 | 4286 | 2001 |
| notify | 67 | 12 | 0.008 | 8 | 2417 | 179 |
| orders | 50 | 5 | 0.006 | 18 | 1878 | 193 |
| profile | 65 | 13 | 0.001 | 15 | 80 | 92 |
| recs | 45 | 15 | 0.006 | 20 | 3459 | 182 |
| shipping | 48 | 6 | 0.007 | 15 | 4774 | 169 |

### cloud-d3-cf791bc11fbe

- Difficulty: 3
- Public hash: `b091e4a5bcdb18346f3d0eaa0550ea910a3991af55810dbfe17645e6cd74b6d0`

Synthetic incident. Services call each other along the listed edges (caller, callee). Using the metrics, name the root-cause service, the fault type (one of ['bad_deploy', 'cpu_saturation', 'memory_leak', 'pool_exhaustion']) and the remediation action (one of ['increase_connection_pool', 'restart_service', 'rollback_deploy', 'scale_out']).

Call edges (caller → callee): recs → gateway, recs → inventory, inventory → orders, recs → billing, billing → catalog, recs → auth, billing → shipping, shipping → reviews

| Service | CPU % | DB pool wait ms | Error rate | Mem trend MB/h | Min since deploy | p95 ms |
|---|---|---|---|---|---|---|
| auth | 48 | 13 | 0.007 | 4 | 4550 | 54 |
| billing | 93 | 2 | 0.463 | 18 | 2988 | 2459 |
| catalog | 57 | 2 | 0.01 | 5 | 2536 | 77 |
| gateway | 53 | 7 | 0.009 | 19 | 697 | 199 |
| inventory | 35 | 4 | 0.003 | 1 | 3997 | 104 |
| orders | 41 | 2 | 0.007 | 2 | 2200 | 163 |
| recs | 40 | 9 | 0.102 | 15 | 4722 | 2380 |
| reviews | 35 | 9 | 0.002 | 19 | 4233 | 163 |
| shipping | 35 | 9 | 0.001 | 17 | 3757 | 145 |

### cloud-d3-535d2549ae91

- Difficulty: 3
- Public hash: `afb7f42ae9466234b9ca59518b41626349d758810eeef0463f22600811464895`

Synthetic incident. Services call each other along the listed edges (caller, callee). Using the metrics, name the root-cause service, the fault type (one of ['bad_deploy', 'cpu_saturation', 'memory_leak', 'pool_exhaustion']) and the remediation action (one of ['increase_connection_pool', 'restart_service', 'rollback_deploy', 'scale_out']).

Call edges (caller → callee): shipping → search, search → notify, shipping → billing, notify → recs, billing → orders, orders → inventory, search → cart, billing → payments

| Service | CPU % | DB pool wait ms | Error rate | Mem trend MB/h | Min since deploy | p95 ms |
|---|---|---|---|---|---|---|
| billing | 70 | 9 | 0.002 | 18 | 3446 | 111 |
| cart | 44 | 80 | 0.003 | 14 | 918 | 125 |
| inventory | 69 | 12 | 0.005 | 80 | 844 | 141 |
| notify | 56 | 3 | 0.002 | 14 | 2570 | 106 |
| orders | 57 | 4 | 0.004 | 5 | 1561 | 112 |
| payments | 49 | 3 | 0.008 | 5 | 4420 | 154 |
| recs | 62 | 1 | 0.003 | 8 | 80 | 82 |
| search | 36 | 686 | 0.352 | 15 | 3027 | 1535 |
| shipping | 50 | 6 | 0.098 | 1 | 1872 | 1332 |

### cloud-d3-86f539d02e61

- Difficulty: 3
- Public hash: `7b4704fc0a4c813dcfed23a881edbcffb1bee8eba78e4dca959dc1ff208c103d`

Synthetic incident. Services call each other along the listed edges (caller, callee). Using the metrics, name the root-cause service, the fault type (one of ['bad_deploy', 'cpu_saturation', 'memory_leak', 'pool_exhaustion']) and the remediation action (one of ['increase_connection_pool', 'restart_service', 'rollback_deploy', 'scale_out']).

Call edges (caller → callee): notify → shipping, shipping → search, search → billing, shipping → catalog, billing → profile, search → inventory, search → auth, search → orders

| Service | CPU % | DB pool wait ms | Error rate | Mem trend MB/h | Min since deploy | p95 ms |
|---|---|---|---|---|---|---|
| auth | 39 | 2 | 0.007 | 10 | 834 | 163 |
| billing | 97 | 5 | 0.466 | 6 | 1759 | 1601 |
| catalog | 64 | 13 | 0.003 | 20 | 2471 | 45 |
| inventory | 61 | 3 | 0.004 | 11 | 60 | 64 |
| notify | 36 | 12 | 0.051 | 15 | 670 | 2043 |
| orders | 69 | 11 | 0.001 | 80 | 3215 | 102 |
| profile | 49 | 6 | 0.007 | 6 | 2304 | 69 |
| search | 56 | 11 | 0.086 | 13 | 3709 | 1437 |
| shipping | 80 | 8 | 0.055 | 8 | 4881 | 1113 |

### cloud-d3-f17314cdb0d2

- Difficulty: 3
- Public hash: `982d7c48c701847248155115ab5594dfd4a5834e87f4b19cddddaab3e9df78f2`

Synthetic incident. Services call each other along the listed edges (caller, callee). Using the metrics, name the root-cause service, the fault type (one of ['bad_deploy', 'cpu_saturation', 'memory_leak', 'pool_exhaustion']) and the remediation action (one of ['increase_connection_pool', 'restart_service', 'rollback_deploy', 'scale_out']).

Call edges (caller → callee): profile → recs, profile → payments, recs → search, profile → reviews, payments → notify, search → gateway, profile → catalog, reviews → inventory

| Service | CPU % | DB pool wait ms | Error rate | Mem trend MB/h | Min since deploy | p95 ms |
|---|---|---|---|---|---|---|
| catalog | 59 | 13 | 0.007 | 0 | 3417 | 160 |
| gateway | 48 | 15 | 0.005 | 16 | 3669 | 72 |
| inventory | 63 | 5 | 0.008 | 8 | 3193 | 132 |
| notify | 63 | 0 | 0.005 | 17 | 4329 | 76 |
| payments | 48 | 15 | 0.008 | 15 | 853 | 58 |
| profile | 80 | 5 | 0.095 | 13 | 2443 | 1957 |
| recs | 62 | 6 | 0.142 | 6 | 4170 | 2275 |
| reviews | 39 | 3 | 0.0 | 15 | 1575 | 104 |
| search | 53 | 3 | 0.482 | 223 | 4310 | 1189 |

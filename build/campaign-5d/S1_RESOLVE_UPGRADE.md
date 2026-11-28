# Learning episode 2: local upgrade of site.ref-resolve to contract 1.1.0 (honour `<base href>`)

Target chosen by the sleep cycle. Ranking at cycle 3: `OPERATOR:site.ref-resolve:wrong` scored priority 1.0 (from operator feedback with V-06 evidence), ahead of the exhausted extract signature at 0.33. Producer: `openai/gpt-oss-20b`, local runtime. Assistance: LOCAL_HIVE. The 1.1.0 contract and suite were written by the independent verifier (V-07).

| Attempt | Experiment | Calls | Proposals | Dev (10) | Verdict |
|---|---|---|---|---|---|
| 1 (cycle 3, 28 Nov 18:22Z) | d-a5d6210261ec9e42f831 | 2 (one a 35-token refusal) | 1 | 3 | BUDGET_EXHAUSTED: in_tokens. Each call carried 14,407 prompt tokens, so only 2 calls fit the signed 36,000 cap |

Parent v1 on the new 1.1.0 hidden set: 7/24 (verdict FAIL). The scripted baseline: 1/24.

Process repair WO-08 (a6d3a60), external infrastructure: improvement and upgrade prompts now fit the plan's 8,000-token builder packet. The real record went from 14,407 to about 7,777 tokens. Cases the parent fails come first, and feedback is kept. The hypothesis for attempt 2 was frozen before it ran: the prompt size, not the model, ended attempt 1. With about 4 calls inside the same caps, a feedback round becomes possible.

Attempt 2 is the last one allowed for base v1. It runs at the next sleep cycle, at about 14:23 PT on 28 Nov.

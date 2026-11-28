# Learning episode 2: local upgrade of site.ref-resolve to contract 1.1.0 (honour `<base href>`)

Target chosen by the sleep cycle. Ranking at cycle 3: `OPERATOR:site.ref-resolve:wrong` scored priority 1.0 (from operator feedback with V-06 evidence), ahead of the exhausted extract signature at 0.33. Producer: `openai/gpt-oss-20b`, local runtime. Assistance: LOCAL_HIVE. The 1.1.0 contract and suite were written by the independent verifier (V-07).

| Attempt | Experiment | Calls | Proposals | Dev (10) | Verdict |
|---|---|---|---|---|---|
| 1 (cycle 3, 28 Nov 18:22Z) | d-a5d6210261ec9e42f831 | 2 (one a 35-token refusal) | 1 | 3 | BUDGET_EXHAUSTED: in_tokens. Each call carried 14,407 prompt tokens, so only 2 calls fit the signed 36,000 cap |

Parent v1 on the new 1.1.0 hidden set: 7/24 (verdict FAIL). The scripted baseline: 1/24.

Process repair WO-08 (a6d3a60), external infrastructure: improvement and upgrade prompts now fit the plan's 8,000-token builder packet. The real record went from 14,407 to about 7,777 tokens. Cases the parent fails come first, and feedback is kept. The hypothesis for attempt 2 was frozen before it ran: the prompt size, not the model, ended attempt 1. With about 4 calls inside the same caps, a feedback round becomes possible.

Attempt 2 is the last one allowed for base v1. It runs at the next sleep cycle, at about 14:23 PT on 28 Nov.

## Attempt 2 (sleep cycle 4, 28 Nov 22:33Z), experiment d-bdc76d2986e5b600d3da: REJECTED
- The cycle was due after a real audit job on the newest local release, fd6d09b (`j-83b7394f482f`), added a new episode. Ranking: extract 1.33 (no allowance left, skipped), then resolve 0.5, which was chosen.
- With the WO-08 prompt (about 7.9k tokens), 4 calls fit. That gave 2 proposals, both 3/10 dev: proposal 1 ignored the base; proposal 2 classed the base href itself as escapes-root. Then the signed 36,000 input-token cap was spent (`BUDGET_EXHAUSTED`).
- The improvement limit for site.ref-resolve v1 is now exhausted: 2 of 2 experiments used.

**Local learning so far:** 4 of 4 experiments over two targets were correctly REJECTED, and there was no capability gain. The best result was extract attempt 2, which gained 9 qualification cases but regressed 2. The local model `openai/gpt-oss-20b` did not produce an admissible repair within the signed discovery limits.

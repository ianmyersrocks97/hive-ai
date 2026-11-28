# Learning episode 1: local repair of site.ref-extract (A4), both allowed attempts REJECTED

The target was chosen by the sleep cycle: failure signature `VERIFICATION_FAILED:site.ref-extract`, from episode `j-41e9c9555733` (A4, fd6d09b). Assistance: LOCAL_HIVE. The producer was `openai/gpt-oss-20b` (local LM Studio) under the local-runtime profile; no hosted inference.

The gate was frozen before generation:
- every dev case passes, including the disclosed repro;
- the fresh generated hidden set passes;
- on the sealed 62-case qualification set (`ecc1b0fd…`, V-01), no case the parent passed regresses, and at least one case the parent failed is gained.

| Attempt | Experiment | Calls | Proposals | Dev (9) | Qualification | Verdict |
|---|---|---|---|---|---|---|
| 1 (maintenance 1, 28 Nov 10:20Z) | d-a06919cde9fa77666b74 | 4 | 2 | 8, 8 (repro failed) | not reached | REJECTED (6000 out-token cap spent) |
| 2 (maintenance 2, 28 Nov 14:20Z) | d-ad51df7f5198b8d4f166 | 3 | 2 | 8, **9** | parent 47/62, candidate **54/62**: gained 9, **regressed 2** | REJECTED (no-regression rule) |

**Between attempts** (WO-05, 7d00347): attempt 1 showed the proposer only 6000 of the parent's 7992 characters and base64-elided dev inputs. Attempt 2 showed the whole parent and the decoded public inputs. With that change the local model repaired the A4 reproduction and 9 withheld cases, but broke 2 cases the parent passed. The gate correctly refused it.

**Outcome:**
- The signed limit of 2 improvement experiments per base version is exhausted for site.ref-extract v1, so no further attempt is allowed on this base. It may reopen only with a changed dependency or materially new evidence.
- A4 remains a known failure of the release.
- This is a correct rejection, which is evidence that the loop works. It is **not** a capability gain.

**Spend:** 7 runtime attempts out of the day-0 cap of 48, and $0 external API.

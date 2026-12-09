Verified C:/hive-work/cmp, build/prototype @63a32e2; canonical c5d unchanged by this worker.

Changed executable_skills.py, skill_specialist.py, test_learning_evidence.py: grounded visual PASS/FAIL now labels pending invocations; features stay unchanged. FAIL needs its matching filed receipt. Checks: 35 passed/1 symlink skip (learning-takeover-focused.xml).

Next, from C:/hive-work/cmp, each invocation a fresh process:

```powershell
$env:PYTHONPATH='C:/hive-work/cmp/src'
$s='C:/hive-work/demo/c5d'
python -m hive --store $s work visual sj-10b4b5a5cc5b
python -m hive --store $s work visual sj-10b4b5a5cc5b --receipt $receipt
python -m hive --store $s work skill-run --skill sk-d5874fbcac51 --contract build/function-first/jobs/alarm-banner-cutout-skill.contract.json
python -c "import json;from hive.skill_specialist import export_dataset,readiness;d=export_dataset(r'C:/hive-work/demo/c5d');print(json.dumps({'dataset':d,'readiness':readiness(d)}))"
```

Set $receipt to genuine review JSON using the first command's exact template/hashes and real screenshot paths. PASS captures #visual and reinstates the skill (.7 applicability). Review the new job visually before export.

Inspection: 0 labels; two .kt jobs/one group; no grounded decline. Need 12 labels/4 positives/4 negatives/3 groups. Ranker stays shadow. Remaining 10,128 tokens/425.811s fits one maximal edit. No calls/grants. Runtime issue: skill-run caches AWAITING_CHECK; read current job status after review.

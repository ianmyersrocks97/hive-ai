# Customization check (plan 7.3): operator preference persists through a restart and changes behaviour

1. While the supervisor was stopped (28 Nov 06:27 PT), on store `C:/hive-work/demo/c5d`:
   - `hive job prefs set report_format markdown`
   - `hive job prefs set max_job_wall_s 300`, which tightens the default 600 s goal wall budget. It can only tighten.
2. The supervisor restarted as a new process (ops/run-supervisor.cmd).
3. The new job `j-803453bd2ef7` (A-workflow regression input 0b3854a) completed VERIFIED.
   - `prefs_used = {report_format: markdown, max_job_wall_s: 300, effective_wall_s: 300}`
   - `hive job result` renders markdown instead of JSON.
4. Contracts and limits are unchanged. `max_job_wall_s` cannot raise any limit (tests/test_supervisor.py).

Caveat: this input's capability execution was answered from retained results (0 model calls, 1.7 s). It proves the preference path. It does not prove new-input execution, which is done separately with the P1–P4 probes.

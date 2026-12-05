# Independent post-restart repeat result

PASS: all four jobs reached VERIFIED and the unchanged frozen oracle passed each contract, output manifest, independent HTML reference and exact ZIP byte check. A and each B ZIP contains one file; C contains four. The source inputs are repeats, not newly unseen. CSS is covered by the production observer, and visual quality was not assessed.

All four were recorded QUEUED after old supervisor PID 34680 was confirmed dead and before resume; the replacement PID was 33260 with a distinct recorded start token. Stop request to resume request was 38.418 seconds. This is a supervisor-process restart, not a host reboot.

B-memory retrieved a procedure from earlier VERIFIED job `wo-4f70430b20b3cdff` and cited it in the package proposer reply. Its content-addressed origin episode also says VERIFIED. It did **not** retrieve repeat A's newly retained procedure; therefore this run does not establish A-to-B transfer. B-control retrieved no procedures.

Both B jobs used four calls. B-memory used 2.844 active seconds, 1,704 input and 268 output tokens; control used 3.344 seconds, 1,400 input and 313 output tokens. This single fixed-order pair does not establish a causal memory benefit or a fair model-speed comparison. C used zero model calls. Per-case records and oracle JSON are preserved alongside this report.

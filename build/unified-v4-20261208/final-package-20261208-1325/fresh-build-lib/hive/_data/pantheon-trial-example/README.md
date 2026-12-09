# Public synthetic recipe trial

This example compares the conventional case-sensitive substring method with a
fixed tokenized BM25 challenger. Both execute `pantheon.lexrank` through the
existing work-order runner. Method selection is an immutable input setting;
the recipe graph is shared. Recipe ID, qualification fingerprint and individual
run fingerprints remain separate identities. References were written by hand.

This is a deliberately constructed engineering fixture. It does not estimate
real-corpus relevance, qualify C07, establish independent evaluator lineages,
use a private holdout, train a model or authorize production activation.

From the source checkout, with Python and HIVE available:

```powershell
$env:PYTHONPATH = 'src'
$env:HIVE_RESOURCE_FIXTURE = '1'
$trialStore = Join-Path $env:TEMP ('hive-public-trial-' + [guid]::NewGuid().ToString('N'))
$planFile = 'configs/pantheon-trial-example/plan.json'
python -m hive.pantheon_trials --store $trialStore validate --plan $planFile
python -m hive.pantheon_trials --store $trialStore init --label 'disposable public synthetic trial'
$trial = python -m hive.pantheon_trials --store $trialStore freeze --plan $planFile | ConvertFrom-Json
python -m hive.pantheon_trials --store $trialStore run $trial.comparison
python -m hive.pantheon_trials --store $trialStore inspect $trial.comparison
$activated = python -m hive.pantheon_trials --store $trialStore activate $trial.comparison | ConvertFrom-Json
python -m hive.pantheon_trials --store $trialStore reuse $trial.comparison --case configs/pantheon-trial-example/later-public.json
python -m hive.pantheon_trials --store $trialStore rollback --target $activated.incumbent_checkpoint --expected-current $activated.checkpoint
```

The integrated spelling is `python -m hive --store <path> pantheon trials <action>`.
Installed Python packages expose the same standalone and integrated commands;
find the bundled example with
`python -c "from hive.resources import config_path; print(config_path('pantheon-trial-example'))"`.
No repository/Git metadata is invented for installed bytes.

Initialization requires a new empty Store directory and creates one explicitly
owned sibling `<store>.trial-inputs` directory because canonical work orders
forbid input overlapping the Store. Neither directory may relabel existing data.
`inspect` uses a disposable read-only SQLite snapshot and writes no source files
or sidecars. Repeat completed `freeze`, `run`, `reuse` and `activate` to resume or
retrieve existing evidence; canonical submission metadata may refresh, but no
new invocation, receipt or usage entry is created for completed work.

On equal checked quality selection reports INCONCLUSIVE and retains the frozen
incumbent. Activation then refuses. Later disjoint public fixture reuse can run
that retained incumbent after a complete no-gain decision. Rejected/failing
candidate history stays in the Store. Rollback requires the compatible prior
checkpoint and the exact current checkpoint.

Supported scope: two fixed one-node deterministic operator arms, 2–8 public
cases, one pinned S05 operator-envelope reference check per job, CPU batch
PRACTICE, R1 confined output, zero model calls and spend. Scalar scores use
`s05_exact_reference_acceptance` (1 accepted, 0 refuted), derived exclusively from
authenticated executed evidence. Models, R2/R3, production promotion, grants,
training, PANEL/CHORUS and generalization claims remain unsupported.

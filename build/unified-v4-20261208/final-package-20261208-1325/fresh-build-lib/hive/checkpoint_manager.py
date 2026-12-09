from .review_gate import evaluate


SELECTION_KIND = 'selection_activation'
FIXTURE_KEY = 'controlled_fixture_profile'
CANONICAL_STORES = ('c:/hive-work/demo/c5d',)
_UNSET = object()


class Checkpoints:
    def __init__(self, store): self.store = store
    def save(self, policy, evidence, approved=False):
        if type(approved) is not bool: raise ValueError('approval must be an explicit boolean')
        ref = self.store.put_artifact({'policy': policy, 'evidence': evidence, 'approved': approved})
        self.store.set('checkpoint:' + ref, True)
        return ref
    def _load(self, checkpoint_id):
        if not self.store.get('checkpoint:' + checkpoint_id, False): raise ValueError('unknown checkpoint')
        checkpoint = self.store.read_artifact(checkpoint_id)
        if not isinstance(checkpoint, dict) or checkpoint.get('approved') is not True or 'policy' not in checkpoint or 'evidence' not in checkpoint: raise ValueError('checkpoint is not approved')
        return checkpoint
    def record_review(self, checkpoint_id, gate_input):
        """Evaluate review_gate evidence for this checkpoint and store the verdict (promote needs PROMOTE)."""
        self._load(checkpoint_id)
        verdict = evaluate(gate_input)
        self.store.set('review:' + checkpoint_id, {'decision': verdict['decision'], 'reasons': verdict['reasons']})
        return verdict
    def _reviewed(self, checkpoint_id):
        verdict = self.store.get('review:' + checkpoint_id)
        return isinstance(verdict, dict) and verdict.get('decision') == 'PROMOTE'
    def _was_promoted(self, checkpoint_id):
        # current/previous cover stores promoted before the explicit marker existed.
        return bool(self.store.get('promoted:' + checkpoint_id)) or checkpoint_id in (self.store.get('current_checkpoint'), self.store.get('previous_checkpoint'))
    def promote(self, checkpoint_id):
        checkpoint = self._load(checkpoint_id)
        if not self._reviewed(checkpoint_id): raise ValueError('checkpoint has no passing review_gate verdict')
        self._switch(checkpoint_id, compatible=True)
    # --- P08 additive typed selection checks. The production review_gate path above is unchanged and remains required outside fixtures.
    def _selection(self, ref):
        if ref is None: return None
        policy = self._load(ref)['policy']
        return policy if isinstance(policy, dict) and policy.get('kind') == SELECTION_KIND else None
    def _check_compatible(self, policy):
        if not isinstance(policy, dict) or policy.get('kind') != SELECTION_KIND: return
        self._check_adapter(policy)
        ref = self.store.get('current_checkpoint')
        cur = self._selection(ref)
        if ref is not None and cur is None: raise ValueError('current checkpoint is not a typed selection policy; activation would overwrite it')
        if cur is None:
            if policy.get('predecessor') is not None: raise ValueError('no active incumbent matches the declared predecessor')
            return
        if (cur.get('requirement_sha256'), cur.get('candidate_kind')) != (policy.get('requirement_sha256'), policy.get('candidate_kind')):
            raise ValueError('incompatible activation: requirement or candidate kind differs from the active policy')
        if policy.get('predecessor') != cur.get('active'): raise ValueError('stale activation: declared predecessor is not the active candidate')
        self._adapter_compatible(cur, policy)
    def _check_adapter(self, policy):
        if policy.get('candidate_kind') != 'model_adapter': return
        from . import model_registry as MR
        record = self.store.read_artifact(policy['adapter_record_ref'])
        MR.verify_candidate(record)
        if record['binding'] != policy.get('binding'):
            raise ValueError('adapter checkpoint binding differs from its immutable candidate')
    def _adapter_compatible(self, current, target):
        if target.get('candidate_kind') != 'model_adapter': return
        keys = ('base_id', 'base_sha256', 'tokenizer_sha256', 'template_sha256', 'runtime_sha256')
        a, b = current.get('binding') or {}, target.get('binding') or {}
        if any(not a.get(k) or a.get(k) != b.get(k) for k in keys):
            raise ValueError('incompatible adapter base, tokenizer, template or runtime')
    def mark_fixture(self, label):
        """Label THIS store an isolated controlled fixture profile (never the canonical store or a store with a real checkpoint)."""
        if not isinstance(label, str) or not label.strip(): raise ValueError('fixture label required')
        if str(self.store.root.resolve()).replace('\\', '/').casefold().rstrip('/') in CANONICAL_STORES: raise ValueError('canonical store cannot be a fixture')
        if self.store.get('current_checkpoint') is not None and not self.is_fixture(): raise ValueError('store already has a real checkpoint')
        self.store.set(FIXTURE_KEY, {'controlled_fixture': True, 'label': label})
    def is_fixture(self):
        mark = self.store.get(FIXTURE_KEY)
        canonical = str(self.store.root.resolve()).replace('\\', '/').casefold().rstrip('/') in CANONICAL_STORES
        return isinstance(mark, dict) and mark.get('controlled_fixture') is True and not canonical
    def promote_fixture(self, checkpoint_id):
        """Controlled-fixture activation only: labelled fixture store + fixture-labelled typed selection policy. Not a production gate."""
        checkpoint = self._load(checkpoint_id)
        policy = checkpoint['policy']
        if not self.is_fixture(): raise ValueError('fixture promotion refused: store is not a labelled isolated fixture')
        if not isinstance(policy, dict) or policy.get('kind') != SELECTION_KIND or policy.get('controlled_fixture') is not True:
            raise ValueError('fixture promotion refused: checkpoint is not a fixture-labelled selection policy')
        self._switch(checkpoint_id, compatible=True)
    def rollback_compatible(self, checkpoint_id, expected_current):
        """Typed revert: refuses a stale request (current moved) and a target that is not the active policy's compatible predecessor."""
        ref = self.store.get('current_checkpoint')
        if ref != expected_current: raise ValueError('stale revert: current checkpoint changed')
        self._check_revert(checkpoint_id)
        self.rollback(checkpoint_id, expected_current=expected_current, typed_revert=True)
    def _check_revert(self, checkpoint_id):
        ref = self.store.get('current_checkpoint')
        cur, target = self._selection(ref), self._selection(checkpoint_id)
        if cur is None or target is None: raise ValueError('typed revert needs selection checkpoints on both sides')
        if (cur.get('requirement_sha256'), cur.get('candidate_kind')) != (target.get('requirement_sha256'), target.get('candidate_kind')):
            raise ValueError('incompatible revert: requirement or candidate kind differs')
        if target.get('active') != cur.get('predecessor'): raise ValueError('incompatible revert: target is not the active policy predecessor')
        if cur.get('controlled_fixture') != target.get('controlled_fixture'): raise ValueError('incompatible revert: fixture label differs')
        self._check_adapter(target)
        self._adapter_compatible(cur, target)
    def _switch(self, checkpoint_id, *, expected_current=_UNSET, compatible=False, typed_revert=False):
        self.store.db.execute('BEGIN IMMEDIATE')
        try:
            previous = self.store.get('current_checkpoint')
            if expected_current is not _UNSET and previous != expected_current:
                raise ValueError('stale switch: current checkpoint changed')
            if compatible:
                self._check_compatible(self._load(checkpoint_id)['policy'])
            if typed_revert:
                self._check_revert(checkpoint_id)
            self.store.set('previous_checkpoint', previous)
            self.store.set('current_checkpoint', checkpoint_id)
            self.store.set('promoted:' + checkpoint_id, True)
            self.store.db.execute('COMMIT')
        except BaseException:
            self.store.db.execute('ROLLBACK'); raise
    def rollback(self, checkpoint_id, *, expected_current=_UNSET, typed_revert=False):
        self._load(checkpoint_id)
        if not self._was_promoted(checkpoint_id): raise ValueError('rollback target was never promoted')
        current, target = self._selection(self.store.get('current_checkpoint')), self._selection(checkpoint_id)
        if any(p and p.get('candidate_kind') == 'model_adapter' for p in (current, target)):
            typed_revert = True
        self._switch(checkpoint_id, expected_current=expected_current, typed_revert=typed_revert)
        self.store.set('last_rollback', {'restored': checkpoint_id, 'reason': 'explicit or verified-regression rollback'})
    def current(self):
        ref = self.store.get('current_checkpoint')
        if ref is None: return None
        return self._load(ref)

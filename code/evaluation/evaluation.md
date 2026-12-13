# Evaluation — run `final_500`

Generated 2026-12-13T12:23:27+00:00 by `python code/main.py evaluate`.

## Summary

- Scored cases: **500** — PASS 0 · WARN 500 · FAIL 0
- Layer 1 (deterministic, all cases): §1.7 hard invariants (budget reconciliation, eligibility, campaign ads, delivered placements, fundable metrics, scope/ad caps), plan and metric equality with an independent engine recomputation, citation allowlist and §1.9 mandatory citations, brief matched by header.
- Layer 2 (LLM rubric): skipped (`--deterministic-only`).
- WARN = Layer 1 passes but the row used the deterministic skeleton, heuristic screening, the LLM time budget, a quarantine, or creative evidence that was not inspected.

| Tier | PASS | WARN | FAIL |
|---|---|---|---|
| A | 0 | 244 | 0 |
| B | 0 | 163 | 0 |
| C | 0 | 93 | 0 |

## Per-case verdicts

| case_id | tier | family | verdict | reason | pipeline steps |
|---|---|---|---|---|---|
| case_36 | A | per_ad_signed_contribution | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_37 | B | ab_readout_reconstruction | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_38 | A | standard_allocation | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_41 | B | ab_claim_attribution | WARN | fallback_skeleton; screen_degraded; skeleton_soft_issues | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_43 | A | min_evidence_threshold | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_44 | A | per_ad_signed_contribution | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_46 | A | reference_extract_trap | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_47 | B | ab_claim_attribution | WARN | fallback_skeleton; screen_degraded; skeleton_soft_issues | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_48 | B | ab_claim_attribution | WARN | fallback_skeleton; screen_degraded; skeleton_soft_issues | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_49 | A | reference_extract_trap | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_50 | B | priced_test_feasibility | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_52 | C | placement_creative_compliance | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_54 | A | indivisible_block | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_55 | B | conditional_zero_count_test | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_57 | A | reference_extract_trap | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_58 | B | ab_readout_reconstruction | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_59 | A | full_budget_reservation | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_60 | A | standard_allocation | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_61 | C | placement_creative_compliance | WARN | fallback_skeleton; media_not_inspected; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_62 | A | standard_allocation | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_63 | A | indivisible_block | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_64 | C | placement_creative_compliance | WARN | fallback_skeleton; media_not_inspected; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_65 | A | funnel_vs_outcome_trap | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_67 | A | funnel_vs_outcome_trap | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_68 | C | peer_creative_benchmark | WARN | fallback_skeleton; media_not_inspected; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_70 | A | min_evidence_threshold | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_71 | C | creative_golive_ab_followup | WARN | screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → SYNTHESIZE → VERIFY → CHECKPOINT |
| case_72 | C | peer_creative_benchmark | WARN | fallback_skeleton; media_not_inspected; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_73 | A | reference_extract_trap | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_74 | A | min_evidence_threshold | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_75 | C | placement_creative_compliance | WARN | fallback_skeleton; media_not_inspected; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_76 | A | floor_operator_audit | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_77 | B | ab_claim_attribution | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_78 | C | creative_golive_ab_followup | WARN | media_not_inspected; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → SYNTHESIZE → VERIFY → CHECKPOINT |
| case_80 | B | ab_claim_attribution | WARN | fallback_skeleton; screen_degraded; skeleton_soft_issues | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_81 | A | min_evidence_threshold | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_82 | B | rollout_plus_comparison | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_83 | B | conditional_zero_count_test | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_85 | B | ab_readout_reconstruction | WARN | fallback_skeleton; screen_degraded; skeleton_soft_issues | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_86 | C | creative_golive_ab_followup | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_87 | A | min_evidence_threshold | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_88 | A | standard_allocation | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_89 | B | ab_readout_reconstruction | WARN | fallback_skeleton; screen_degraded; skeleton_soft_issues | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_90 | A | reference_extract_trap | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_91 | B | priced_test_feasibility | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_93 | C | creative_golive_ab_followup | WARN | compliance_reallocated; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → SYNTHESIZE → VERIFY → CHECKPOINT |
| case_94 | A | reference_extract_trap | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_99 | A | reference_extract_trap | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_100 | B | rollout_plus_comparison | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_101 | C | placement_creative_compliance | WARN | fallback_skeleton; media_not_inspected; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_102 | A | min_evidence_threshold | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_103 | C | placement_creative_compliance | WARN | fallback_skeleton; media_not_inspected; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_106 | C | peer_creative_benchmark | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_107 | B | ab_readout_reconstruction | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_109 | B | conditional_zero_count_test | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_111 | A | standard_allocation | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_112 | B | ab_claim_attribution | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_113 | B | priced_test_feasibility | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_114 | A | min_evidence_threshold | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_115 | A | standard_allocation | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_116 | A | standard_allocation | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_117 | A | reference_extract_trap | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_118 | A | min_evidence_threshold | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_119 | B | conditional_zero_count_test | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_121 | B | priced_test_feasibility | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_122 | B | priced_test_feasibility | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_123 | B | ab_claim_attribution | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_124 | B | conditional_zero_count_test | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_126 | C | creative_golive_ab_followup | WARN | screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → SYNTHESIZE → VERIFY → CHECKPOINT |
| case_127 | C | creative_golive_ab_followup | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_128 | B | ab_readout_reconstruction | WARN | fallback_skeleton; screen_degraded; skeleton_soft_issues | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_129 | A | min_evidence_threshold | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_131 | C | peer_creative_benchmark | WARN | fallback_skeleton; media_not_inspected; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_132 | C | placement_creative_compliance | WARN | fallback_skeleton; media_not_inspected; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_133 | A | reference_extract_trap | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_134 | B | ab_claim_attribution | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_135 | A | funnel_vs_outcome_trap | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_138 | A | standard_allocation | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_139 | A | min_evidence_threshold | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_140 | A | reference_extract_trap | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_141 | A | standard_allocation | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_142 | A | reference_extract_trap | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_143 | B | rollout_plus_comparison | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_145 | A | full_budget_reservation | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_147 | A | standard_allocation | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_148 | A | standard_allocation | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_149 | A | min_evidence_threshold | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_150 | B | ab_readout_reconstruction | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_151 | A | standard_allocation | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_152 | A | reference_extract_trap | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_153 | B | priced_test_feasibility | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_155 | A | funnel_vs_outcome_trap | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_156 | B | ab_readout_reconstruction | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_157 | C | placement_creative_compliance | WARN | fallback_skeleton; media_not_inspected; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_158 | A | per_ad_signed_contribution | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_160 | C | peer_creative_benchmark | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_161 | B | ab_readout_reconstruction | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_162 | C | standard_allocation | WARN | fallback_skeleton; media_not_inspected; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_164 | A | measurement_reconciliation | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_165 | B | rollout_plus_comparison | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_166 | B | ab_claim_attribution | WARN | fallback_skeleton; screen_degraded; skeleton_soft_issues | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_168 | B | conditional_zero_count_test | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_169 | A | reference_extract_trap | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_170 | C | peer_creative_benchmark | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_171 | C | placement_creative_compliance | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_172 | B | conditional_zero_count_test | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_173 | A | reference_extract_trap | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_175 | A | reference_extract_trap | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_176 | C | peer_creative_benchmark | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_177 | A | min_evidence_threshold | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_178 | A | reference_extract_trap | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_179 | A | standard_allocation | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_180 | A | standard_allocation | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_182 | B | priced_test_feasibility | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_183 | A | reference_extract_trap | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_184 | B | ab_claim_attribution | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_188 | C | placement_creative_compliance | WARN | fallback_skeleton; media_not_inspected; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_189 | A | floor_operator_audit | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_190 | C | peer_creative_benchmark | WARN | fallback_skeleton; media_not_inspected; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_191 | C | standard_allocation | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_192 | C | creative_golive_ab_followup | WARN | screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → SYNTHESIZE → VERIFY → CHECKPOINT |
| case_193 | C | peer_creative_benchmark | WARN | fallback_skeleton; media_not_inspected; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_195 | B | rollout_plus_comparison | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_196 | B | ab_readout_reconstruction | WARN | fallback_skeleton; screen_degraded; skeleton_soft_issues | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_197 | A | indivisible_block | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_198 | A | reference_extract_trap | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_199 | A | funnel_vs_outcome_trap | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_200 | B | ab_readout_reconstruction | WARN | fallback_skeleton; screen_degraded; skeleton_soft_issues | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_201 | B | ab_readout_reconstruction | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_202 | A | funnel_vs_outcome_trap | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_205 | B | rollout_plus_comparison | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_207 | B | rollout_plus_comparison | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_208 | A | reference_extract_trap | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_209 | A | floor_operator_audit | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_210 | B | conditional_zero_count_test | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_211 | A | reference_extract_trap | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_212 | B | ab_readout_reconstruction | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_213 | A | reference_extract_trap | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_214 | A | reference_extract_trap | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_215 | A | reference_extract_trap | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_216 | C | creative_golive_ab_followup | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_217 | A | reference_extract_trap | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_218 | A | standard_allocation | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_219 | A | standard_allocation | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_221 | B | rollout_plus_comparison | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_222 | B | ab_readout_reconstruction | WARN | fallback_skeleton; screen_degraded; skeleton_soft_issues | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_224 | B | rollout_plus_comparison | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_225 | A | min_evidence_threshold | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_226 | A | standard_allocation | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_227 | A | min_evidence_threshold | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_228 | C | creative_golive_ab_followup | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_229 | C | peer_creative_benchmark | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_231 | A | standard_allocation | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_232 | B | conditional_zero_count_test | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_233 | B | priced_test_feasibility | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_234 | A | reference_extract_trap | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_235 | B | conditional_zero_count_test | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_236 | C | placement_creative_compliance | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_237 | C | standard_allocation | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_238 | A | min_evidence_threshold | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_240 | A | reference_extract_trap | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_241 | C | creative_golive_ab_followup | WARN | fallback_skeleton; media_not_inspected; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_242 | C | placement_creative_compliance | WARN | fallback_skeleton; media_not_inspected; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_243 | A | standard_allocation | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_244 | B | ab_claim_attribution | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_245 | A | full_budget_reservation | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_246 | C | creative_golive_ab_followup | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_247 | A | indivisible_block | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_249 | C | creative_golive_ab_followup | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_250 | B | ab_claim_attribution | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_251 | B | ab_readout_reconstruction | WARN | fallback_skeleton; screen_degraded; skeleton_soft_issues | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_253 | A | min_evidence_threshold | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_254 | A | min_evidence_threshold | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_255 | A | reference_extract_trap | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_256 | B | ab_readout_reconstruction | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_257 | C | placement_creative_compliance | WARN | fallback_skeleton; media_not_inspected; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_258 | B | ab_readout_reconstruction | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_260 | B | conditional_zero_count_test | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_261 | B | ab_readout_reconstruction | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_263 | B | conditional_zero_count_test | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_264 | B | rollout_plus_comparison | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_265 | B | ab_readout_reconstruction | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_266 | B | ab_readout_reconstruction | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_267 | C | placement_creative_compliance | WARN | fallback_skeleton; media_not_inspected; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_268 | C | creative_golive_ab_followup | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_270 | A | reference_extract_trap | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_272 | A | funnel_vs_outcome_trap | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_273 | A | reference_extract_trap | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_274 | A | reference_extract_trap | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_275 | C | new_creative_brief | WARN | fallback_skeleton; media_not_inspected; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_276 | C | placement_creative_compliance | WARN | fallback_skeleton; media_not_inspected; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_277 | A | reference_extract_trap | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_281 | B | conditional_zero_count_test | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_282 | A | full_budget_reservation | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_283 | C | peer_creative_benchmark | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_285 | A | reference_extract_trap | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_287 | A | reference_extract_trap | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_288 | A | reference_extract_trap | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_289 | A | reference_extract_trap | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_290 | A | standard_allocation | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_291 | A | full_budget_reservation | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_293 | A | standard_allocation | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_294 | B | ab_claim_attribution | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_295 | A | reference_extract_trap | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_296 | A | per_ad_signed_contribution | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_297 | A | reference_extract_trap | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_298 | A | min_evidence_threshold | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_299 | A | standard_allocation | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_300 | C | peer_creative_benchmark | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_302 | B | ab_readout_reconstruction | WARN | fallback_skeleton; screen_degraded; skeleton_soft_issues | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_303 | C | placement_creative_compliance | WARN | fallback_skeleton; media_not_inspected; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_304 | C | placement_creative_compliance | WARN | fallback_skeleton; media_not_inspected; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_305 | C | creative_golive_ab_followup | WARN | fallback_skeleton; media_not_inspected; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_306 | A | reference_extract_trap | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_307 | A | indivisible_block | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_308 | A | indivisible_block | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_309 | A | standard_allocation | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_311 | A | min_evidence_threshold | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_312 | A | standard_allocation | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_313 | B | rollout_plus_comparison | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_314 | A | reference_extract_trap | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_315 | C | min_evidence_threshold | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_316 | A | reference_extract_trap | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_317 | B | ab_claim_attribution | WARN | fallback_skeleton; screen_degraded; skeleton_soft_issues | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_318 | B | ab_claim_attribution | WARN | fallback_skeleton; screen_degraded; skeleton_soft_issues | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_319 | B | rollout_plus_comparison | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_320 | B | rollout_plus_comparison | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_322 | A | standard_allocation | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_323 | A | measurement_reconciliation | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_325 | A | reference_extract_trap | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_326 | C | placement_creative_compliance | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_327 | A | min_evidence_threshold | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_328 | B | rollout_plus_comparison | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_329 | A | funnel_vs_outcome_trap | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_330 | B | ab_readout_reconstruction | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_331 | C | peer_creative_benchmark | WARN | fallback_skeleton; media_not_inspected; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_332 | B | rollout_plus_comparison | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_333 | B | rollout_plus_comparison | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_334 | B | ab_readout_reconstruction | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_335 | A | standard_allocation | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_336 | A | reference_extract_trap | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_337 | B | ab_claim_attribution | WARN | fallback_skeleton; screen_degraded; skeleton_soft_issues | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_339 | A | funnel_vs_outcome_trap | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_340 | A | reference_extract_trap | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_342 | A | reference_extract_trap | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_343 | A | full_budget_reservation | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_346 | A | full_budget_reservation | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_347 | B | ab_claim_attribution | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_348 | A | min_evidence_threshold | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_349 | A | floor_operator_audit | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_350 | A | reference_extract_trap | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_351 | A | reference_extract_trap | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_352 | B | priced_test_feasibility | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_353 | B | ab_readout_reconstruction | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_354 | A | reference_extract_trap | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_355 | B | ab_readout_reconstruction | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_358 | A | floor_operator_audit | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_359 | C | peer_creative_benchmark | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_360 | A | standard_allocation | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_361 | A | standard_allocation | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_362 | A | reference_extract_trap | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_364 | A | reference_extract_trap | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_365 | A | standard_allocation | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_366 | B | conditional_zero_count_test | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_367 | A | standard_allocation | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_370 | A | standard_allocation | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_371 | C | peer_creative_benchmark | WARN | fallback_skeleton; media_not_inspected; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_372 | C | reference_extract_trap | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_374 | B | priced_test_feasibility | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_375 | B | rollout_plus_comparison | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_376 | C | creative_golive_ab_followup | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_377 | C | peer_creative_benchmark | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_378 | B | ab_claim_attribution | WARN | fallback_skeleton; screen_degraded; skeleton_soft_issues | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_379 | C | creative_golive_ab_followup | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_380 | A | floor_operator_audit | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_382 | A | floor_operator_audit | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_383 | B | rollout_plus_comparison | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_384 | C | peer_creative_benchmark | WARN | fallback_skeleton; media_not_inspected; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_385 | A | standard_allocation | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_386 | B | rollout_plus_comparison | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_387 | A | reference_extract_trap | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_388 | C | creative_golive_ab_followup | WARN | fallback_skeleton; media_not_inspected; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_389 | A | floor_operator_audit | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_390 | C | min_evidence_threshold | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_391 | C | creative_golive_ab_followup | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_392 | B | rollout_plus_comparison | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_393 | B | ab_claim_attribution | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_394 | C | creative_golive_ab_followup | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_395 | A | standard_allocation | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_396 | B | ab_readout_reconstruction | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_397 | C | creative_golive_ab_followup | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_398 | A | standard_allocation | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_399 | B | ab_readout_reconstruction | WARN | fallback_skeleton; screen_degraded; skeleton_soft_issues | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_400 | A | standard_allocation | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_401 | B | rollout_plus_comparison | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_402 | B | rollout_plus_comparison | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_404 | B | rollout_plus_comparison | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_406 | B | conditional_zero_count_test | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_407 | C | placement_creative_compliance | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_408 | A | standard_allocation | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_409 | C | creative_golive_ab_followup | WARN | fallback_skeleton; media_not_inspected; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_411 | B | ab_claim_attribution | WARN | fallback_skeleton; screen_degraded; skeleton_soft_issues | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_412 | A | standard_allocation | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_413 | A | reference_extract_trap | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_414 | B | priced_test_feasibility | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_415 | B | ab_readout_reconstruction | WARN | fallback_skeleton; screen_degraded; skeleton_soft_issues | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_416 | B | rollout_plus_comparison | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_417 | A | standard_allocation | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_418 | A | min_evidence_threshold | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_419 | B | ab_readout_reconstruction | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_421 | A | min_evidence_threshold | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_422 | A | min_evidence_threshold | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_423 | A | standard_allocation | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_424 | B | ab_claim_attribution | WARN | fallback_skeleton; screen_degraded; skeleton_soft_issues | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_425 | A | reference_extract_trap | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_426 | C | placement_creative_compliance | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_427 | B | ab_claim_attribution | WARN | fallback_skeleton; screen_degraded; skeleton_soft_issues | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_429 | A | floor_operator_audit | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_430 | B | ab_readout_reconstruction | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_431 | A | floor_operator_audit | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_432 | B | conditional_zero_count_test | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_433 | A | standard_allocation | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_434 | A | reference_extract_trap | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_435 | C | creative_golive_ab_followup | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_436 | A | standard_allocation | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_437 | B | ab_readout_reconstruction | WARN | fallback_skeleton; screen_degraded; skeleton_soft_issues | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_438 | B | ab_claim_attribution | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_440 | A | indivisible_block | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_441 | B | ab_readout_reconstruction | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_442 | A | standard_allocation | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_443 | A | standard_allocation | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_444 | B | ab_readout_reconstruction | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_446 | B | priced_test_feasibility | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_447 | A | reference_extract_trap | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_448 | A | reference_extract_trap | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_449 | B | ab_readout_reconstruction | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_450 | A | reference_extract_trap | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_451 | C | placement_creative_compliance | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_452 | C | placement_creative_compliance | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_453 | A | standard_allocation | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_454 | C | creative_golive_ab_followup | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_455 | C | creative_golive_ab_followup | WARN | fallback_skeleton; media_not_inspected; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_456 | C | creative_golive_ab_followup | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_457 | C | placement_creative_compliance | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_458 | B | ab_readout_reconstruction | WARN | fallback_skeleton; screen_degraded; skeleton_soft_issues | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_459 | A | standard_allocation | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_460 | A | reference_extract_trap | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_461 | A | standard_allocation | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_462 | A | standard_allocation | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_463 | B | ab_readout_reconstruction | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_464 | A | reference_extract_trap | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_465 | B | rollout_plus_comparison | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_466 | A | standard_allocation | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_467 | A | standard_allocation | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_468 | A | standard_allocation | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_469 | A | reference_extract_trap | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_470 | A | full_budget_reservation | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_471 | B | ab_readout_reconstruction | WARN | fallback_skeleton; screen_degraded; skeleton_soft_issues | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_472 | B | ab_readout_reconstruction | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_473 | A | standard_allocation | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_474 | B | ab_readout_reconstruction | WARN | fallback_skeleton; screen_degraded; skeleton_soft_issues | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_477 | A | indivisible_block | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_479 | B | ab_readout_reconstruction | WARN | fallback_skeleton; screen_degraded; skeleton_soft_issues | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_480 | A | standard_allocation | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_481 | A | standard_allocation | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_482 | B | conditional_zero_count_test | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_483 | A | reference_extract_trap | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_484 | A | reference_extract_trap | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_485 | A | reference_extract_trap | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_486 | B | ab_claim_attribution | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_487 | A | min_evidence_threshold | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_488 | A | standard_allocation | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_490 | B | priced_test_feasibility | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_491 | A | reference_extract_trap | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_492 | A | standard_allocation | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_494 | C | peer_creative_benchmark | WARN | fallback_skeleton; media_not_inspected; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_495 | B | rollout_plus_comparison | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_497 | A | standard_allocation | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_498 | A | min_evidence_threshold | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_499 | A | standard_allocation | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_500 | B | rollout_plus_comparison | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_501 | B | ab_claim_attribution | WARN | fallback_skeleton; screen_degraded; skeleton_soft_issues | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_502 | A | reference_extract_trap | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_503 | B | ab_claim_attribution | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_505 | B | ab_readout_reconstruction | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_507 | A | standard_allocation | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_510 | A | standard_allocation | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_512 | B | ab_readout_reconstruction | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_513 | C | placement_creative_compliance | WARN | fallback_skeleton; media_not_inspected; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_514 | A | standard_allocation | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_515 | B | rollout_plus_comparison | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_516 | C | placement_creative_compliance | WARN | fallback_skeleton; media_not_inspected; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_517 | A | reference_extract_trap | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_518 | A | full_budget_reservation | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_519 | A | reference_extract_trap | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_520 | A | indivisible_block | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_521 | A | standard_allocation | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_522 | A | min_evidence_threshold | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_523 | B | rollout_plus_comparison | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_525 | B | conditional_zero_count_test | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_526 | B | ab_readout_reconstruction | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_528 | B | ab_readout_reconstruction | WARN | fallback_skeleton; screen_degraded; skeleton_soft_issues | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_529 | B | ab_readout_reconstruction | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_531 | B | ab_claim_attribution | WARN | fallback_skeleton; screen_degraded; skeleton_soft_issues | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_532 | A | per_ad_signed_contribution | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_533 | B | rollout_plus_comparison | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_534 | A | reference_extract_trap | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_535 | A | min_evidence_threshold | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_536 | C | creative_golive_ab_followup | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_537 | B | ab_readout_reconstruction | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_538 | A | reference_extract_trap | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_539 | B | ab_claim_attribution | WARN | fallback_skeleton; screen_degraded; skeleton_soft_issues | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_541 | B | ab_readout_reconstruction | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_542 | A | standard_allocation | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_543 | A | reference_extract_trap | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_544 | C | standard_allocation | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_545 | A | min_evidence_threshold | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_546 | B | ab_readout_reconstruction | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_547 | A | reference_extract_trap | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_548 | A | funnel_vs_outcome_trap | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_550 | B | ab_readout_reconstruction | WARN | fallback_skeleton; screen_degraded; skeleton_soft_issues | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_551 | A | standard_allocation | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_552 | B | ab_readout_reconstruction | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_553 | A | standard_allocation | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_554 | A | funnel_vs_outcome_trap | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_555 | A | min_evidence_threshold | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_556 | B | ab_readout_reconstruction | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_557 | A | standard_allocation | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_559 | A | min_evidence_threshold | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_561 | B | ab_readout_reconstruction | WARN | fallback_skeleton; screen_degraded; skeleton_soft_issues | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_562 | A | standard_allocation | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_565 | B | ab_readout_reconstruction | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_567 | A | standard_allocation | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_568 | A | min_evidence_threshold | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_569 | A | per_ad_signed_contribution | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_570 | C | placement_creative_compliance | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_571 | B | conditional_zero_count_test | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_572 | C | placement_creative_compliance | WARN | fallback_skeleton; media_not_inspected; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_573 | A | reference_extract_trap | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_574 | A | standard_allocation | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_575 | B | ab_readout_reconstruction | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_576 | A | standard_allocation | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_577 | A | standard_allocation | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_578 | B | conditional_zero_count_test | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_579 | C | creative_golive_ab_followup | WARN | fallback_skeleton; media_not_inspected; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_580 | A | standard_allocation | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_581 | C | placement_creative_compliance | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_582 | A | reference_extract_trap | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_584 | B | ab_readout_reconstruction | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_585 | B | ab_readout_reconstruction | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_586 | A | indivisible_block | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_587 | A | reference_extract_trap | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_588 | C | creative_golive_ab_followup | WARN | fallback_skeleton; media_not_inspected; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_589 | A | standard_allocation | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_590 | A | standard_allocation | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_591 | B | ab_readout_reconstruction | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_592 | B | priced_test_feasibility | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_593 | A | reference_extract_trap | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_595 | C | placement_creative_compliance | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_596 | B | ab_readout_reconstruction | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_597 | A | min_evidence_threshold | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_598 | B | priced_test_feasibility | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_599 | C | placement_creative_compliance | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_600 | B | rollout_plus_comparison | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_601 | C | peer_creative_benchmark | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_602 | A | reference_extract_trap | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_603 | A | reference_extract_trap | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_604 | A | funnel_vs_outcome_trap | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_605 | B | ab_readout_reconstruction | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_606 | A | reference_extract_trap | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_607 | A | reference_extract_trap | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_608 | A | reference_extract_trap | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_609 | A | min_evidence_threshold | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_610 | C | placement_creative_compliance | WARN | fallback_skeleton; media_not_inspected; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_611 | A | reference_extract_trap | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_612 | C | creative_golive_ab_followup | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_613 | B | ab_claim_attribution | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_614 | C | placement_creative_compliance | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_617 | A | standard_allocation | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_618 | B | rollout_plus_comparison | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_619 | A | min_evidence_threshold | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_620 | B | ab_readout_reconstruction | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_621 | A | min_evidence_threshold | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_622 | A | standard_allocation | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_624 | C | reference_extract_trap | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_625 | C | placement_creative_compliance | WARN | fallback_skeleton; media_not_inspected; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_626 | A | full_budget_reservation | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_627 | C | creative_golive_ab_followup | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_628 | B | rollout_plus_comparison | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_629 | A | standard_allocation | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_631 | B | rollout_plus_comparison | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_632 | B | ab_claim_attribution | WARN | fallback_skeleton; screen_degraded; skeleton_soft_issues | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_634 | A | min_evidence_threshold | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_635 | A | min_evidence_threshold | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_638 | C | placement_creative_compliance | WARN | fallback_skeleton; screen_degraded; skeleton_soft_issues | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_639 | C | placement_creative_compliance | WARN | fallback_skeleton; screen_degraded; skeleton_soft_issues | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_640 | B | standard_allocation | WARN | fallback_skeleton; screen_degraded; skeleton_soft_issues | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_641 | B | standard_allocation | WARN | fallback_skeleton; screen_degraded | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_642 | B | standard_allocation | WARN | fallback_skeleton; screen_degraded; skeleton_soft_issues | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |
| case_643 | B | standard_allocation | WARN | fallback_skeleton; screen_degraded; skeleton_soft_issues | SCREEN → TRIAGE → EVIDENCE → ENRICH → FALLBACK_SKELETON → VERIFY → CHECKPOINT |

# Agreements triage — 2026-12-14

Source: `.memory-bank/agreements.md` § Active (123 entries; `mb-agree.sh list` prints 123). Read-only triage, nothing changed in the repo.

Notes on the scope mechanism (`scripts/mb-agree.sh:496-519`): `scope_closed` only looks at `plans/` and `plans/done/` (file stem or `_<topic>` suffix); specs are never matched. So decisions that belong to a spec are scoped to the plan that carries that spec (mostly `2026-11-05_feature_unfinished-work-completion.md`, which links all `svp-*` specs and G-001).

Plan states used below:
- done: `plans/done/2026-07-13_feature_update-notify.md`, `2026-07-28_fix_graph-semantic-adoption.md`, `2026-10-05_feature_pi-native-integration.md`, `2026-10-06_fix_anthropic-skill-guide-compliance-sprint1-skill.md`, `2026-10-06_fix_adr-registry.md`, `2026-10-07_fix_upgrade-safe-install.md`, `2026-10-08_fix_ordinary-pi-mb-dispatch.md`, `2026-09-24_fix_opus55-prompt-fit.md`, `2026-11-18_feature_master-completion.md`
- open: `plans/2026-11-05_feature_unfinished-work-completion.md` (paused), `2026-09-05_fix_mb-work-cost-diet-sprint3.md` (paused), `2026-10-07_fix_proportional-effortsprint2-execution-economy.md` (in_progress), `2026-12-13_fix_performance-simplification.md` (in_progress)

Abbreviations in the target column: UWC = `2026-11-05_feature_unfinished-work-completion.md` (paused, NOT done); GSA = `2026-07-28_fix_graph-semantic-adoption.md` (DONE); PNI = `2026-10-05_feature_pi-native-integration.md` (DONE); MC = `2026-11-18_feature_master-completion.md` (DONE).

| AGR | short gist (≤12 words) | action | target | reason |
|---|---|---|---|---|
| 001 | donor-evolution: umbrella spec + JIT release slices | ASK | — | Donor program 0/132 tasks, v5.4 wrapper queued 0/2 (roadmap.md:20,42); version slots already consumed. Is the program alive? See Q1 |
| 003 | Two roadmap tracks, donor wins on overlap | ASK | — | Same donor question; queue order was in practice replaced by AGR-103 master plan (done). See Q1 |
| 004 | Icebox GSD/OpenSpec engines (v6.5/6.6) | ASK | — | Donor question; note OpenSpec interop now native via AGR-101/105. See Q1 |
| 005 | 2026-07-15 grilling counts as donor /mb discuss | SCOPE-NOPLAN | — | One-off: interview happened, decisions live in context/mb-donor-evolution.md |
| 006 | Finish update-notify before donor v5.4.0 | SCOPE | 2026-07-13_feature_update-notify.md (done) | Plan in plans/done; Stages 3–5 finished |
| 007 | sdd-openspec-parity: native parity in 2 phases | KEEP | — | Still a live HIGH lane on the roadmap (roadmap.md:146), spec exists, not started; no plan to scope to |
| 008 | quality-track = donor v6.2.0 after 6.1.0 | ASK | — | Bound to donor numbering; QA mode partly delivered by qa-pipeline-integration (done) and AGR-139. See Q1 |
| 009 | Donor release numbering 5.4.0…6.7.0 | REJECT/OBSOLETE | — | Tags v5.4.0…v5.7.2 already shipped other content (VERSION=5.7.2); the mapping can no longer hold |
| 010 | Docs site MkDocs Material, /docs/ subpath | KEEP | — | mkdocs.yml present; standing docs-site decision |
| 011 | drive-loop finished inside donor v5.6.0 | REJECT/OBSOLETE | — | drive-loop superseded by drive-autopilot, closed 2026-11-18 (specs/drive-loop/requirements.md:4, roadmap.md:136); quality-track part duplicates AGR-008 |
| 012 | adapter-parity first in roadmap queue | REJECT/OBSOLETE | — | One-off ordering; T1–T7 done (roadmap.md:141), queue later driven by AGR-103 |
| 014 | adapter-parity discuss outcomes (nudge, Pi dispatch, honesty) | SCOPE-NOPLAN | spec adapter-parity (no plan) | Design of spec adapter-parity, T1–T7 done, T8 open without plan; Codex honesty part overtaken by AGR-119. Wrap T8 in a plan or reject |
| 015 | Site may document /mb agree before release | REJECT/OBSOLETE | — | /mb agree shipped long ago; the pre-release exception has nothing left to permit |
| 017 | sdd-vision-pipeline becomes main track | SUPERSEDE-BY | AGR-103 | 017: "встаёт главным треком"; 103: "one master plan… GraphRAG adoption is the top-priority track"; G-001 then parked (AGR-106) |
| 018 | Contract-first loop: contract task first, mandatory red run | ASK | — | Implemented as opt-in layer (commands/work.md:116, commands/sdd.md:96) but conflicts with AGR-126/133 "process order… not gates". See Q2 |
| 019 | /mb plan stays manual, no contract/eval mechanics | KEEP | — | Consistent with AGR-131 simple plans; plan path has no contract gate |
| 020 | Cursor in full intra-session parallel (S3) | SCOPE | UWC (paused) | svp-parallel-engine 0/10, carried by UWC Stage 11 |
| 021 | ICE auto-computed, unconfirmed used with warning | KEEP | — | Live: roadmap renders "ice=… (unconfirmed)" (roadmap.md:63-70) |
| 022 | S9 spec-review loop design, spec without codex review | SCOPE | UWC (paused) | svp-spec-review-loop 2/5; UWC Stage 8 (S9 remainder) |
| 024 | drive-loop T2/T4 pulled forward | SCOPE-NOPLAN | — | Done: drive-autopilot closed 7/7 (roadmap.md:136) |
| 025 | memsearch plugin disabled globally | KEEP | — | Still true: ~/.claude/settings.json:604 `memsearch@memsearch-plugins: false` |
| 026 | Eval-proof signed by orchestrator, not subagent | SCOPE | UWC (paused) | svp-sdd-core decision; public MBW_EVAL_PROOF_KEY gone from scripts (grep empty); conformance is UWC Stage 3 |
| 027 | I-147 slice: a test never seen red is no proof | ASK | — | Used as standing rule by later plans (i208, sprint1-review-blockers) but red-before-fix is process vs AGR-126/133. See Q3 |
| 028 | /mb work judge on Opus after codex review | KEEP | — | Matches .memory-bank/pipeline.yaml:15,45 (`judge: mb-judge, model: opus`) |
| 029 | SVP group execution: codex-governed, Opus, ≤3 tracks | SCOPE | UWC (paused) | Execution policy of the G-001 group only; UWC header cites it |
| 030 | 400 lines is a guide, not a gate (globally) | KEEP | — | No global 400 gate (rules/ only SRP 300 WARNING); consider merging with 035 |
| 031 | Topic closure gate only on final spec generation | KEEP | — | Standing /mb discuss→sdd behaviour; no newer conflict |
| 032 | A file has one owner at a time | KEEP | — | Standing coordination rule, consistent with AGR-073 |
| 033 | commands/mb.md removed from do-not-touch list | SCOPE-NOPLAN | — | One-off permission for S7 task 4 (July); commit-hygiene caveat already covered by COORDINATION.md |
| 034 | S2 escalations [7][8][13] resolved | SCOPE | UWC (paused) | svp-sdd-core decisions; S1/S2 conformance is UWC Stage 3 |
| 035 | svp-sdd-core zone keeps 400-line contract | KEEP | — | tests/pytest/test_s2_file_size_contract.py:20 `LIMIT = 400`; mb-sdd-review-result.sh now 394 lines (one-off part done) |
| 036 | Structural Eval = pytest/bats targeting doc/config | KEEP | — | Current validator semantics; no newer conflict |
| 037 | C8 battery --phase generation/done | KEEP | — | Implemented: scripts/mb-sdd-self-check.sh:11-24 |
| 038 | graph-semantic-adoption as a 5-stage tactical plan | SCOPE | GSA (done) | Plan closed 2026-11-19; weekly measurement tracked as I-303 |
| 039 | mb-context per-file budget 12288 bytes | KEEP | — | scripts/mb-context.sh:47 `CONTEXT_CAP_DEFAULT=12288` |
| 042 | cost-diet quality gate: faster only without regression | SCOPE | 2026-09-05_fix_mb-work-cost-diet-sprint3.md (paused) | Program gate for Sprints 2–3 (both open, 0%); last sprint plan retires it |
| 043 | status.md/checklist.md strict registries with caps | KEEP | — | scripts/mb-core-cap.sh:135-137 (60/100) + hooks/mb-core-cap-guard.sh |
| 044 | Graphs mandatory for implementer/verifier/reviewer | SUPERSEDE-BY | AGR-128 | 044: "Графы обязательны…"; 128: "call is no longer mandatory"; 126: "search tools… its own decision". Push `## Graph` block survives (commands/work.md:104) |
| 045 | Embeddings backend fastembed, not sentence-transformers | KEEP | — | semantic_embeddings.py uses fastembed (11 hits); standing dependency decision |
| 046 | Backfill graphs into 4 named banks | SCOPE | GSA (done) | One-off backfill inside the plan |
| 047 | semantic-search re-exec into bootstrap interpreter | SCOPE | GSA (done) | Implementation decision of the plan, embodied in code |
| 048 | Embedding cache: one slot, misses never encode inline | SCOPE | GSA (done) | Implementation decision of the plan, embodied in code |
| 049 | Remaining stage order 1→4→5→7 | SCOPE | GSA (done) | Stage ordering of a finished plan |
| 050 | Add Stage 9 for I-225 fix | SCOPE | GSA (done) | Stage insertion in a finished plan |
| 052 | Stage 11 for louvain determinism | SCOPE | GSA (done) | Stage insertion in a finished plan |
| 053 | Bootstrap venv installs full [codegraph] extra | KEEP | — | hooks/lib/venv-requirements.sh:9, pyproject.toml:45; standing dependency decision |
| 054 | Stage 11 DoD narrowed; networkx pin enforced | SCOPE | GSA (done) | DoD of a finished stage; pin already in code |
| 055 | Pi native: thin adapter, no second executor/fallback | KEEP | — | Standing architecture of the Pi adapter (AGR-090/115 build on it) |
| 057 | Tintin+Nico, Nico default, one backend per run | SUPERSEDE-BY | AGR-088 | 057: "Nico по умолчанию"; 088: "Tintin — бэкенд по умолчанию… остальное из AGR-057 в силе" — reissue merged with --supersedes 57 |
| 058 | Opt-in managed Pi session via public SDK | SCOPE | PNI (done) | Permission for the Pi-native plan; later acceptance ran without Nico (AGR-122) |
| 059 | One runtime probe of native leaf | SCOPE | PNI (done) | One-off probe permission, explicitly "not acceptance" |
| 060 | Sprint 1 takes SKILL.md split from opus55 | SCOPE | 2026-10-06_fix_anthropic-skill-guide-compliance-sprint1-skill.md (done) | Work re-assignment between two finished plans |
| 061 | No disable-model-invocation on skill commands | KEEP | — | grep: no `disable-model-invocation` in commands/ or skills/ |
| 062 | ADRs live in .memory-bank/adr.md | KEEP | — | .memory-bank/adr.md exists |
| 063 | Key rules block injected at top of CLAUDE.md/AGENTS.md | KEEP | — | Visible in current CLAUDE.md managed blocks |
| 064 | Rules onboarding checklist + own rules + override command | KEEP | — | /mb rules exists; 077/133 refine defaults, no conflict |
| 065 | Delete backlog.md.bak after ADR migration | SCOPE | 2026-10-06_fix_adr-registry.md (done) | Done: .memory-bank/backlog.md.bak absent |
| 066 | Project files reference local RULES.md, global → global | KEEP | — | Current CLAUDE.md points to .memory-bank/RULES.md and ~/.claude/RULES.md |
| 067 | Five effort tiers routing | KEEP | — | references/effort-tiers.md:1-4 calls itself the source of AGR-067; 124 refines small tier |
| 068 | Instruction tone by model strength | KEEP | — | references/pipeline.default.yaml:412 discipline block + agents/mb-discipline-strict.md |
| 069 | /mb work gate only when plan/spec exists | KEEP | — | Project CLAUDE.md § /mb work Gate says exactly this |
| 070 | Tests check behavior; coverage off by default | KEEP | — | memory_bank_skill/quality.py:34 `"enabled": False` |
| 072 | Savings measured on real tasks, not synthetic bench | SCOPE | 2026-10-07_fix_proportional-effortsprint2-execution-economy.md (in_progress) | Measurement method of that sprint; AGR-132 pilot is separate |
| 073 | Independent tasks run in parallel subagents | KEEP | — | effort-tiers.md § Parallel work (AGR-073); compatible with AGR-127 |
| 074 | Pipelines: complexity × cost tier × host | KEEP | — | references/pipeline.default.yaml:99-125 presets, :437-439 tiers |
| 075 | Verifier cadence stage/plan/run/off, default plan | KEEP | — | commands/work.md:6,22; pipeline.default.yaml `verify: {cadence: plan}` |
| 076 | Quality settings in one place — rules profile | KEEP | — | mb-profile.sh quality → memory_bank_skill/quality.py |
| 077 | SOLID/DRY/KISS/YAGNI default on, switchable | KEEP | — | Consistent with AGR-133 "on by default" |
| 078 | Plans not split without reason; one stage allowed | SUPERSEDE-BY | AGR-140 | 078: "этап — граница зависимости… план из одного этапа допустим"; 140: "by default one plan with a single stage… several stages only… real boundaries" — subsumed |
| 079 | Remove "200k tokens per Sprint" rule | SCOPE-NOPLAN | — | Done: no "200k" left in rules/, commands/, references/ |
| 082 | ADaPT-lite: split only stuck item, 3 verify fails | KEEP | — | references/pipeline.default.yaml:281 `verify_fail_cycles: 3` |
| 083 | Project Key rules block holds only differences | KEEP | — | Current CLAUDE.md "project overrides" block |
| 084 | No 5.4.0 release yet; install over old version | SCOPE | 2026-10-07_fix_upgrade-safe-install.md (done) | Release part obsolete (tags v5.4.0…v5.7.2); install-over-old delivered by that plan |
| 085 | Repo text in English, replies in Russian | KEEP | — | Project CLAUDE.md override + rules-profile.json custom rule |
| 086 | pi-native continued from Claude Code, mb-* subagents | SCOPE | PNI (done) | Execution choice for a finished plan |
| 088 | Tintin default, Nico with capability ceiling | KEEP | — | adapters/pi_native_bootstrap.mjs:105 registerSubagentCapabilityCeiling; Nico code still present |
| 090 | MB subagents usable from ordinary Pi natively | KEEP | — | Standing capability (AGR-115 reconfirms) |
| 091 | Inline implementation for ordinary-Pi bootstrap repair | SCOPE | 2026-10-08_fix_ordinary-pi-mb-dispatch.md (done) | One-off authorization for that repair |
| 092 | MB_FLOW_CLOSURE=off for one Pi commit | SCOPE-NOPLAN | — | One commit on 2026-10-09; done |
| 094 | /mb work stays Claude Code + Codex compatible | KEEP | — | Standing; codex-memory-parity plan still in_progress |
| 095 | MB_FLOW_CLOSURE=off for one Codex commit | SCOPE-NOPLAN | — | One commit (2026-10-09); done |
| 097 | /mb team: standard = executor+verifier, dead-lock takeover | KEEP | — | commands/team.md:120 standard preset = plan-verifier, no review |
| 098 | unfinished-work-completion Q1–Q4 answers | SCOPE | UWC (paused) | Decisions of that plan only |
| 099 | MB_FLOW_CLOSURE=off for two branches' commits | SCOPE-NOPLAN | — | One-off, 2026-11-17 |
| 100 | MB_FLOW_CLOSURE=off for drive argparse commit | SCOPE-NOPLAN | — | One-off, 2026-11-18 |
| 101 | OpenSpec read/import/write-back round-trip | KEEP | — | Standing interop capability |
| 102 | opus55-prompt-fit finished only for Opus/Fable | SCOPE | 2026-09-24_fix_opus55-prompt-fit.md (done) | Scope cut of a finished plan |
| 103 | One master plan for unfinished work | SCOPE | MC (done) | Plan closed 2026-11-19 |
| 104 | pi-dynamic-workflows not adopted as engine | KEEP | — | Standing "no dependency" decision; spike part lived in MC Stage 21 |
| 105 | OpenSpec round-trip design (11 answers) | KEEP | — | Behaviour contract of current sync/export; no newer conflict |
| 106 | G-001 parked in goals/G-001.md | SCOPE | UWC (paused) | Still true (goals/G-001.md, no goal.md); UWC Stage 1 restores it |
| 107 | svp-adapt-escalation rebased on ADaPT-lite | SCOPE | MC#Stage 18a (done) | Spec amended, svp-adapt-escalation 5/5 (roadmap.md:52) |
| 108 | Live Pi settle-resume check skipped | SCOPE | MC#Stage 20 (done) | Already scoped; plan done → can be archived |
| 110 | CI coverage gate 85% with pinned OpenCode | KEEP | — | .github/workflows/test.yml:85 `--fail-under=85` |
| 111 | Project code RAG opt-in, chosen model only | KEEP | — | Standing; plan project-code-rag done but rule governs setup |
| 113 | Offer repo indexing; announce releases with versions | KEEP | — | Standing; matches global CLAUDE.md rules-only mode |
| 114 | Auto-refresh configured index, bounded | KEEP | — | Standing |
| 115 | After Pi acceptance: release + update all global installs | ASK | — | Plan done, but AGR-123 limited that step to Pi only. See Q4 |
| 116 | Exact @tintinweb/pi-subagents 0.26.3 everywhere | KEEP | — | adapters/_lib_pi_global.sh:65 pins 0.26.3 |
| 117 | Stage 5 may download all-MiniLM ONNX to temp cache | SCOPE | PNI#Stage 5 (done) | Already scoped; plan done → archive |
| 118 | Extra acceptance on installed Pi 1.7.0 | SCOPE | PNI (done) | Acceptance condition of a finished plan |
| 119 | Codex native hooks; Pi/OpenCode extensions opt-in | KEEP | — | Standing install policy |
| 120 | Stage 5 manual settings-ownership fix | SCOPE | PNI#Stage 5 (done) | Already scoped; plan done → archive |
| 121 | Stage 5 manual temp settings cleanup fix | SCOPE | PNI#Stage 5 (done) | Already scoped; plan done → archive |
| 122 | Publish Stage 5 without new LLM reviews/judges | SCOPE | PNI#Stage 5 (done) | Already scoped; plan done → archive |
| 123 | Commit, push, release, install into working Pi 1.7.0 | SCOPE | PNI#Stage 5 (done) | Already scoped; plan done → archive |
| 124 | Fast track vs full track by task size | KEEP | — | effort-tiers.md § Fast track (AGR-124) |
| 125 | Review has no diff-size limit | KEEP | — | Recent standing rule |
| 126 | Strong model bound by constraints + outcome | KEEP | — | Recent standing rule |
| 127 | Subagents only for standard tier and up | KEEP | — | Recent standing rule |
| 128 | code_context preferred when index initialized | KEEP | — | Recent standing rule (replaced AGR-112) |
| 130 | Strict REQ traceability | KEEP | — | Recent standing rule |
| 131 | Plans stay simple | KEEP | — | Recent standing rule |
| 132 | Skill-effect pilot on Sol via Pi | SCOPE | 2026-12-13_fix_performance-simplification.md (in_progress) | Already scoped; keep until plan done |
| 133 | Nine base rules default-on as code criteria | KEEP | — | Recent standing rule |
| 134 | Tests run once; full suite before first push | KEEP | — | Recent standing rule; effort-tiers.md standard tier cites it |
| 135 | No new docs; README/CHANGELOG 1–2 lines | KEEP | — | Recent standing rule |
| 136 | Pi runner self-check / refuse instead of approximate | KEEP | — | Recent standing rule |
| 137 | Base rules inline when phase hook absent | KEEP | — | Recent standing rule |
| 138 | Where base rules apply; precedence | KEEP | — | Recent standing rule |
| 139 | QA checklists with plan, QA run after review | KEEP | — | Recent standing rule |
| 140 | Plan shape follows amount of work | KEEP | — | Recent standing rule |
| 142 | Configurable publish gate, default block | KEEP | — | scripts/mb-config.sh:11,40 publish_gate modes |

## Summary

| action | count |
|---|---|
| KEEP | 63 |
| SCOPE (plan file) | 36 — of which 7 already carry a `[scope: …]` (108, 117, 120–123, 132) |
| SCOPE-NOPLAN | 9 |
| SUPERSEDE-BY | 4 (017→103, 044→128, 057→088, 078→140) |
| REJECT/OBSOLETE | 4 (009, 011, 012, 015) |
| ASK | 7 (001, 003, 004, 008, 018, 027, 115) |
| total | 123 |

SCOPE targets already done (entry would retire as soon as scoped): 006, 038, 046–050, 052, 054, 058, 059, 060, 065, 084, 086, 091, 102, 103, 107, 108, 117, 118, 120–123 — 26 entries. Still open: UWC ×7 (020, 022, 026, 029, 034, 098, 106), cost-diet sprint3 (042), proportional-effort sprint2 (072), performance-simplification (132).

Side observations:
- Entries 108, 117, 120–123 already have closed scopes but still sit in § Active; `mb-agree.sh list` shows them (123 lines). Either `list` should drop closed scopes like the rendered block, or they should be archived.
- Merge candidates while keeping: 030+035 (400-line rule: global guide, zone gate); 057 into 088.
- Q-001 (core caps 60/100) is still listed as an open question although scripts/mb-core-cap.sh:135-137 implements exactly those numbers.

## ASK questions for the owner

1. **Donor program (AGR-001, 003, 004, 008).** mb-donor-evolution is at 0/132 tasks, its v5.4 wrapper is queued at 0/2, and the 5.4–5.7 version numbers were used by other releases (AGR-009 is obsolete). Is the donor program still planned? If yes, the four entries stay and AGR-009 needs a new numbering. If no, reject all four and drop roadmap Track 2. AGR-008 (quality-track) has the same question, since QA mode now exists through qa-pipeline-integration and AGR-139.
2. **Contract-first red gate (AGR-018).** svp-contract-test-loop is implemented as an opt-in spec layer: the contract task goes first and a red run is required (commands/work.md:116, references/work-loop-reference.md:154). AGR-126 and AGR-133 say process order is not a gate. Does the opt-in layer stay as an exception the user chooses per spec, or should AGR-018 be superseded and the gate relaxed to outcome checks?
3. **"A test never seen red is not proof" (AGR-027).** Is this honest evidence, which AGR-126 keeps as a constraint, or process order, which AGR-126 and AGR-133 now leave to the model? Keep it as a standing evidence rule, or scope the I-147 slice and retire the rule?
4. **Global installs after Pi acceptance (AGR-115).** AGR-123 limited the Stage 5 step to Pi only: "Остальные хосты в этом шаге не обновлять". Were the Hermes, Claude Code, Codex and OpenCode global installs updated after the release? If yes, scope AGR-115 to PNI (done). If no, keep it open as a pending task.

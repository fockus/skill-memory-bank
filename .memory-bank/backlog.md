# Backlog

## Ideas

- I-086 follow-up (LOW) — propagate `memory_bank_skill.pipeline_yaml.load_file` to all 13 `safe_load` pipeline callers (Stage 2 scoped validate path only).
- I-114 (LOW, docs-site plan Stage 1, 2026-07-15) — consolidate duplicated docs deps in `pyproject.toml`: they live in both `[project.optional-dependencies].docs` and `[dependency-groups].docs` (deliberate — `uv --group` reads PEP 735, `pip install .[docs]` reads extras), but versions can drift out of sync. Keep in sync or consolidate when tooling allows. Source: verifier + judge (GO_WITH_BACKLOG).
- I-115 (LOW, docs-site plan Stage 1, 2026-07-15) — `mkdocs build --strict` alone will NOT fail on a Stage 2/3 page forgotten from nav: `links.not_found` is downgraded to `info` and mkdocs treats orphan/omitted pages as INFO by default. Keep the deterministic file-vs-nav cross-check (`find docs -name '*.md'` ↔ nav) in Stage 2/3 verification. Source: verifier + judge.
- I-117 (LOW, docs-site plan Stage 4, 2026-07-15) — SHA-pin GitHub Actions in `.github/workflows/pages.yml` (`astral-sh/setup-uv@v3`, `actions/*`) for reproducible/supply-chain-hardened deploys. Non-blocking: docs-only deploy, and the repo does not SHA-pin actions elsewhere (consistency, not regression). Do it as part of a repo-wide action-pinning pass. Source: codex-review + judge.
- I-116 (LOW, docs-site plan Stage 2/3, 2026-07-15) — README.md lines ~548–578 ("Staying up to date" + env-var table, from committed work a46473a) document `MB_UPDATE_CHECK`/`MB_UPDATE_CHECK_TTL`/`MB_AUTO_UPDATE`, but these ship with update-notify which is still in CHANGELOG [Unreleased]. New docs-site pages deliberately excluded them, so README and `docs/environment-variables.md` will diverge until update-notify tags a release. Reconcile at that release: move update-notify out of [Unreleased] and add the env-var rows to `docs/environment-variables.md`. Source: judge (GO_WITH_BACKLOG) + main-agent.



### I-133 — Code graph: авто-обновление + стал-nudge (граф протухает и потому не используется) [HIGH, 2026-07-19]

**STATUS: FIXED 2026-07-19** — коммиты 553e80f / 3e506e4 / 2a6f517 / c0c5415, codex-ревью
4 раунда (1 blocker + 6 major + 2 minor — все закрыты, финал APPROVED). Реализовано по дизайну
ниже: dirty-queue (`codebase/.graph-dirty`: file-change-log на source-правки, session-start
`MB_GRAPH_AUTO`, git post-commit — все теперь mark-only, 2 detached-спавна убраны) + inline
catch-up (`memory_bank_skill/codegraph_catchup.py`, `mb-graph-query.py catchup`) под flock
`codebase/.graph.lock` c бюджетом `MB_GRAPH_CATCHUP_BUDGET` (30s, process-group kill — внуки
не сиротеют) и cooldown (600s); триггер также git-HEAD drift vs meta; opt-in слои записываются
в meta `flags` и сохраняются; SessionEnd — bounded синхронный catchup; stale-nudge честный
(auto-catchup обещается только когда реально сработает); cheat-sheet со строкой свежести;
kill-switch `MB_GRAPH_AUTOUPDATE=off`. Инструкционный слой приведён к дисциплине (work.md 5g,
mb-tooling-core, активный план code-graph-activation Stage 5/6) + prose-aware spawn-скан по
hooks/commands/agents/активным планам. 13 catchup-pytest + 45 графовых bats.

**Context:** graph.json обновляется только руками (`/mb graph --apply`) и протухает за дни
(в этом репо: граф 07-15 при HEAD 07-19). Порочный круг: nudge-хук (`mb-graph-nudge.sh`)
предлагает граф ТОЛЬКО когда тот fresh → протухший граф молча исчезает из подсказок → агент
никогда его не запрашивает → никто не замечает, что граф мёртв. Ключевой факт: **инкрементальный
движок уже есть** — `mb-codegraph.py` ведёт per-file SHA256-кэш (`codebase/.cache/`), пересборка
парсит только изменённые файлы. Не хватает только триггеров и честного stale-поведения.

**Design (дисциплина I-132: dirty-queue + один потребитель под flock, никаких detached):**
1. Dirty-queue: PostToolUse `file-change-log.sh` (уже логирует все Write/Edit) дополнительно
   аппендит путь в `codebase/.graph-dirty`; git post-merge/checkout → mark-all.
2. Catch-up при запросе: `mb-graph-query.py`/`mb-code-context.py` при непустой очереди —
   инкрементальная пересборка инлайн под flock с бюджетом (SHA-кэш ⇒ reparse только изменённых);
   очередь больше порога/бюджета → отвечаем по stale + явный warning в выводе.
3. Второй триггер: SessionEnd — bounded synchronous update с hard deadline (как semantic CLI).
   Full rebuild + аналитика (communities/betweenness, god-nodes.md) — только явный
   `/mb graph --apply` или по расписанию; в инкременте аналитику не пересчитывать.
4. Stale-nudge: nudge при протухшем графе НЕ молчит, а говорит «graph stale N days →
   `/mb graph --apply`»; session-start cheat-sheet получает строку свежести графа.
5. Guardrails: skip gitignored/vendored, file-size cap, один воркер, nice, деадлайн.

**Оценки (full build, стрим per-file, RAM = O(файл + символьный индекс)):**
~100k LOC ≈ 10–40 s / <200 MB; ~1M LOC ≈ 3–15 мин / сотни MB (питон-AST + tree-sitter);
инкремент после первой сборки — миллисекунды–секунды на файл. Для монорепо 10M+ LOC —
upgrade path: SQLite-backed symbol table + шардированный graph.json (не сейчас, YAGNI).

**Prompt-слой:** cheat-sheet/nudge обновить (см. выше); AGENTS.md-адаптеры — через adapter-parity.

### I-132 — OOM: embedding-процессы semantic-слоя без лимитов валят macOS [HIGH, 2026-07-19]

**Context:** расследование OOM на машине пользователя (32 GB): JetsamEvent-отчёты почти ежедневно 13–19.07, окно «system has run out of application memory». Виновник — semantic-слой хуков: python-процессы с fastembed/ONNX (`qdrant/paraphrase-multilingual-MiniLM-L12-v2-onnx-Q`) по 2.5–2.7 GB RSS (пик 3.5), 5–6 одновременно = 13–16 GB, компрессор памяти 21–27 GB.

Механика (все пути подтверждены по коду):
- `hooks/mb-semantic-recall.sh` (UserPromptSubmit) спавнит свежий python на каждый промпт — модель грузится с нуля в каждом процессе, демона/шаринга нет; N параллельных сессий = N копий.
- `--timeout 3` — мягкий бюджет поиска внутри CLI (`mb-semantic.py`), ни загрузку модели, ни процесс не убивает.
- `hooks/mb-session-summarize.sh:164` (SessionEnd) запускает `mb-semantic.py reindex --incremental` detached (`( … & )`) без таймаута и без lock → закрытие нескольких сессий = несколько параллельных 2.6-GB индексаторов (ночные jetsam-события 03:31/05:05).
- fastembed-кэш в `$TMPDIR/fastembed_cache` (240 MB) — macOS чистит temp → периодические повторные скачивания модели.

**Fix (минимум):**
- singleton-lock (flock) на любой процесс, грузящий модель, — максимум один на машину; recall при занятом lock мгновенно отдаёт `{}` (лексический fallback);
- реальный kill по бюджету времени (включая фазу загрузки модели), а не аргумент поиска;
- reindex: очередь через тот же lock вместо parallel detach;
- кэш модели в стабильный путь (`~/.cache/fastembed`), не `$TMPDIR`.

**STATUS: FIXED 2026-07-19** — коммиты 158c2d8 / 3d6d69f / f728b80 / aa1c692 / cacd2a2 / 6d3d444
/ b084b61. Реализовано всё из Fix-минимума и больше: BM25 — дефолтный бэкенд (model-free hot
path, ~53 MB / 0.4 s на промпт; эмбеддинги opt-in `MB_SEMANTIC_BACKEND=embeddings` за машинным
singleton-flock c worker-owned release + hard process deadline), все detached-точки убраны —
включая 5-ю в `adapters/pi_session_memory_extension.ts` (TS, codex round-5 blocker; теперь
dirty-marker, runtime-тесты через node harness), agreements/progress — первоклассные источники,
транскрипты opt-in, prompt-гейтинг, кэш модели в `~/.cache/fastembed`. Maintenance-команды
(`index`/`reindex`/`prune`) — свой hard deadline `MB_SEMANTIC_MAINTENANCE_TIMEOUT` (300 s),
развязан с поисковым. Codex-ревью: 6 раундов, закрыто 2 blocker + 6 major + 4 minor; финальная
верификация b084b61 (round 7). 42 pytest + 15 semantic bats + 10 pi bats. `MB_SEMANTIC=off`
у пользователя снят — фича снова включена.

**Follow-ups (не блокируют):** (1) унификация движка в один CLI `--scope memory|code` + общий
модуль токенизатора вместо зеркальной копии в `hooks/lib/bm25.py`; (2) kind-label
(`agreement/progress/…`) в компактной строке инжекта; (3) телеметрия expand-rate — если инжект
по-прежнему не приводит к `--expand`, честно убить push-слой; (4) реклама recall/graph в
AGENTS.md-адаптерах — через adapter-parity (AGR-012…014). Авто-обновление графа — I-133.

<!-- Cluster I-082..I-086 — codex/GPT-5.5 adversarial review 2026-06-23. Source: reports/2026-06-23_codex-gpt5.5-skill-review.md (9 read-only sessions). -->

### I-082 — Security hardening: code-exec + path traversal + private/secret leak [HIGH, DONE 2026-07-15, 2026-06-23] — Wave 1, commit 49f9ad5, план plans/done/2026-06-23_fix_security-hardening.md

**Context:** codex/GPT-5.5 security pass (`reports/2026-06-23_codex-gpt5.5-skill-review.md` §05). Affects SHIPPED 5.1.0 code — 5.1.1 candidate. Threat model: `/mb` run on a cloned/untrusted repo, or a project path/bank path containing a `'`.

- `hooks/_skill_root.sh:110` [BLOCKER] `bash -c` built by interpolating `cwd`/`MB_PROJECT_ROOT`/`agent` without quoting → project path with `'` = command injection on hook fire. (corroborated by §01) Fix: source `_lib.sh` in-process, call with quoted positional args — no shell-string.
- `scripts/mb-plan-done.sh:379` [BLOCKER] `.` (source) of repo-controlled `.memory-bank/.mbenv` → arbitrary code. Fix: whitelist `KEY=value` parser, no `source`.
- `scripts/mb-work-resolve.sh:51,110` [MAJOR] active-plan link from `roadmap.md` may be `../../…`; realpath'd → read/exfil outside bank. Fix: accept only canonical paths under `$BANK/plans/*.md` | `$BANK/specs/*/tasks.md`.
- `scripts/mb-pipeline.sh:130,169` [MAJOR] `MB_PIPELINE` / `.mb-config pipeline=` skip `valid_pipeline_name` → `../../x` selects YAML outside `<bank>/pipelines` → bypass protected_paths/gates. Fix: validate name before path-join + realpath inside bank.
- `scripts/mb-work-protected-check.sh:138` [MAJOR] absolute paths bypass `ci/**`/`.github/workflows/**`; basename fallback only catches `.env`/`Dockerfile`. Fix: canonicalize candidate path, derive repo root, match repo-relative + basename.
- `hooks/mb-protected-paths-guard.sh:31`, `hooks/block-dangerous.sh:67` [MAJOR] guard only on `Write|Edit`; Bash `tee`/`sed -i`/redirect into `.env`/`ci/**`/`.pem` bypasses. Fix: Bash PreToolUse protected-path parser routing extracted write targets through `mb-work-protected-check.sh`.
- `hooks/mb-session-turn.sh:128`, `hooks/lib/session-common.sh:140` [MAJOR] `<private>…</private>` NOT stripped before `session/*.md` persist or LLM summary — documented privacy feature is broken. Fix: shared sanitizer strips `<private>` before persist + summary.
- `scripts/mb-context.sh:39` [MAJOR] `cat` follows symlinks → `status.md -> ~/.ssh/config` exfil into context. Fix: reject symlinks, realpath under bank, regular-files only.
- `scripts/mb-search.sh:107,127` [MAJOR] tag mode trusts `index.json` path, `head "$MB_PATH/$rel"` → `../../` traversal. Fix: canonicalize each indexed path under `$MB_PATH`.
- `scripts/mb-flow-sync.sh:130`, `scripts/mb-handoff.sh:111` [MAJOR] trap-string interpolates lock path → exec on `EXIT` for a path with `'`. Fix: cleanup function + globals, `trap _cleanup EXIT`.
- `hooks/file-change-log.sh:127` [MAJOR] prints full secret line to stderr → transcript/log leak. Fix: emit only `file:line`+var name, value `[REDACTED]`.

**Plan:** `plans/done/2026-06-23_fix_security-hardening.md`
**Outcome:** no shell-string interpolation of untrusted paths; no `source` of repo-controlled files; all bank/pipeline/index paths canonicalized under their root; `<private>` honored on persist; protected-path guard covers Bash writes.

### I-083 — Verification gates fail-closed + multi-stack test runner + CI surface [HIGH, DONE 2026-07-15, 2026-06-23] — Wave 1, commit 49f9ad5, план plans/done/2026-06-23_fix_verification-gates.md

**Context:** §04. Gates can silently pass un-run/crashed checks — undermines trust in `/mb done` and `/mb work`.

- `scripts/mb-done-gates.sh:227,261` [BLOCKER] runner crash / malformed JSON / `tests_pass=null` silently → WARN/pass via `|| true`. Fix: fail when runner exits non-zero, output is invalid JSON, or `tests_pass=null` without explicit `not_applicable=true`; bats per path.
- `scripts/mb-test-run.sh:10,84` [BLOCKER] only Python+Go; exits 0 for bats/node/rust → project with red shell tests passes `/mb done`. Fix: consistent stack detection via `_lib.sh` or require `test_command`; cover bats/node/rust/no-pytest/failing-cmd.
- `.github/workflows/test.yml:44` + `hooks/tests/*.bats` [MAJOR] tracked `hooks/tests/` not run in CI. Fix: add `bats hooks/tests/*.bats` (+ any pytest) to CI + README verification commands.
- `.github/workflows/test.yml:77` [MINOR] shellcheck skips `hooks/lib/*.sh`, adapters, install; ruff skips `scripts/*.py`, `hooks/lib/*.py`, `memory_bank_skill/`. Fix: expand static-analysis targets.

**Plan:** `plans/done/2026-06-23_fix_verification-gates.md`
**Outcome:** gates fail-closed on un-run/crashed/null; runner covers the project's real stacks incl. bats; CI runs the full test+lint surface.

### I-084 — Capability dispatcher: wire into execution + transports + default routing [HIGH, OPEN, 2026-06-23]

**Context:** §01/02/06/07/08/09 — dominant root cause (6/9 reviewers). `mb-agent-caps.sh` (pi/opencode/codex resolver) is NOT called by the execution path; transports are not executable end-to-end. Likely the next unfinished dynamic-flow Phase 2 task (relates to [[I-080]], `mb-fanout.sh`, Task 12 sub-invoke).

- `scripts/mb-work-plan.sh:319` [BLOCKER] caps not wired: reads `agent/model/thinking` from YAML directly; nothing calls `mb-agent-caps.sh resolve` → `dispatch.priority/prefer/model_map` inert. Fix: resolve each role via caps, emit `transport` into JSONL, route CLI transports through subinvoke.
- `scripts/mb-subinvoke-resolve.sh:114` [BLOCKER] only `codex`+`claude-code`; `pi`/`opencode` fail unless `--cmd`. Fix: add tested `pi` (`pi -p --no-session --model …`) + `opencode` templates; `adapters/opencode.sh` `subinvoke` action.
- `references/pipeline.default.yaml:10` + `mb-agent-caps.sh:210` [MAJOR] default roles have no `model` → `resolve` exits 1 (no tier fallback). Fix: default contract models OR empty-contract → `claude-agent` tier default.
- `references/pipeline.default.yaml:292,298,305` [MAJOR] default `prefer={}`/`model_map={}`/priority excludes codex → codex-family not routed by default. Fix: ship real defaults (`prefer: {"openai-codex/*": codex, "gpt-*": codex}`, matching `model_map`).
- `scripts/mb-agent-caps.sh:124` [MAJOR] `roles.<role>.agent` ignored; `agent: codex-cli` → resolves to `claude-agent/opus` (`.memory-bank/pipeline.yaml:29`). Fix: translate transport-like agents into `prefer`.
- `scripts/mb-agent-caps.sh:63` [MAJOR] `codex --list-models`/`codex models` are non-existent CLI commands; codex is trusted → should not probe. Fix: drop the bad probe; when enumeration is needed parse `codex debug models` JSON (`.models[].slug`). VERIFIED 2026-06-23 vs live codex 0.137.0 (`--bundled` is NOT a flag).
- `scripts/mb-agent-caps.sh:89` + `scripts/mb-reviewer-resolve.sh:47` [MAJOR] caps/reviewer resolvers bypass `mb-pipeline.sh path` → ignore `MB_PIPELINE`/named pipelines/host-binding. Fix: resolve pipeline only via `mb-pipeline.sh path`.
- `scripts/mb-agent-caps.sh:118,121` [MAJOR] YAML parse error swallowed as `{}` → misleading "no model" exit 1 instead of documented parse-fail exit 2. Fix: emit error, return 2; bats with invalid YAML.
- `scripts/mb-agent-caps.sh:59` [MAJOR] `opencode models` errors silenced → indistinguishable from missing model; strict gating falls through silently. Fix: distinguish empty-list vs command-failure; on `on_none_available: error` fail.
- `scripts/mb-agent-caps.sh:134` [MINOR] `dispatch.enumerable: []` impossible (empty → default). Fix: check key presence, not truthiness.
- `scripts/mb-agent-caps.sh:62` [MINOR] pi parser: malformed stdout (`NF>=2`) parsed as models; header skip only `NR==1`. Fix: parse only after `provider model` header, validate provider/model regex.

**Plan:** `plans/2026-06-23_feature_dispatcher-wiring-transports.md`
**Outcome:** `/mb work` resolves transport+model via caps; pi/opencode/codex executable end-to-end; shipped default pipeline usable + routes codex-family; single pipeline-resolution path. (Or: gate transports as experimental and de-advertise.)

### I-085 — Logic correctness & GNU/BSD portability [MED, DONE 2026-07-15, 2026-06-23] — Wave 1, commit 49f9ad5, план plans/done/2026-06-23_fix_logic-correctness-portability.md

**Context:** §01/02/04. Correctness bugs + latent Linux portability in product helpers (the deferred mtime issue).

- `scripts/mb-work-range.sh:151` + `mb-work-plan.sh:285` [BLOCKER] empty `--range N` (marker gaps) → treated as "all" → whole plan executes. Fix: range emitting no existing item → non-zero; default-to-all only when no range requested.
- `scripts/mb-flow-route.sh:428` [MAJOR] route-floor misses lowercase `*interface*`/`*contract*`/`*protocol*`/`*abc*`. Fix: normalize lowercase basename/path + tests.
- `scripts/mb-flow-route.sh:390` [MAJOR] changed-file detection ignores untracked. Fix: add `git ls-files --others --exclude-standard`.
- `scripts/mb-work-plan.sh:108` [MAJOR] regex frontmatter misses `tasks: 1-3 # comment` / quoted `linked_spec` → runs all spec tasks. Fix: comment-aware scalar / YAML frontmatter parse.
- `scripts/mb-conflicts.sh:342` [MAJOR] `base64 --decode` not BSD-portable + `|| true` masks → empty bodies to judge. Fix: decode via Python stdlib or `base64 -d || base64 -D`.
- `scripts/mb-handoff.sh:35`, `scripts/mb-flow-sync.sh:56`, `scripts/_lib.sh:66` [MAJOR] BSD-first `stat -f %m || stat -c %Y` broken on GNU when `stat -f` exits 0 non-numeric; helpers lack the regression test the hook has. Fix: centralize numeric mtime (GNU-first + validation); stat-shim tests for all call sites.
- `scripts/mb-fanout.sh:393` [MINOR] branch stderr discarded → aggregate only `exit N`. Fix: capture `err.<i>`, include truncated snippet.
- `scripts/mb-conflicts.sh:81` [MINOR] `--threshold nan/inf` accepted. Fix: require finite `0<=t<=1`, else exit 64.
- `scripts/mb-work-resolve.sh:124` [MINOR] bank-relative `specs/<topic>/tasks.md` targets fail. Fix: resolve `plans/*`/`specs/*` relative to `BANK` before sanitization.

**Plan:** `plans/done/2026-06-23_fix_logic-correctness-portability.md`
**Outcome:** range/route/frontmatter false-positives eliminated; conflict bodies decoded portably; one validated mtime helper across all call sites.

### I-086 — Config validation, executable defaults & doc-vs-code drift [MED, OPEN, 2026-06-23]

**Context:** §06/03. Config knobs documented but unenforced/ignored; public docs drift from `commands/*.md` + `settings/hooks.json`.

Config:
- `scripts/mb-pipeline-validate.sh:442` [MAJOR] validator skips runtime blocks (`review`/`judge`/`review_ensemble`/`done_gates`/`dispatch.*`); bad enum/type reach runtime. Fix: schema-check all top-level knobs.
- `.memory-bank/pipeline.yaml:34,41` [MAJOR] duplicate YAML key `judge`; `validate` returns 0 (PyYAML keeps last). Fix: duplicate-key-rejecting loader in validator + runtime. DECIDED 2026-06-23: canonical judge = `mb-judge` (delete line 34 `{ agent: main-agent }` + its stale comment; behavior-preserving).
- `references/pipeline.default.yaml:217` + `scripts/mb-work-budget.sh:41` [MAJOR] `budget.default_limit` documented but ignored when no `--budget` (`commands/work.md:298`). Fix: apply non-null `default_limit` when CLI budget absent.
- `memory_bank_skill/rules_profile.py:125` [MINOR] profile validation skips `scope` (docs: `user|project`). Fix: validate, reject unknown.
- `scripts/mb-rules-check.sh:39` [MINOR] `mb-profile.sh init --scope=project` profiles not auto-consumed (only `MB_PROFILE`/`--profile`). Fix: default to `<bank>/rules-profile.json` + user profile, CLI override wins.
- `scripts/mb-config.sh:9` [MINOR] `mb-config` only `lang`, while `mb-pipeline.sh:96` stores `pipeline=` in same `.mb-config` — split ownership. Fix: add `pipeline` get/set/validate or rename.

Docs:
- `README.md:39` vs `:259` [MAJOR] `25` vs `29` commands; table omits `/analyze-task`, `/flow`, `/goal`. Fix: regenerate count/table from `commands/*.md` + add generated consistency check.
- `/mb reindex` [MAJOR] documented (`README:312`, `SKILL:290`) but absent from `commands/mb.md` router (only `hooks/mb-reindex.sh`). Fix (DECIDED 2026-06-23): ADD `reindex [--full|--incremental]` route in `commands/mb.md` → `hooks/mb-reindex.sh`; keep README/SKILL; generated pytest enforces router↔docs consistency.
- `references/hooks.md` [MAJOR] says "five hooks" but `settings/hooks.json` has many lifecycle hooks. Fix: regenerate from `settings/hooks.json`; split tool vs lifecycle.
- [MINOR/NIT] stale counts: `commands/mb.md:52` graph flags (`--docs`/`--sessions`), `work.md:12` `--slim`/`--full`/"Phase 4", `mb.md:929` "18 subcommands", `done.md:42` "6-step"=8 steps, `SKILL.md:219` missing `tests_failed`, `work.md:472` `max-cycles` vs `--max-cycles`, `structure.md:269` god-nodes PageRank-vs-degree.

**Plan:** `plans/2026-06-23_fix_config-validation-docs.md`
**Outcome:** validator covers runtime config + rejects duplicate keys; documented defaults (budget/profile) actually apply; public docs generated from source-of-truth with a consistency test.

### I-081 — session-lifecycle review residuals (3 minor, APPROVED) [LOW, OPEN, 2026-06-22]

**Context:** независимое ревью session-lifecycle (catchup/summarize/prune/timeout) дало APPROVED — 0 blocker / 0 major / 3 minor. Логика error-rejection присутствует и покрыта end-to-end в `session-end-summary.bats`; пункты ниже — упрочнение, не баги.

- **Test-coverage:** `session-summarize.bats` заявляет «proven identical» после DRY-extraction, но не портировал 3 кейса из `session-end-summary.bats` — (1) error-shaped LLM output → `summarized:false`, no `## Summary`; (2) `_recent` keeps newest `MB_RECENT_KEEP`; (3) oversized transcript → distilled Live-log fallback.
- **Edge (theoretical):** `mb-settings-ensure-timeout.py` `LINE_RE` требует `command` последним ключом объекта; нет теста на trailing-comma случай (exit 1 с понятным сообщением — текущее поведение).
- **Hygiene (low-prob):** `mb-session-summarize.sh` `_recent.md` пишет через `$RECENT.tmp.$$` + `mv` без cleanup-trap на сбой `mv` (disk-full); `$$`-суффикс исключает коллизии.

### I-080 — Architect / Decomposition-as-Artifact stage перед параллельным исполнением [MED, PROPOSED, 2026-06-16]

**Context:** Сейчас раскладку фичи на параллельные потоки делает сам оркестратор (main-loop) — декомпозиция эфемерна (не аудируется/не реплеится), на сам план нет независимого гейта, и параллелизм небезопасен без декларации владения файлами. Предложение: промотировать декомпозицию в явный **execution-DAG** (deps + `owns_paths` + контракт) с одним ревью-гейтом до фан-аута; исполнители — по фиксированным role-контрактам (Contract-First); per-item verify + integration-reviewer (barrier) → `mb-judge`. Off by default, threshold-gated. Достраивает планировочную половину к runtime фан-аута (`mb-fanout.sh` / паттерн `fanout-synthesize`); `owns_paths` — верхняя половина гарантии к fence из dynamic-flow Task 12.

**Proposal (детально):** `reports/2026-06-16_parallel-architect-decomposition-proposal.md` — мотивация, дизайн (§4), связка с Task 12 (§6), open questions (§7), EARS-seeds (§8), ICE (§9), риски (§10).

**Spec:** TBD — кандидат в `specs/<topic>/` (Phase 3, после fanout/sub-invoke Task 12–14). Базировать на §8 (acceptance/EARS-seeds) и §7 (open questions).

**Outcome (целевой):** Декомпозиция = durable ревьюируемый артефакт; гейт на план до траты токенов исполнителей; безопасный параллелизм by construction (непересекающиеся `owns_paths`).

### I-061 — Cursor compatibility remediation (hook bundle paths + global storage) [HIGH, DONE, 2026-05-24]

**Context:** Audit `reports/2026-05-24_cursor-compatibility-audit.md`. Copied hooks in `.cursor/hooks/` break `scripts/` resolution; five hooks fail silently. Global storage not wired without `MB_AGENT=cursor`.

**Plan:** `plans/done/2026-05-24_fix_cursor-compatibility-remediation.md`  
**Spec:** `specs/cursor-extension/` (REQ-300..REQ-324)

**Outcome:** Ten CC-compat hooks functional from skill bundle; docs accurate; optional W12 `adapters/cursor/dispatch.md`.

### I-033 — `mb-checklist-prune.sh` — auto-archive completed sections to progress.md [HIGH, DONE, 2026-04-25]

**Outcome:** SHIPPED 2026-04-25. `scripts/mb-checklist-prune.sh` + 12 pytest tests + CI cap-test + wire-ins (`commands/done.md`, `mb-plan-done.sh`, `mb-compact.sh`). Repo checklist auto-pruned to 36 lines under hard cap of 120. Plan: `plans/done/2026-04-25_refactor_checklist-prune-i033.md`.

**Original sketch (kept for reference):**

**Problem:** `checklist.md` росла до 534 строк потому что `mb-plan-done.sh` только меняет `⬜` → `✅` в существующих секциях, но никогда не удаляет завершённые sprint-секции. Spec §3 (line 61, 67) явно говорит: "checklist.md ... ротируется ... после `/mb done` → `progress.md`". Spec §13 объявляет `mb-checklist-auto-update.sh` как non-hook script, вызываемый из `/mb done` — но он так и не был построен. В результате каждый закрытый Sprint оставался в checklist'е навсегда и дублировал то, что уже есть в `progress.md` + `roadmap.md "Recently completed"` + `plans/done/`.

**Sketch:**
1. `scripts/mb-checklist-prune.sh [--dry-run|--apply] [--mb <path>]`:
   - Сканирует `## ` секции в checklist.md.
   - Помечает к архивации: секцию, где все bullets имеют `✅` AND содержит ссылку на `plans/done/...`. Опционально дополнительный фильтр "old enough" (≥7d с момента закрытия плана — найти по mtime done-плана).
   - Compresses секцию в одну строку: `### <heading> ✅ — Plan: [path]`. Полный текст уже есть в plans/done и progress.md, дубль не нужен.
   - Hard cap: после prune файл ≤120 строк. Если всё ещё длинный — emit warning о ручном trim.
   - Pre-write backup: copy в `.checklist.md.bak.<timestamp>`.

2. Wire в `/mb done` flow (commands/done.md): после actualize + note + progress, run prune --apply automatically.

3. Wire в `/mb compact` (scripts/mb-compact.sh) как опциональный шаг при `--apply`.

4. Wire в `mb-plan-done.sh`: после flip checkmarks, проверить — если вся секция плана теперь зелёная, immediately collapse её в одну строку (instead of waiting for `/mb done`).

5. Test coverage: pytest для prune script (RED tests for >120 lines triggers warn, all-✅-section collapses, dry-run shows plan, --apply mutates).

6. Add explicit "Hard cap ≤120 lines" convention к header чеклиста (уже сделано вручную 2026-04-25, требуется инструментальное enforcement).

**Plan:** Фолды в Phase 4 Sprint 3 как pre-release polish, либо отдельным small refactor sprint после Phase 4 close.

### I-001 — Benchmarks (LongMemEval + custom 10 scenarios) [HIGH, DEFERRED, 2026-04-20]

**Problem:** нет baseline для recall/tokens/session/precision; public release заявляет преимущества без измерений.
**Sketch:** 3 configs — A (CLAUDE.md only), B (claude-mem stock, optional с API credits), C (наш skill). Вернуться после v3.0 с 1+ месяцем реального использования.
**Plan:** — (решение ADR-009)

### I-002 — sqlite-vec semantic search [HIGH, DEFERRED, 2026-04-20]

**Problem:** grep-based `mb-search.sh` не поднимает семантически близкие заметки.
**Sketch:** заменить на embedding-поиск через sqlite-vec + local MiniLM. Отложено до v3.1+ после того как реальные use-cases покажут недостаточность keyword+tags+codegraph.
**Plan:** — (решение ADR-007)

### I-003 — Bridge to native Claude Code memory [HIGH, NEW, 2026-04-19]

**Problem:** нет программной синхронизации ключевых записей между `.memory-bank/` и `~/.claude/projects/.../memory/` — только документация coexistence (Stage 5).
**Sketch:** двунаправленный mapper: MB `notes/` ↔ auto-memory entries.
**Plan:** —

### I-004 — Auto-commit hook после `/mb done` [HIGH, DONE, 2026-04-25]

**Outcome:** SHIPPED 2026-04-25. `scripts/mb-auto-commit.sh` — opt-in (`MB_AUTO_COMMIT=1` env or `--force` flag) auto-commit `.memory-bank/` после `/mb done`. Safety gates: refuses on dirty source outside bank, during rebase/merge/cherry-pick, on detached HEAD, no-op when bank clean. Subject из last `### ` heading в `progress.md` (truncated to 60 chars), fallback `chore(mb): session-end YYYY-MM-DD`. Never pushes. Wired into `commands/done.md` step 7. 10 pytest tests + registration test green. Plan: `plans/done/2026-04-25_feature_i004-auto-commit.md`.

**Original sketch (kept for reference):**
**Problem:** изменения в `.memory-bank/` теряются при переключении веток если не закоммичены руками.
**Sketch:** post-`/mb done` хук создаёт `chore(mb): <session-summary>` commit с дельтой `.memory-bank/`.
**Plan:** [plans/done/2026-04-25_feature_i004-auto-commit.md](plans/done/2026-04-25_feature_i004-auto-commit.md)

### I-005 — /mb graph — визуализация связей plan→checklist→STATUS→progress [HIGH, NEW, 2026-04-20]

**Problem:** для больших проектов сложно проследить откуда пришла задача и где она закрылась.
**Sketch:** SVG/DOT-граф с cross-references между core-файлами. Подпитывает contextual recall.
**Plan:** —

### I-006 — Tree-sitter adapter для non-Python языков [HIGH, DONE, 2026-04-20]

**Problem:** `mb-codegraph.py` был Python-only, не покрывал Go/JS/TS/Rust/Java в polyglot проектах.
**Outcome:** SHIPPED 2026-04-20. 6 языков через `HAS_TREE_SITTER` флаг (fallback на Python-only без зависимости). 14 bats/pytest тестов зелёные.
**Plan:** shipped as part of v2.2 / Stage 6.5.

### I-007 — i18n error-сообщений [LOW, NEW, 2026-04-19]

**Problem:** сейчас часть stderr сообщений на русском, часть на английском — несогласованность.
**Sketch:** единый source-of-truth строк + env `MB_LOCALE`. Отложено как LOW priority (v3.1+ backlog).
**Plan:** —

### I-008 — GUI/TUI для просмотра банка (`mb ui`) [LOW, NEW, 2026-04-19]

**Problem:** для adoption новым пользователям полезен overview без ручного `cat`.
**Sketch:** TUI через `gum` / fzf; возможно простой localhost dashboard. Пересмотреть если Gate v3.0 показывает что UI — bottleneck adoption.
**Plan:** —

### I-009 — Экспорт банка в Obsidian/Logseq vault [LOW, NEW, 2026-04-19]

**Problem:** пользователи Obsidian хотят читать MB в своём knowledge management.
**Sketch:** `mb export --format obsidian` — конвертирует frontmatter + backlinks.
**Plan:** —

### I-010 — Webhook integration: Slack-нотификация при изменении status.md [LOW, NEW, 2026-04-19]

**Problem:** команды не видят когда milestone/gate сдвинулись без проверки репо.
**Sketch:** опциональный post-commit hook, POST на webhook URL из env.
**Plan:** —

### I-011 — Auto-generate README.md проекта из .memory-bank/ data [LOW, NEW, 2026-04-19]

**Problem:** README проекта часто устаревает относительно plan/STATUS.
**Sketch:** `mb readme-gen` — пересобирает README.md из STATUS + tech stack из codebase.
**Plan:** —

### I-012 — Split skill на 3 плагина (core, dev-commands, hooks) [MED, DECLINED, 2026-04-19]

**Problem:** (рассмотрено) слишком много фрагментации UX для v2. Может быть в v3 если скилл вырастет.
**Decision:** DECLINED — единый skill проще для install/update.

### I-013 — Миграция bash → Python для всех скриптов [LOW, DECLINED, 2026-04-19]

**Problem:** (рассмотрено) shell-скрипты якобы плохо тестируются.
**Decision:** DECLINED — shell приемлем для lightweight ops; Python overhead не оправдан для `cat status.md`.

### I-014 — Drop YAML frontmatter, использовать JSON-only [LOW, DECLINED, 2026-04-19]

**Problem:** (рассмотрено) frontmatter якобы усложняет парсинг.
**Decision:** DECLINED — frontmatter industry standard для note-taking (Obsidian, Logseq); сохраняем совместимость.

### I-015 — Hash-based IDs для заметок/планов [LOW, DECLINED, 2026-04-20]

**Problem:** (предложено в ревью 2026-04-20) решает multi-device конфликты.
**Decision:** DECLINED — YAGNI. Single-user workflow; multi-device — теоретическая проблема. Sequential IDs (H-NNN, EXP-NNN, I-NNN) работают.

### I-016 — KB compilation (concepts/, connections/, qa/ иерархия) [MED, DECLINED, 2026-04-20]

**Problem:** (предложено в ревью) преждевременная структура a-la Karpathy.
**Decision:** DECLINED — у нас ≤50 notes, Karpathy-pattern имеет смысл при 300+.

### I-017 — GWT (Given/When/Then) в DoD [LOW, DECLINED, 2026-04-20]

**Problem:** (предложено из GSD) добавить BDD-секцию в DoD шаблона планов.
**Decision:** DECLINED — дублирует test requirements; BDD tests достаточны без редундантной markdown-секции.

### I-018 — Schema drift detection [MED, DECLINED, 2026-04-20]

**Problem:** (предложено из GSD) проверять DB schema migrations на drift.
**Decision:** DECLINED — domain-specific для fintech; не fits generic skill, оставляем pre-commit hooks пользователей.

### I-019 — /mb debug (4-phase systematic debugging) [LOW, DECLINED, 2026-04-20]

**Problem:** (предложено из Superpowers) встроить отладочный workflow.
**Decision:** DECLINED — дублирует `superpowers:debugging` skill. Tool composition > duplication.

### I-020 — REST API / daemon mode [HIGH, DECLINED, 2026-04-20]

**Problem:** (предложено из mcp-memory-service) серверный режим для shared memory.
**Decision:** DECLINED — ломает архитектурное преимущество (93% Shell, simplicity, offline). Ниша занята mcp-memory-service (1500+ тестов), не конкурируем.

### I-021 — Viewer UI / localhost dashboard [MED, DECLINED, 2026-04-20]

**Problem:** (предложено для adoption) веб-интерфейс для просмотра банка.
**Decision:** DECLINED — chrome over substance. Пересмотреть если Gate v3.0 покажет что UI — bottleneck adoption. Пересекается с I-008 (LOW/NEW), как LOW-severity альтернатива оставляем.

### I-022 — OpenAI/Cohere embeddings через API [LOW, DECLINED, 2026-04-20]

**Problem:** (рассмотрено как альтернатива I-002) SaaS embeddings вместо local MiniLM.
**Decision:** DECLINED — теряем детерминированность и оффлайн-работу. Local MiniLM (если когда-нибудь добавим sqlite-vec) достаточен.

### I-023 — Унифицировать v1-detection grep → find (commands/start.md, agents/mb-doctor.md) [MED, NEW, 2026-04-22]

**Problem:** (ревью Phase 1 Sprint 1) detection в `commands/start.md` и `agents/mb-doctor.md` использует `ls | grep -E '^(STATUS|BACKLOG|RESEARCH|plan)\.md$'` — на macOS APFS это чувствительно к кэшированию FS. Migrator уже использует корректный `find -maxdepth 1 -type f -name`. Три entry-точки должны давать одинаковый ответ.
**Sketch:** заменить `ls | grep` на `find .memory-bank -maxdepth 1 -type f -name STATUS.md` и аналоги в обоих файлах.
**Plan:** Sprint 2 (часть plan-verifier расширения).

### I-024 — Добавить `--` end-of-options handling в mb-migrate-v2.sh [LOW, NEW, 2026-04-22]

**Problem:** (ревью Phase 1 Sprint 1) `bash mb-migrate-v2.sh -- somepath` упадёт с `[error] unknown flag: --`, хотя GNU convention — `--` означает конец опций.
**Sketch:** в `case "$arg" in` добавить `--) shift ;;` до `--*)`. Одна строка.
**Plan:** Sprint 2 (low priority — one-shot скрипт, manual users unlikely to pass `--`).

### I-025 — Переименовать переменные `PLAN_MD` → `ROADMAP_MD` в mb-plan-sync.sh / mb-plan-done.sh [LOW, NEW, 2026-04-22]

**Problem:** (ревью Phase 1 Sprint 1) переменные `PLAN_MD="$MB_PATH/roadmap.md"` — имя устарело после переименования. Работает, но misleading при чтении.
**Sketch:** `sed -i '' 's/PLAN_MD/ROADMAP_MD/g'` в двух скриптах + визуальная проверка что нет коллизий с комментариями.
**Plan:** Sprint 2 (cleanup, вместе с обучением обоих скриптов парсить Phase/Sprint/Task структуру).

### I-026 — Научить mb-plan-done.sh / mb-plan-sync.sh парсить Phase/Sprint/Task структуру [MED, NEW, 2026-04-22]

**Problem:** (Sprint 1 carry-over) скрипты распознают только `### Stage N:` — новый формат `## Phase N / ### Sprint M / #### Task K` не парсится. В Sprint 1 пришлось вручную move'ить план в `plans/done/`.
**Sketch:** расширить regex в обоих скриптах: `^#{2,4} (Phase|Sprint|Stage|Task) [0-9]+`. Добавить тесты на новый формат.
**Plan:** Sprint 2 baseline item (перед новыми планами которые будут использовать новый формат).

### I-027 — Test-guard против bash 4+ конструкций в mb-migrate-v2.sh [LOW, NEW, 2026-04-22]

**Problem:** (ревью Phase 1 Sprint 1 recommendation) macOS bash намертво 3.2. Будущие edit'ы могут reintroduce `declare -A`, `${var,,}`, `${var^^}` и сломать миграцию на Mac.
**Sketch:** pytest который grep'ом ищет запрещённые конструкции и fail'ит если найдены.
**Plan:** Sprint 2 (часть расширения test-suite для migrator).

### I-028 — multi-active plan collision in checklist.md (Sprint 2 reviewer C1) [HIGH, DONE, 2026-04-22]

**Problem:** mb-plan-sync.sh keys checklist sections by `## Stage N: <name>` heading. Two active plans sharing a section name (e.g. both have `## Task 1: Setup`) collapse onto one checklist entry. When one plan is closed via mb-plan-done.sh, its removal takes the other plan's entry with it — silent data loss.
**Repro:** create two plans with `## Task 1: Setup`. `mb-plan-sync.sh p1.md && mb-plan-sync.sh p2.md && mb-plan-done.sh p1.md` → checklist now empty, p2 orphaned.
**Sketch:** emit `<!-- mb-plan:<basename> -->` marker above each `## Stage N:` section; key remove-logic by marker (plan-scoped), not section heading. Backward-compat: sections without markers are treated as owned by the currently-being-closed plan (conservative legacy behavior).
**Plan:** [plans/done/2026-04-25_refactor_sprint3-multi-active-fix.md](plans/done/2026-04-25_refactor_sprint3-multi-active-fix.md)
**Outcome:** SHIPPED 2026-04-25. Marker `<!-- mb-plan:<basename> -->` emitted above each checklist section by mb-plan-sync.sh; mb-plan-done.sh keys removal by marker (plan-scoped). Backward-compat path for legacy unmarked sections preserved (conservative removal — only when no marker conflict). pytest 289 → 293 (4 new collision tests + bats fixture refresh from Sprint-1 v2 rename catch-up). bats 479 → 515 passed (legacy-marker-aware contract update for `test_plan_sync.bats` line ~105).

### I-029 — mb-traceability-gen: extension list is hard-coded, no `.rb/.kt/.swift/.java/.c/.cpp/.h` [LOW, NEW, 2026-04-22]

**Problem:** (Batch C reviewer M1) `tf.suffix not in {".py", ".ts", ".tsx", ".js", ".go", ".rs", ".sh"}` — hard-coded list excludes common languages. Plan spec said "substrings in file content" without enumerating.
**Sketch:** move extensions to `_lib.sh` env variable `MB_TRACEABILITY_EXTENSIONS` with sensible default; document override.
**Plan:** Sprint 3 or later.

### I-030 — mb-roadmap-sync: `.md` file scan omitted from REQ detection [LOW, NEW, 2026-04-22]

**Problem:** (Batch C reviewer M1) Prose mentions of REQ-NNN in `.md` design documents are not counted as coverage. This is probably correct (too noisy), but not documented.
**Sketch:** add a comment in mb-traceability-gen.sh header explaining the intentional `.md` exclusion.
**Plan:** Sprint 3 polish.

### I-031 — mb-traceability-gen: traceability.md full-overwrite isn't documented [LOW, NEW, 2026-04-22]

**Problem:** (Batch C reviewer I4) Manual edits to `traceability.md` are silently clobbered. Current header says "Do not edit manually" but the write semantics ("FULL OVERWRITE — any manual edits are lost") should be in the script header comment too.
**Sketch:** one-line doc addition in `scripts/mb-traceability-gen.sh`.
**Plan:** Sprint 3 polish.

### I-032 — Phase/Sprint/Task parser: Phase and Sprint as container-only? [LOW, NEW, 2026-04-22]

**Problem:** (final reviewer recommendation) `^#{2,4} (Task|Stage|Phase|Sprint) [0-9]+:` accepts all four equally. In plans like Sprint 2's own (which has `## Phase 1 > Sprint 2 > Task N` nesting), both `Phase 1` and `Task N` become checklist entries. Probably tracking-correct, but semantically `Phase`/`Sprint` are containers, not executable units.
**Sketch:** decide — allow all four (current), or restrict to `Task|Stage` only with `Phase|Sprint` being document structure. If the latter: narrow regex to `^#{2,4} (Task|Stage) [0-9]+:`.
**Plan:** Sprint 3 design discussion.


### I-034 — Plugin-namespaced skill detection for mb-reviewer-resolve.sh + install.sh probe [MED, NEW, 2026-04-25]

**Problem:** Phase 4 Sprint 3 ship-нул `mb-reviewer-resolve.sh` который ищет `superpowers` skill только по path `~/.claude/skills/superpowers/`. В реальности у пользователей skill часто живёт в **plugin namespace** (например `superpowers:requesting-code-review`, `commit-commands:commit`, `gsd:*`, `kaizen:*`) — это plugin-bundled skills, и они НЕ создают `~/.claude/skills/<name>/` директорию. Probe в `install.sh` step 6.5 говорит "superpowers skill not detected", и `mb-reviewer-resolve.sh` всегда возвращает `mb-reviewer` даже когда plugin-version skill реально доступен. Validated на этой машине 2026-04-25 — `superpowers:requesting-code-review` есть в Skill list, но resolver его не видит.

**Sketch:**
1. **Inventory mechanism для plugin-namespaced skills.** Claude Code skills могут попасть в session тремя способами:
   - file-system skill: `~/.claude/skills/<name>/` (наш текущий probe).
   - plugin-bundled skill: `<plugin-root>/skills/<plugin>:<skill-name>/` (e.g. `~/.claude/plugins/superpowers/skills/requesting-code-review/`).
   - marketplace/installed plugin: location depends on plugin manager.
   
   Reliable detection: scan `~/.claude/plugins/*/skills/<name>/` AND `~/.claude/skills/<name>/`. If either matches, skill is "present".

2. **Update `scripts/mb-reviewer-resolve.sh`:**
   - Replace `if os.path.isdir(skill_dir)` block with helper `def skill_present(skill_name, roots)`.
   - `roots`: env-injected `MB_SKILLS_ROOT` + `MB_PLUGINS_ROOT` (default `~/.claude/skills` and `~/.claude/plugins`).
   - For plugin namespace `<plugin>:<inner>` syntax in pipeline.yaml (already supported in `agent` field), check `<plugins-root>/<plugin>/skills/<inner>/` first.
   - Fallback to legacy `<skills-root>/<skill>/` for back-compat.

3. **Update `install.sh` step 6.5:** mirror the same probe logic. Print which path matched: `superpowers detected via plugin (~/.claude/plugins/superpowers/skills/requesting-code-review/)` vs `via skill dir (~/.claude/skills/superpowers/)`.

4. **Tests:**
   - `test_mb_reviewer_resolve.py` — new cases: plugin-style skill present in `MB_PLUGINS_ROOT`, both present, neither.
   - Mirror in registration test.

5. **Risk:** plugin paths are not stable Claude Code public API yet. Document the assumption in `mb-reviewer-resolve.sh` header. If layout changes, the resolver still fails-safe (returns `mb-reviewer`).

**Effort estimate:** 1 short sprint (1-2 hours): resolver patch + 3-4 new tests + install.sh probe update + docs comment.

**Plan:** —


### I-035 — Refresh bats fixtures referencing legacy plan.md after roadmap.md migration [MED, NEW, 2026-04-27]

### I-036 — Worktree per item (sub-isolation within plan) [MED, NEW, 2026-05-23]

**Problem:** parallel-pipeline (S5) использует worktree per plan, но items внутри одного плана работают в shared tree. Если два item'а в плане touch overlapping files (например оба правят `commands/work.md`) — implicit race condition.

**Sketch:** опция `--isolate-items` для `/mb run`, или per-stage frontmatter marker `<!-- mb-stage:N isolate -->`. Создаёт sub-worktree per item внутри плана. Lead cherry-pick'ит результаты последовательно при merge phase. Cost: больше worktree management, дольше старт.

**Trigger:** ждать пока появится реальный кейс с конфликтами; tracking — `pivot-log.jsonl` или новый `parallel-collision.jsonl`.

### I-037 — DAG cycles вне `loop_target` (general cycles support) [LOW, NEW, 2026-05-23]

**Problem:** parallel-pipeline (S5) разрешает только явные loops (phase → phase по условию failure). Не разрешает циклы вида A → B → C → A через произвольные триггеры.

**Sketch:** расширить валидатор pipeline.yaml: разрешить named cycle groups с явным max_iterations. Сейчас планировщик это блокирует.

**Trigger:** появится реальный сценарий, где нужен treble loop (например QA → security → arch-review → QA).

### I-038 — Динамическое создание ролей на ходу [LOW, NEW, 2026-05-23]

**Problem:** parallel-pipeline (S5) фиксирует все роли в pipeline.yaml до запуска. Невозможно создать ad-hoc роль по факту обнаруженной проблемы.

**Sketch:** runtime API `spawn_role(name, prompt, model)` доступен из bash executor'а; роль existует только до конца текущего run'а. Use case: «mb-reviewer обнаружил security issue → spawn временную роль mb-security-auditor с узким контекстом».

**Trigger:** появится паттерн где нужно эфемерное расширение ролей.

### I-039 — Real-time UI / progress bars для `/mb run` [LOW, NEW, 2026-05-23]

**Problem:** parallel-pipeline (S5) выводит только текстовый stderr log. На длинных run'ах (несколько часов, multi-plan) сложно отследить прогресс.

**Sketch:** опциональный TUI dashboard (через `tput` или внешний `--watch` процесс) показывающий: текущая wave, items in-flight, items waiting, budget consumed. Не блокирует исполнение, чисто observability.

**Trigger:** real-world feedback что текстовый log недостаточен.

### I-040 — Auto-merge conflict resolution через mb-architect [MED, NEW, 2026-05-23]

**Problem:** parallel-pipeline (S5) при cherry-pick conflict между worktree → main делает fail-fast (halt, surface to user). На multi-plan run'ах с большой степенью overlap это блокирует прогресс.

**Sketch:** при cherry-pick conflict — автоматически dispatch'ить Task → mb-architect с conflict diff + контекст обоих планов, запрашивать resolution; если architect возвращает clean resolution — apply, otherwise — escalate to user.

**Trigger:** появится паттерн где cross-plan conflicts частые (например когда несколько sub-projects одной phase'ы трогают один config).

### I-041 — Engine sharing с claude-skill-build (extract to shared package) [LOW, NEW, 2026-05-23]

**Problem:** parallel-pipeline (S5) и claude-skill-build реализуют схожий wave-pipeline engine независимо. Schema общая (по нашей договорённости), engine — нет. Дублирование maintenance.

**Sketch:** вынести `mb_pipeline_plan.py` + `mb-pipeline-run.sh` в отдельный PyPI пакет или git-submodule `pipeline-engine`. Оба скила импортируют. Требует stable contract API между пакетом и скилами.

**Trigger:** если оба скила будут активно эволюционировать engine — раньше; если один из них уйдёт в backlog — отпадает.

### I-042 — Full Python re-write pipeline engine (Approach B) [LOW, NEW, 2026-05-23]

**Problem:** parallel-pipeline (S5) реализован как hybrid (Python planner + bash executor). Marshalling через JSON-файлы — overhead и точка ошибок.

**Sketch:** перенести executor в Python (asyncio для параллельного Task dispatch). Bash остаётся только как тонкие action-primitives (`mb-work-budget.sh`, `mb-work-protected-check.sh`).

**Trigger:** если bash executor превысит 500 LOC и/или будут systematic bugs в JSON marshalling layer.

### I-062 — Ужесточить EARS-валидатор и spec-checking [MED, NEW, 2026-05-29]

**Problem:** `scripts/mb-ears-validate.sh` проверяет лишь наличие слова-триггера (`The|When|While|Where|If`) И слова `shall` как отдельных токенов в `- **REQ-NNN** ...`. Строка `The when shall while` проходит. Структура EARS-паттерна не валидируется; нет проверок атомарности, уникальности REQ-ID, раннего REQ→task покрытия; traceability на regex молча промахивается при дрейфе формата. Замечено на реальном проходе `/mb discuss` во внешнем проекте-потребителе.

**Sketch:**
1. Per-pattern structural regex (ровно один из 5 шаблонов с порядком слов): Ubiquitous `^The .+ shall`, Event `^When .+, the .+ shall`, State `^While .+, the .+ shall`, Optional `^Where .+, the .+ shall`, Unwanted `^If .+, then the .+ shall`.
2. Atomicity warning при >1 `shall` в одной REQ-строке.
3. REQ-ID uniqueness/monotonic lint (дубли + пропуски).
4. Ранний REQ→task coverage lint (каждый REQ упомянут в `tasks.md` `**Covers:** REQ-NNN`) — сейчас только в `/mb verify`.
5. `mb-traceability-gen.sh`: warning, если REQ-подобные строки не попали в матрицу (drift-resistance).

**Trigger:** при следующем касании SDD-тулинга (`discuss`/`sdd`/`verify`) — дешевле сделать вместе. Не блокер: текущий валидатор ловит главное.

**Детали:** [`notes/2026-05-29_ears-validator-hardening.md`](notes/2026-05-29_ears-validator-hardening.md).

### I-063 — Code graph `--semantic` LLM code↔docs layer [LOW, DONE, 2026-06-06]

**Outcome (2026-06-06):** Realized as the opt-in LLM wiki + surprising-connections layer + semantic search, with the contract carve-out the user explicitly approved (opt-in commands, graceful degradation, LLM via host subagents — no API key; default path byte-identical). `semantic` edges + `/mb wiki` + `mb-semantic-search.py` (BM25 default, optional embeddings). Plan: [`plans/done/2026-06-06_feature_graph-wiki-semantic.md`](plans/done/2026-06-06_feature_graph-wiki-semantic.md).


**Problem:** The code graph is purely structural (AST + tree-sitter + git co-change). It cannot link a concept described in a doc/spec to the code that implements it, nor surface "these two functions solve the same problem" without a shared call/import. graphify gets this from an LLM extraction pass.

**Sketch:** opt-in `--semantic` flag that runs an LLM pass over docs/specs + selected source to emit `semantically_similar_to` / `implements_concept` edges (INFERRED, with confidence). Reuse the `codegraph_*` module layout; new pure `codegraph_semantic.py` + an injectable LLM port so the core stays testable.

**Why deferred:** Breaks the three contract pillars that are the skill's differentiator — **$0** (LLM tokens), **deterministic** (non-reproducible edges), **zero required deps** (needs an API/provider). Warrants its own ADR (contract carve-out) + plan, not a drive-by. Default path must remain byte-identical and offline.

**Trigger:** explicit user demand for concept↔code linking that keyword + structural graph + co-change cannot satisfy. Decided alongside `feature_codegraph-cochange` (2026-06-06) where co-change + decomposition shipped and `--semantic` was scoped out.


### I-064 — rrf.py: test + docstring for duplicate-keys-in-one-ranking semantics (review tier1 task1 #1) [MED, NEW, 2026-06-12]

_Still OPEN — LOW/MED, not release-gated; deferred past 5.1.0._

### I-065 — rrf.py:47 docstring example — replace ellipsis with concrete tuples (review tier1 task1 #2) [LOW, NEW, 2026-06-12]

_Still OPEN — LOW/MED, not release-gated; deferred past 5.1.0._

### I-066 — BEFORE 5.1.0: bind_calls unique-fallback — build definitions from module-level symbols only (exclude methods/nested; Codex tier1-task3 r3 major) [HIGH, RESOLVED 2026-06-14 — 306835a]


### I-067 — BEFORE 5.1.0: unique-fallback dst for root __init__.py formats as '.foo' — guard empty module prefix (Codex tier1-task3 r3 minor) [MED, RESOLVED 2026-06-14 — 306835a]


### I-068 — Flaky test: session-end-judge.bats 'judge returns [] still marks judged=true' fails ~1/6 (pre-existing, reproduced on pristine hook; found during tier1 task 8) [MED, NEW, 2026-06-12]

_Still OPEN — pre-existing flaky test, not introduced by tier1; not release-gated._

### I-069 — BEFORE 5.1.0: strict v2 heading state machine in mb-session-end.sh — reject duplicate/out-of-order recognized headings inside the summary body (Codex r3 finding, task 8); add duplicate+out-of-order bats tests [HIGH, RESOLVED 2026-06-14 — 07221e9]

### I-071 — cursor-extension requirements.md: 13 REQ bullets fail EARS validation (pre-existing) [LOW, NEW, 2026-06-15]

_Pre-existing, not introduced by the cursor-finish work (`mb-spec-validate cursor-extension` already exit=1 on HEAD before the 2026-06-15 changes). REQ-308, 309, 310, 311–316, 318, 319, 320, 322 use "On `<event>`, when `<cond>`, the hook shall …" phrasing, which the EARS validator rejects because the bullet does not START with an EARS keyword (When/While/Where/If/The). Fix = mechanical rephrase "On X, when Y, the hook shall Z" → "When X and Y, the hook shall Z", preserving meaning, then re-run to exit 0. Deferred from cursor-finish (S, light gate): rewording normative requirements warrants its own review pass. Orphan-coverage (REQ-310→Task 2, REQ-312–317) and Task 9 missing-Testing were fixed in the 2026-06-15 pass; EARS phrasing is the only remaining validator failure._

### I-072 — sc_lock stale-break is not single-writer-safe repo-wide (mkdir lock TOCTOU) [MEDIUM, NEW, 2026-06-15]

_The shared lock primitive `hooks/lib/session-common.sh::sc_lock` (and its mirror in `scripts/mb-handoff.sh`) breaks a stale lock with `mkdir` + `rm -rf` on TTL expiry — a TOCTOU window where a slow original writer can delete a newer owner's lock. `mb-handoff.sh` now writes an owner token (`<pid>-<rand>`) at acquire and only `rm -rf`s on release when the on-disk token still matches (handoff-v2 Stage 1, MAJOR #6). The acquire-loop stale-break itself was left at `sc_lock` parity (out of scope for Stage 1). Follow-up: apply the same owner-token stale-break consistently in `session-common.sh::sc_lock` AND make handoff's TTL-break path verify the token before deleting, so the fix lands repo-wide in one pass._

### I-073 — session-start hook checklist grep misses ⬜ emoji items [LOW, NEW, 2026-06-15]

_`hooks/mb-session-start-context.sh:48` greps `^- \[ \]` for unfinished checklist items, but the live checklist format uses `⬜` (the same emoji dialect the handoff capsule's `unchecked_items` now handles). On real banks the "checklist (unfinished)" injection is therefore empty. Fix: match `⬜` (and `- [ ]` for back-compat), mirroring `handoff_capsule.unchecked_items`. Found independently by the Task 2 and Task 4 reviewers during handoff-v2; cosmetic (context-injection only), out of scope for the hook-rename task._

### I-074 — done-gate placeholder scan reads working-tree, not the staged blob [LOW, NEW, 2026-06-15]

_`mb_rules_check_lib.sh::scan_placeholders` greps the working-tree file, so a placeholder staged in the index but already removed from the working tree is not seen (Codex handoff-v2 Task 3 finding). Consistent with the rest of `mb-rules-check.sh`, which reads working-tree content everywhere — fixing only the placeholder scan would be inconsistent. Follow-up: decide whether the whole rules checker should scan staged blobs (`git show :path`) and apply uniformly._


### I-078 — Harden `_phase_makes_false_claim` against exotic verbs/phrasing [LOW, NEW, 2026-06-16]

_`tests/pytest/test_flow_route_templates.py::_phase_makes_false_claim` guards a ROUTE template from falsely claiming the firewall `--phase` flag is load-bearing (it is informational — `scripts/mb-flow-verify.sh`). The detector is now broad (14+ active verbs + passive voice + two-sided negation-awareness, pinned by 22 good/bad examples), but open-ended NL claim-detection can always be probed with an unregistered verb/construction. No actual route template contains such a claim today, so this is hardening for future template authors, not a shipped defect. Backlog raised by the `mb-judge` GO_WITH_BACKLOG verdict on dynamic-flow Task 11 (independent Codex review rounds R3–R5). Follow-up: add parametrized examples (e.g. `restricts which checks`, `governs the gate`) as new routes are introduced, or replace the verb-blocklist with a disclaimer-required inversion if drift recurs._

### I-079 — `mb-idea.sh` allocates next `I-NNN` from backlog.md only → collides with progress.md IDs [MED, NEW, 2026-06-16]

_`scripts/mb-idea.sh` computes the next idea id by scanning `backlog.md` alone. But the `I-NNN` sequence is GLOBAL across the bank — `progress.md` carries implementation entries `I-075/076/077` that the script never sees. On Task 11 it emitted `I-075` (backlog max was `I-074`) which collided with the existing `progress.md` I-075 "handoff-v2 delivered" entry; had to be hand-corrected to I-078. This violates the never-reused-ID invariant. Fix: `mb-idea.sh` (and any `I-`/`EXP-`/`ADR-` allocator) must take the max id across BOTH `backlog.md` AND `progress.md` (and ideally `index.json`) before incrementing — a single shared next-id helper in `_lib.sh`. Found while recording the Task 11 judge backlog._

### I-087 — Session-capture correctness + Memory-Bank drift hygiene [HIGH, RESOLVED 2026-07-04]

_Plan `plans/done/2026-07-04_fix_session-capture-and-mb-hygiene.md`. Track A (capture correctness,
A1-A7) + Track B (drift/enforcement, B1-B4) shipped, TDD red→green, governed review
(codex-cli gpt-5.5 CHANGES_REQUESTED → all findings fixed) + mb-judge (NO_GO on one broken
proxy test → fixed → clean). Commits `89caee6`/`37a4409`/`27e4d6a`/`cd6c387`/`e2bce6c`/`f2b2d56`/`4a8e29c`/`740cf5d`/`f4d8051`/`3ca4653`/`85c57ff`/`6207346`.
A1 splice-before-Summary + resummarize; A2 bullet/file caps; A3 user-cap 1000; A4 wrapper
filter (+opt-out); A5 _recent cap; A6 summary window 60k; A7 mb-session-repair.sh + prune
threshold; B1 mb-freshness.sh drift alarm; B2 auto-commit/freshness docs; B3 checklist
autoprune hook; B4 memsearch per-turn summarize disabled. Track C: project-a + project-b
sessions repaired + MB tails committed (MB-only, no push); content-archiving/stray-dir
removal deferred → I-092._

### I-088 — mb-session-repair.sh: add regression test for multi-`## ` section preservation (Auto-notes) [LOW, NEW, 2026-07-04]

_The plan edge case "`## Auto-notes emitted` preserved as its own section, only `- HH:MM ` bullets
moved" is implemented in the repair awk (verified by inspection) but has no dedicated bats case.
Raised by the mb-judge GO_WITH_BACKLOG on I-087._

### I-089 — Re-verify memsearch search after summarize.enabled=false (B4 smoke) [LOW, NEW, 2026-07-04]

_`~/.memsearch/config.toml` summarize disabled + verified via `memsearch config get` (=False);
the "search still returns results" DoD smoke wasn't independently re-run (memsearch CLI is via
uvx, not on PATH in the sandbox). Run a `memsearch` query once to confirm recall unaffected._

### I-090 — Pre-existing `test_mb_agent_caps.bats:147` env/pi-CLI-dependent failure [LOW, NEW, 2026-07-04]

_Full-suite sweep during I-087 judging found `test_mb_agent_caps.bats:147` (`resolve: real pi
2-column --list-models`) failing independent of the I-087 diff (last touched by `3c16381`/`45e01df`).
Environment/`pi`-CLI-dependent; track + fix separately._

### I-091 — mb-checklist-prune can't collapse flat `- ✅` checklists → cross-project checklists stay over-cap [MED, NEW, 2026-07-04]

_`mb-checklist-prune.sh` only collapses `### ` sections carrying a `plans/done/…` link with no
`⬜`/`[ ]`. project-a (904 lines) and project-b (680 lines) use flat `## Stage` + `- ✅` items,
so prune is a no-op and they never reach the 120-line cap. Found during I-087 Track C. Fix: add
a flat-format collapse mode (fold a fully-`✅` `## Stage` block to a one-line `plans/done` link)._

### I-092 — I-087 Track C residue: project-b content-archiving + stray-dir cleanup (deferred) [MED, NEW, 2026-07-04]

_Deferred from I-087 Track C as too risky to auto-apply on the users' ACTIVE repos:
(a) project-b `progress.md` March verify-boilerplate → `progress.archive.md`; extract RESOLVED
I-066/I-072 + ADR-004/006/007 from `BACKLOG.md` into dedicated files — large manual surgery on
live domain files. (b) project-a/project-b stray `~/.claude/projects/*--memory-bank*` dirs were
NOT removed: they hold nested session `tool-results/` (some dated today), contradicting the
plan's "empty, 0 jsonl" premise. Do deliberately, with review._

### I-093 — /mb work engine resilience: durable state, gated flip, external parse, codex preflight [HIGH, DONE, 2026-07-04]

_Closed same day. 9 stages, TDD (red commit before each feat, 18 commits c46d9ac..82624b2):
(T1) `mb-work-state.sh` durable `.work-state.json` + max_cycles enforcement by exit 3, budget bound
to run_id; (T2) `mb-work-checkbox.sh` deterministic DoD flip gated on `phase=done` + implementer ban;
(T3) `mb-work-review-parse.sh --external` normalizes cross-model "APPROVED with issues" + consumes
codex-reviewer SKIPPED contract, one bounded retry; (T4) `mb-work-codex-preflight.sh` fail-safe
health-check + loud `cross-model review SKIPPED` degradation + --auto confirmation hard-stop.
Verification: 49 pytest + 22 bats green, shellcheck clean, all scripts <=400 lines.
Plan: `plans/done/2026-07-04_fix_mb-work-resilience.md`. Zero file overlap with I-087 (verified)._


### I-095 — reviewer-2.0 backlog: DRY-fold resolve_touched_files/resolve_diff_text in mb-review.sh (~85% dup) [LOW, NEW, 2026-07-05]


### I-096 — reviewer-2.0 backlog: cover or remove inert last_verdict_cache_path() (Phase-2 hook, output discarded) [LOW, NEW, 2026-07-05]


### I-097 — reviewer-2.0 Task 2 backlog: wire pipeline.yaml:review_examples.max_count/rotation into mb-review.sh render_examples_section (loader currently uses built-in defaults --max 8/hash_run_id; keys not yet in pipeline.yaml) [LOW, NEW, 2026-07-05]


### I-098 — reviewer-2.0 backlog: split scripts/mb-review.sh (501 ln > 400 SRP threshold; pre-existing from Task 1, grows on Task 4/5 — extract plan-context/cache-resolution helpers) [MED, NEW, 2026-07-05]

### I-099 — work-loop-v2/reviewer-2.0: reconcile cache key — mb-review.sh last_verdict_cache_path() uses mb_sanitize_topic(item) but mb-work-trend.sh uses sha256(plan+stage+item); wire mb-review.sh to call `mb-work-trend.sh key` so the last-verdict cache doesn't diverge when progress_trend goes live (extends I-096) [MED, NEW, 2026-07-05]

### I-100 — work-loop-v2: mb-workflow.sh --loop returns {} (no on_max_cycles/max_cycles) for the composable `execution`+`--review`/`review.enabled` path — stage composition toggles `steps` but never synthesizes a `loop` from the top-level `review:` block, so a composable review loop has no max-cycle policy. Presets with an explicit `loop` (full/governed-execution/review-fix/review-only) are unaffected. [MED, NEW, 2026-07-05]

### I-101 — tooling: mb-traceability-gen.sh test-suffix whitelist excludes `.bats`, so bats-only-tested requirements (e.g. all drive-loop REQ-DR-*) show 🏗️ not ✅ in traceability.md despite passing tests. Add `.bats` to the suffix set. Project-wide visibility gap, not correctness. [LOW, NEW, 2026-07-05]

### I-102 — drive-loop: scripts/mb-drive.sh is 455 lines, over the 400 file-size budget. Overflow is load-bearing after fix-cycle 1 (6 fail-closed guards + timeout wrapper), not prose. Split candidate (Task-1b): hoist the timeout wrapper (`_mbd_init_timeout`/`_mbd_run`) and/or the `_mbd_json` introspection helper into a tiny sourced lib (e.g. `mb-drive-lib.sh`) to land ≤400 without churning the just-hardened decision core. Quality debt, not correctness. [LOW, NEW, 2026-07-06]

### I-103 — update-notify: scripts/_lib.sh is 814 lines, over the 400 file-size budget. Pre-existing (702 at HEAD before Stage 1 added the 113-line flavor block), and the file is sourced by 66 scripts, so a split is a cross-cutting refactor of its own. Suggested cut: hoist the install/upgrade helpers (`mb_install_flavor`/`mb_upgrade_command`/`mb_resolve_install_alias`) into `scripts/_lib_install.sh`, sourced from `_lib.sh`. Quality debt, not correctness. [MED, NEW, 2026-07-13]

### I-104 — update-notify: `mb_upgrade_command git` falls back to the cwd-relative `scripts/mb-upgrade.sh --force` when no install_dir is passed. Deliberate and tested, and every current caller passes `$SKILL_DIR` — but nothing *forces* a future caller to, so the footgun is contained, not removed. Fix: self-locate the bundle root from `${BASH_SOURCE[0]}` and default to it, making the relative form unreachable. [MED, NEW, 2026-07-13]

### I-105 — update-notify: the DRY guard in tests/bats/test_upgrade.bats ("no second copy of the flavor pattern-matching remains") keys on glob punctuation, so a quoted reintroduction like `*"site-packages"*)` slips through. Replace with the keyword form `grep -cE 'site-packages|dist-packages|Cellar|pipx/venvs' == 0`, which cannot be evaded. [LOW, NEW, 2026-07-13]

### I-106 — update-notify: `mb_install_flavor` forks `brew --prefix` (~100–200ms cold) on every path that reaches the unknown branch. Harmless today (Stage 2 caches the check with a TTL), but memoize the prefix in a global once the SessionStart hook lands, so a session start never pays it twice. [LOW, NEW, 2026-07-13]

### I-107 — agents: 20 of our 29 agents have no `SendMessage` in `tools:` — including the WHOLE review ensemble (`mb-reviewer-{logic,quality,security,scalability,tests,lead}`), `mb-rules-enforcer`, `mb-test-runner`, `mb-research`, `mb-doctor`, `mb-codebase-mapper`. Harmless today because `/mb work` dispatches them **synchronously** (a sync agent's final text comes back as the tool result). But a background/teammate dispatch can ONLY report through `SendMessage` — its plain output goes nowhere. So any of these, run in background, does the work and then goes silent. This is exactly where drive-loop (Phase 3) and work-loop-v2 parallel branches are heading, so it will bite there. Discovered when a `debugger` subagent (a GLOBAL agent, `~/.claude/agents/debugger.md`, tools = `Read, Bash, Grep, Glob` — no SendMessage, no Write/Edit either) was dispatched in background: it could neither fix nor report, and just idled. Fix: audit `tools:` across `agents/*.md`, add `SendMessage` to every agent that a background dispatcher may spawn, and add a test asserting it. [RESOLVED 2026-07-15, commit 72fcf2f] — 15 report-role agents (the review ensemble incl. `mb-reviewer-lead`, the 4 implementer specialists, `mb-rules-enforcer`, `mb-test-runner`, `mb-doctor`, `mb-research`, `mb-researcher`) got `SendMessage` + the canonical `## Report delivery (background runs)` block; `mb-engineering-core` got a rationalization-table row (the behavioural nudge — `mb-backend` had the section yet still went silent). `test_agent_report_delivery.bats` pins the invariant. Deliberately EXCLUDED: `mb-codebase-mapper`, `mb-wiki-{author,synthesizer}` — their deliverable is files on disk, not a message, so `SendMessage` would be an unused tool (YAGNI). [HIGH, NEW, 2026-07-13]

### I-108 — codegraph: `graph.json`'s meta record embeds `generated_at: datetime.now(UTC)` at second resolution, so ANY byte-identity test that builds twice races the clock — it flakes 1-in-10 locally and reds CI on the slower macOS runner. The byte-identity invariant (opt-in layers must not alter base output) is correct; a wall clock in the payload just makes it unverifiable. Fix in flight: honour `SOURCE_DATE_EPOCH` (the reproducible-builds convention) and have the byte-identity tests set it. [HIGH, RESOLVED 2026-07-15, 2026-07-13] — починено в 3eb9b96 (SOURCE_DATE_EPOCH, reproducible-builds convention)

### I-109 — agents: add our own `mb-debugger` (modelled on the global `~/.claude/agents/debugger.md`, but with the toolset it actually needs). The global one has `tools: Read, Bash, Grep, Glob` — no `Write`/`Edit`, so it cannot apply the fix it just root-caused, and no `SendMessage`, so a background dispatch of it does the work and then goes silent (see [[I-107]]). Dispatching it for a find-and-fix task is therefore structurally impossible, which is exactly what happened on 2026-07-13. Ours should keep the global's 4-phase root-cause discipline (reproduce → isolate → hypothesize → verify) and add `Write`, `Edit`, `SendMessage`. Do this as part of the same pass as I-107 — audit `tools:` for the whole roster, not one agent at a time, and add a test that every agent a background dispatcher may spawn has `SendMessage`. [PARTIAL 2026-07-15] — the roster-wide `tools:` audit + `SendMessage` + the parity test are done (see [[I-107]], commit 72fcf2f). Still OPEN: creating the actual `mb-debugger` agent (4-phase discipline + `Write`/`Edit`/`SendMessage`) so find-and-fix can be delegated. [HIGH, NEW, 2026-07-13]

### I-110 — update-notify Stage 4: the auto-update/watchdog bats tests assert on wall-clock deadlines with real `sleep` (hang→watchdog kill, "capture reaches EOF fast", 20s `MB_AUTO_UPDATE_TIMEOUT`). Green in an isolated run (43/43), but 2 flaked when 3 hook suites ran concurrently under load (measured this session). The hook LOGIC is correct — this is test determinism only. Fix: replace wall-clock deadline assertions with a fake/injectable clock or a much smaller injected timeout (`MB_AUTO_UPDATE_TIMEOUT`/`MB_UPDATE_NOTIFY_TIMEOUT` already env-overridable — drive them to sub-second in tests and assert on behavior, not elapsed seconds), so a busy CI runner cannot flake them. Related to the same watchdog pattern in Stage 3's tests (lines 468-594). [MED, NEW, 2026-07-15]

### I-111 — update-notify Stage 4 (codex round-3, non-blocking): the bats helper `make_clean_git_root` (tests/bats/test_mb_update_notify.bats ~112-119) asserts `.git` exists and `git status` exits 0, but does NOT prove the fixture's `git commit` actually succeeded — a repo where `git init` succeeds but `commit` fails would pass those checks yet be a dirty, uncommitted tree. In practice the 50/50 positive tests are green (so fixtures are genuinely clean today) and a failed-commit fixture would make a positive test FAIL loudly rather than falsely pass — hence non-blocking, test-hygiene only. Fix: also assert `git -C "$dir" rev-parse --verify HEAD` AND empty `git status --porcelain --untracked-files=all --ignore-submodules=none` before returning the path. Also (info) fix the stale comment in hooks/_skill_root.sh:9-20 / the Stage-4 note that says the shared resolver is "untouched" — cycle 1 DID add a SKILL.md-OR-VERSION gate to the MB_SKILL_ROOT override candidate (intentional; just document it accurately). [LOW, NEW, 2026-07-15]


### I-112 — Lift kill-0-gated _lock_acquire into scripts/_lib.sh and retire blind-rm-rf TOCTOU in mb-handoff.sh + mb-work-progress-append.sh [HIGH, NEW, 2026-07-15]


### I-113 — Optional fcntl/flock hardening for mb-agree.sh lock to close documented sub-ms crash-recovery race (recoverable single-write dup, never corruption) [LOW, NEW, 2026-07-15]


### I-118 — adapter-parity: forward --with-extensions CLI flag through memory_bank_skill/cli.py argparse to install.sh (env MB_WITH_EXTENSIONS already passes; only the flag form is missing) — closes REQ-005 for pipx/pip/brew [MED, NEW, 2026-07-15]


### I-119 — Pi session-memory: reuse session_start's resolved cwd const in session_shutdown reindex spawn instead of recomputing PROJECT_ROOT || ctx.cwd inline (pi_session_memory_extension.ts:288) — inert DRY nit from T3 judge [LOW, NEW, 2026-07-15]


### I-120 — openspec-adapter: apply anchor_safe hardening to design.md REMOVED/RENAMED headings (defense-in-depth) [LOW, NEW, 2026-07-15]


### I-121 — adapter-parity: /mb work has no deterministic per-role headless dispatch path for non-CC hosts today — commands/work.md 5a dispatches via Claude Code's Task tool only; mb-fanout.sh/mb-subinvoke-resolve.sh is a same-prompt parallel fan-out (dynamic-flow Task 9/12), not per-role routing, and mb-agent-caps.sh's transport/model resolver is never called from any dispatch site. Task 4 ships the guaranteed-floor registry primitive (--role scoping) + opt-in mb_dispatch_subagent tool on Pi; a real cross-host per-role dispatch harness for /mb work is future work [MED, NEW, 2026-07-15]


### I-122 — adapter-parity: no headless host dispatch path (mb-fanout.sh/mb-subinvoke-resolve.sh, any agent) prepends agents/mb-engineering-core.md or mb-tooling-core.md — that core+tooling+role composition only exists in commands/work.md's prose for the CC Task-tool path (5a). Pi's mb_dispatch_subagent tool is at parity with every other headless host on this (role-body only); if/when a deterministic non-CC role-dispatch harness lands, it must compose core+tooling+role like 5a does [LOW, NEW, 2026-07-15]


### I-123 — openspec-normalize: symmetry — convert.py mb_openspec_normalize import except-branch re-import (# pragma no cover, unreachable) + route cache write through _assert_within [LOW, NEW, 2026-07-15]


### I-124 — adapter-parity T8: align OpenCode adapter's install-global-agents action name with Pi's install-global-extensions (or document the intentional agents-vs-extensions distinction) before wiring uninstall/upgrade symmetry across adapters [LOW, NEW, 2026-07-15]


### I-125 — openspec-adapter: race-free openat-style NormalizeCache write guard (fully close TOCTOU beyond single-user CLI threat model) [LOW, NEW, 2026-07-15]


### I-126 — openspec-adapter: strengthen non-discriminating security tests (absolute-path-leak via absolute arg; R4 cache-OSError e2e) [LOW, NEW, 2026-07-15]


### I-127 — openspec-adapter: wire /mb openspec router entry into commands/mb.md [HIGH, DONE, 2026-07-15 → 2026-11-18]

**Outcome:** landed in `c89d5fd` (v5.3.1): router row + `### openspec` section in `commands/mb.md`; closed by master-completion Stage 1.


### I-128 — v5.3.2 hotfix: green the 9 foreign red tests shipped in v5.3.1 — docs-site landing/pages (styles.css asset + path: ./site), .opencode STATUS/plan.md stale refs, cursor 11v10 hooks, adapters/pi.sh SRP 398 lines, Cyrillic terminology in roadmap/status donor planning, install.sh command-count 29->30 [HIGH, NEW, 2026-07-15]

### I-129 — adapter-parity T7 follow-up: `manifest_pi_global_extensions()` has the same meta-test coverage gap that finding-3 fixed for OpenCode's global-extensions manifest — Pi's `.mb-global-extensions-manifest.json` (`["role-routing"]`, T4) is NOT in `test_platform_limited_honesty.bats`'s closed-vocab / REQ-017 meta-test loops, so the meta-test can't guard it. Add a `manifest_pi_global_extensions()` producer + TESTED_PAIRS entries for full parity with the project manifest. Adjacent, out of T7 scope (Codex re-review agreed it's an acceptable follow-up). Note also: T7 bumped adapters/pi.sh 398->418 lines (manifest block) — the pi.sh SRP refactor tracked in I-128 must account for extracting the platform_limited write site. [MED, NEW, 2026-07-15]


### I-130 — mb-req-next-id.sh --spec считает covers_umbrella-ссылки: следующий REQ-номер завышается чужими ссылками во frontmatter (коллизии S2 REQ-049..055 с umbrella, S4 получил занятый REQ-042); скоуп подсчёта должен ограничиваться собственными Acceptance-Criteria строками спеки [HIGH, NEW, 2026-07-17]

### I-131 — mb-flow-closure-guard.sh виснет каждый Stop при активном goal.md: гоняет полный firewall (default-набор включает `tests` = вся батарея bats+pytest, замер >600s на этом репо) на КАЖДОМ завершении хода, а не только при заявке на closure. Дефекты: (a) предикат — существование goal.md, поле `status:` игнорируется (paused всё равно гейтит); (b) нет env kill-switch (нужен MB_FLOW_CLOSURE=off); (c) settings-запись без timeout — session wedge на минуты (наблюдалось «running stop hooks 4/7 · 5m+»); (d) нужен fast-path: кэш вердикта по HEAD+dirty-hash или дешёвый check-набор (без tests) в Stop-контексте, полный — только при явном closure-claim. Митигация 2026-07-19: timeout=45 на hook-запись в ~/.claude/settings.json (installer при регенерации должен её сохранять). Правильный фикс — в зоне drive-loop T4 (Stop-hook resume-gate, тот же hook-слой) [HIGH, DONE 2026-07-28]

**Закрыто 2026-07-28** (все четыре дефекта, замер до/после на этом репо: >600s → 1.2s):
(a) предикат читает `status:` — гейтит только `active`, отсутствие поля = прежнее поведение;
(b) kill-switch `MB_FLOW_CLOSURE=off`;
(c) бюджет в самом хуке `MB_FLOW_VERIFY_BUDGET` (20s, kill process-group, деградация в allow + systemMessage) — не зависит от settings-таймаута;
(d) fast-path: `MB_FLOW_VERIFY_SKIP` (default `tests`) поверх нового `mb-flow-verify.sh --skip <name[,name]>`; кэш вердикта был раньше.
Тесты: `tests/bats/test_mb_flow_closure_guard_budget.bats` (10), `test_mb_flow_verify_skip.bats` (6), +4 в `test_mb_flow_closure_guard.bats`.

### I-135 — drive-loop: валидация run_id на границе слот-семейства (mbw_state_slot/mbw_budget_slot/mbw_drive_slot + CLI mb-drive-stop.sh) — грамматика [A-Za-z0-9._-]+, реджект path-разделителей/`../`-траверса и переводов строк (инжект в progress-телеметрию); traversal+newline тесты. Паттерн интерполяции идентичен до-T4 слотам I-094 — класс pre-existing на всё семейство, run_id задаёт оркестратор/env, не недоверенный ввод (src: codex-ревью T4 MAJOR-6, judge cycle 1) [MED, NEW, 2026-07-19]

### I-136 — hooks: allow при отсутствующем/невалидном cwd вместо $PWD-fallback — единая конвенция Stop-хуков, править синхронно в mb-drive-resume-gate.sh (:157) и mb-flow-closure-guard.sh (:146, зона I-131); CC всегда шлёт cwd, поэтому edge-hardening (src: codex-ревью T4 MAJOR-2, judge cycle 1) [LOW, NEW, 2026-07-19]

### I-137 — mb-drive-resume-gate.sh: парсинг acceptance — требовать exit 0 хелпера + корневое поле `ok` через jq/python вместо подстрочного матча `"ok":false` с `|| true`; producer (mb-goal-acceptance.sh, один плоский printf-JSON) контролируемый, репродуцируемого mis-block пути нет — robustness (src: codex-ревью T4 MAJOR-3, judge cycle 1) [LOW, NEW, 2026-07-19]

### I-138 — mb-drive-resume-gate.sh: портируемый жёсткий таймаут (~2s) на acceptance-подпроцесс без coreutils timeout/gtimeout (стоковый macOS) или in-process чтение; сейчас ограничен только внешним 15s hook-timeout, который fail-open — деградация latency при патологическом goal.md, не нарушение контракта (src: codex-ревью T4 MAJOR-4, judge cycle 1) [LOW, NEW, 2026-07-19]

### I-139 — mb-drive-stop.sh record: идемпотентность/transition-guard — повторный/конкурентный retry того же стопа дублирует progress-строки; идентичный повтор должен быть no-op, конфликтующая причина — детерминированно первая; state-slot запись уже атомарна, дубль в append-only нарративе косметичен (src: codex-ревью T4 MINOR-1, judge cycle 1) [LOW, NEW, 2026-07-19]

### I-140 — drive-loop тесты: настоящий concurrent-write bats для drive-слотов (фоновые процессы + wait, не последовательные записи) + прогон test_mb_drive_resume_gate.bats без jq (python3- и manual-fallback пути парсера сейчас скипаются целиком) (src: codex-ревью T4 MINOR-2/3, judge cycle 1) [LOW, NEW, 2026-07-19]

### I-144 — /mb drive: global-bank e2e smoke для preflight-фенса — текущие тесты гоняют временные локальные банки; прогнать фенс против банка, зарегистрированного через registry.json (ветка mb_resolve_path global). FIX-3 сделан именно ради global/relocated банков, но e2e-подтверждения этой ветки нет (src: T2 judge cycle 1→2) [LOW, OBSOLETE 2026-11-18 — mb-drive-preflight.sh was removed by drive-autopilot]

### I-142 — drive-loop T3 forward-ref re-verify: loop-таблица commands/drive.md описывает `pivot <in_role|via_architect>` и trend-семантику, чей вайринг уходит в T3 (donor v5.6.0, AGR-024/011); при посадке T3 перепроверить дословное совпадение фактических эмиссий mb-drive.sh с контрактом T2 — сейчас непроверяемо by design (src: T2 judge cycle 1→2) [LOW, RESOLVED 2026-11-18 — superseded by drive-autopilot: `pivot <plan>` replaced the old pivot grammar and `test_REQ_046__drive_commands_resolve_paths_and_match_the_scripts` pins drive.md to the actions mb-drive.sh prints]

### I-143 — mb-goal-validate.sh FIX-6 edge: цель, у которой КАЖДЫЙ acceptance-критерий — одиночный `<...>`-спан (`- [ ] <feature flag removed>`), отклоняется как незаполненный шаблон даже если написана намеренно (ALL-правило, отказ громкий exit 1 + хинт). Добавить в хинт «перефразируйте критерий без обрамляющих угловых скобок» или escape-hatch, если кейс всплывёт у пользователей (src: fixer disclosure / T2 judge cycle 2) [LOW, NEW, 2026-07-19]


### I-141 — SKILL.md '## Tools' таблица отстала от scripts/ на 35 скриптов — doc-count тесты красные [MED, NEW, 2026-07-19]

**Обнаружено:** 2026-07-19, при верификации рефакторинга S2 (вынос eval-слоя из `mb-work-state.sh`).

`tests/pytest/test_doc_counts.py::test_skill_md_script_table_lists_all_scripts` красный. Таблица
`## Tools` в `SKILL.md` не пополнялась несколько волн: из `scripts/*.sh` в ней отсутствуют **35
скриптов, давно лежащих в HEAD** (`mb-plan.sh`, `mb-sdd.sh`, `mb-context.sh`, `mb-search.sh`,
`mb-secret-scan.sh`, `mb-spec-validate.sh`, `mb-estimate-check.sh`, `mb-glossary.sh`, весь
`mb-sdd-*`-набор и другие) плюс 2 новых из текущей волны (`mb-work-state-eval.sh`,
`mb-work-state-lib.sh`).

**Важно для честности:** это НЕ регрессия текущей волны. Тест был красный до неё; рефакторинг S2
лишь увеличил недостачу на 2. Долг накоплен постепенно и никем не закрывался.

Смежно и в том же файле теста красные: `test_readme_command_count_matches_filesystem`
(README объявляет 30 команд, в `commands/` — 32) и `test_install_sh_header_command_count_matches_filesystem`
(install.sh объявляет 29). Расхождение частично создано `commands/groom.md` (наша волна) и
`commands/drive.md` (параллельная drive-loop-сессия, ещё не закоммичена), поэтому счётчики нельзя
свести к зелёному, пока drive-loop не приземлится — иначе число разъедется обратно.

**Действие:** одним проходом дописать все 37 строк в таблицу `## Tools` и синхронизировать три
счётчика (SKILL.md / README.md / install.sh) — **после** того, как drive-loop-сессия закоммитит
свою зону. Делать раньше значит гарантированно переделывать.

**Не блокирует G-001:** критерий приёмки «полный прогон зелёный» этим тестом задет, поэтому
закрыть долг нужно ДО закрытия цели, но он не блокирует ревью-циклы S1/S2/S4 и раскрытие DAG.


### I-145 — атомарная запись без переноса mode зажимает файлы банка до 0600 — ~22 точки записи (python mkstemp + shell mktemp/mv), порча воспроизводится [HIGH, NEW, 2026-07-19]

**Обнаружено:** 2026-07-19, повторным codex-ревью зоны S4 (находка [5]); при проверке оказалось
шире заявленного и **уже сработавшим на живом банке**.

`tempfile.mkstemp()` создаёт файл с mode `0600`. Если затем сделать `os.replace(tmp, target)` без
переноса прав оригинала, целевой файл наследует `0600`. Паттерн повторяется в **6 скриптах** без
единого `chmod`/`st_mode`:

- `scripts/mb_backlog_state_engine.py`
- `scripts/mb-agree.sh`
- `scripts/mb-work-checkbox.sh`
- `scripts/mb-version-check.sh`
- `scripts/mb-init-bank.sh`
- `scripts/mb-settings-ensure-timeout.py`

(`scripts/mb-glossary.sh` — тот же паттерн, но файл в активной зоне S1-fixer, передан ему отдельно.)

**Порча была не гипотетической.** На момент обнаружения 5 из 13 `.memory-bank/*.md` стояли
`-rw-------`: `agreements.md`, `backlog.md`, `checklist.md`, `roadmap.md`, `status.md` — ровно те,
что пишутся этими скриптами. Остальные 8 сохраняли норму `0644`. Права восстановлены оркестратором
(`chmod 644`), но **источник не устранён** — следующая запись через любой из шести скриптов зажмёт
файл снова.

**Коварная деталь:** `scripts/mb_roadmap_render.py::atomic_write` перенос mode делает правильно
(`os.chmod(tmp, mode)`), но переносит права **текущего** файла. Если файл уже зажат — фикс
консервирует повреждение вместо починки. Поэтому одного «переносить mode» мало: нужен разумный
дефолт, когда исходные права уже испорчены, либо явная нормализация.

**Последствие:** общий/командный Memory Bank становится нечитаемым для других пользователей.
Git это не ловит — он версионирует только exec-бит, поэтому дефект невидим в диффе и не
воспроизводится через клон, а проявляется только на живой машине.


**ОБНОВЛЕНИЕ 2026-07-19 (охват втрое шире первоначального):** дефект не ограничен python-`mkstemp`.
Тот же результат даёт шелловый паттерн `tmp=$(mktemp ...)` → `mv "$tmp" "$target"`: `mktemp`
создаёт файл с `0600`, а `mv` внутри одной ФС — это `rename(2)`, поэтому цель наследует `0600`.

Найдено ещё **16 shell-писателей** без `chmod`: `mb-adr.sh`, `mb-config.sh`, `mb-drive-stop.sh`,
`mb-idea.sh`, `mb-init-bank.sh`, `mb-interview-artifact-write.sh`, `mb-pipeline.sh`,
`mb-plan-done.sh`, `mb-plan-sync.sh`, `mb-review-cache.sh`, `mb-work-contract.sh`,
`mb-work-progress-append.sh`, `mb-work-slots.sh`, `mb-work-state-eval.sh`, `mb-work-state.sh`,
`mb-work-trend.sh`. Итого с python-ветвью — **порядка 22 точек записи**.

**Доказано экспериментом, а не выведено:** `chmod 644 backlog.md` → `bash scripts/mb-idea.sh <title>`
→ `-rw-------`. Именно так живой `backlog.md` был зажат ПОВТОРНО через считанные минуты после
ремонта прав — писателем оказался вызов оркестратора (`mb-idea.sh` при регистрации этого самого
I-145), а не код фиксера. Зондовая запись удалена, права восстановлены.

**Следствие для приоритета:** любой ремонт прав живёт до первой записи любым из ~22 скриптов, то
есть чинить файлы без починки писателей бессмысленно. Приоритет поднят MED → **HIGH**.

**Уточнение решения (S4-fixer, принято оркестратором):** автоматическое расширение прав при записи
НЕ делается. Из файла нельзя отличить испорченный `0600` от намеренно приватного, а молча
расширить права — это security-действие по догадке. Правильное разделение: для НОВОГО файла —
нормальный дефолт `0666 & ~umask` (не приватный `mktemp`-овый `0600`); для существующего — точный
перенос его прав; ремонт уже испорченных — одноразовая миграция, не write-path.
Готовый примитив для python-ветви уже есть: `scripts/mb_fs_atomic.py` (S4, круг 2). Нужен
парный shell-хелпер и перевод на него всех shell-писателей.


**ПОПРАВКА 2026-07-19 (премиса по одному файлу опровергнута исполнителем):**
`scripts/mb-glossary.sh` в список виновников попал по формальному признаку
(`grep -c 'chmod|st_mode'` = 0) — вывод из грепа оказался неверным. Файл публикует через
`open()`, а НЕ через `tempfile.mkstemp()`, поэтому `0600` не порождает никогда: create давал 644,
update поверх 0600 давал 644 (то есть он повреждение ЧИНИЛ, а не консервировал). Пять испорченных
файлов живого банка пришли не отсюда — источник в остальных писателях.
Реальный дефект в этом файле оказался обратным и тоже закрыт (коммит `2ff3923`): update не
переносил режим вообще, поэтому сознательно выставленный `0664` для шаренного командного банка
молча схлопывался в `0644` на каждой записи.
**Урок для остальных ~21 точки: проверять каждую прогоном, а не грепом** — признак «нет chmod»
недостаточен, значение имеет способ создания временного файла.

**Семантика прав зафиксирована как preserve-verbatim** (единая для `mb_fs_atomic.py` и
`mb-glossary.sh`): существующий файл — режим дословно; новый — вычисляемый `0666 & ~umask`;
«лечение» подозрительного `0600` на write-path НЕ делается, потому что расширение прав необратимо
и неотличимо от намеренной приватности. Ремонт уже повреждённых банков — одноразовая миграция,
которая видит весь банк и может спросить пользователя.

**Действие:** единый хелпер атомарной записи с переносом прав и вменяемым дефолтом (`0644` с
учётом umask), перевести все 6 скриптов на него, добавить регрессионный тест на mode после записи.
Часть в зоне S4 (`mb_backlog_state_engine.py`) закрывается сразу S4-fixer'ом в рамках повторного
ревью; остальные 5 — отдельным проходом.


### I-134 — Ручной запуск embeddings-пути молчал при отсутствии зависимостей [LOW, 2026-07-19]

**Context:** живой прогон I-132/133 (сессия 1910cfed): `python3 mb-semantic.py reindex/search`
с `MB_SEMANTIC_BACKEND=embeddings` на интерпретаторе без fastembed возвращал пустоту без
единого слова — fail-safe «никогда не ломай хук» глотал ImportError. Для хуков поведение
верное (они и глушат stderr через `exec 2>/dev/null`, и сами выбирают venv-python через
`sc_semantic_py`), для человека — плохой UX.

**STATUS: FIXED 2026-07-19** — stderr-подсказки (видны только людям: хуки глушат stderr) в трёх
точках: (1) search при недоступном fastembed/numpy → «embeddings backend unavailable … install
deps via mb-semantic-bootstrap.sh» + **fallback на BM25 вместо пустоты**; (2) search при
отсутствии векторного индекса (BM25-формат) → «no embeddings index … build one first» + BM25;
(3) reindex/index при недоступных deps → та же подсказка (перехват на call-site: fastembed
грузится лениво внутри embed()). 3 новых pytest с hermetic-отравлением fastembed через
PYTHONPATH-стаб. 45 hooks-pytest зелёные.


### I-146 — scripts/_lib.sh 991 строка при гейте 400 — выделить lock-слой в отдельный модуль [HIGH, NEW, 2026-07-19]

### I-147 — Ловушка отрицания в bats: 81 из 157 утверждений вида '! grep' пустые в 37 файлах — не роняют тест, если после них есть команды [HIGH, NEW, 2026-07-19]

### I-148 — Мёртвые guard'ы — второй механизм нерабочих тестов: 'if [ -f X ]' где X не существует в фикстуре, статически неотличим от легитимного условия; нужен inversion-prover (~40 строк) как инструмент по требованию, не как гейт на каждый коммит [HIGH, NEW, 2026-07-20]

### I-149 — Флейки-тест по стенным часам: 'warm cache renders the notice in well under 100ms' в test_mb_update_notify.bats падает под нагрузкой (изолировано на оригинальном файле: not ok/ok/ok) — порог wall-clock в сьюте будет падать и дальше [MED, NEW, 2026-07-20]

**Направление фикса (от исполнителя I-147, не просто поднять порог):** утверждение по стенным
часам будет флейкать при любом пороге, пока сьюта идёт рядом с adapter/e2e тестами. Реальный
контракт, который тест хочет доказать, — «тёплый путь не ходит в сеть и не поднимает резолвер».
В том же файле уже есть шов `calls.log`, пишущий вызовы резолвера, — утверждать ноль вызовов
вместо миллисекунд. Детерминированно и ближе к смыслу.

### I-150 — install.sh делает бэкап уже существующего Pi-скила пользователя, но НЕ записывает его в манифест — uninstall.sh восстанавливает только из manifest.backups, поэтому оригинал навсегда остаётся осиротевшим в ~/.pi/agent/.memory-bank-backups, а ожидаемый каталог пуст; e2e-тест 'uninstall: restores pre-existing Pi skill from hidden backup' падает детерминированно и, судя по отсутствию restore-кода в истории, падал давно [HIGH, NEW, 2026-07-20]

### I-151 — prove_assertions.py: нет правила инверсии для '[ $output = ... ]', поэтому на файлах, где утверждения такой формы, инструмент честно даёт 0 invertible — это НУЛЕВОЕ покрытие, а не пропуск; добавить правило либо оставить как есть, но не считать такие файлы проверенными [MED, NEW, 2026-07-20]

**Уточнение из S7 (важнее самой дыры):** пер-утверждательная живость **интерпретируема только
на тесте, который СЕЙЧАС проходит.** На падающем тесте инверсия даёт мусор в обе стороны: DEAD
означает лишь «тест и так падал», ALIVE — «падают и оригинал, и мутант». Прувер обязан либо
отказываться судить падающий тест с явной пометкой, либо помечать вердикт как неинтерпретируемый.
Иначе три заблокированных утверждения выглядят как результат, которым они не являются.
Обходной путь S7 на время: инверсия операторов для скобочных форм (-eq→-ne, =→!=, -f→! -f) —
строка остаётся обычной командой и не превращается в `! cmd`, которую set -e прощает.

### I-152 — prove_assertions.py пишет .prove-tmp в репозиторий, а extensions-offer rsync'ает всё дерево — параллельный запуск прувера со сьютой даёт ложное падение; либо изолировать сателлит, либо задокументировать запрет на параллельный прогон [MED, NEW, 2026-07-20]

### I-153 — Инструменты, мутирующие рабочее дерево (mutation-батареи, prove_assertions.py), обязаны исполняться строго по одному, и никто не должен читать дерево во время их работы: две батареи на одних файлах молча портят базовые линии друг друга (S7 получил 35/35 с ложным baseline, после сериализации 37/37), а сателлит прувера ломает extensions-offer через rsync [HIGH, NEW, 2026-07-20]

**Метод пересмотрен (S8-исполнитель, принято): мутировать КОПИЮ, а не общее дерево.**
Батарея гоняется в `/tmp/<slice>mut`, куда репозиторий копируется целиком. Это убирает опасность
структурно, вместо того чтобы полагаться на память четырёх исполнителей, и не блокирует работу,
пока кто-то другой держит дерево. Сериализация остаётся запасным правилом только для инструментов,
которые скопировать нельзя. Тот же довод, что «замок, а не аккуратность», на уровень выше.

### I-154 — check_run_complete.py --watch наблюдает только переданное: неполный список путей выглядит снаружи так же, как полный, поэтому механизм ложного зелёного не исчез, а переехал в забытый путь. Выведение набора (файлы, которые сьюта load'ит и вызывает) отвергнуто сознательно — ошибка вывода в разрешающую сторону хуже явности [MED, NEW, 2026-07-20]

### I-155 — Тест, утверждающий о РАЗДЕЛЯЕМОМ ресурсе (общий TMPDIR, глобальный каталог), не удостоверяет ничего: падает от чужого процесса и проходит при замаскированной утечке — линтер на этот класс [MED, NEW, 2026-07-20]

### I-156 — Обёртка запуска, чей код возврата берётся от завершающего echo, а не от работы: codex упал rc=1 (промпт исчез вместе со стёртым scratchpad), а фоновый таск отрапортовал exit 0 — четвёртый механизм ложного зелёного, условием выхода должен быть артефакт, а не последняя команда [MED, NEW, 2026-07-27]

### I-157 — Общий не файл, а ФОРМАТ: два исполнителя пишут половины одного контракта (писатель дискриминатора и читатель status), по путям не пересекаются, каждый зелёный против своей половины, стык не проверяет никто — AGR-032 покрывает файлы, но не форматы; нужен явный владелец контракта и передача его текстом, а не пересказом [HIGH, NEW, 2026-07-27]

### I-158 — Stop-хук mb-flow-closure-guard гоняет ПОЛНУЮ тестовую батарею на каждом завершении хода (mb-flow-verify → mb-test-run, >40s измерено). Кэш вердикта ключуется по HEAD+diff+untracked, поэтому в активной сессии сигнатура меняется каждый ход и кэш промахивается ВСЕГДА — экономит только в простое, когда экономить нечего. Дешёвого выключателя у хука нет; подмена MB_TEST_COMMAND сделала бы гейт зелёным и ничего не проверяющим. Снят из ~/.claude/settings.json (бэкап .bak-closure-guard). Фикс: дорогой чек не на синхронном Stop-пути — асинхронно, инкрементально по изменённым файлам, либо явный env-выключатель [HIGH, NEW, 2026-07-27]

### I-159 — svp-sdd-core design.md не объявляет НИ ОДНОГО блока **Seams:**, хотя её же C9/REQ-051 требует ровно один — спека нарушает контракт, которым судятся остальные девять. Механическое следствие: mb-spec-validate.sh svp-sdd-core exit 1 → mb-sdd-self-check.sh exit 1 (self_check=invalid) → по её собственной C7 state machine эта спека НИКОГДА не может стать ready. Правильная форма: §Contract с блоком **Seams:** из ровно одного элемента (rationale не требуется при одном); design.md:520-535 (C8a) — естественное место рядом с §Architecture [HIGH, NEW, 2026-07-27]

### I-160 — svp-sdd-core tasks.md task 4: **Scope:** commands/sdd.md (+ own test file) = documentation-only по is_no_runtime, а **Eval:** pytest — поведенческий, поэтому REQ-049 (структурный Eval: file/section presence или linter exit) нарушен — второй из двух violations, из-за которых спека не проходит собственную батарею. Глубже опечатки: structural_form() знает только test/grep/линтеры/json.tool, поэтому НЕ УМЕЕТ выразить ту форму, которой спека пользуется повсеместно — pytest, проверяющий структуру prompt-файла. Решение либо (а) task 4 объявляет структурный Eval (grep -q '### Step 7' commands/sdd.md), либо (б) REQ-049/structural_form признаёт документ-контрактный тест; выбор за судьёй, но молча оставлять нельзя [MED, NEW, 2026-07-27]

### I-161 — Закрытие находки [10] круга 4 НЕПОЛНОЕ по триплету: design.md приведён к порядку 'C8 по staged draft ДО промоушена' (f886e21), а tasks.md остался со старым — task 4 строки 123/129 ('батарея C8 как обязательный шаг 8 на **опубликованном draft**-триплете', 'шаг 7 публикует как draft') и task 5 строки 124/150 ('шаг 7 публикует через mb-sdd-candidate.sh publish'). Исполнитель, читающий задачу, восстановит ровно тот порядок, который блокер отверг. Класс: правка применена по одному пути и испарилась на другом — тот же класс, что ищет судья. Нашёл при сборке сводки для судьи, не ревьюер [HIGH, NEW, 2026-07-27]

### I-162 — Уровень severity в mb-rules-check зависит от того, как вызывающий нарезал --files, а не от кода: mb_rules_check_baseline.sh:22 поднимает до CRITICAL при total>=3, где total — число ОФЕНДЕРОВ В ОДНОМ ВЫЗОВЕ (не файлов проекта), поэтому три офендера одним вызовом дают CRITICAL, а те же три по одному — три WARNING. Перекос, вероятно, у всех правил с кардинальностной эскалацией через emit_violation; проверен только check_srp. commands/done.md:21 валит гейт на CRITICAL, то есть вердикт решается формой вызова; DoD-строку 'mb-rules-check clean' пытаются удовлетворить дроблением файлов — подгонкой под счётчик [HIGH, NEW, 2026-07-27]

### I-163 — Пятый механизм ложного зелёного: bats -j 4 без GNU parallel печатает план 1..27, затем 'Executed 0 instead of expected 27' и выходит НУЛЁМ — ноль исполненных тестов при exit 0 читается как зелёный прогон. Поймал гейт полноты check_run_complete.py, не глаз. Нужен явный отказ на несоответствие плана числу результатов там, где параллельный режим разрешён [HIGH, NEW, 2026-07-27]

### I-164 — Собственная ошибка оркестратора: утверждение 'лимит 400 не проверяется механически нигде' было выведено из отсутствия ГЛОБАЛЬНОГО правила и доложено пользователю как основание AGR-030, но существует узкий зонный контракт tests/pytest/test_s2_file_size_contract.py на 23 файла зоны svp-sdd-core. Он красный (mb-sdd-review-result.sh 429), сломан коммитом a50e113, который я застейжил без прогона pytest этой зоны. Класс ошибки: вывод об отсутствии из проверки одного уровня [HIGH, NEW, 2026-07-27]

### I-165 — ZONE_FILES в tests/pytest/test_s2_file_size_contract.py — список, а не правило: r4-сплитауты (tests/bats/test_mb_sdd_self_check_r4.bats, test_sdd_spec_review_r4.bats) в него не попали и лимит не наследуют, хотя собственный комментарий контракта гласит 'a new file must inherit the limit, not escape it' — ровно то, что он писал про r3. Сегодня оба под лимитом (217/150), нарушения нет; дыра в том, что гейт связывает только то, что кто-то вспомнил вписать. Форма: выводить зону из glob (scripts/mb-sdd-*, tests/bats/test_mb_sdd_*, ...) с явным allowlist-исключением, либо тест, требующий, чтобы каждый файл, трогаемый спекой, был в списке [MED, NEW, 2026-07-27]

### I-166 — mb-pipeline-validate.sh без аргумента = usage exit 2, но именно так он записан проверкой в Testing-списке S8 задачи 5 — проверка, которая не может пройти, это ноль проверки; аудировать все Testing/DoD-строки спек на команды, чей единственный возможный исход — usage [MED, NEW, 2026-07-27]

### I-167 — Судья на первом же вердикте прогнал батарею по всему корпусу спек — то, чего не сделал ни один из четырёх кругов ревью: 10 из 10 спек программы sdd-vision-pipeline проваливают гейт, который эта программа строит, и 9 из 9 слайсов сами себе объявили status:ready (umbrella 64 нарушения). Правило для остальных девяти: когда спека поставляет чекер, приёмочные улики обязаны включать вывод ЭТОГО чекера по реальным входам, а не по фикстурам. Фикстура, построенная чтобы пройти, доказывает что чекер запускается; только корпус доказывает, что он различает [HIGH, NEW, 2026-07-27]

### I-168 — Поле status: в requirements.md не читает и не пишет НИКАКОЙ код: mb-sdd-candidate.sh:37 прямо от него открещивается, mb-spec-validate.sh не проверяет, /mb work не открывает requirements.md. Вся C7 draft->ready state machine — промпт-конвенция, чьё единственное исполнение это послушание оркестратора. Механизм, которым spec объявила себя ready при красной батарее и осталась незамеченной четыре круга [HIGH, NEW, 2026-07-27]

### I-169 — Ошибка оркестратора, повтор прецедента 214380b: коммит 622cec8 (S1, круг 5) увёз 41 строку references/templates.md, из которых секция 'Test-layer tasks and Quality DoD' — работа S8-задачи 4, а не S1. Причина: файл был в списке, который назвал САМ исполнитель, и я не проверил, что в файле только его работа — правило AGR-033 я применил к commands/mb.md и не применил здесь. Урок: наличие файла в списке исполнителя не означает, что в файле только его правка; сверять надо содержимое диффа, а не список. Работа не потеряна, провенанс неверен; история не переписывается (git-заморозка), факт зафиксирован здесь и в следующем коммите [HIGH, NEW, 2026-07-27]

### I-170 — commands/done.md:21 утверждает 'a CRITICAL violation fails the gate', но mb-rules-check.sh отдаёт EXIT_CODE=1 только при strictness: block (mb_rules_check_baseline.sh:113-119), а профиль проекта — warn: три CRITICAL дают exit 0. Документация описывает срабатывание гейта, который при текущей конфигурации не срабатывает; тот же класс, что I-162, и тот же чекер [MED, NEW, 2026-07-27]

### I-171 — Гейт ready недостижим для РЕАЛИЗОВАННОЙ спеки по построению: mb-sdd-self-check.sh исполняет каждую Eval-команду и требует, чтобы она была КРАСНОЙ (rc!=0 + совпадение с якорем), а C7 state machine делает self-check exit 0 единственным условием перехода status->ready. Пока спека не реализована, Eval красные и гейт проходим; после реализации все Eval зелёные (проверено прямым прогоном: pytest tests/pytest/test_work_items_v2.py -> 33 passed rc=0) и батарея объявляет eval.N=invalid, self_check=invalid. Следствие: ready достижим ТОЛЬКО у нереализованной спеки — наоборот от смысла слова. Режима для реализованной спеки у батареи нет (единственный usage: --spec <topic>). Проверка, которую нельзя перезапустить, не гейт, а одноразовый ритуал. Затрагивает все 10 спек программы [HIGH, NEW, 2026-07-27]

### I-172 — Батарея mb-sdd-self-check.sh выдаёт eval.N=invalid БЕЗ ЕДИНОЙ ПРИЧИНЫ: stdout несёт только статусные слова, stderr пуст (0 строк, измерено). При этом шапка скрипта прямо объявляет, что диагностика уходит в stderr, потому что тихий self_check=invalid меняет одно слепое пятно на другое. Класс invalid имеет минимум четыре различимых причины (tool_unavailable, malformed, exit:0 в объявлении, команда не красная), и ни одна не доходит до вызывающего. Отладка сегодня заняла четыре шага чтения исходника вместо одной строки вывода [HIGH, NEW, 2026-07-27]

### I-173 — Изоляция мутационного харнесса: путь копии обязан проверяться до запуска, иначе пустая переменная молча отменяет изоляцию [HIGH, NEW, 2026-07-27]

### I-174 — Заявленный **Eval:** задачи покрывает ОДИН файл из семьи, а рапортует за задачу целиком: у svp-sdd-core task 9 Eval называл test_mb_sdd_self_check.bats, тогда как её тесты живут в семи файлах (base, _multi, _r2, _r3, _r4, _phase, _hardening) — 13 из ~85 тестов. eval.9=ready в фазе done означал зелёные 13, а читается как зелёная задача. Мой сплит по AGR-035 сузил покрытие ещё на два теста, пока я не добавил _multi в команду. Класс: сплит файла молча сужает Eval, который его называет — ни один гейт этого не видит (CPR-D сверяет design↔tasks байт-в-байт, но обе стороны одинаково неполны). Форма: либо Eval называет директорию/шаблон семьи, либо гейт требует, чтобы каждый тест-файл в Scope задачи входил в её Eval-команду [HIGH, NEW, 2026-07-27]

### I-175 — Delegate-гейт умбреллы обещает done через /mb work, а меряет только валидатор+чекбоксы: T4 (svp-sdd-core) уже rc=0, хотя ревью и суд по ней не состоялись [HIGH, NEW, 2026-07-27]

### I-176 — Полный pytest красный с начала сессии: 9 падений (SKILL.md/README/install.sh счётчики команд, hook-матрица, landing, pages-workflow, graph_rag SRP, no_v1_uppercase) — треки докладывали зелёное по точечным прогонам [HIGH, NEW, 2026-07-27]

### I-177 — C7 расходится: design требует --phase done, commands/sdd.md:162 зовёт батарею голой, дефолт скрипта generation [MED, NEW, 2026-07-27]

### I-178 — AGR-037 переставил ловушку: свежесгенерированная спека не проходит --phase done на шаге 10 /mb sdd (target_missing) — зеркало I-171, требует решения что значит ready [HIGH, NEW, 2026-07-27]

### I-179 — Ни один сценарий не покрывает следствие C7: REQ-056 и сценарий 22 проверяют батарею, а не гейт-потребитель [LOW, NEW, 2026-07-27]

### I-180 — C7 переход draft->ready недостижим ни одним санкционированным писателем: record --kind judge отвергает по model_not_in_roster (sdd.spec_judge не сконфигурирован), decide отвергает по no_review (журнал ревью не ведётся) — вердикт судьи GO_WITH_BACKLOG некуда записать [HIGH, NEW, 2026-07-27]

### I-181 — mb-sdd-review-result.sh decide: схема в шапке скрипта обещает ключ status, код требует kind — docstring расходится с кодом [LOW, NEW, 2026-07-27]

### I-182 — Формат **Eval:** не выражает задачу с двумя раннерами: у task 5 svp-sdd-core Scope это bats+pytest, а строка несёт один exit: и один output~: — склейка через && делает exit: неоднозначным и заставляет якорь наблюдать одну половину, игнорируя вторую; решение по формату, не правка [MED, NEW, 2026-07-27]

### I-183 — HEAD внутренне несогласован: SKILL.md ссылается на hooks/mb-drive-resume-gate.sh, который не закоммичен — на чистом клоне HEAD test_skill_md_hooks_table_lists_all_hooks красный, в рабочем дереве зелёный за счёт untracked-файла чужого трека [MED, NEW, 2026-07-27]

### I-184 — bats на этом дереве виснет без < /dev/null: фикстура mkspec читает tasks.md со stdin, открытый stdin от харнесса заставляет cat ждать вечно [MED, NEW, 2026-07-27]

### I-185 — mb-cost-report follow-ups — 6 minor findings from Stage 1 review (judge GO-backlog) [LOW, NEW, 2026-09-05]
Источник: judge NO_GO/backlog по item 1 плана mb-work-cost-diet-sprint1 (codex gpt-5.6-sol xhigh + main-agent inline, 2026-09-05). Не блокируют DoD; чинить одним мелким слайсом.
- [ ] `roles` эмитит `manager`/`research` сверх документированного разбиения implementer/verifier/reviewer/judge/other — свернуть в `other` или зафиксировать в плане (cost_report.py ROLE_MARKERS).
- [ ] `--since` принимает 0 и отрицательные значения (0 = молча без фильтра) — positive-int тип в argparse + тесты отказа (scripts/mb-cost-report.py).
- [ ] Сабагентский транскрипт парсится дважды и целиком материализуется ради первого промпта — передавать итератор в `_first_prompt`, останавливаться на первом user-сообщении (cost_report.py subagent_stats).
- [ ] `compactions` считает записи `type == "summary"`, которых в реальных транскриптах этой версии Claude Code нет (0 в двух сессиях, одна из них компактилась) — проверить маркер на 33 сессиях project-i, починить детектор или задокументировать как best-effort.
- [ ] `default_project_dir` заменяет только `/`, а слаг Claude Code заменяет и `.` — cwd с точкой резолвится в несуществующий каталог (падает громко, exit 2); повторить правило слага + параметризованный тест.
- [ ] Запись baseline в progress.md не содержит замеренного времени для DoD «< 10 s» (улики есть: 0.068 s implementer, 0.075 s verifier) — дописать при следующем касании заметки.
- [ ] SRP: `cost_report.py` 313 строк (>300, WARNING) — парсинг записей / классификация ролей / агрегация / сборка отчёта; резать по смыслу при следующем содержательном изменении, не ради числа (AGR-030). Источник: codex цикл 3 + судья.
- [ ] Окно идентичности `role_for_prompt` принимает любую `#`/`name:` строку в первых 400 символах — заголовок промпта с чужим литералом роли (`# Fix cycle — CHANGES_REQUESTED`) даст ложную классификацию; репро в сторах нет; при следующей правке якорить на первую identity-строку. Источник: судья.

### I-186 — commands/work.md § Why /mb work? (line 12): qualify the review-loop claim — review/judge are opt-in, default is execution (judge backlog, Sprint1 Stage2, source: codex reviewer) [LOW, NEW, 2026-09-05]

### I-187 — commands/work.md § Reference material (line 28): split the double parenthetical (cost-ladder provenance + work-loop-v2 pointer) without adding a net line — 400-line zone (judge backlog, Sprint1 Stage2) [LOW, NEW, 2026-09-05]

### I-188 — Doc-contract autopatch: mb-doc-contract.sh add-script|add-hook <name> "<desc>" вставляет строки в SKILL.md § Tools / таблицу хуков, commands/mb.md и CHANGELOG по шаблону — каждая стадия с новым скриптом сегодня тратит ~10 tool-вызовов на эти правки (Stage 3, Stage 4); кандидат в Sprint 3 cost-diet [MED, NEW, 2026-09-06]

### I-189 — mb-coord.sh active: верхняя граница вывода не гарантирована — дословный хвост --tail N растёт с длиной тел записей (2696 → 3198 байт после одной записи), нужен кап на запись в хвосте с обрезкой + маркером [MED, NEW, 2026-09-10]

### I-190 — actualize --strict: контракт в agents/mb-manager.md держится только прозой — у сабагента полные Read/Edit/Write/Bash, ничто механически не заставляет подтверждать grep -qxF до вырезания из status.md и ходить в checklist.md только через прунер [MED, NEW, 2026-09-10]

### I-191 — mb-roadmap-sync.sh не чистит блок mb-active-plans после переноса планов: в status.md 9 мёртвых ссылок на файлы, лежащие в plans/superseded/ [MED, NEW, 2026-09-10]

### I-192 — mb-test-run.sh: 'go test ./... -v' на строке 182 без timeout — в песочнице без сети Go-тулчейн ждёт proxy.golang.org бесконечно, полная батарея висит навсегда с нулевым выводом (два независимых прогона зависли на 26 и 58 минут). Нужен timeout + честный статус 'skipped: no network' вместо вечного ожидания [HIGH, NEW, 2026-09-10]

### I-193 — commands/brief.md существует и упомянут в CLAUDE.md workflows, но строки роутера в commands/mb.md для него не было никогда (git log -S brief по файлу пуст) — tests/bats/test_mb_brief_docs.bats красный с момента написания: router-row, синопсис C0, пометка повторяемости --input [MED, NEW, 2026-09-10]

### I-194 — [review S1 J1, blocker/logic, judge-reproduced] scripts/mb-checklist-prune.sh:105 — [slice B, reviewer line 'mb-checklist-prune.sh:102'] Archive identity is `## [checklist archive] <TODAY> — <label>` and confirmation is a ba [HIGH, DONE 2026-09-13, 2026-09-13] — plan sprint1-review-blockers Stage 1 (run 506bb6f9): ключ `legacy:<sha1(text)[:8]>:<heading>` + подтверждение полного текста в progress.md; тесты +2 CLI / +1 unit, verifier PASS

### I-195 — [review S1 J2, major/security, judge-reproduced] scripts/mb-checklist-v2.py:47 — [slice B, reviewer line 'mb-checklist-v2.py:47'] `_titles` joins the plan name parsed from `<!-- mb-plan:.. [HIGH, DONE 2026-09-16, 2026-09-13] — plan sprint1-review-blockers Stage 2 (run 506bb6f9): is_safe_plan_name + единственная точка склейки _plan_file с realpath-containment; тесты +3, verifier PASS с воспроизведением мутаций

### I-196 — [review S1 J3, major/logic, judge-reproduced] scripts/mb-work-state-lib.sh:117 — [slice A, reviewer line 'mb-work-state-lib.sh:116'] The file IS in the sprint range — `git log --oneline 364164a..a18235b -- scripts/mb-work [HIGH, DONE 2026-09-16, 2026-09-13] — plan sprint1-review-blockers Stage 3 (run 506bb6f9): резолвнутый tasks.md = поверхность декларации, пустой/битый/непарсимый → NOITEM (done exit 5); bats +3, verifier PASS

### I-197 — [review S1 reviewer A] memory_bank_skill/cost_report.py:43 — cost_report.py: marker regexes match any substring, so `cat pytest.ini` counts as a test run [MED, NEW, 2026-09-13]

### I-198 — [review S1 reviewer A] scripts/mb-context.sh:120 — mb-context.sh: checklist trimming drops ✅ lines individually, orphaning continuation lines in non-v2 checklists [LOW, NEW, 2026-09-13]

### I-199 — [review S1 reviewer A] tests/bats/test_context_budget.bats:31 — test_context_budget.bats mutates and rm -f's .mb-config inside the checked-in fixture dir [LOW, NEW, 2026-09-13]

### I-200 — [review S1 reviewer A] memory_bank_skill/cost_report.py:0 — cost_report.py is 313 lines with five responsibilities (SRP split candidate) [LOW, NEW, 2026-09-13]

### I-201 — [review S1 reviewer B] scripts/mb-status-rotate.sh:141 — mb-status-rotate.sh confirms archival by heading only; a stale identical heading can mask a silent no-append [MED, NEW, 2026-09-13]

### I-202 — [review S1 reviewer B] scripts/mb-status-rotate.sh:100 — mb-status-rotate.sh --keep N keeps the first N dated sections in file order, not the newest N by date [LOW, NEW, 2026-09-13]

### I-203 — [review S1 reviewer B] memory_bank_skill/checklist_v2.py:157 — checklist_v2.merge: on a duplicate stage the later block's name always wins, discarding richer v1 text [MED, NEW, 2026-09-13]

### I-204 — [review S1 reviewer B] scripts/mb-checklist-prune.sh:74 — checklist cap resolver accepts 0, silently disabling the documented hard cap [MED, NEW, 2026-09-13]

### I-205 — [review S1 reviewer C] hooks/mb-core-cap-guard.sh:156 — mb-core-cap-guard.sh ignores marker-creation failure, so an unwritable bank is nudged every Stop [MED, NEW, 2026-09-13]

### I-206 — [review S1 reviewer C] scripts/mb-core-cap.sh:170 — mb-core-cap.sh fix downgrades rotate failures to warnings and discards prune failures other than exit 3 [MED, NEW, 2026-09-13]

### I-207 — [review S1 reviewer C] scripts/mb-coord.sh:195 — mb-coord.sh legacy-freeze heuristic requires a `**` somewhere on the line, not around the marker itself [LOW, NEW, 2026-09-13]

### I-208 — [review S1 judge] .memory-bank/plans/done/2026-09-05_fix_mb-work-cost-diet-sprint1.md:291 — Full test battery is not green; Sprint 1's Gate wording requires tests_pass: true [HIGH, DONE 2026-09-17, 2026-09-13] — план fix_i208-test-battery, 9 стадий, verifier PASS по каждой. Было (0c0e50a): pytest 12 failed / 2550 passed / 26 skipped; bats 13 падений + 10 тестов не исполнялись (Executed 3356 вместо 3366). Стало: pytest 2577 passed / 11 skipped / 0 failed; bats 3376 исполнено = bats --count 3376, 0 not ok, 0 warnings. Двенадцать корней A…M: три бага продукта (eval_declaration после aaa1b2b; valid_topic зависел от collation локали и пропускал topic 'Foo', из-за чего candidate с секретом оставался на диске; mb-lint-run.sh и mb-test-run.sh читали раскрашенный вывод и рапортовали ok=true / tests_pass=null при реальных ошибках), пробел в commands/mb.md, кириллица в именах bats-тестов, необъявленная dev-зависимость networkx, четыре бага харнеса, три устаревших теста

### I-209 — [review S1 reviewer C] references/coordination.md — документ обещает, что тегированный LIFT снимает legacy-заморозку, а mb-coord.sh этого не умеет (scope у нетегированной записи пустой): переписать фразу на «перевыпустить заморозку тегом, затем LIFT» либо сделать scope выводимым [MED, NEW, 2026-09-13]

### I-210 — [/mb doctor 2026-09-13] scripts/mb-plan-done.sh:96 — парсер стадий понимает только `## Stage N:` (цифра + двоеточие); планы с `## Stage 1 — …` или буквенно-цифровыми id (`## Stage A1 — …`) падают с `[error] Failed to extract stages` и не закрываются — 4 плана (install-and-cross-agent-parity, session-capture-and-mb-hygiene, update-notify, docs-site-and-landing-refresh) закрыты вручную тем же набором шагов; принять тире и буквенные id либо закрывать план без стадий, если чеклист-блока нет [MED, NEW, 2026-09-13]

### I-211 — [/mb doctor 2026-09-13, fact-check code-graph-activation] scripts/mb-context.sh:231 — хвосты закрытого плана code-graph-activation: (1) подсказка пересборки в stale-ветке `mb-codegraph.py --apply --docs . .` передаёт `.` вместо пути банка (первый аргумент — bank, mb-codegraph.py:431,438) → по подсказке граф пишется в `./codebase/graph.json` корня проекта; not-built-ветка (:212) верна; bats test_context_integration.bats:141-147 проверяет только подстроку `--apply`; (2) нет тестов Stage 7: прирост вывода < 2 KB (замер вручную 571 B) и фолбэк без python3 (он же не печатает mtime вопреки DoD); (3) freshness/adoption-остаток (cooldown catch-up на 113 MB графе project-a, project-b отстаёт на 33 коммита, mb-graph-query 7 вызовов / mb-semantic-search 0 против цели ≥20/≥5) — к graph-semantic-adoption; (4) project-a `.claude/agents/documentor.md:52` — старая формулировка `/mb context` [MED, NEW, 2026-09-13]

### I-212 — [/mb doctor 2026-09-13, fact-check specs/agreements] tests/bats/test_mb_agree.bats — 5 из 24 пунктов спеки agreements не подтверждены (19 отмечены по доказательствам): (1) tasks.md:90 — утверждение сценария 6 `*"prune"* || *"26"*` проходит всегда (id AGR-026 в stdout), сценарий 5 не сравнивает байты вокруг блока, сценарий 1 не проверяет, что новый AGENTS.md содержит только блок — три мутанта выжили; (2) tasks.md:110 — нет теста на `.mb-config` off при существующем реестре (мутант выжил); (3) tasks.md:46 — сценарий 2 (requirements.md:92) противоречит design.md:60 (суффикс `[supersedes AGR-NNN]`); (4) tasks.md:175 — dogfood: 8 решений фичи (design.md:92-99) не записаны в реестр, в корневом AGENTS.md (gitignored) нет блока соглашений; (5) tasks.md:174 — CI красный на всех прогонах с фичей (не из-за agree-тестов); (6) расхождения со спекой: нет подкоманды `supersede` (REQ-002, SKILL.md:572), `MB_AGREEMENTS=on` не перебивает `.mb-config` off (mb-agree.sh:181-187), свой лок вместо `_lib.sh::mb_lock_acquire`, нет теста terminology-guard Task 6, лишняя строка `ok` в stdout (mb-agree.sh:608), prune-ворнинг печатается дважды (:405-409, :643-647) [MED, NEW, 2026-09-13]

### I-213 — [/mb doctor 2026-09-13, fact-check specs/adapter-parity] adapter-parity T8 (lifecycle) не начат — улики для исполнителя: (1) `scripts/mb-upgrade.sh:256-283` перезапускает install без `--with-extensions`, `install.sh:548` пропускает оффер в non-interactive → обновлённое расширение не копируется, `extensions_installed` сбрасывается в `[]` при файлах на диске; (2) `adapters/_lib_pi_extensions.sh:32-55` молча перезаписывает пользовательскую правку расширения, без бэкапа; (3) `uninstall.sh` не трогает глобальные расширения: остаются `~/.pi/agent/extensions` (4), `~/.pi/agent/agents` (27), `~/.config/opencode/agent` (54) и оба `.mb-global-extensions-manifest.json`; (4) docs: `platform_limited` 0 раз в `docs/`+README, таблица клиентов README без уровней расширений; (5) NFR-001-тест `tests/bats/test_extensions_offer.bats:507-508` сравнивает `HEAD:install.sh` сам с собой — нужен закреплённый pre-spec baseline; (6) у T1 (941b154) нет записи ревью/судьи, GO судьи T2 (4652e91) только в сообщении коммита; галочки T1/T2 отмечены по поведенческим доказательствам, маркеры `done:` не ставились. Связаны I-118, I-124 [MED, NEW, 2026-09-13]

### I-214 — spec tasks.md с ошибочными mb-stage-маркерами сертифицируется как «нечего гейтить» (NOFILE rc 0) вместо NOITEM — четвёртая форма битой поверхности декларации, не закрытая ни I-196, ни Stage 2 плана i208-test-battery: по имени и содержимому легаси-план в work/tasks.md и спека с перепутанными маркерами неразличимы [MED, NEW, 2026-09-17]

### I-215 — В bats-тестах этого репозитория падение [[ ]] в СЕРЕДИНЕ тела не роняет тест — только в последней позиции (проверено зондом: '[[ abc == *zzz* ]]; true' даёт ok, '[ abc = zzz ]; true' даёт not ok). Тот же класс, что I-147 для '! cmd': любая проверка [[ ]] не в последней строке декоративна. Нужен линтер/контракт по образцу tests/pytest/test_bats_assertion_contract.py, расширенный на [[ ]], и ревизия существующих [HIGH, NEW, 2026-09-17]

### I-216 — mb-glossary.sh:96 гасит 2>/dev/null у mb_lock_acquire и клеит ярлык error=lock_timeout на ЛЮБОЙ ненулевой код, включая lock_usage/lock_corrupt: под 4-кратной параллельной нагрузкой тест 'with an adequate lock timeout every concurrent upsert succeeds' падает в 10 из 24 прогонов, рейсеры выходят rc=2 через секунды, а не через 90с таймаута — реальная причина, вероятно, fail-closed ветка [ -L ] || [ ! -d ] в _lib.sh:910 в окне между mkdir и -d. Диагностика, которая называет таймаутом не таймаут, — тот же класс врущего харнеса, ради которого делался i208 [HIGH, NEW, 2026-09-17]

### I-217 — Двухслойная защита от раскраски в mb-lint-run.sh и mb-test-run.sh (NO_COLOR у ребёнка + снятие ANSI перед матчингом) полностью взаимно перекрыта тестами: отключение ЛЮБОГО одного слоя оставляет наборы зелёными, краснеет только отключение обоих. Каждый слой может сгнить молча. Нужен тест, который спасает только strip_ansi_file — раскрасить вывод ребёнка способом, который NO_COLOR не гасит [MED, NEW, 2026-09-17]

### I-218 — Два валидатора слага разошлись по грамматике и это не сведено: valid_topic в mb-interview-artifact-write.sh отвергает 'a--b' и 'a-', а mb-brief.sh их принимает (и до, и после локале-фикса Stage 3). Плюс красный прогон brief-половины на darwin/BSD grep физически недостижим — BSD grep не раскрывает [a-z] по collation, симптом только на glibc; TDD-обязательство закрыто мутацией продукта, подтвердить красным на linux-CI [LOW, NEW, 2026-09-17]

### I-219 — detect_communities недетерминирован по PYTHONHASHSEED — god-nodes.md не воспроизводим между прогонами **Дополнение 2026-09-30:** после Stage 6 (bash/bats в графе) сводка `communities=217`, но 188 из них — одиночки (132 `tests/bats/*.bats`, 16 `scripts/*.sh`, 11 `hooks/tests/*.bats` …): связь «тест → скрипт по пути» не считается ребром между модулями для louvain. На `graph_tests` это не влияет (сверено с grep на 4 скриптах — совпадение), но число сообществ в сводке вводит в заблуждение, и одиночки дают louvain лишнюю свободу. Дёшево: не считать одиночек в сводке либо не подавать их в louvain. [HIGH, DONE 2026-10-01, 2026-09-18] — graph-semantic-adoption Stage 11: узлы и рёбра в networkx вставляются отсортированными (источник — порядок set, замер мутациями), одиночки не подаются в louvain (219 → 31 сообщество), пин networkx исполняется bootstrap-ом (AGR-052, AGR-054); PYTHONHASHSEED=0,1,2, .venv и системный python3, catchup — побайтно

### I-220 — Top symbols засоряют омонимы коротких имён (append/run/open/read/join) — degree тысяч несвязанных вызовов схлопывается в один узел, bash-функции вытесняются [MED, NEW, 2026-09-18]

### I-221 — Имена @test bats попадают в Top symbols целой фразой — узел 'codex: re-install drops the version/_mb_warning...' нечитаем в отчёте [LOW, NEW, 2026-09-18]

### I-222 — Две предсуществующие находки ruff: SIM108 (tests/bats/fixtures/brief/mkbrief.py:160) и SIM105 (tools/prove_assertions.py:264) — полная батарея их не ловит, ruff check . в неё не входит [LOW, NEW, 2026-09-18]

### I-223 — Флак bats: 'flow-verify: default set on an unknown-stack bank with a MET goal' (test_mb_flow_verify.bats:309) падает по [ status -eq 0 ] при параллельной нагрузке — тест запускает вложенный mb-test-run.sh (родня I-158/I-131); изолированно 7/7 зелёный, под искусственной нагрузкой не воспроизвёлся [MED, NEW, 2026-09-18]

### I-224 — Флак bats: 'update-notify: warm cache … well under 100ms' (test_mb_update_notify.bats:780) — утверждение [ elapsed_ms -lt 100 ] меряет стенные часы вокруг запуска bash-хука; при load average ~8 падает 1 из 3 даже изолированно. Порог времени в тесте не отделяет регресс от занятой машины [MED, NEW, 2026-09-18]

### I-225 — /mb graph --apply системным python3 (без networkx) молча ужимает git-отслеживаемый god-nodes.md на ~83 строки — Communities и Bridge files исчезают. Пометка в отчёт пишется, но содержимое коммитится разное в зависимости от интерпретатора; --apply должен либо требовать networkx, либо не перезаписывать секции, которые не может построить  **Эскалация 2026-09-30:** баг не эпизодический, а постоянный. Секция `## Communities` в git-истории `god-nodes.md` есть ровно в тех коммитах, где граф пересобирали под `.venv` (`9fb7b32`, `3bf7ff1`, `cfee2e0`), и отсутствует во всех остальных, включая текущий HEAD (последний раз снесена в `ba445aa`). Stage 3 закрепила это окончательно: `hooks/mb-session-start.sh` детачит `python3 mb-graph-query.py catchup`, а тот поднимает `mb-codegraph.py --apply` через `sys.executable` — системный python3, в котором networkx нет. Значит, каждый catchup, реально пересобирающий граф, будет сносить Communities и Bridge files. Лечение по-прежнему одно из двух: `--apply` без networkx не перезаписывает секции, которые не может построить (сохраняет прежние), либо резолвит интерпретатор с networkx по образцу `semantic_index._semantic_python()` из Stage 8 [HIGH, NEW, 2026-09-18]

### I-226 — plan-sync теряет метку статуса плана в status.md: у graph-semantic-adoption во frontmatter status: in_progress, а в блоке mb-active-plans строка после синхронизации осталась без ярлыка (у соседних планов queued/in_progress на месте) [LOW, NEW, 2026-09-18]

### I-227 — Семантический кэш: `is_warm` (semantic_embeddings.py:152-156) сверяет только `.key`, а `_load_cache` (:104) — ещё и число строк. `_save_cache` пишет матрицу первой, ключ последним (:108-125), поэтому между двумя `os.replace` на диске лежит НОВАЯ матрица со СТАРЫМ ключом: запрос, попавший в это окно, получает `is_warm=True`, затем `_load_cache=None`, и кодирует весь корпус в переднем плане — ровно то, что запрещает AGR-048. Окно — миллисекунды и нужен параллельный build, но цена — минуты блокировки. Репро: подложить `.npy` с другим числом строк при неизменном `.key`. Лечение: в `is_warm` дочитать форму через `np.load(mmap_mode='r').shape[0]`. Находка verify Stage 8 [MED, NEW, 2026-09-24]

### I-228 — Расклеивание skip-статуса семантического индекса не работает при `pip install --user`: `semantic_index.py:76` берёт `sysconfig.get_paths()['purelib']` (для homebrew-python это `/opt/homebrew/lib/python3.14/site-packages`), а `--user` ставит в `~/Library/Python/3.14/lib/python/site-packages` — mtime записанного purelib не меняется, и `skipped` держится вечно, хотя fastembed уже импортируется. Homebrew-python externally-managed, так что `--user` — типовой путь. Штатный путь (mb-semantic-bootstrap.sh → venv) не задет, деградация честная. Лечение: сверять mtime обоих каталогов либо раз в N вызовов пускать `python -c 'import fastembed'`. Находка verify Stage 8 [LOW, NEW, 2026-09-24]

### I-229 — `_site_packages()` (semantic_index.py:78-79) при `OSError/KeyError` возвращает `('', '0')`; тогда `_reported_skip` (:110) делает `os.stat('')` → `OSError` → `False`, и потомок порождается на каждом вызове снова — в точности баг CRITICAL-1, который чинила Stage 8. Ветка помечена `pragma: no cover` и достижима только на relocated/exotic-инсталляциях, поэтому LOW, но класс бага в ней воскресает молча. Находка verify Stage 8 [LOW, NEW, 2026-09-24]

### I-230 — `tests/bats/test_bats_test_names.bats` (кириллица в @test-именах, гард I-208) не завершается под bats: процесс-потомок `bats-exec-test` крутит 99% CPU в состоянии R неограниченно (наблюдал >7 мин, убивал 5 раз). Полная bats-батарея из-за этого недостижима — Stage 3 graph-semantic-adoption гонял её в обход этого файла. **Не вызвано Stage 3**: воспроизводится с убранным новым `test_session_graph_catchup.bats` и на копии файла в /tmp; сам гард от HEAD не отличается. **Тело гарда вне bats — <1 с** (сбор 402953 байт имён + grep 0 находок за 0.005 с), и каждый кусок ПО ОТДЕЛЬНОСТИ под bats тоже быстрый: накопление 400 КБ в цикле 1.1 с; цикл `while read < <(sed …)` по `tests/bats/*` 1.7 с; он же плюс `tests/e2e/*` 1.8 с; он же плюс `hooks/tests/*` 1.8 с; `grep` в command substitution по 400 КБ 1.1 с. Зависает только полная комбинация на реальных данных. Между родителем `bats-exec-test` и спинящим потомком ~520 PID — то есть форки цикла проходят, спинит последний subshell. Побочный эффект, который сбивает с толку: каждый убитый прогон оставляет процессы, они копятся между воркtree'ями (видел остатки из `skill-memory-bank-opus55` и `/tmp/mb-opus55/base`) и загоняют машину в load average 144 — на таком фоне краснеют и wall-clock-тесты (ср. I-224). Репро: `bats tests/bats/test_bats_test_names.bats`. Обходной путь сейчас: гонять батарею списком файлов без этого одного [HIGH, NEW, 2026-09-24]

### I-231 — Общий `.memory-bank/codebase/.graph-catchup.log` затирается конкурентными сессиями. Каждая сессия открывает его через `>` (O_TRUNC в момент диспатча) и пишет со смещения 0 в момент завершения (`hooks/mb-session-start.sh:59-60`). При порядке «победитель гонки записал длинный результат раньше, опоздавший `locked` записал короткий позже» получается склейка, невалидная для jq. Это подрывает свойство, ради которого лог и заведён («a graph that never catches up is visible, not silent»): честный `timed_out` может быть частично затёрт. Вероятность низкая (обычно победитель пишет последним — в 5-параллельном прогоне verify лог вышел корректным), ущерб только диагностический, самолечится на следующем старте. Лечение на одну строку: писать в `.graph-catchup.log.$$` + `mv`, либо `>>` с меткой времени. Находка verify Stage 3 [LOW, NEW, 2026-09-24]

### I-232 — 14 красных в `hooks/tests/`, ТРИ разные причины (диагностировано 2026-09-24). **(a) 11 из 13 в `session-end-summary-v2.bats`** — коммит `61d922c` («выход из сессии больше не ждёт два холодных старта claude -p») научил `hooks/mb-session-end.sh` детачить самого себя: без `MB_SESSION_END_DETACHED=1` хук возвращается сразу, а работу делает фоновый потомок. Соседние `session-end-judge.bats` и `session-end-summary.bats` тогда получили `export MB_SESSION_END_DETACHED=1` на строке 10, а v2-файл — нет, и его тесты гоняются наперегонки с потомком. Доказано: тот же сценарий с выставленной переменной вызывает стаб и создаёт `stdin_seen`; продукт при этом РАБОТАЕТ — детачнутый потомок дописывает `summarized: true` в файл сессии. Правка на одну строку в setup. **(b) 2 в `session-end-summary.bats`** (`fallback to Live log when transcript file missing`, `oversized transcript → summarize distilled Live-log`) — у этого файла переменная ВЫСТАВЛЕНА, `stdin_seen` создаётся, но не содержит `second request please`. Версия «судья перезаписывает захват» проверена и ОТВЕРГНУТА: с `MB_SESSION_JUDGE=off` те же два падают. Причина не найдена, нужна отдельная сессия. **(c) 1 в `recall-disclosure.bats`** — `id-collision: two sources colliding on slug+hash6 → distinct ids` ожидает 2 различных id, получает иное число. Не связано с session-end. Важно для дисциплины отчётности: закрытие I-208 («батарея зелёная») мерило `tests/bats`, `hooks/tests/` в тот счёт не входил — то есть «полная батарея зелёная» в этом репо сейчас неверно. Репро: `bats hooks/tests/session-end-summary-v2.bats hooks/tests/session-end-summary.bats hooks/tests/recall-disclosure.bats` [MED, NEW, 2026-09-24]

### I-233 — Маркер nudge, недоступный на запись при доступном каталоге, глушит подсказки до конца сессии [LOW, NEW, 2026-09-30]

### I-234 — MB_GRAPH_NUDGE_EVERY с минусом уходит в дефолт 25, а не в 1 — case перехватывает нечисловое раньше [LOW, NEW, 2026-09-30]

### I-235 — MB_SKILLS_ROOT означает разное: хуки и commands читают его как каталог скила, adapters/cursor.sh и mb-reviewer-resolve.sh задают как родителя (~/.cursor/skills) — запасная ветка резолва хрупкая [LOW, NEW, 2026-09-30]

### I-236 — ~40 запусков ~/.claude/... к скриптам вне графа остались в agents/ (mb-manager, mb-doctor, mb-test-runner, mb-rules-enforcer, mb-codebase-mapper:mb-metrics) и references/ (templates, planning-and-verification, command-template, metadata) — тот же класс, что d31a5fb: на Codex/OpenCode/pi работает только через алиас Claude [MED, NEW, 2026-09-30]

### I-237 — mb-wiki.py plan на графе этого репо не завершается за 10 мин: wiki_store.community_hash → _record_in_files → _candidate_files хеширует весь граф на каждое из 219 сообществ (квадратично); раньше маскировалось 0 сообществ без networkx, Stage 10 это вскрыло [MED, NEW, 2026-09-30]

### I-238 — mb-idea.sh принимает '--help' как заголовок и создаёт идею (I-237 родилась так, переименована); нужен отказ на заголовки, начинающиеся с '-', и честный --help [LOW, NEW, 2026-09-30]

### I-239 — mb-deps-check.sh проверяет networkx и tree_sitter только в системном python3 — пишет 'отсутствует', хотя они есть в bootstrap-venv, куда mb-codegraph.py делает re-exec (Stage 10) [LOW, NEW, 2026-09-30]

### I-240 — mb-semantic-bootstrap.sh без отрицательного кэша: пакет, который не ставится никогда, заставляет каждый /mb reindex заново делать до 11 вызовов pip (офлайн — десятки секунд) [LOW, NEW, 2026-09-30]

### I-241 — progress_chain: auto-capture пишет дубли заголовков '## YYYY-MM-DD' — якорь цепочки становится неоднозначным (anchor_lost, CRITICAL drift); нужен уникальный заголовок или различение дублей по позиции [MED, NEW, 2026-10-06]

### I-242 — /mb cost (memory_bank_skill/cost_report.py::session_stats) не дедуплицирует usage по message.id: Claude Code пишет одно API-сообщение несколькими записями с одинаковым usage → input/cache завышены в 1.5–3 раза; mb-effort-report.sh уже считает правильно, переиспользовать [MED, NEW, 2026-10-07]

### I-243 — GPT-5.5 снимается с ChatGPT-входа 2026-10-14: дефолт scripts/mb-subinvoke-resolve.sh и пример pipeline.default.yaml:335 ссылаются на него — перевести на актуальную модель Codex (reports/2026-10-07_host-model-matrix.md) [HIGH, DONE 2026-10-07, 2026-10-07] — дефолт скрипта → `gpt-6.1-sol` / `openai-codex/gpt-6.1-sol` (константы DEFAULT_CODEX_MODEL/DEFAULT_PI_CODEX_MODEL, bats в test_subinvoke_resolve.bats); пример в pipeline.default.yaml обновляет его владелец

### I-244 — adapters/cursor.sh ошибочно утверждает, что у Cursor нет сабагентов: Cursor читает ~/.cursor/agents и ~/.claude/agents (видит mb-* агентов); проверить совместимость frontmatter (model: haiku и др.) [MED, DONE 2026-10-07, 2026-10-07] — `adapters/cursor.sh install-global` рендерит не-partial роли в `~/.cursor/agents/` через `mb-agent-render.py --host cursor` (frontmatter только name/description, без model = inherit; `.cursor/` перекрывает `~/.claude/agents` по имени — cursor.com/docs/agent/subagents), файлы в манифесте, uninstall снимает только их; platform_limited `subagents` → `role-routing`; bats в test_cursor_adapter.bats + test_platform_limited_honesty.bats, pytest в test_agent_render.py

### I-245 — tests/bats/test_bats_test_names.bats падает внутри bats без трассы ('from function `'' in test file , line 0'), хотя та же проверка вне bats чистая (grep rc=1) — сломан сам гард, нужна диагностика (2026-10-07) [MED, NEW, 2026-10-07]

### I-246 — /mb work verify при cadence stage: baseline_ref пунктов не сдвигается (между пунктами нет коммита), поэтому целевой прогон пункта N копит тесты всех предыдущих пунктов; передавать в 5c mb-test-run.sh --files <Files ∩ changed> вместо --changed-since <baseline> (найдено тестом test_proportional_full_suite_once.bats) [LOW, DONE 2026-10-07, 2026-10-07] — commands/work.md 5c передаёт verifier-у `Item files:` (Files ∩ changed, тот же список, что для mb-work-diff.sh); agents/plan-verifier.md Step 3.5 для не-финального пункта гоняет `mb-test-run.sh --files <Item files>`, `--changed-since <baseline>` — только без `Files:`; test_proportional_full_suite_once.bats сценарий 2: пункт 2 гоняет только тесты beta, + гард на текст обоих документов

### I-247 — ADaPT-lite: гард item_token_budget не имеет счётчика на пункт — mb-work-budget.sh ведёт итог на запуск, оркестратор передаёт --item-tokens вручную; нужен снимок spent при init пункта в mb-work-state-lib.sh [LOW, NEW, 2026-10-07]

### I-248 — proportional-effort Sprint 2 Stage 4: замер экономии «после» на боевых задачах (AGR-072) [HIGH, NEW, 2026-10-07]

### I-249 — Ужать rules/CLAUDE-GLOBAL.md ради запаса глобальных инструкций: Pi 7895/8192 B, цель Cursor 7000 B не достигнута (7289 B) [MED, DONE 2026-10-08, 2026-10-07] — rules/CLAUDE-GLOBAL.md ужат, Pi global 7895 → 6667 B; гейт /mb work в Pi global условный (AGR-069)

### I-250 — Переустановка: разовые копии *.pre-mb-backup.* для файлов, которыми владеет скил (не плодить бэкапы на каждый reinstall) [LOW, DONE 2026-10-08, 2026-10-07] — бэкапы *.pre-mb-backup.* только для чужих файлов: владение по манифесту+sha256, без манифеста — эвристика mtime ±60 с

### I-251 — Проектные Key rules как дельта считаются при sync — устаревают после смены глобальных правил до следующего project sync [MED, DONE 2026-10-08, 2026-10-07] — штамп свежести проектного блока `mb-stamp` + подсказка на session-start (Claude Code/Codex/Cursor/OpenCode), `MB_AUTO_REFRESH=on` для автообновления

### I-252 — Механические архитектурные проверки есть только для fsd — нет для clean/ddd/mobile профилей [LOW, DONE 2026-10-08, 2026-10-07] — архитектурные проверки для clean (полное направление слоёв), modular-monolith, microservices, ddd, hexagonal, mobile-udf

### I-253 — Не проведён живой интерактивный прогон /mb init --full (онбординг Key rules) [MED, DONE 2026-10-08, 2026-10-07] — живой прогон /mb init --full проведён, найдено и исправлено 3 бага шаблонов

### I-254 — Пред-существующий красный: hollow negations в test_pi_agents_dispatch.bats:239-240 (test_bats_assertion_contract) и неотслеживаемый hooks/lib/venv-requirements.sh [MED, DONE 2026-10-08, 2026-10-07] — hollow negations в test_pi_agents_dispatch.bats исправлены, venv-requirements.sh разобран; full run зелёный

### I-255 — pipx-путь не прогоняется в тестах: build не объявлен dev-зависимостью (9 e2e pipx skipped) [LOW, NEW, 2026-10-08]

### I-256 — Pi: нет подсказки свежести проектного блока на session-start (в Pi-расширении чужой WIP) [LOW, NEW, 2026-10-08]

### I-257 — SRP-предупреждения: scripts/_lib.sh 1136, adapters/opencode.sh 820, cursor.sh 778, _lib_agents_md.sh 460 строк [LOW, NEW, 2026-10-08]

### I-258 — Key rules: полный блок всего на 107 B ниже бюджета 3072 B [LOW, NEW, 2026-10-08]

### I-259 — Эвристика владения mtime ±60 с: без манифеста файлы, неизменные за несколько установок, всё равно получают бэкап [LOW, NEW, 2026-10-08]

### I-263 — Parallel /mb work claims use plan/spec categories rather than source/item keys, blocking independent stage runs and path-based skip-claimed resolution on both hosts [MED, NEW, 2026-10-09]

### I-288 — Stop hook mb-flow-closure-guard: tell red-and-idle (block, as now) from red-but-waiting (background tracks/agents in team.json dispatched/verifying/fixing, active work-state, or a recorded next milestone such as build/smoke with ACK) — then stay silent or print one line every N turns. Goal: Ralph-loop and goal work, noise gone (the hook now fires on every orchestrator reply while it waits for background tracks). Source: the owner 15.10. [HIGH, DONE 2026-10-15, 2026-10-15] — scripts/mb_flow_busy.py (open team with working tracks / fresh in-progress work-state) + deferral in the hook

### I-289 — team dup-scan: suppress Go error-check boilerplate windows (if err != nil) from cross-track duplicate candidates (scripts/mb_dup_scan.py) [LOW, NEW, 2026-11-18]

### I-290 — team dup-scan: parse quoted +++ "b/..." diff paths (spaces, non-ASCII) instead of skipping those files (scripts/mb_dup_scan.py) [LOW, NEW, 2026-11-18]

### I-291 — team rules gate: optional built-in function-length / param-count check for projects without a lint-new rules_gate (scripts/mb_team_gate.py) [LOW, NEW, 2026-11-18]

### I-292 — team gate test: portable symlinked-tree variant so Linux CI covers longest-root-first stripping (tests/pytest/test_mb_team_gate.py) [LOW, NEW, 2026-11-18]

### I-293 — Claude Code SubagentStart hook: confirm whether the event exists and whether its additionalContext reaches the subagent; if yes, wire the graph status line (Codex already has it in hooks/mb-codex.py). Ad-hoc Agent dispatches outside /mb work get no graph context until then. [MED, NEW, 2026-11-18]

### I-294 — mb-team review backlog: 30 deferred minor/nit findings (cycle-1 minors and nits + judge J-1 symlinked default checkpoint dir, J-2 pre-marker custom checkpoint dir refused) — list in .memory-bank/reports/master-completion-wave1/C-review/judge.json [LOW, NEW, 2026-11-18]

**Partial (2026-11-19):** J-1 fixed in d3e4939 (H1: realpath check before --adopt in scripts/mb_team_ops.py, test in test_mb_team_cli.bats); the other items stay open.

### I-295 — Pi roster tool-name mapping: our agents declare Claude-style tool names (Bash/Read/Grep/Glob); any Pi-side engine that binds the roster (e.g. pi-dynamic-workflows agentType) needs a mapping to bash/read/grep/find. pdw spike no-go (EXP-pdw-spike); revisit only if a live run with credentials is approved. [LOW, NEW, 2026-11-19]
**Type:** IDEA

### I-296 — S4 backlog-db follow-ups from Stage 17 verification: promote can reuse an unrelated plan matching plans/*_<type>_<slug>.md (mb-idea-promote.sh:118-123); re-promote of an IN-PROGRESS idea exits 0 when its plan is not in roadmap.md (:99-107); list and bank-lint miss 29 of 241 live headings and I-144 (OBSOLETE) gets no lint error (T2 heading grammar); no duplicate-ID lint; mb_backlog_state_engine.py is 441 lines (split). Evidence: reports/master-completion-wave1/F2-verify.md [MED, NEW, 2026-11-19]
**Type:** IDEA

**Also (H2 review, minors):** duplicate_id hides other backlog findings even when only a malformed twin heading is duplicated (return early only for full-grammar duplicates, scripts/mb_bank_lint_backlog.py:46); no test for 'duplicates are the only findings' and 'malformed twin counts'; svp-roadmap-backlog-db design.md:466 / tasks.md:275 lint-code table lacks `duplicate_id` (16 codes now). Evidence: reports/master-completion-wave1/H2-review.json.

**Partial (2026-11-19):** duplicate-id lint delivered in d3e4939 (H2, mb_bank_lint_backlog.py `_duplicate_ids`); the other items stay open.

### I-297 — Code graph: 'mb-graph.sh tests <py module>' maps no tests to Python modules that tests reach only through a .sh entry point (e.g. scripts/mb_bank_lint_backlog.py via mb-bank-lint.sh, covered by tests/bats/test_mb_bank_lint.bats). Link sh→py invocation edges into the test mapping so agents get the real test set (found in the Stage 7 graph demo, H2). [HIGH, DONE, 2026-11-19]
**Type:** IDEA

**Also (H1, Stage 7 demo):** `mb-graph.sh tests scripts/mb_team_ops.py` misses the bats files that reach it through `mb-team.sh`, and argparse-dispatched `cmd_*` functions have no incoming call edges, so `who-calls cmd_checkpoint` returns nothing.

**Outcome (2026-11-19):** fixed in 0139fcb (master-completion Stage 22): bats → sh → py closure in find_tests, argparse dispatch edges; code_context gets the closure. Left: team bats behind variable paths (no dynamic resolution); `with`-statement use has no incoming edges.

### I-298 — mb-team checkpoint: add tests for the two untested comment claims in scripts/mb_team_ops.py:117 — a symlinked backups/ loses --adopt, and a bank opened through a symlink still adopts (H1 review minor 2, reports/master-completion-wave1/H1-review.json) [LOW, NEW, 2026-11-19]
**Type:** IDEA

### I-299 — OpenSpec round-trip backlog after Stage 9 judge (GO_WITH_BACKLOG): race window vs editors that don't take the bank lock; mid-batch rename failure can leave a partial publication and stray .staged files; bank_lock has no timeout or waiting message and imports private mb_fs_atomic._dir_lock; export --new can create a requirement with no scenario; blank line after inline-moved scenario; codex re-review of fix cycle 2 (do in Stage 10 review); pre-existing mypy error mb_openspec_convert.py:185. Evidence: reports/master-completion-wave1/B3-judge.json [LOW, NEW, 2026-11-19]
**Type:** IDEA

**Codex re-pass (Stage 10 review, B4-review.json part 2), deferred by the orchestrator:** a shared writer lock across all bank writers (/mb work, manual edits) or CAS for the final requirements/sidecar publish in export and export --new; a recoverable journal (rollback/roll-forward) for a rename failing mid-batch plus cleanup of stale staged files. Both were documented limits in the judge verdict; fail-open lock and mode widening were fixed in Stage 10.

### I-300 — Installer follow-ups from the upgrade debug (reports/master-completion-wave1/upgrade-debug.md): the manifest-HOME mismatch message should name the manifest path and the MB_MANIFEST_PATH way out (its 'recovery:' dir is empty and misleading); a failed install leaves tmp.* dirs in the system temp dir; test harnesses that install under a temp HOME must use a git-archive snapshot or MB_MANIFEST_PATH, not the real checkout; scripts that need TMPDIR on macOS should use mktemp -p. [LOW, NEW, 2026-11-19]
**Type:** IDEA

### I-301 — /mb work over OpenSpec (Stage 10 judge, B4-judge.json): the bare-id ambiguity check misses a refused change (native collision, other-change link, symlink) — treat guard exit 2 like 0 so a plan with the same substring does not resolve silently; move the ~55-line Python guard out of the mb-work-resolve.sh heredoc into a helper with pytest cases. [LOW, NEW, 2026-11-19]
**Type:** IDEA

### I-302 — S5 adapt-escalation follow-ups (F3b-verify.md): design.md:135 still says mb_lock_acquire 5 30 (code uses 30 30, justified at :252); _lib.sh mb_lock_acquire can raise a spurious lock_corrupt under contention (TOCTOU; the journal holder retries); 6 missing type hints flagged by mb-rules-check; T1 waiver line numbers point at 190251c and have moved; verify-stub may flag Protocol '...' bodies as bare placeholders in changed files without a stub marker. [LOW, NEW, 2026-11-19]
**Type:** IDEA

### I-303 — Graph adoption 7-day re-measure on 2026-11-26: python3 scripts/mb-cost-report.py --since 7 --json; target implementer graph_share >= 0.5 and judge > 0 (AGR-038); append to reports/2026-11-19_graph-adoption.md. Also confirm whether Claude Code PreToolUse payloads carry agent_id (graph nudge per-subagent budget falls back to session_id if not). [MED, NEW, 2026-11-19]
**Type:** IDEA

### I-304 — mb-plan-sync registers a spec tasks.md as a plan named tasks.md (roadmap/status/checklist entries for a non-existent plan; seen for svp-adapt-escalation in d3e4939) [MED, NEW, 2026-11-19]
**Type:** IDEA

### I-305 — Local-only e2e failures in test_install_reliability.bats: render EIO first/legacy/partway/late (4) and RST10 missing committed hash (1) fail on this macOS machine at baseline 1815bcc and at HEAD, green in CI; the injected EIO never fires and the hashless reinstall succeeds [MED, NEW, 2026-11-19]
**Type:** IDEA

### I-306 — mb-work-state claim index is keyed by the category (spec/plan), not the source path: parallel runs on disjoint specs refuse each other with exit 4 (seen in project-g wave-1; worked around with --takeover) [HIGH, NEW, 2026-11-20]
**Type:** IDEA

### I-307 — Hermes host detection: mb_detect_host / mb-pipeline.sh do not detect Hermes, so agents: [hermes] is only picked when MB_AGENT=hermes is set [MED, NEW, 2026-11-20]
**Type:** IDEA

### I-308 — test_doc_counts fails: references/scripts.md lacks mb_work_active.py (since ee5cfce) [LOW, DONE, 2026-11-20]
**Type:** IDEA

**Brief:** The scripts reference table should list every bundled script so the doc-count test passes.

**Reason:** fixed in c499012, CI run 44628907588 green


### I-309 — mb-done-gates: default to scope=touched or a quick subset locally; local scope=full takes >45 min on macOS (no timeout binary), CI sharding is the fast path [LOW, NEW, 2026-11-20]
**Type:** IDEA


### I-310 — memory-bank Hermes SOUL sync: make a leftover swap temp after a second-exchange failure or crash discoverable on next sync (warn, never delete); treat as retryable [LOW, NEW, 2026-11-20]
**Type:** IDEA


### I-311 — memory-bank Hermes SOUL sync: add st_mode/st_uid/st_gid to the displaced-file identity (not ctime) [LOW, NEW, 2026-11-20]
**Type:** IDEA


### I-312 — memory-bank Hermes SOUL sync: skip publish when SOUL.md carries an extended ACL [LOW, NEW, 2026-11-20]
**Type:** IDEA


### I-313 — memory-bank Hermes SOUL sync: cold start — bounded join on the sync thread before the first prompt section per profile [LOW, NEW, 2026-11-20]
**Type:** IDEA


### I-314 — memory-bank Hermes SOUL sync: transient render timeout/OSError returns retry instead of disabling until restart [LOW, NEW, 2026-11-20]
**Type:** IDEA


### I-315 — mb-session-start-context.sh: jq-1.7.1-apple corrupts multibyte chars at 4096-byte -Rs boundaries; cut in Python [LOW, NEW, 2026-11-20]
**Type:** IDEA


### I-316 — tests: 0444 SOUL test fails under root (CAP_DAC_OVERRIDE); first-start concurrency test does not exercise the race [LOW, NEW, 2026-11-20]
**Type:** IDEA


### I-317 — test_project_blocks_freshness.bats #48: $((10#$t)) breaks when the shell prints time with a decimal comma (ru locale); force LC_ALL=C for the timing [LOW, NEW, 2026-11-20]
**Type:** IDEA


### I-318 — Flaky bats: update-notify warm cache renders the notice in well under 100ms — падает под параллельной нагрузкой (полный набор -j 8), отдельно проходит (2/3) [LOW, NEW, 2026-12-07]
**Type:** IDEA


### I-319 — install.sh refuses any claude-code install while a scoped OpenCode install has its own manifest: the unconditional _mb_oc_preflight_existing checks ~/.config/opencode/commands/*.md against PREV_MANIFEST, which does not record them, and --clients claude-code cannot skip it (--only opencode also conflicts with --clients) [HIGH, NEW, 2026-12-16]
**Type:** IDEA


### I-320 — test_wheel_ships_templates: test_opencode_uses_package_interpreter_for_installed_roles fails on clean HEAD 34d7e2e (all 3 params: .opencode/agent/mb-developer.md is not created) [MED, DONE, 2026-12-18]
**Type:** IDEA

**Reason:** fixed in e4ff955

**Brief:** A globally registered OpenCode must install no project copies, and its tests should expect the roles and commands in the global location.


### I-321 — mb-publish-gate.sh: git -C with a quoted path that holds a space, or with options after -C, is gated against the hook's own directory instead of the target repository (the push gate had it before; the commit gate shares the parser) [MED, DONE, 2026-12-18]
**Type:** IDEA

**Reason:** fixed in e4ff955

**Brief:** The commit and publish gates must check every git call in the repository it targets, also when the path is quoted and holds a space.


### I-322 — OpenCode adapter bats fail on clean HEAD 34d7e2e: test_opencode_adapter (session-start hook, optional native helpers) and test_opencode_install_safety S5-FAILURE-7; probably one cause with I-320 [MED, DONE, 2026-12-18]
**Type:** IDEA

**Reason:** fixed in e4ff955

**Brief:** The OpenCode adapter tests should follow the global registration, the same cause as the failing role test.


### I-323 — /mb work on Claude, route main: a project that only turns the verifier off or names its own roles.verifier.agent is not marked configured, so the short path still asks the default reviewer (scripts/mb_work_stages.py pipeline) [LOW, NEW, 2026-12-18]
**Type:** IDEA


### I-324 — Command guards: crafted shell the parser still misreads (quotes spanning a comment with operators in a sed script, an unclosed substitution in a here-document, nested here-document cost); the guards stop accidents, they are no security boundary [LOW, NEW, 2026-12-18]
**Type:** IDEA


### I-325 — test_proxy_log_never_holds_the_token reads proxy.log before the proxy has written the refusal line: failed once in CI on 2026-12-18 [LOW, NEW, 2026-12-18]
**Type:** IDEA


### I-326 — install.sh: after an OpenCode-only install every plain install.sh silently stays OpenCode-only and the main manifest keeps stale OpenCode records, so a full upgrade needs MB_MANIFEST_PATH and a manual merge; say the scope loudly and adopt the newer records [MED, NEW, 2026-12-19]
**Type:** IDEA


### I-327 — Future host adapter: DeepSeek Harness — integrate Memory Bank with native commands, workflows and extension points [MED, NEW, 2026-12-20]
**Type:** IDEA


### I-328 — Future host adapter: Antigravity CLI — integrate Memory Bank with native commands, workflows and extension points [MED, NEW, 2026-12-20]
**Type:** IDEA


### I-329 — Future host adapter: ADE — integrate Memory Bank with native commands, workflows and extension points [MED, NEW, 2026-12-20]
**Type:** IDEA


### I-330 — Future host adapter: Devian — integrate Memory Bank with native commands, workflows and extension points [MED, NEW, 2026-12-20]
**Type:** IDEA


### I-331 — mb-pipeline.sh pins / adopt-defaults do not report top-level review.enabled: true and judge.enabled: true, which also make the route heavier than the shipped default (found in the Stage 2 fix of agent-economy) [LOW, NEW, 2026-12-20]
**Type:** IDEA


### I-332 — mb_work_waves declared_files keeps annotations and braces from a Files line, so a cut-off attempt's pathspec can match nothing and the backlog note still says the declared files are covered [LOW, NEW, 2026-12-20]
**Type:** IDEA


### I-333 — mb_work_args refuses a non-Claude implementer model on route main, where no agent is dispatched; require a named model only for route workflow [LOW, NEW, 2026-12-20]
**Type:** IDEA


### I-334 — Commit a topic page after its automatic refresh: mb-topic.py refresh --due changes <bank>/wiki/ in the main checkout and nothing commits it, so other checkouts keep the old page [MED, NEW, 2026-12-23]
**Type:** IDEA


### I-335 — Privacy check of outgoing commits: a pre-push or CI step that refuses home paths, private contacts and the names in a local, untracked list (AGR-198); today it is a manual scan [HIGH, NEW, 2026-12-23]
**Type:** IDEA


### I-336 — mb-exec.py runs the check command outside the sandbox and with the full environment, although it executes code an external model wrote; run it confined, with an opt-out [MED, NEW, 2026-12-23]
**Type:** IDEA


### I-337 — block-dangerous.sh does not see a removal of the home directory written with a quoted HOME variable, with -fr or with split flags (found by the probe on 2026-12-23, older than the excuses) [HIGH, NEW, 2026-12-23]
**Type:** IDEA


### I-338 — The pre-commit hook prints about 40 lines about private blocks in files that are not staged, on every commit; print one line with the count [LOW, NEW, 2026-12-23]
**Type:** IDEA


### I-339 — Heavy local test runs of parallel sessions overload the machine: one machine-wide queue for them, or a rule that sends full suites to CI [MED, NEW, 2026-12-23]
**Type:** IDEA


### I-340 — Known limits of git_commands.py: a redirection before source and a GraphQL query with undeclared variables hide a git or merge call; suggest branch protection in the docs instead of more parsing [LOW, NEW, 2026-12-23]
**Type:** IDEA


### I-341 — OpenCode still counts dispatches in one shared counter, so parallel sessions can stop each other; count per session as Claude Code does [LOW, NEW, 2026-12-23]
**Type:** IDEA

## Archived plans

- 2026-11-20: Phase 4 Sprint 3 — installer auto-register + superpowers reviewer detection + v4.0.0 release → archived (was: plans/done/2026-04-25_feature_phase4-sprint3-installer-and-release.md)
- 2026-11-20: Plan: feature — mb-research-tooling-core → archived (was: plans/done/2026-06-09_feature_mb-research-tooling-core.md)
- 2026-11-20: Plan: feature — Handoff 2.0 (S3 of harness-upgrade) → archived (was: plans/done/2026-05-23_feature_handoff-v2.md)
- 2026-11-20: Plan: refactor — v4-audit-remediation → archived (was: plans/done/2026-04-25_refactor_v4-audit-remediation.md)
- 2026-11-20: I-004 — Auto-commit hook после `/mb done` → archived (was: plans/done/2026-04-25_feature_i004-auto-commit.md)
- 2026-11-20: Feature: Phase 3 Sprint 2 — `/mb work` execution engine + 9 role-agents → archived (was: plans/done/2026-04-25_feature_phase3-sprint2-work-engine.md)
- 2026-11-20: Plan: refactor — core-files-v3-1 → archived (was: plans/done/2026-04-21_refactor_core-files-v3-1.md)
- 2026-11-20: Feature: Phase 4 Sprint 1 — 4 critical hooks → archived (was: plans/done/2026-04-25_feature_phase4-sprint1-critical-hooks.md)
- 2026-11-20: Plan: Session-memory + code-graph hardening → archived (was: plans/done/2026-07-15_feature_session-memory-graph-hardening.md)
- 2026-11-20: Feature: Phase 3 Sprint 3 — review-loop ядро → archived (was: plans/done/2026-04-25_feature_phase3-sprint3-review-loop.md)
- 2026-11-20: Plan: feature — global-storage-core → archived (was: plans/done/2026-05-21_feature_global-storage.md)
- 2026-11-20: Plan: feature — Work loop 2.0 (S2 of harness-upgrade) → archived (was: plans/done/2026-05-23_feature_work-loop-v2.md)
- 2026-11-20: Plan: refactor — agents-quality → archived (was: plans/done/2026-04-21_refactor_agents-quality.md)
- 2026-11-20: Fix: Logic Correctness & Portability → archived (was: plans/done/2026-06-23_fix_logic-correctness-portability.md)
- 2026-11-20: Fix: /mb work engine resilience (durable loop-state · deterministic checkbox flip · lenient external review · codex preflight) → archived (was: plans/done/2026-07-04_fix_mb-work-resilience.md)
- 2026-11-20: Docs site (MkDocs Material) + landing refresh → archived (was: plans/done/2026-07-15_feature_docs-site-and-landing-refresh.md)
- 2026-11-20: Plan: refactor — rules-context-economy → archived (was: plans/done/2026-06-07_refactor_rules-context-economy.md)
- 2026-11-20: Feature: Code-Graph Activation (Path A — all four steps) → archived (was: plans/done/2026-07-04_feature_code-graph-activation.md)
- 2026-11-20: Plan: feature — Reviewer 2.0 (S1 of harness-upgrade) → archived (was: plans/done/2026-05-23_feature_reviewer-v2.md)
- 2026-11-20: Cursor Global Parity — план → archived (was: plans/done/2026-04-20_feature_cursor-global-parity.md)
- 2026-11-20: Plan: refactor — docs-codebase-folder → archived (was: plans/done/2026-04-21_refactor_docs-codebase-folder.md)
- 2026-11-20: Fix: Verification Gates Fail-Closed → archived (was: plans/done/2026-06-23_fix_verification-gates.md)
- 2026-11-20: Plan: fix — mb-work-cost-diet · Sprint 1 «context-diet + измерение» → archived (was: plans/done/2026-09-05_fix_mb-work-cost-diet-sprint1.md)
- 2026-11-20: План: refactor — skill-v2 → archived (was: plans/done/2026-04-19_refactor_skill-v2.md)
- 2026-11-20: Feature: Phase 4 Sprint 2 — `--slim`/`--full` end-to-end + sprint_context_guard → archived (was: plans/done/2026-04-25_feature_phase4-sprint2-slim-and-context-guard.md)
- 2026-11-20: Feature — Code-graph analytics layer (ports from graphify) → archived (was: plans/done/2026-06-06_feature_codegraph-analytics.md)
- 2026-11-20: Plan: architecture — graph-rag-lite-code-context → archived (was: plans/done/2026-05-21_architecture_graph-rag-lite-code-context.md)
- 2026-11-20: Plan: refactor — sdd-traceability-docs → archived (was: plans/done/2026-05-21_refactor_sdd-traceability-docs.md)
- 2026-11-20: Skill v2 — Phase 1 Sprint 1: Rename Migration (v1 → v2) → archived (was: plans/done/2026-04-22_refactor_skill-v2-phase1-sprint1-rename.md)
- 2026-11-20: Fix: Security Hardening → archived (was: plans/done/2026-06-23_fix_security-hardening.md)
- 2026-11-20: Feature: Phase 3 Sprint 1 — `/mb config` + `pipeline.yaml` → archived (was: plans/done/2026-04-25_feature_phase3-sprint1-config-pipeline.md)
- 2026-11-20: Update notification + cross-install upgrade → archived (was: plans/done/2026-07-13_feature_update-notify.md)
- 2026-11-20: Plan: feature — session-memory & MB hygiene gaps (A1–A6) → archived (was: plans/done/2026-06-08_feature_session-memory-gaps.md)
- 2026-11-20: Feature: Phase 2 Sprint 1 — `/mb discuss` + EARS validator + `context/<topic>.md` → archived (was: plans/done/2026-04-25_feature_phase2-sprint1-discuss-ears.md)
- 2026-11-20: Plan: feature — rule-profiles-and-stack-presets → archived (was: plans/done/2026-05-21_feature_rule-profiles-and-stack-presets.md)
- 2026-11-20: Install Idempotency Fix — `3.0.0-rc3` → archived (was: plans/done/2026-04-20_bugfix_install-idempotency.md)
- 2026-11-20: Plan: feature — global-storage-agent-support → archived (was: plans/done/2026-05-21_feature_global-storage-agent-support.md)
- 2026-11-20: Plan: refactor — commands-audit-fixes → archived (was: plans/done/2026-04-21_refactor_commands-audit-fixes.md)
- 2026-11-20: Fix: Install reliability + cross-agent parity → archived (was: plans/done/2026-07-04_fix_install-and-cross-agent-parity.md)
- 2026-11-20: Refactor: Sprint 3 — Multi-Active Plan Checklist Collision Fix (I-028) → archived (was: plans/done/2026-04-25_refactor_sprint3-multi-active-fix.md)
- 2026-11-20: Fix: Session-capture correctness + Memory-Bank drift hygiene → archived (was: plans/done/2026-07-04_fix_session-capture-and-mb-hygiene.md)
- 2026-11-20: Fix: safe PARALLEL `/mb work` runs (per-run state+budget · claim-on-resolve · baseline-scoped diffs · concurrent core-file writes · Parallel-runs doc) → archived (was: plans/done/2026-07-04_fix_mb-work-parallel-runs.md)
- 2026-11-20: Plan: fix — spec-group-round3-remediation → archived (was: plans/done/2026-07-18_fix_spec-group-round3-remediation.md)
- 2026-11-20: Plan: refactor — sdd-task-model → archived (was: plans/done/2026-05-21_refactor_sdd-task-model.md)
- 2026-11-20: I-033 — `mb-checklist-prune.sh` + checklist hard-cap enforcement → archived (was: plans/done/2026-04-25_refactor_checklist-prune-i033.md)
- 2026-11-20: Review Findings Hardening and Installer Boundary Refactor → archived (was: plans/done/2026-04-21_refactor_review-hardening-installer-boundaries.md)
- 2026-11-20: Skill v2 — Phase 1 Sprint 2: Roadmap Autosync + Traceability + Phase/Sprint/Task Parser → archived (was: plans/done/2026-04-22_refactor_skill-v2-phase1-sprint2-autosync.md)
- 2026-11-20: Feature: Phase 2 Sprint 2 — `/mb sdd` + SDD-lite в `/mb plan` → archived (was: plans/done/2026-04-25_feature_phase2-sprint2-sdd-and-plan-lite.md)
- 2026-11-20: План: refactor — skill v2.1 → v2.2 → v3.0 (путь к public-ready product) → archived (was: plans/done/2026-04-20_refactor_skill-v2.1.md)
- 2026-11-20: Plan: refactor — sdd-work-engine → archived (was: plans/done/2026-05-21_refactor_sdd-work-engine.md)
- 2026-11-20: Code graph — git co-change edges + module decomposition → archived (was: plans/done/2026-06-06_feature_codegraph-cochange.md)
- 2026-11-20: Plan: refactor — Subagent strengthening (engineering-core composition) → archived (was: plans/done/2026-06-02_refactor_subagent-strengthening.md)
- 2026-11-20: Plan: feature — landing-website → archived (was: plans/done/2026-04-21_feature_landing-website.md)
- 2026-11-20: Sprint 1 — Skill audit: data safety → archived (was: plans/done/2026-09-13_fix_skill-audit-data-safety.md)
- 2026-11-20: Code graph — opt-in LLM wiki + surprising connections + semantic search + suggested questions → archived (was: plans/done/2026-06-06_feature_graph-wiki-semantic.md)
- 2026-11-20: Sprint 2 — Skill audit: runtime and command contracts → archived (was: plans/done/2026-09-13_fix_skill-audit-runtime.md)
- 2026-11-20: Plan: fix — CI baseline (Wave 0 before Wave 1) → archived (was: plans/done/2026-05-24_fix_ci-baseline-wave-0.md)
- 2026-11-20: Plan: fix — mb-work-cost-diet · Sprint 2 «work-loop-diet» → archived (was: plans/2026-09-05_fix_mb-work-cost-diet-sprint2.md)
- 2026-11-20: Plan: fix — mb-work-cost-diet · Sprint 3 «instruction-diet + гигиена» → archived (was: plans/2026-09-05_fix_mb-work-cost-diet-sprint3.md)

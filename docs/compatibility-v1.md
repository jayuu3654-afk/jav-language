# JAV v1.0.0 Versioning & Compatibility Policy

## 1. Semantic Versioning (`MAJOR.MINOR.PATCH`)

- **MAJOR (`1.x.x` -> `2.x.x`):** Breaking language syntax or guaranteed semantics changes, accompanied by a written migration plan.
- **MINOR (`1.0.x` -> `1.1.x`):** Backward-compatible language features, stdlib additions, optimizations, or backend completions.
- **PATCH (`1.0.0` -> `1.0.1`):** Bug fixes, security hardening, and documentation corrections.

## 2. Backward Compatibility Guarantees

- Valid v0.1–v0.9 `.jav` programs using classic syntax (`set x to 1`, `function f with a, b`) and modern syntax (`let x as number = 1`, `function f(a as number) -> number`) remain supported.
- **Bytecode:** `.jbc` v1 and v2 remain readable by the v1.0.0 VM after passing `bytecode/verifier.py`.
- **Native Runtime ABI:** `JAV_RT_ABI_VERSION = 5`.
  - ABI v5 adds `JavTask.wait_task`, `JavTask.step_state`, `JavTask.frame`, `JAV_TAG_CHANNEL (10)`, `JAV_TAG_MUTEX (11)`, and `JAV_TAG_SEM (12)`.
  - Binaries compiled against ABI v2/v3/v4 must be recompiled for ABI v5; incompatible archives are not silently mixed.
- **Packages:** `jav.toml` and `jav.lock.json` (`lock_version: 1`) remain stable.

## 3. Deprecation Policy

- No existing CLI alias or stdlib function will be removed without at least one minor release warning and documented replacement.
- Short CLI commands (`jav packages`, `jav remove`) coexist with legacy aliases (`jav list`, `jav uninstall`).

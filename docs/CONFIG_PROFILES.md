# Config Profiles

MASE uses two independent kinds of profile. They must not be used as substitutes
for one another.

## Benchmark lineage profiles

- `baseline`: safe reference configuration, not itself a publish claim.
- `published`: config lineage allowed to back a public benchmark claim only when
  the claim registry and official-source evidence also pass.
- `experimental`: research-only or tuning-oriented config lineage.

These names classify benchmark evidence. They do not activate runtime features.

## Runtime profiles

Runtime profiles provide explicit, inspectable environment defaults:

| `MASE_RUNTIME_PROFILE` | Intended use | Default boundary |
| --- | --- | --- |
| `safe_local` | Compatibility-first local operation | Advanced governed and semantic paths off |
| `governed_local` | Local governed write/read evaluation | Dual-write, governed read and hybrid evidence on |
| `semantic_local` | Local semantic retrieval evaluation | Governed defaults plus semantic and multipass paths |
| `server` | Server process defaults | Governed paths and structured logs; not an enterprise-readiness claim |

No profile is activated implicitly by importing MASE. `MaseEngine` applies a
profile only when `MASE_RUNTIME_PROFILE` was explicitly set. Individual
environment variables always override the profile default.

Inspect the effective result without starting the service:

```powershell
$env:MASE_RUNTIME_PROFILE = "governed_local"
python -m mase capabilities
```

Use `python -m mase capabilities --profile safe_local` for a non-mutating
manifest of another profile. The runtime authority and status vocabulary are in
[`CAPABILITIES.md`](CAPABILITIES.md).

For stable/experimental source boundaries, see
[`ARCHITECTURE_BOUNDARIES.md`](ARCHITECTURE_BOUNDARIES.md).

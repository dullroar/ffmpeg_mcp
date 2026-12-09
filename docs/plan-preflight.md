---
gist: "Read when: you run the plan preflight checker on a plan, or you change how CI runs it."
---

# Plan preflight

Run the checker before the first run of a plan and after each change of its steps.

```bash
python3 scripts/plan_preflight.py plans/<plan>
```

CI runs `python3 scripts/plan_preflight.py --all`. Exit 0 is a pass. Exit 1 is a conflict.

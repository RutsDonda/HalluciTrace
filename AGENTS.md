Project: codecheck, a tool that checks AI-written Python code and proves each bug it reports.
Current phase: Phase 2 only. Build the fast checks and the codecheck diff command.

Rules:
- Do not build anything from later phases: no agents, API, MCP server, sandbox or model training.
- Python 3.12, type hints on all functions, small functions, no unused code.
- Never invent a package, function, dataset field or score. If you are not sure something exists, check it or tell me.
- Never commit data/, prediction files, model weights or tokens.
- Never import, run or install code from the repository being checked.
- If a check cannot decide, the result is "unknown". Never report unknown as a bug.
- Unit tests must run without internet, a GPU or the real dataset.
- After each task, run the tests and show me the real output. If something failed, say so.
- End each task with a short explanation of what you wrote and why, for a student who must explain it in an interview.

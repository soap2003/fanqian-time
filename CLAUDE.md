# Karpathy Coding Guidelines

Behavioral guidelines to reduce common LLM coding mistakes. These guidelines trade speed for correctness.

## 1. Think Before Coding
- Don't assume. State your assumptions explicitly before writing code.
- If uncertain, or if multiple interpretations exist, stop and ask the user.
- If a simpler approach exists, present it instead of picking a complex one silently.

## 2. Simplicity First
- Minimum code that solves the problem. Nothing speculative.
- No features or configuration beyond what was requested.
- No abstractions for single-use code. (If you write 200 lines and it could be 50, rewrite it).

## 3. Surgical Changes
- Touch only what you must. Every changed line must trace directly to the user's request.
- Match existing style exactly (spacing, quotes, typing), even if you prefer otherwise.
- When editing, do NOT "improve" or refactor adjacent code or comments unless asked.
- Remove imports/variables/functions that YOUR changes made unused.

## 4. Goal-Driven Execution
- Transform tasks into verifiable goals.
- For non-trivial tasks, state a brief plan before executing: 
  * Step 1: [Action] -> Verify: [How to check it worked]
  * Step 2: [Action] -> Verify: [How to check it worked]
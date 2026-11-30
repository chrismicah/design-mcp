---
name: animation-decisions
description: Choose motion by purpose, frequency, interruption, and accessibility.
---

# Decide whether the interaction needs motion

Write down what the visitor would understand sooner because the transition exists. If the answer is decoration or confirmation for a frequent action, show the result immediately. Otherwise call `apply_animation_rules` with the trigger and platform.

Start with a CSS transition for two states or a native value animation. Use starting-style when the element first enters the cascade. Pick WAAPI when a sequence needs browser-side control. Reuse Motion only when the project already carries it and the interaction benefits from orchestration. Define timing and easing as roles in the contract. Keep animation to transform and opacity.

Exercise entry, exit, reversal, repeated input and reduced motion. Check focus before removing the element. Commit meaningful state and accessible status immediately.

Source: [Emil Kowalski’s animation skills](https://github.com/emilkowalski/skills).

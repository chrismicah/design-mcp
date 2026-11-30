# Design contract

The versioned block below defines the audience, primary task, art direction and token values. Generate the platform token definitions from this block. Cite a specific design reason for each exception.

```design-contract
{
  "audience": "Library circulation staff sorting cart returns during a busy shift",
  "composition": "Set a short task title over a ruled worksheet. Include only the fields the task needs. Wrap related inputs in a fieldset with one visible legend. When there is just one group, its legend can supply the title. Within 54rem, give short legends at least 12rem or the width of their text, and stack labeled controls in a right column up to 32rem wide. If the tracks no longer leave room for the inputs, move the legends over their fields. Start each group on a rule. Align the primary button with the inputs. At 390px use 16px side gutters, with each legend above its fields. Keep short task phrases and numeric ranges together. Adjust title size or break before the phrase if needed, and let longer text wrap. Read label, hint, input, then inline error. Put the action after the last field.",
  "exceptions": {},
  "platforms": [
    "web"
  ],
  "premise": "The first field of the active group, aligned with its legend across the rule.",
  "primary_task": "Find the destination shelf for a scanned return",
  "product": "Return shelf locator for a public library",
  "tokens": {
    "color-accent": "#175F55",
    "color-canvas": "#F5F8F6",
    "color-contrast-canvas": "#ffffff",
    "color-contrast-ink": "#000000",
    "color-focus": "#203136",
    "color-ink": "#203136",
    "color-on-accent": "#F5F8F6",
    "elevation-focus-ring": "0 0 0 2px #F5F8F6, 0 0 0 4px #203136",
    "elevation-overlay": "none",
    "motion-distance": ".25rem",
    "motion-easing": "cubic-bezier(.2,.7,.2,1)",
    "motion-enter": "180ms",
    "motion-exit": "120ms",
    "motion-feedback": "140ms",
    "motion-hidden-opacity": "0",
    "motion-instant": "0ms",
    "motion-rest-opacity": "1",
    "radius-control": "0rem",
    "space-large": "1.5rem",
    "space-medium": "1rem",
    "space-section": "4rem",
    "space-small": ".5rem",
    "space-target": "44px",
    "type-body": "\"Source Sans 3\"",
    "type-body-leading": "1.55",
    "type-body-size": "1rem",
    "type-display": "\"Barlow Semi Condensed\"",
    "type-display-weight": "600",
    "type-title-size": "2.50rem",
    "type-tracking": "-0.02em"
  },
  "version": 1
}
```

## Acceptance

- Run the source audit against this contract. Resolve blocking findings and review each warning.
- Exercise the main action and failure recovery with keyboard or native accessibility input.
- Check 390 px reflow, enlarged type, contrast and the reduced-motion path.
- Give the exact candidate to a separate reviewer for live critique. Record evidence with the candidate hash.

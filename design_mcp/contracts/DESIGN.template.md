# DESIGN.md starter

Replace the sample token values and composition to fit your product.

The versioned block below defines the audience, primary task, art direction and token values. Generate the platform token definitions from this block. Cite a specific design reason for each exception.

```design-contract
{
  "audience": "Describe who uses this interface and in what situation.",
  "composition": "7/5 split; the product image sits left, offset 1 column, and overlaps into a facts band Put the product name at the image edge. Give the deciding detail its own line. Keep the remaining facts and the add control together on the same column edges. At 390 px, use a shallow product crop up to 35% of the visible height. Keep the product name, deciding detail, size, price, supplied purchase facts, and add control together in reading order. Put the action in flow so it cannot cover a fact.",
  "exceptions": {},
  "platforms": [
    "web"
  ],
  "premise": "the featured product and one supplied detail that helps a buyer choose it, such as a tasting note, material, or finish",
  "primary_task": "Name the one action the person must complete.",
  "product": "Replace with the product name and facts",
  "tokens": {
    "color-accent": "#6b2148",
    "color-canvas": "#f3ebe0",
    "color-contrast-canvas": "#ffffff",
    "color-contrast-ink": "#000000",
    "color-focus": "#2a1610",
    "color-ink": "#2a1610",
    "color-on-accent": "#f3ebe0",
    "elevation-focus-ring": "0 0 0 2px #f3ebe0, 0 0 0 4px #2a1610",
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
    "type-body": "\"Instrument Sans\"",
    "type-body-leading": "1.55",
    "type-body-size": "1rem",
    "type-display": "\"Fraunces\"",
    "type-display-weight": "600",
    "type-title-size": "4.00rem",
    "type-tracking": "-0.03em"
  },
  "version": 1
}
```

## Acceptance

- Run the source audit against this contract. Resolve blocking findings and review each warning.
- Exercise the main action and failure recovery with keyboard or native accessibility input.
- Check 390 px reflow, enlarged type, contrast and the reduced-motion path.
- Give the exact candidate to a separate reviewer for live critique. Record evidence with the candidate hash.

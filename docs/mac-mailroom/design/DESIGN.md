---
name: Kinetic Utility
colors:
  surface: '#f8f9ff'
  surface-dim: '#cbdbf5'
  surface-bright: '#f8f9ff'
  surface-container-lowest: '#ffffff'
  surface-container-low: '#eff4ff'
  surface-container: '#e5eeff'
  surface-container-high: '#dce9ff'
  surface-container-highest: '#d3e4fe'
  on-surface: '#0b1c30'
  on-surface-variant: '#45464d'
  inverse-surface: '#213145'
  inverse-on-surface: '#eaf1ff'
  outline: '#76777d'
  outline-variant: '#c6c6cd'
  surface-tint: '#565e74'
  primary: '#000000'
  on-primary: '#ffffff'
  primary-container: '#131b2e'
  on-primary-container: '#7c839b'
  inverse-primary: '#bec6e0'
  secondary: '#0051d5'
  on-secondary: '#ffffff'
  secondary-container: '#316bf3'
  on-secondary-container: '#fefcff'
  tertiary: '#000000'
  on-tertiary: '#ffffff'
  tertiary-container: '#271901'
  on-tertiary-container: '#98805d'
  error: '#ba1a1a'
  on-error: '#ffffff'
  error-container: '#ffdad6'
  on-error-container: '#93000a'
  primary-fixed: '#dae2fd'
  primary-fixed-dim: '#bec6e0'
  on-primary-fixed: '#131b2e'
  on-primary-fixed-variant: '#3f465c'
  secondary-fixed: '#dbe1ff'
  secondary-fixed-dim: '#b4c5ff'
  on-secondary-fixed: '#00174b'
  on-secondary-fixed-variant: '#003ea8'
  tertiary-fixed: '#fcdeb5'
  tertiary-fixed-dim: '#dec29a'
  on-tertiary-fixed: '#271901'
  on-tertiary-fixed-variant: '#574425'
  background: '#f8f9ff'
  on-background: '#0b1c30'
  surface-variant: '#d3e4fe'
typography:
  display:
    fontFamily: Geist
    fontSize: 32px
    fontWeight: '600'
    lineHeight: '1.2'
    letterSpacing: -0.02em
  headline-md:
    fontFamily: Geist
    fontSize: 24px
    fontWeight: '600'
    lineHeight: '1.3'
    letterSpacing: -0.01em
  headline-sm:
    fontFamily: Geist
    fontSize: 18px
    fontWeight: '600'
    lineHeight: '1.4'
  body-lg:
    fontFamily: Geist
    fontSize: 16px
    fontWeight: '400'
    lineHeight: '1.6'
  body-md:
    fontFamily: Geist
    fontSize: 14px
    fontWeight: '400'
    lineHeight: '1.5'
  body-sm:
    fontFamily: Geist
    fontSize: 13px
    fontWeight: '400'
    lineHeight: '1.5'
  label-caps:
    fontFamily: JetBrains Mono
    fontSize: 11px
    fontWeight: '500'
    lineHeight: '1'
    letterSpacing: 0.05em
  data-tabular:
    fontFamily: JetBrains Mono
    fontSize: 13px
    fontWeight: '400'
    lineHeight: '1'
rounded:
  sm: 0.125rem
  DEFAULT: 0.25rem
  md: 0.375rem
  lg: 0.5rem
  xl: 0.75rem
  full: 9999px
spacing:
  unit: 4px
  xs: 4px
  sm: 8px
  md: 16px
  lg: 24px
  xl: 48px
  container-max: 1440px
  gutter: 24px
---

## Brand & Style
The design system is rooted in **Modern Minimalism** with a focus on high-utility information density. It prioritizes the "tool" over the "interface," ensuring that CRM data and email threads remain the focal point. The brand personality is disciplined, precise, and authoritative, avoiding the soft, organic trends of consumer AI products in favor of a structural, architectural aesthetic.

The target audience consists of power users who require speed and clarity. The emotional response should be one of "calm productivity"—where the interface recedes, leaving only the necessary actions and information visible. Visual interest is generated through perfect alignment, high-contrast typography, and purposeful use of whitespace rather than decorative elements.

## Colors
This design system utilizes a sophisticated, low-saturation palette to maintain focus during long periods of email processing.

- **Primary:** A deep Slate/Charcoal (#0F172A) used for primary text and high-priority UI elements to ensure maximum legibility.
- **Action (Secondary):** A focused Indigo (#2563EB) reserved strictly for interactive "intent" actions, such as sending an email or saving a contact.
- **Neutral:** A range of cool greys used for secondary metadata, borders, and disabled states.
- **Dark Mode:** Surfaces should use a custom near-black (#0F0F11) to maintain depth without the harshness of pure #000000. Borders in dark mode shift to a muted zinc to define structure without adding visual noise.

## Typography
The typography system leverages **Geist** for its technical precision and neutral character. It is designed for maximum scannability in data-heavy environments.

- **Hierarchical Contrast:** Use a significant weight jump between labels and body text. 
- **Monospaced Accents:** **JetBrains Mono** is introduced for metadata, timestamps, and CRM IDs to provide a distinct "data" feel and ensure numerical alignment in tables.
- **Scale:** Large display sizes are kept tight with negative letter spacing, while small labels use increased tracking for legibility at small sizes.

## Layout & Spacing
The layout follows a **Fixed-Fluid Hybrid** model. Navigation and sidebars are fixed-width to ensure tool accessibility, while the main workspace (email thread or CRM list) is fluid to maximize data visibility.

- **The 4px Grid:** All components, padding, and margins must be multiples of 4px.
- **Density Management:** For CRM tables, use "Compact" (8px vertical padding) and "Comfortable" (16px vertical padding) modes.
- **Desktop:** 12-column grid for dashboard views.
- **Mobile:** Elements reflow into a single-column stack with a standard 16px side margin. Horizontal scrolling is permitted for data tables to maintain cell integrity.

## Elevation & Depth
This design system rejects traditional shadows in favor of **Structural Layering** and **Low-Contrast Outlines**.

- **Level 0 (Base):** The primary background color.
- **Level 1 (Panels):** Separated by 1px solid borders (#E2E8F0 in light, #27272A in dark). No shadows.
- **Level 2 (Popovers/Modals):** High-contrast borders with a very subtle, sharp 4px "block" shadow (0 4px 0 0 rgba(0,0,0,0.05)) to suggest physical stacking without the fuzziness of ambient blurs.
- **Selection State:** Use a 2px interior border or a subtle tonal shift (e.g., 2% tint of the primary color) to indicate active items.

## Shapes
The shape language is "Soft-Industrial." Corners are minimally rounded to feel professional and sturdy.

- **Standard Elements:** 4px (0.25rem) radius for buttons, input fields, and small cards.
- **Large Containers:** 8px (0.5rem) for main workspace panels and modals.
- **Strictness:** Avoid full pills or circles unless used for user avatars. This maintains the structural, grid-based aesthetic of the tool.

## Components
- **Buttons:** Sharp 4px corners. Primary buttons use a solid Fill (Slate). Secondary buttons use a 1px border. States (hover/active) should be indicated by a 10% brightness shift, never a gradient.
- **Input Fields:** 1px borders. On focus, the border color changes to the Action Blue with a 0px spread, high-contrast focus ring.
- **CRM Tables:** No vertical borders, only horizontal dividers. Header cells use `label-caps` typography with a subtle grey background fill.
- **Email Threads:** Grouped by "card" containers with 8px rounding. Use generous 24px internal padding to ensure long-form text remains readable.
- **Chips/Status:** Rectangular with 2px radius. Use low-saturation background tints (e.g., pale green for "Open", pale red for "Closed") with high-contrast text.
- **Lists:** High-density rows (32px-40px height) with monospaced timestamps on the right-hand side for chronological scanning.
# G3 Reference Production CSS Measurements

Measured live in headless Google Chrome via `getComputedStyle()` (no screenshot guessing).

| Site | Status | Body Bg | Body Font / Weight / Size | H1 Font / Weight / Size | H1:Body Ratio | H1 Letter-Spacing |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| Foxglove (`https://foxglove.dev`) | HTTP 200 | `rgb(242, 244, 248)` | `Soehne` / 400 / 16px | `Soehne` / 500 / 56px | **3.50x** | `-1.4px` |
| Rerun (`https://rerun.io`) | HTTP 200 | `rgb(0, 0, 0)` | `Geist` / 400 / 15px | `Geist` / 400 / 48px | **3.20x** | `-0.96px` |
| Teenage Engineering (`https://teenage.engineering`) | HTTP 200 | `rgb(0, 0, 0)` | `te-20` / 300 / 16px | `-` / - / - | **1.00x** | `-` |

## Empirical Takeaways Applied to VLARUX Prototypes

- **Foxglove** H1 sample: `"The data platform for Physical AI."`
- **Rerun** H1 sample: `"Build on robotics native foundations"`
- **Teenage Engineering** H1 sample: `"(none)"`
- **Weight restraint (400–650)**: High-craft hardware and robotics developer sites avoid bloated 800–900 poster weights, achieving authority via tight negative H1 tracking + generous typographic scale contrast.
- **Clear tonal separation**: None mix neon sci-fi glass cards with clinical metrology surfaces; VLARUX directions D1 (Dark Obsidian `#0A0C10`), D2 (Mid Titanium `#D4D9DE`), and D3 (Bright Metrology `#F7F7F4`) stay cleanly separated.

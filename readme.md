# Smart Pill Organizer

![Device Image](./device.jpg)

## Description

The Smart Pill Organizer is an ESP32-based physical computing device that helps users take medications correctly and on time. It manages four daily dose slots — **MORNING, NOON, EVENING, NIGHT** — and provides multimodal feedback (LED color, OLED display, buzzer tones) at every step.

A rule-based **Explainable AI layer** is triggered for ambiguous or risky events (wrong compartment opened, suspected double dose). The AI emits structured JSON request/response logs so every decision is traceable. All other interactions are handled locally by a deterministic state machine without calling the AI layer.

### Hardware components

| Component                       | Role                                    |
| ------------------------------- | --------------------------------------- |
| ESP32 DevKit C v4               | Main microcontroller (MicroPython)      |
| SSD1306 OLED 128×64             | Text status display                     |
| 4× WS2812 NeoPixel LEDs         | Per-slot color indicators               |
| Passive buzzer (PWM)            | Audio alerts and confirmation tones     |
| 4× slide switches (lid sensors) | Detect slot open/close events           |
| OVERRIDE pushbutton             | Manual confirmation hold (3 s)          |
| REFILL slide switch             | Unlock all slots for refilling          |
| FAULT pushbutton                | Simulate AI/network offline → Safe Mode |

### State machine (10 states)

```
IDLE → REMINDER_PENDING → OPEN_CORRECT → IDLE
                       → RISK_EVALUATION → OPEN_WRONG → (back to reminder)
                                        → CONFIRMATION_REQUIRED → MANUAL_OVERRIDE → IDLE
                       → MISSED_DOSE → (next slot reminder)
     → SAFE_MODE  (AI offline, slots unlocked manually, auto-exits after timeout)
     → REFILL_MODE (all slots unlocked, history reset on exit)
```

## Links

- Notion Documentation: [View](https://sfilosha.notion.site/Smart-Pill-Organizer-AI-enhanced-PUI-393a95650eb080398d84f43cd0fe8136?source=copy_link)
- HTML demo: https://sfilosha.github.io/PUI_final/
- Wowki simulation: https://wokwi.com/projects/468648873786717185
- States Playbook: [View PDF](./AI%20Pill%20Organiser%20-%20States.pdf)

## Repository Structure

```
PUI_final/
│
├── index.html                     # Interactive web demo (hosted on GitHub Pages)
│                                  # Simulates the device UI in the browser — all
│                                  # states, LEDs, OLED screen, and audio cues
│
├── test_demo.html                 # Test simulator with manual controls panel
│                                  # Lets you fire every state transition by hand
│                                  # for QA and design review
│
├── device.jpg                     # Photo of the physical prototype
│
├── AI Pill Organiser - States.pdf # Full states playbook — diagrams, transition
│                                  # tables, and XAI decision rationale
│
└── wowki/
    ├── main.py                    # MicroPython firmware for ESP32
    │                              # Contains the state machine, AI request/response
    │                              # simulation, LED/OLED/buzzer drivers, and the
    │                              # main event loop
    ├── diagram.json               # Wokwi circuit definition — ESP32 wiring for
    │                              # OLED, NeoPixels, buzzer, switches, and buttons
    └── ssd1306.py                 # SSD1306 I2C OLED driver (MicroPython library)
```

## Running locally

**Web demo** — open `index.html` directly in a browser (no server needed).

**Test simulator** — open `test_demo.html` in a browser; use the control panel to trigger state transitions manually.

**Hardware / Wokwi** — open the [Wokwi project](https://wokwi.com/projects/468648873786717185) in the browser and click Run. To deploy to real hardware, flash `wowki/main.py` and `wowki/ssd1306.py` to an ESP32 running MicroPython (e.g., via Thonny or `mpremote`).

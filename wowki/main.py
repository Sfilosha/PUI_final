import machine
import neopixel
import ssd1306
import time
import math
import json

# ==========================================
# 1. КОНФІГУРАЦІЯ ПІНІВ ТА ОБЛАДНАННЯ
# ==========================================
PIN_SDA = 21
PIN_SCL = 22
PIN_BUZ = 25
PIN_NEO = 15  # один пін даних на весь ланцюжок WS2812 (4 пікселі)

PIN_SLOTS = [13, 12, 14, 27]  # MORNING, NOON, EVENING, NIGHT — reed-емуляція
SLOT_NAMES = ["MORNING", "NOON", "EVENING", "NIGHT"]

PIN_OVR = 34      # зовнішній резистор r_ovr (GPIO34 без внутрішнього pull-up)
PIN_REFILL = 35   # зовнішній резистор r_refill (той самий клас пінів)
PIN_FAULT = 0     # внутрішній pull-up, зовнішній резистор не потрібен

# Ініціалізація I2C та OLED (128x64)
i2c = machine.SoftI2C(scl=machine.Pin(PIN_SCL), sda=machine.Pin(PIN_SDA))
oled = ssd1306.SSD1306_I2C(128, 64, i2c)

# Ініціалізація NeoPixel (WS2812) — 4 адресовані пікселі, по одному на слот
np = neopixel.NeoPixel(machine.Pin(PIN_NEO), 4)

# Ініціалізація динаміка (пасивний buzzer через PWM)
buzzer = machine.PWM(machine.Pin(PIN_BUZ))
buzzer.freq(440)
buzzer.duty(0)

# Ініціалізація слотів-перемикачів (внутрішній pull-up доступний)
slot_switches = [machine.Pin(p, machine.Pin.IN, machine.Pin.PULL_UP) for p in PIN_SLOTS]

# GPIO 34/35 — input-only, БЕЗ внутрішнього pull-up, підтяжка зовнішнім резистором
btn_ovr = machine.Pin(PIN_OVR, machine.Pin.IN)
sw_refill = machine.Pin(PIN_REFILL, machine.Pin.IN)

# GPIO0 — звичайний пін, внутрішній pull-up доступний
btn_fault = machine.Pin(PIN_FAULT, machine.Pin.IN, machine.Pin.PULL_UP)

def set_led(idx, color):
    np[idx] = color
    np.write()

def set_all_leds(color):
    for i in range(4):
        np[i] = color
    np.write()

# ---------- КОЛЬОРИ (0-255 на канал) ----------
COL_OFF    = (0, 0, 0)
COL_WHITE  = (180, 170, 150)
COL_GREEN  = (20, 160, 70)
COL_RED    = (200, 40, 30)
COL_YELLOW = (200, 170, 20)
COL_AMBER  = (190, 120, 30)
COL_EVAL   = (120, 140, 150)

# ==========================================
# 2. СТАНИ СИСТЕМИ (STATE MACHINE)
# ==========================================
IDLE = 0
REMINDER_PENDING = 1
RISK_EVALUATION = 2
OPEN_CORRECT = 3
OPEN_WRONG = 4
CONFIRMATION_REQUIRED = 5
MANUAL_OVERRIDE = 6
MISSED_DOSE = 7
SAFE_MODE = 8
REFILL_MODE = 9

state_names = {
    IDLE: "IDLE", REMINDER_PENDING: "REMINDER_PENDING",
    RISK_EVALUATION: "RISK_EVALUATION", OPEN_CORRECT: "OPEN_CORRECT",
    OPEN_WRONG: "OPEN_WRONG_COMPARTMENT",
    CONFIRMATION_REQUIRED: "CONFIRMATION_REQUIRED",
    MANUAL_OVERRIDE: "MANUAL_OVERRIDE", MISSED_DOSE: "MISSED_DOSE",
    SAFE_MODE: "SAFE_MODE", REFILL_MODE: "REFILL_MODE"
}

# ---------- ЧАСОВІ ВІКНА (прискорено для демо-стенду) ----------
REMINDER_WINDOW_MS    = 15000
DOUBLE_OPEN_WINDOW_MS = 8000
OVERRIDE_HOLD_MS      = 3000
SAFE_MODE_DURATION_MS = 6000
EVAL_DELAY_MS         = 500

state = IDLE
expected_slot = 0
state_start = time.ticks_ms()

taken_today = [False, False, False, False]
missed_today = [False, False, False, False]
last_open_time = [-999999, -999999, -999999, -999999]

pending_eval_slot = None
pending_eval_is_wrong = False
confirm_slot = None
override_hold_start = None
refill_active = False
safe_mode_active = False
safe_mode_start = 0

# ==========================================
# 3. ЛОГУВАННЯ ТА ІМІТАЦІЯ AI (rule-based, не справжня модель)
# ==========================================
def log_debug(message):
    print("[DEBUG {}ms] {}".format(time.ticks_ms(), message))

def send_ai_request(sequence_pattern, opened_slot_idx, time_delta_min, open_count):
    req = {
        "schema_version": "v1",
        "request": "AI_EVALUATION",
        "expected_slot": SLOT_NAMES[expected_slot],
        "opened_slot": SLOT_NAMES[opened_slot_idx],
        "timestamp_ms": time.ticks_ms(),
        "time_delta_min": time_delta_min,
        "open_count_last_10_min": open_count,
        "sequence_pattern": sequence_pattern,
        "previous_missed": missed_today[expected_slot],
        "manual_confirmed": False
    }
    log_debug(">>> REQUEST -> AI-шар >>>")
    print(json.dumps(req))

def receive_ai_response(is_wrong):
    if is_wrong:
        resp = {
            "schema_version": "v1", "response": "AI_EVALUATION",
            "ai_result": "risky", "confidence": 0.97,
            "reason": "wrong_slot", "action": "RISK_WARNING", "fallback": False
        }
    else:
        resp = {
            "schema_version": "v1", "response": "AI_EVALUATION",
            "ai_result": "uncertain", "confidence": 0.62,
            "reason": "suspected_double_dose",
            "action": "CONFIRMATION_REQUIRED", "fallback": False
        }
    log_debug("<<< RESPONSE <- AI-шар <<<")
    print(json.dumps(resp))

# ==========================================
# 4. ФІДБЕК (OLED / LED / BUZZER)
# ==========================================
def beep(freq, duration_ms):
    if freq > 0:
        buzzer.freq(freq)
        buzzer.duty(512)
    time.sleep_ms(duration_ms)
    buzzer.duty(0)

def draw_ui(line1, line2=""):
    oled.fill(0)
    oled.text(line1, 0, 16)
    if line2:
        oled.text(line2, 0, 34)
    oled.show()

def render_persistent_leds(except_idx=-1):
    for k in range(4):
        if k == except_idx:
            continue
        if taken_today[k]:
            np[k] = COL_GREEN
        elif missed_today[k]:
            np[k] = COL_AMBER
        else:
            np[k] = COL_OFF
    np.write()

# ==========================================
# 5. ПЕРЕХОДИ МІЖ СТАНАМИ
# ==========================================
def set_state(new_state):
    global state, state_start
    log_debug("STATE: {} -> {}".format(state_names.get(state), state_names.get(new_state)))
    state = new_state
    state_start = time.ticks_ms()

def start_reminder():
    global expected_slot
    render_persistent_leds(expected_slot)
    set_led(expected_slot, COL_WHITE)
    draw_ui("TIME FOR MEDS", "-> " + SLOT_NAMES[expected_slot])
    beep(600, 100); time.sleep_ms(80); beep(600, 100)
    set_state(REMINDER_PENDING)

def go_idle_after_correct():
    global expected_slot
    # ВИПРАВЛЕНО: раніше expected_slot не просувався після успішного
    # прийому (лише після MISSED_DOSE). Через це наступний виклик
    # start_reminder() перефарбовував уже прийнятий (зелений) слот
    # назад у білий "нагадування", ніби його щойно відкрили вперше.
    expected_slot = (expected_slot + 1) % 4
    render_persistent_leds(-1)
    draw_ui("READY", "")
    set_state(IDLE)

def fire_missed():
    missed_today[expected_slot] = True
    render_persistent_leds(expected_slot)
    set_led(expected_slot, COL_AMBER)
    draw_ui(SLOT_NAMES[expected_slot] + ": MISSED", "Marked as missed")
    beep(300, 300)
    set_state(MISSED_DOSE)

def advance_to_next_slot():
    global expected_slot
    expected_slot = (expected_slot + 1) % 4
    start_reminder()

def enter_risk_evaluation(slot_idx, is_wrong, sequence_pattern, open_count, time_delta_min):
    global pending_eval_slot, pending_eval_is_wrong
    pending_eval_slot = slot_idx
    pending_eval_is_wrong = is_wrong
    set_led(slot_idx, COL_EVAL)
    draw_ui("Checking...", "AI is evaluating")
    send_ai_request(sequence_pattern, slot_idx, time_delta_min, open_count)
    set_state(RISK_EVALUATION)

def resolve_risk_evaluation():
    global confirm_slot
    receive_ai_response(pending_eval_is_wrong)
    if pending_eval_is_wrong:
        set_led(pending_eval_slot, COL_RED)
        draw_ui("WRONG SLOT!", "Close " + SLOT_NAMES[pending_eval_slot] + " -> open " + SLOT_NAMES[expected_slot])
        beep(300, 120); time.sleep_ms(60); beep(300, 120)
        set_state(OPEN_WRONG)
    else:
        confirm_slot = pending_eval_slot
        set_led(pending_eval_slot, COL_YELLOW)
        draw_ui("ALREADY TAKEN", "Hold override to confirm")
        beep(500, 100); time.sleep_ms(60); beep(500, 100)
        set_state(CONFIRMATION_REQUIRED)

def resolve_manual_override():
    global confirm_slot
    taken_today[confirm_slot] = True
    set_led(confirm_slot, COL_GREEN)
    draw_ui("CONFIRMED", "Saved as user_forced_validation")
    beep(1200, 250)
    set_state(MANUAL_OVERRIDE)
    confirm_slot = None

def enter_safe_mode():
    global safe_mode_active, safe_mode_start
    if refill_active:
        log_debug("SAFE_MODE неможливо: активний REFILL_MODE")
        return
    safe_mode_active = True
    safe_mode_start = time.ticks_ms()
    set_all_leds(COL_WHITE)
    draw_ui("AI OFFLINE", "Slots unlocked manually")
    set_state(SAFE_MODE)

def exit_safe_mode():
    global safe_mode_active
    safe_mode_active = False
    log_debug("AI/мережа відновлені автоматично — без участі користувача")
    start_reminder()

def enter_refill_mode():
    global refill_active
    if safe_mode_active:
        log_debug("REFILL_MODE неможливо: активний SAFE_MODE")
        return
    refill_active = True
    for i in range(4):
        taken_today[i] = False
        missed_today[i] = False
    set_all_leds(COL_WHITE)
    draw_ui("REFILL MODE", "All slots unlocked")
    beep(800, 120); time.sleep_ms(60); beep(1000, 160)
    set_state(REFILL_MODE)

def exit_refill_mode():
    global refill_active, expected_slot
    refill_active = False
    expected_slot = 0
    log_debug("Новий день: історія попереднього дня скинута")
    start_reminder()

def handle_slot_opened(i):
    """Спільна логіка обробки відкриття слота — і для REMINDER_PENDING,
    і для IDLE."""
    global last_open_time
    now = time.ticks_ms()
    if i == expected_slot:
        last = last_open_time[i]
        delta_min = time.ticks_diff(now, last) / 60000.0
        if last != -999999 and time.ticks_diff(now, last) < DOUBLE_OPEN_WINDOW_MS:
            enter_risk_evaluation(i, False, "repeated_open_same_slot", 2, round(delta_min, 2))
        else:
            taken_today[i] = True
            set_led(i, COL_GREEN)
            draw_ui("SUCCESS!", "Dose taken: " + SLOT_NAMES[i])
            beep(1000, 200)
            log_debug("Локальний гейт: тривіальний normal-кейс, AI не викликається")
            set_state(OPEN_CORRECT)
        last_open_time[i] = now
    else:
        delta_min = time.ticks_diff(now, state_start) / 60000.0
        enter_risk_evaluation(i, True, "unexpected_slot_opened", 1, round(delta_min, 2))
        last_open_time[i] = now

# Старт системи
log_debug("System booting...")
draw_ui("SMART PILL ORG.", "Booting...")
time.sleep_ms(500)
start_reminder()

# ==========================================
# 6. ГОЛОВНИЙ ЦИКЛ
# ==========================================
while True:
    now = time.ticks_ms()
    time_in_state = time.ticks_diff(now, state_start)

    # --- Refill Mode switch ---
    refill_switch_on = (sw_refill.value() == 0)
    if refill_switch_on and not refill_active:
        enter_refill_mode()
    if not refill_switch_on and refill_active:
        exit_refill_mode()
    if refill_active:
        time.sleep_ms(50)
        continue

    # --- Fault button (GPIO0, внутрішній pull-up) ---
    if btn_fault.value() == 0 and not safe_mode_active:
        enter_safe_mode()
    if safe_mode_active:
        if time.ticks_diff(now, safe_mode_start) >= SAFE_MODE_DURATION_MS:
            exit_safe_mode()
        time.sleep_ms(50)
        continue

    opened_slots = [i for i, sw in enumerate(slot_switches) if sw.value() == 1]
    ovr_pressed = (btn_ovr.value() == 0)

    if state == RISK_EVALUATION:
        if time_in_state >= EVAL_DELAY_MS:
            resolve_risk_evaluation()
        time.sleep_ms(20)
        continue

    if state == CONFIRMATION_REQUIRED:
        if ovr_pressed and override_hold_start is None:
            override_hold_start = now
        if not ovr_pressed:
            override_hold_start = None
        if override_hold_start is not None and time.ticks_diff(now, override_hold_start) >= OVERRIDE_HOLD_MS:
            resolve_manual_override()
            override_hold_start = None

    if state == REMINDER_PENDING:
        pulse = int((math.sin(now / 200.0) + 1) * 90) + 40
        set_led(expected_slot, (pulse, pulse, pulse))

        if len(opened_slots) > 0:
            handle_slot_opened(opened_slots[0])
        elif time_in_state > REMINDER_WINDOW_MS:
            fire_missed()

    elif state == IDLE:
        if len(opened_slots) > 0:
            handle_slot_opened(opened_slots[0])

    elif state == OPEN_CORRECT:
        if time_in_state > 2000:
            go_idle_after_correct()

    elif state == OPEN_WRONG:
        if (now // 250) % 2 == 0:
            set_led(pending_eval_slot, COL_RED)
        else:
            set_led(pending_eval_slot, COL_OFF)
        if pending_eval_slot not in opened_slots:
            time.sleep_ms(150)
            log_debug("Користувач закрив помилковий слот — повернення до нагадування")
            start_reminder()

    elif state == CONFIRMATION_REQUIRED:
        if (now // 300) % 2 == 0:
            set_led(confirm_slot, COL_YELLOW)
        else:
            set_led(confirm_slot, COL_OFF)

    elif state == MANUAL_OVERRIDE:
        if time_in_state > 1500:
            go_idle_after_correct()

    elif state == MISSED_DOSE:
        if time_in_state > 2500:
            advance_to_next_slot()

    time.sleep_ms(30)
import pyttsx3
import pygame
import time
import sys
import math
import os
import threading
import queue
import pyaudio
import numpy as np

# ====================== TTS SETUP ======================
def make_engine():
    """Reinitializes the TTS engine each call — fixes the silent-after-first-message bug on Windows."""
    eng = pyttsx3.init()
    eng.setProperty('rate', 155)
    eng.setProperty('volume', 1.0)
    voices = eng.getProperty('voices')
    # eng.setProperty('voice', voices[0].id)  # ← uncomment + change index if needed
    return eng

# Print available voices once at startup for reference
_tmp = pyttsx3.init()
voices = _tmp.getProperty('voices')
print("Available voices:")
for i, v in enumerate(voices):
    print(f"  {i}: {v.name} ({v.id})")
_tmp.stop()
del _tmp

# ====================== PYGAME SETUP ======================
pygame.init()
WIDTH, HEIGHT = 1000, 650
screen = pygame.display.set_mode((WIDTH, HEIGHT))
pygame.display.set_caption("ADAM — Metroid Dread Network Station")
clock = pygame.time.Clock()

try:
    background = pygame.image.load('adam_station.png')
    background = pygame.transform.scale(background, (WIDTH, HEIGHT))
except FileNotFoundError:
    print("❌ adam_station.png not found!")
    sys.exit()

small_font = pygame.font.SysFont("consolas", 18)
DIALOGUE_RECT = pygame.Rect(50, HEIGHT - 180, WIDTH - 100, 140)

# ====================== GRID SETUP ======================
GRID_CENTER_X = 510
GRID_CENTER_Y = 260
GRID_COLS = 8
GRID_ROWS = 7
SQUARE_SIZE = 26
GRID_START_X = GRID_CENTER_X - (GRID_COLS * SQUARE_SIZE) // 2
GRID_START_Y = GRID_CENTER_Y - (GRID_ROWS * SQUARE_SIZE) // 2

# Compute which cells are "center" vs "outer"
# Center = inner 4x3 block (roughly middle third of grid)
CENTER_COL_MIN = GRID_COLS // 2 - 2
CENTER_COL_MAX = GRID_COLS // 2 + 1
CENTER_ROW_MIN = GRID_ROWS // 2 - 1
CENTER_ROW_MAX = GRID_ROWS // 2 + 1

def is_center_cell(row, col):
    return CENTER_COL_MIN <= col <= CENTER_COL_MAX and CENTER_ROW_MIN <= row <= CENTER_ROW_MAX

# ====================== AUDIO LEVEL MONITOR ======================
# Reads mic/loopback in background to get real-time RMS amplitude
audio_level = 0.0          # 0.0 – 1.0, updated by audio thread
audio_lock = threading.Lock()

def audio_monitor():
    """Continuously reads audio input and updates global audio_level."""
    global audio_level
    CHUNK = 512
    RATE = 16000
    pa = pyaudio.PyAudio()
    try:
        stream = pa.open(format=pyaudio.paInt16, channels=1, rate=RATE,
                         input=True, frames_per_buffer=CHUNK)
        while not stop_event.is_set():
            try:
                data = stream.read(CHUNK, exception_on_overflow=False)
                samples = np.frombuffer(data, dtype=np.int16).astype(np.float32)
                rms = math.sqrt(max(1.0, float(np.mean(samples ** 2))))
                # Normalize: typical speech RMS is ~500–3000
                level = min(1.0, rms / 3000.0)
                with audio_lock:
                    audio_level = level
            except Exception:
                pass
    finally:
        stream.stop_stream()
        stream.close()
        pa.terminate()

# ====================== INPUT THREAD ======================
# Runs input() in a thread so pygame never blocks
input_queue = queue.Queue()

def input_worker():
    """Reads user input without blocking the pygame main loop."""
    while not stop_event.is_set():
        try:
            # Wait for any ongoing speech to finish before showing prompt
            while speaking_event.is_set():
                time.sleep(0.05)
            line = input("You: ").strip()
            # Filter ghost inputs: ignore lines that look like shell/venv paths
            if any(kw in line for kw in ['.venv', 'activate', 'Scripts\\', '/bin/']):
                print("(ignored shell ghost input)")
                continue
            input_queue.put(line)
            # Give the main loop time to pick up the input and set speaking_event
            # before we loop back and check it again
            time.sleep(0.2)
        except (EOFError, KeyboardInterrupt):
            input_queue.put(None)  # Signal shutdown
            break

# ====================== SPEECH THREAD ======================
speech_queue = queue.Queue()
speaking_event = threading.Event()   # SET means "currently speaking"

def speech_worker():
    """Speaks responses in a background thread, reinitializing engine each time."""
    while not stop_event.is_set():
        text = speech_queue.get()
        if text is None:
            break
        print(f"[DEBUG speech_worker] Got text: {text!r}")
        speaking_event.set()
        print(f"[DEBUG speech_worker] speaking_event SET")
        try:
            eng = make_engine()
            print(f"[DEBUG speech_worker] engine created")
            eng.say(text)
            eng.runAndWait()
            eng.stop()
            print(f"[DEBUG speech_worker] runAndWait done")
        except Exception as e:
            print(f"[TTS error] {e}")
        finally:
            speaking_event.clear()
            print(f"[DEBUG speech_worker] speaking_event CLEARED")

# ====================== GLOBALS ======================
speaking = False   # Mirror of speaking_event, read each frame by render loop
current_text = ""
stop_event = threading.Event()

# Start background threads
threading.Thread(target=input_worker, daemon=True).start()
threading.Thread(target=speech_worker, daemon=True).start()
threading.Thread(target=audio_monitor, daemon=True).start()

print("\nADAM is online! Type messages below. Type 'quit' to exit.\n")

# ====================== MAIN LOOP ======================
running = True
while running:
    for event in pygame.event.get():
        if event.type == pygame.QUIT:
            stop_event.set()
            speech_queue.put(None)
            pygame.quit()
            sys.exit()

    # Draw background
    screen.blit(background, (0, 0))

    # Sync speaking flag from the thread-safe Event
    speaking = speaking_event.is_set()

    # Get current audio level (thread-safe)
    with audio_lock:
        cur_level = audio_level

    # Pulse animation when speaking
    pulse = 0.6 + 0.4 * math.sin(time.time() * 8) if speaking else 0.25

    for row in range(GRID_ROWS):
        for col in range(GRID_COLS):
            x = GRID_START_X + col * SQUARE_SIZE
            y = GRID_START_Y + row * SQUARE_SIZE

            if is_center_cell(row, col) and speaking:
                # Center cells react to live audio decibel level
                brightness = int(80 + 175 * cur_level)
                brightness = max(80, min(255, brightness))
                blue = min(255, int(brightness * 1.2))
                color = (0, brightness, blue)
                outline = (0, 255, 255)
            else:
                # Outer cells use slow constant pulse (unchanged when speaking)
                intensity = 0.25  # always dim — only center reacts
                brightness = int(90 + 165 * intensity)
                brightness = max(80, min(255, brightness))
                blue = min(255, int(brightness * 1.12))
                color = (0, brightness, blue)
                outline = (0, 180, 180)

            pygame.draw.rect(screen, color, (x, y, SQUARE_SIZE - 3, SQUARE_SIZE - 3))
            pygame.draw.rect(screen, outline, (x, y, SQUARE_SIZE - 3, SQUARE_SIZE - 3), 2)

    # Glow effect while speaking
    if speaking:
        glow = pygame.Surface((380, 380), pygame.SRCALPHA)
        glow_alpha = int(40 + 60 * cur_level)
        pygame.draw.circle(glow, (0, 255, 255, glow_alpha), (190, 190), 170)
        screen.blit(glow, (GRID_CENTER_X - 190, GRID_CENTER_Y - 170))

    # Dialogue box
    pygame.draw.rect(screen, (0, 0, 0, 180), DIALOGUE_RECT)
    pygame.draw.rect(screen, (0, 255, 200), DIALOGUE_RECT, 4)
    label = small_font.render("ADAM", True, (0, 255, 200))
    screen.blit(label, (DIALOGUE_RECT.left + 20, DIALOGUE_RECT.top + 15))

    if current_text:
        words = current_text.split()
        lines, line = [], ""
        for word in words:
            test = line + word + " "
            if small_font.size(test)[0] < DIALOGUE_RECT.width - 50:
                line = test
            else:
                lines.append(line)
                line = word + " "
        lines.append(line)
        for i, ln in enumerate(lines):
            txt = small_font.render(ln.strip(), True, (220, 255, 255))
            screen.blit(txt, (DIALOGUE_RECT.left + 25, DIALOGUE_RECT.top + 55 + i * 32))

    pygame.display.flip()
    clock.tick(60)

    # ====================== CHECK FOR INPUT ======================
    # Only accept new input once speech is fully finished
    if speaking_event.is_set():
        continue
    try:
        user_input = input_queue.get_nowait()
    except queue.Empty:
        continue

    if user_input is None:
        break

    if not user_input:
        continue

    if user_input.lower() in ['quit', 'exit', 'bye', 'goodbye']:
        current_text = "Any objections?"
        print("ADAM:", current_text)
        speech_queue.put(current_text)
        speaking_event.wait()          # block until speech starts
        while speaking_event.is_set(): # then wait until it finishes
            time.sleep(0.05)
        break

    response = f"Analyzing query: {user_input}. That is within expected parameters."
    print("ADAM:", response)
    current_text = response
    print(f"[DEBUG] Putting to speech_queue. speaking_event={speaking_event.is_set()}")
    speech_queue.put(response)
    print(f"[DEBUG] Put done. speaking_event={speaking_event.is_set()}")

stop_event.set()
speech_queue.put(None)
pygame.quit()
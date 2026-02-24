import pyttsx3
import pyaudio
import numpy as np
import time
import threading
import queue
import math

stop_event     = threading.Event()
speech_queue   = queue.Queue()
speaking_event = threading.Event()
_tts_ready     = threading.Event()

# Toggle this to test with vs without audio monitor
ENABLE_AUDIO_MONITOR = True

audio_level = 0.0
audio_lock  = threading.Lock()

def audio_monitor():
    global audio_level
    CHUNK = 512
    RATE  = 16000
    pa = pyaudio.PyAudio()
    try:
        stream = pa.open(format=pyaudio.paInt16, channels=1, rate=RATE,
                         input=True, frames_per_buffer=CHUNK)
        print("[DEBUG] audio_monitor stream opened")
        while not stop_event.is_set():
            try:
                data    = stream.read(CHUNK, exception_on_overflow=False)
                samples = np.frombuffer(data, dtype=np.int16).astype(np.float32)
                rms     = math.sqrt(max(1.0, float(np.mean(samples ** 2))))
                with audio_lock:
                    audio_level = min(1.0, rms / 3000.0)
            except Exception:
                pass
    finally:
        stream.stop_stream()
        stream.close()
        pa.terminate()
        print("[DEBUG] audio_monitor stream closed")

def tts_thread_main():
    engine = pyttsx3.init()
    engine.setProperty('rate', 155)
    engine.setProperty('volume', 1.0)
    _tts_ready.set()

    call_count = 0
    while not stop_event.is_set():
        try:
            text = speech_queue.get(timeout=0.1)
        except queue.Empty:
            continue
        if text is None:
            break

        call_count += 1
        print(f"\n[DEBUG] === Speech call #{call_count} (audio_monitor={'ON' if ENABLE_AUDIO_MONITOR else 'OFF'}) ===")
        speaking_event.set()
        try:
            engine.say(text)
            engine.runAndWait()
            print(f"[DEBUG] completed ok")
        except Exception as e:
            print(f"[DEBUG] EXCEPTION: {type(e).__name__}: {e}")
        finally:
            speaking_event.clear()

if ENABLE_AUDIO_MONITOR:
    threading.Thread(target=audio_monitor, daemon=True).start()
    time.sleep(0.5)  # let stream open first

threading.Thread(target=tts_thread_main, daemon=True).start()
_tts_ready.wait()

print(f"\naudio_monitor is {'ON' if ENABLE_AUDIO_MONITOR else 'OFF'}")
print("Type messages (or 'quit'). Did you HEAR each one?\n")

while True:
    while speaking_event.is_set():
        time.sleep(0.05)
    line = input("You: ").strip()
    if line.lower() in ['quit', 'exit']:
        break
    if not line:
        continue
    if any(kw in line for kw in ['.venv', 'activate', 'Scripts\\', '/bin/']):
        print("(ignored ghost input)")
        continue
    speech_queue.put(line)
    time.sleep(0.2)

stop_event.set()
speech_queue.put(None)
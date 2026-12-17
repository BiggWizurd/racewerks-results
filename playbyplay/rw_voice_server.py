"""Chatterbox voices for Merlin (Derek) and Arthur (Ryan): a small local voice server.

Runs with the Chatterbox Python (RaceWerksVoiceLab venv), loads the model on
the GPU once, then makes each call Merlin sends it. Merlin (rw_caster.py)
uses it automatically whenever this window is open, and goes back to his
Azure voice if it isn't.

    <venv python> rw_voice_server.py

Voices are 10-20 second WAV samples in the "voices" folder next to this
file. "Merlin.wav" = Merlin (Derek), "Arthur.wav" = Arthur (Ryan). Only listens on this PC.
"""
import json
import os
import sys
import threading
import time
import wave
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
VOICES = os.path.join(HERE, "voices")
PORT = 5150
EXAGGERATION, CFG = 1.1, 0.3       # Ron's pick: E settings ("max hype")
TEMPERATURE = 0.8                  # lower = steadier takes, fewer glitches
# Two moods: lines ending in "!" are big moments, the rest are routine.
MOODS = {"excited": (EXAGGERATION, CFG), "calm": (0.6, 0.5)}

model = None
conds = {}                          # voice name -> prepared voice
gpu = threading.Lock()


def load():
    global model
    import torch
    from chatterbox.tts import ChatterboxTTS
    dev = "cuda" if torch.cuda.is_available() else "cpu"
    print(f"Loading Chatterbox on {dev} ...")
    model = ChatterboxTTS.from_pretrained(device=dev)
    for f in sorted(os.listdir(VOICES)):
        if f.lower().endswith(".wav"):
            name = os.path.splitext(f)[0]
            model.prepare_conditionals(os.path.join(VOICES, f),
                                       exaggeration=EXAGGERATION)
            conds[name.lower()] = model.conds
            print(f"  voice ready: {name}")
    if not conds:
        sys.exit(f"No voice samples (.wav) found in {VOICES}")


def make_wav(text, voice, mood=None, ex=None, cfg=None, temp=None):
    import io
    import torch
    with gpu:
        model.conds = conds.get(voice.lower()) or next(iter(conds.values()))
        t0 = time.time()
        m_ex, m_cfg = MOODS.get(mood or ("excited" if text.rstrip().endswith("!")
                                          else "calm"), MOODS["excited"])
        ex = m_ex if ex is None else float(ex)
        cfg = m_cfg if cfg is None else float(cfg)
        temp = TEMPERATURE if temp is None else float(temp)
        wav = model.generate(text, exaggeration=ex, cfg_weight=cfg,
                             temperature=temp)
        took = time.time() - t0
    pcm = (wav.squeeze().clamp(-1, 1) * 32767).to(torch.int16).cpu().numpy()
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(model.sr)
        w.writeframes(pcm.tobytes())
    secs = wav.shape[-1] / model.sr
    print(f"  {took:4.1f}s to make {secs:4.1f}s  [{voice} ex {ex} cfg {cfg}] {text[:60]}")
    return buf.getvalue()


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_GET(self):                      # /ping: is the voice up?
        self._send(200, json.dumps({"voices": sorted(conds)}).encode(),
                   "application/json")

    def do_POST(self):                     # /speak {"text", "voice"} -> WAV
        try:
            n = int(self.headers.get("Content-Length", 0))
            req = json.loads(self.rfile.read(n) or b"{}")
            data = make_wav(req["text"], req.get("voice", "Merlin"),
                            req.get("mood"), req.get("exaggeration"),
                            req.get("cfg"), req.get("temperature"))
            self._send(200, data, "audio/wav")
        except Exception as e:
            print(f"  (couldn't make that line: {e})")
            self._send(500, str(e).encode(), "text/plain")

    def _send(self, code, body, kind):
        self.send_response(code)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def main():
    load()
    make_wav("Testing.", next(iter(conds)))       # warm up the GPU
    print(f"\nChatterbox voices are ON. Leave this window open; Merlin and Arthur will use them."
          f"\nClose this window to put them back on their Azure voices.\n")
    ThreadingHTTPServer(("127.0.0.1", PORT), Handler).serve_forever()


if __name__ == "__main__":
    main()

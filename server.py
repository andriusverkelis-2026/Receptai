# Receptai – vaizdo įrašų ištraukimo serveris (yt-dlp + ffmpeg + whisper)
import sys, os, json, base64, tempfile, subprocess, shutil, threading
from flask import Flask, request, jsonify

BASE = os.path.dirname(os.path.abspath(__file__))
TOKEN = open(os.path.join(BASE, "token.txt")).read().strip()
COOKIES = os.path.join(BASE, "cookies.txt")          # nebūtina; FB/IG slapukai, jei prireiks
WHISPER_MODEL = os.environ.get("WHISPER_MODEL", "small")

app = Flask(__name__)
_model = None
_lock = threading.Lock()

def whisper():
    global _model
    with _lock:
        if _model is None:
            from faster_whisper import WhisperModel
            _model = WhisperModel(WHISPER_MODEL, device="cpu", compute_type="int8")
    return _model

@app.after_request
def cors(r):
    r.headers["Access-Control-Allow-Origin"] = "*"
    r.headers["Access-Control-Allow-Headers"] = "Content-Type, X-Token"
    r.headers["Access-Control-Allow-Methods"] = "POST, GET, OPTIONS"
    return r

@app.route("/", methods=["GET"])
def home():
    return "Receptai server OK"

@app.route("/extract", methods=["POST", "OPTIONS"])
def extract():
    if request.method == "OPTIONS":
        return "", 204
    if request.headers.get("X-Token") != TOKEN:
        return jsonify(error="Neteisingas serverio raktas"), 401
    url = (request.get_json(silent=True) or {}).get("url", "").strip()
    if not url:
        return jsonify(error="Trūksta nuorodos"), 400

    tmp = tempfile.mkdtemp(prefix="reel_")
    try:
        out = os.path.join(tmp, "video.%(ext)s")
        cmd = [sys.executable, "-m", "yt_dlp", "--no-playlist", "-f", "bv*[height<=720]+ba/b[height<=720]/b",
               "--merge-output-format", "mp4", "--write-info-json", "-o", out, url]
        if os.path.exists(COOKIES):
            cmd[1:1] = ["--cookies", COOKIES]
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=300)
        if p.returncode != 0:
            return jsonify(error="Parsisiųsti nepavyko: " + p.stderr.strip()[-400:]), 502

        info_path = next((os.path.join(tmp, f) for f in os.listdir(tmp) if f.endswith(".info.json")), None)
        info = json.load(open(info_path)) if info_path else {}
        video = next((os.path.join(tmp, f) for f in os.listdir(tmp) if f.startswith("video.") and not f.endswith(".json")), None)
        if not video:
            return jsonify(error="Vaizdo įrašo failas nerastas"), 502

        duration = float(info.get("duration") or 0)
        if not duration:
            pr = subprocess.run(["ffprobe", "-v", "quiet", "-show_entries", "format=duration", "-of", "csv=p=0", video],
                                capture_output=True, text=True)
            duration = float(pr.stdout.strip() or 30)

        # 3 stop kadrai: 15 %, 50 %, 85 %
        frames = []
        for frac in (0.15, 0.5, 0.85):
            jpg = os.path.join(tmp, f"f{int(frac*100)}.jpg")
            subprocess.run(["ffmpeg", "-y", "-v", "quiet", "-ss", f"{duration*frac:.2f}", "-i", video,
                            "-frames:v", "1", "-vf", "scale='min(900,iw)':-2", "-q:v", "4", jpg], timeout=60)
            if os.path.exists(jpg):
                frames.append("data:image/jpeg;base64," + base64.b64encode(open(jpg, "rb").read()).decode())

        # garsas -> tekstas
        transcript, lang = "", ""
        try:
            wav = os.path.join(tmp, "a.wav")
            subprocess.run(["ffmpeg", "-y", "-v", "quiet", "-i", video, "-vn", "-ac", "1", "-ar", "16000", wav], timeout=120)
            if os.path.exists(wav) and os.path.getsize(wav) > 20000:
                segs, meta = whisper().transcribe(wav, vad_filter=True, beam_size=3)
                transcript = " ".join(s.text.strip() for s in segs).strip()
                lang = meta.language or ""
        except Exception as e:
            transcript = ""

        return jsonify(
            title=info.get("title") or "",
            description=info.get("description") or "",
            uploader=info.get("uploader") or info.get("channel") or "",
            duration=duration,
            transcript=transcript,
            language=lang,
            frames=frames,
        )
    except subprocess.TimeoutExpired:
        return jsonify(error="Per ilgai užtruko (limitas 5 min)"), 504
    except Exception as e:
        return jsonify(error=str(e)), 500
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

if __name__ == "__main__":
    from waitress import serve
    serve(app, host="127.0.0.1", port=8090, threads=2, channel_timeout=600)

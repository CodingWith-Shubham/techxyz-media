"""Records voice-overs with Gemini TTS. Reads the Voice tab of the queue sheet and saves voice/<id>.wav in this repo.
Results and errors are written to voice/status.json. The API key stays in GitHub Secrets."""
import base64, csv, io, json, os, re, sys, time
from urllib import error, request

E = os.environ
SHEET = E.get("SHEET_URL") or f"https://docs.google.com/spreadsheets/d/{E['SHEET_ID']}/export?format=csv&gid=777"
TTS = E.get("TTS_API", "https://generativelanguage.googleapis.com/v1beta/models/") + E.get("MODEL", "gemini-3.8-flash-tts") + ":generateContent"
GH = E.get("GH_API", "https://api.github.com") + "/repos/" + E["GITHUB_REPOSITORY"] + "/contents/voice/"
KEY = E.get("GEMINI_API_KEY", "").strip()

def call(url, data=None, headers=None, method=None):
  req = request.Request(url, json.dumps(data).encode() if data else None, {"Content-Type": "application/json", "User-Agent": "techxyz-voice", **(headers or {})}, method=method)
  with request.urlopen(req, timeout=240) as r:
    return r.read()

def why(e):
  try:
    text = json.loads(e.read())["error"]["message"]
  except Exception:
    text = str(e.reason)
  return f"{e.code}: {text[:240]}".replace(KEY or "\0", "***")

def repo(name, content=None, message=None):
  auth = {"Authorization": "Bearer " + E["GH_TOKEN"]}
  try:
    old = json.loads(call(GH + name, headers=auth))
  except error.HTTPError as e:
    if e.code != 404:
      raise
    old = None
  if content is None:
    return old
  body = {"message": message, "content": base64.b64encode(content).decode(), **({"sha": old["sha"]} if old else {})}
  call(GH + name, body, auth, "PUT")

def record(row):
  part = {"text": row["text"]}
  if row.get("style"):
    part["speech_metadata"] = {"style": row["style"]}
  body = {"contents": [{"role": "user", "parts": [part]}],
      "generationConfig": {"responseModalities": ["AUDIO"], "speechConfig": {"voiceConfig": {"voice": row.get("voice") or "Puck"}}}}
  out = json.loads(call(TTS, body, {"x-goog-api-key": KEY}))
  wav = base64.b64decode(out["candidates"][0]["content"]["parts"][0]["inlineData"]["data"])
  if wav[:4] != b"RIFF":
    raise ValueError("the reply was not a WAV file")
  return wav

def main():
  if not KEY:
    return print("The secret GEMINI_API_KEY is not set yet.")
  text = call(SHEET).decode("utf-8-sig")
  if text.lstrip().startswith("<"):
    sys.exit("The Voice tab is not readable. Is the queue folder shared by link?")
  old = repo("status.json")
  status = json.loads(base64.b64decode(old["content"])) if old else {}
  before, made = json.dumps(status), 0
  for row in csv.DictReader(io.StringIO(text)):
    k = (row.get("id") or "").strip()
    if not re.fullmatch(r"[a-z0-9-]{3,60}", k) or not row.get("text") or status.get(k, {}).get("ok") or status.get(k, {}).get("tries", 0) >= 5 or made >= 6:
      continue
    made += 1
    try:
      wav = record(row)
      repo(k + ".wav", wav, "voice: " + k)
      status[k] = {"ok": True, "voice": row.get("voice"), "seconds": round((len(wav) - 44) / 48000, 1)}
    except error.HTTPError as e:
      status[k] = {"ok": False, "error": why(e), "tries": status.get(k, {}).get("tries", 0) + (e.code != 429)}
    except (KeyError, IndexError, ValueError) as e:
      status[k] = {"ok": False, "error": f"no audio came back ({type(e).__name__})", "tries": status.get(k, {}).get("tries", 0) + 1}
    print(k, status[k])
    time.sleep(float(E.get("PAUSE", "12")))
  if json.dumps(status) != before:
    repo("status.json", json.dumps(status, indent=1, ensure_ascii=False).encode(), "voice status")
  if not made:
    print("Nothing to record.")

main()

"""Diagnose Gemini setup and tell you what to put in .env:  python check_gemini.py

1. Checks the API key works.
2. Tries the Live API (true real-time) with several models and API versions.
3. Tries the fallback mode (short chunks through normal requests).
"""
import asyncio
import os

from dotenv import load_dotenv
from google import genai
from google.genai import types

load_dotenv()
key = os.getenv("GEMINI_API_KEY", "").strip()
live_model = os.getenv("GEMINI_MODEL", "gemini-3.5-transcribe-live").strip()
chunk_model = os.getenv("GEMINI_CHUNK_MODEL", "gemini-3.5-flash").strip()

print(f"Key loaded: {'yes' if key else 'NO'}  (length {len(key)})")
if not key:
    raise SystemExit("Put GEMINI_API_KEY=... in .env first.")

client = genai.Client(api_key=key)

print("\n[1] Testing the key...")
try:
    models = [m.name.removeprefix("models/") for m in client.models.list()]
    print(f"  OK: key works, {len(models)} models visible")
except Exception as e:
    raise SystemExit(f"  FAILED: {e}")

interesting = [m for m in models if any(w in m for w in ("live", "audio", "transcribe"))]
print("  Live/audio-looking models on your key:", ", ".join(interesting) or "(none)")


async def try_live(name, version):
    c = genai.Client(api_key=key, http_options=types.HttpOptions(api_version=version))
    modality = types.Modality.TEXT if "transcribe" in name else types.Modality.AUDIO
    config = types.LiveConnectConfig(
        response_modalities=[modality],
        input_audio_transcription=types.AudioTranscriptionConfig(),
    )
    async def _open():
        async with c.aio.live.connect(model=name, config=config):
            return True
    return await asyncio.wait_for(_open(), timeout=15)


print("\n[2] Trying the Live API (true real-time)...")
candidates = [live_model] + interesting + [
    "gemini-4-live",
    "gemini-3.1-flash-live-preview",
    "gemini-live-2.5-flash-preview",
    "gemini-2.5-flash-native-audio-preview-09-2025",
]
seen, live_ok = set(), None
for name in candidates:
    if name in seen:
        continue
    seen.add(name)
    for version in ("v1beta", "v1alpha"):
        try:
            asyncio.run(try_live(name, version))
            print(f"  OK   {name} ({version})")
            live_ok = (name, version)
            break
        except Exception as e:
            print(f"  fail {name} ({version}): {str(e)[:80]}")
    if live_ok:
        break

print("\n[3] Trying the fallback mode (normal requests)...")
chunk_ok = None
for name in [chunk_model] + [m for m in models if "flash" in m and "live" not in m and "image" not in m]:
    try:
        r = client.models.generate_content(model=name, contents="Reply with just: OK")
        print(f"  OK   {name} -> {(r.text or '').strip()[:20]}")
        chunk_ok = name
        break
    except Exception as e:
        print(f"  fail {name}: {str(e)[:80]}")

print("\n================ RESULT ================")
if live_ok:
    name, version = live_ok
    print("Real-time Live API works. Put these lines in .env:")
    print(f"  STT_PROVIDER=gemini\n  GEMINI_MODEL={name}")
    if version != "v1beta":
        print(f"  GEMINI_API_VERSION={version}")
elif chunk_ok:
    print("Live API is not available for this key, but the fallback works.")
    print("Put these lines in .env:")
    print(f"  STT_PROVIDER=gemini-chunked\n  GEMINI_CHUNK_MODEL={chunk_ok}")
else:
    print("Neither mode worked. Send a photo of this output.")

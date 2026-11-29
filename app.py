# IT2025C Week 10 - Retrieve, Then Ask. The whole app is in this one file, design included. Help: end of file.
# Web app:   python3 app.py              then open http://127.0.0.1:5001
# Terminal:  python3 app.py terminal     prints the matching chunks, asks, saves chunks.txt and answer.txt
# Needs:     python3 -m pip install flask requests pypdf python-docx

import io
import os
import re
import sys
from flask import Flask, jsonify, render_template_string, request, send_from_directory
import requests

# ---------- 1. Settings: the lines you change ----------
FILE_NAME = "TEMPLATE_it_support_handbook.pdf"   # terminal only. In the web app, you upload the file.
QUESTION = "How long can I keep a loaner laptop?"   # terminal only. In the web app, you type it.
CHUNK_SIZE = 70               # words per chunk. Lab 10: try 40 or 120.
TOP = 3                       # how many matching chunks are shown on the answer page
QUERY_STOP_WORDS = {
    "a", "about", "above", "after", "again", "against", "all", "am", "an",
    "and", "any", "are", "as", "at", "be", "because", "been", "before",
    "being", "below", "between", "both", "but", "by", "can", "could", "did",
    "do", "does", "doing", "down", "during", "each", "few", "for", "from",
    "further", "give", "had", "has", "have", "having", "he", "her", "here",
    "hers", "herself", "him", "himself", "his", "how", "i", "if", "in",
    "into", "is", "it", "its", "itself", "just", "list", "me", "my",
    "myself", "of", "off", "on", "once", "or", "our", "ours",
    "ourselves", "out", "over", "own", "please", "she", "should", "some",
    "such", "tell", "than", "that", "the", "their", "theirs", "them",
    "themselves", "then", "there", "these", "they", "this", "those",
    "through", "to", "too", "under", "until", "up", "very", "was", "we",
    "were", "what", "when", "where", "which", "while", "who", "whom",
    "whose", "why", "with", "would", "you", "your", "yours", "yourself",
    "yourselves",
}
SHORT_QUERY_TERMS = {"no", "not", "nor", "pop", "tre", "180", "360", "5-0", "50-50"}

url = "https://apim-azr-ue2-bgpt-prd-ucin.azure-api.net/openai/deployments/gpt-5.4-ptu/chat/completions?api-version=2024-10-21"
NO_ANSWER = "The file does not answer this question."   # one fixed sentence, so a script can spot it later
instructions = (
    "Use a compact shop-note format based on the files below. Start with 'Quick take:' and give the direct answer in one sentence, then add 'From the file:' with one or two sentences grounded in relevant details. Keep it practical and do not invent missing information.\n"
    "Only if none of the files contains information related to the question, reply with exactly this sentence: " + NO_ANSWER
)


def require_api_key():
    api_key = os.environ.get("BEARCAT_KEY")
    if not api_key:
        raise RuntimeError("BEARCAT_KEY is not set. Configure it in your environment before asking questions.")
    return api_key


# ---------- 2. Read: any file -> text (Week 9) ----------
def read_any(filename, data):
    """data is the raw bytes of the file. Return the text inside it."""
    name = filename.lower()
    if name.endswith(".pdf"):
        from pypdf import PdfReader
        reader = PdfReader(io.BytesIO(data))       # treat the bytes as a file
        text = ""
        for page in reader.pages:
            text = text + page.extract_text() + "\n"
        return text
    if name.endswith(".docx"):
        import docx
        document = docx.Document(io.BytesIO(data))
        text = ""
        for paragraph in document.paragraphs:
            text = text + paragraph.text + "\n"
        return text
    return data.decode("utf-8", errors="replace")  # .txt .csv .md: the bytes already are text


# ---------- 3. Retrieve: keep the chunks that match the question (new this week) ----------
def split_into_chunks(text, size=CHUNK_SIZE):
    """Cut the text into windows of `size` words. Each chunk gets an ID: C01, C02, ..."""
    words = text.split()
    chunks = []
    start = 0
    while start < len(words):
        chunk_words = words[start:start + size]
        chunk_id = "C" + str(len(chunks) + 1).zfill(2)          # C01, C02, ...
        chunks.append({"id": chunk_id, "text": " ".join(chunk_words)})
        start = start + size
    return chunks


def score(chunk_text, question):
    """Count meaningful query terms found in the chunk, including short trick names."""
    chunk_lower = chunk_text.casefold()
    chunk_terms = set(re.findall(r"[a-z0-9]+(?:-[a-z0-9]+)*", chunk_lower))
    points = 0
    for word in set(re.findall(r"[a-z0-9]+(?:-[a-z0-9]+)*", question.casefold())):
        if word in QUERY_STOP_WORDS or (len(word) < 4 and word not in SHORT_QUERY_TERMS):
            continue
        if word in SHORT_QUERY_TERMS:
            matched = word in chunk_terms
        else:
            variants = {word}
            if word.endswith("s") and len(word) > 4:
                variants.add(word[:-1])
            elif len(word) >= 4:
                variants.add(word + "s")
            matched = any(variant in chunk_lower for variant in variants)
        if matched:
            points += 1
    return points


def retrieve(text, question, top=TOP):
    """Return the `top` chunks with the most words in common with the question."""
    chunks = split_into_chunks(text)
    for chunk in chunks:
        chunk["score"] = score(chunk["text"], question)
    ranked = sorted(chunks, key=lambda chunk: chunk["score"], reverse=True)
    return ranked[:top]


# ---------- 4. Ask: send the WHOLE text of every file and the question to GPT-5.4 (like Week 9) ----------
def ask_files(file_texts, prompt):
    """file_texts is a list of (file name, text). The model reads all of it, not just the chunks."""
    api_key = require_api_key()
    context = ""
    for name, text in file_texts:
        context = context + "File: " + name + "\n" + text + "\n\n"
    payload = {
        "model": "gpt-5.4-ptu",
        "messages": [{"role": "system", "content": instructions}, {"role": "user", "content": "Files:\n" + context + "Question: " + prompt}],
        "max_completion_tokens": 2000
    }
    response = requests.post(url, headers={"api-key": api_key}, json=payload)
    data = response.json() if "json" in response.headers.get("Content-Type", "") else {}   # some errors are not JSON
    if "choices" not in data:
        return "The API said no (status " + str(response.status_code) + "): " + (str(data) if data else response.text[:300])
    return data["choices"][0]["message"]["content"]


# ---------- 5. The web app (Week 9's routes; /ask now takes one or more files; the pages are in Part 7) ----------
app = Flask(__name__)


@app.route("/Skating.png")
def skating_button_image():
  return send_from_directory(app.root_path, "Skating.png")


@app.route("/skate_pop_1.wav")
def first_button_sound():
    return send_from_directory(app.root_path, "skate_pop_1.wav")


@app.route("/skate_pop_2.wav")
def second_button_sound():
    return send_from_directory(app.root_path, "skate_pop_2.wav")


@app.route("/skate_wheel_tick.wav")
def subtle_wheel_tick_sound():
    return send_from_directory(app.root_path, "skate_wheel_tick.wav")


@app.route("/about")
def about():
    return render_template_string(ABOUT_PAGE)


@app.route("/upload")
def upload():
    return render_template_string(UPLOAD_PAGE)


@app.route("/")
def index():
    return render_template_string(INDEX_PAGE)


@app.route("/health")
def health():
    return jsonify({"status": "ok", "message": "Grind Guide is running."})


@app.route("/ask", methods=["POST"])
def ask():
    prompt = request.form.get("prompt", "").strip()
    uploads = [u for u in request.files.getlist("file") if u.filename != ""]   # one or more files
    if prompt == "" or uploads == []:
        return render_template_string(RESULT_PAGE, files=[], prompt=prompt, chunks=[],
                                      answer="Choose at least one file and type a question first.")
    try:
        require_api_key()
    except RuntimeError as error:
        return render_template_string(RESULT_PAGE, files=[], prompt=prompt, chunks=[],
                                      answer=str(error)), 503
    found, file_texts = [], []
    for upload in uploads:                                    # every file: read it, then retrieve from it
        file_text = read_any(upload.filename, upload.read())  # 2. bytes -> text
        file_texts.append((upload.filename, file_text))         # the whole text goes to the model
        for chunk in retrieve(file_text, prompt):            # 3. this file's best chunks, shown on the page
            chunk["file"] = upload.filename
            found.append(chunk)
    words = sum(len(text.split()) for name, text in file_texts)           # for the summary line
    total = sum(len(split_into_chunks(text)) for name, text in file_texts)
    chunks = sorted(found, key=lambda chunk: chunk["score"], reverse=True)[:TOP]   # the best 3 of all files
    answer = ask_files(file_texts, prompt)                   # 4. the model reads every file
    return render_template_string(RESULT_PAGE, files=[u.filename for u in uploads], prompt=prompt,
                                  chunks=chunks, answer=answer, words=words, total=total)


# ---------- 6. The terminal version: same steps, no browser ----------
def run_in_terminal():
    with open(FILE_NAME, "rb") as file:
        text = read_any(FILE_NAME, file.read())                          # 2. bytes -> text
    print("File:", FILE_NAME, "  Words:", len(text.split()), "  Chunks:", len(split_into_chunks(text)))
    print("Question:", QUESTION)
    chunks = retrieve(text, QUESTION)                                     # 3. the chunks that matter
    for chunk in chunks:
        print(chunk["id"], "score", chunk["score"], ":", chunk["text"][:80] + "...")
    with open("chunks.txt", "w", encoding="utf-8") as file:              # save the matching chunks, so you can check the answer
        for chunk in chunks:
            file.write(chunk["id"] + ": " + chunk["text"] + "\n")
    try:
        require_api_key()
    except RuntimeError as error:
        print(str(error) + " chunks.txt is saved, but no request was sent.")
        return
    answer = ask_files([(FILE_NAME, text)], QUESTION)                    # 4. the model reads the whole file
    print("Answer:", answer)
    with open("answer.txt", "w", encoding="utf-8") as file:
        file.write(answer)
    print("Saved chunks.txt and answer.txt. Check the answer against chunks.txt.")


# ---------- 7. The page: how it looks (STYLE) and what it shows (two pages) ----------
# Live coding happens here: change STYLE or a page, save, and refresh the browser.
# Never paste credentials into source code or share them with the chatbot.

STYLE = """

:root {
  --brand: #3D8A60;      /* your project's color: header, button, score labels */
  --page: #1A1B19;       /* near-black concrete page background */
  --text: #F2F1EB;       /* text over the dark page */
  --muted: #D2D1C9;      /* small text over the dark page */
}

/* Step 1. One readable column in the middle of the page */
body {
  font-family: Arial, sans-serif;
  color: var(--text);
  background-color: var(--page);
  background-image:
    radial-gradient(circle at 20% 30%, rgba(255, 255, 255, 0.06) 0 1px, transparent 1.7px),
    radial-gradient(circle at 70% 65%, rgba(0, 0, 0, 0.2) 0 1px, transparent 1.8px),
    repeating-linear-gradient(0deg, rgba(255, 255, 255, 0.015) 0 1px, transparent 1px 4px);
  background-size: 17px 19px, 23px 27px, auto;
  max-width: 760px;
  margin: 0 auto;
  padding: 0 16px 40px;
  line-height: 1.5;
}

/* Step 2. A header bar: the biggest thing on the page says what the app is */
.header {
  position: relative;
  isolation: isolate;
  overflow: hidden;
  background: var(--brand);
  color: white;
  padding: 20px 24px;
  border: 1px solid rgba(0, 0, 0, 0.3);
  border-top: 0;
  border-radius: 0 0 5px 12px;
  margin-bottom: 24px;
  box-shadow: 4px 4px 0 rgba(0, 0, 0, 0.16);
}
.header::after {
  content: "";
  position: absolute;
  z-index: -1;
  inset: 0;
  pointer-events: none;
  opacity: 0.22;
  background-image:
    radial-gradient(circle at 18% 24%, rgba(255, 255, 255, 0.22) 0 1px, transparent 1.8px),
    radial-gradient(circle at 72% 68%, rgba(0, 0, 0, 0.34) 0 1px, transparent 2px),
    repeating-linear-gradient(166deg, transparent 0 18px, rgba(0, 0, 0, 0.7) 19px, transparent 20px 37px);
  background-size: 13px 15px, 19px 17px, auto;
}
.header-nav { display: flex; justify-content: flex-end; margin-bottom: 10px; }
.header-link {
  display: inline-block;
  padding: 5px 12px;
  color: white;
  background: rgba(0, 0, 0, 0.24);
  border: 1px solid rgba(255, 255, 255, 0.55);
  border-radius: 3px 8px 4px 7px;
  box-shadow: 2px 2px 0 rgba(0, 0, 0, 0.2);
  font-weight: bold;
  text-decoration: none;
}
.header-link:hover { background: rgba(0, 0, 0, 0.4); }
.header-link:focus-visible { outline: 2px solid white; outline-offset: 3px; }
.brand-lockup { display: flex; align-items: center; gap: 14px; }
.brand-mark {
  width: 52px;
  height: 52px;
  flex: 0 0 auto;
  object-fit: contain;
  background: white;
  padding: 3px;
  border: 2px dashed rgba(0, 0, 0, 0.45);
  border-radius: 3px 8px 4px 7px;
  box-shadow: 3px 3px 0 rgba(0, 0, 0, 0.22);
  transform: rotate(-3deg);
}
.header h1 { margin: 0 0 4px; text-shadow: 2px 2px 0 rgba(0, 0, 0, 0.28); }
.header p { margin: 0; }

/* Step 3. Cards: a white box groups things that belong together */
.card {
  background: white;
  color: #000000;
  border: 1px solid rgba(0, 0, 0, 0.18);
  border-radius: 4px 12px 5px 10px;
  padding: 20px 24px;
  margin-bottom: 24px;
  box-shadow: 3px 3px 0 rgba(0, 0, 0, 0.12), inset 0 0 0 1px rgba(0, 0, 0, 0.025);
}
label { display: block; font-weight: bold; margin: 12px 0 6px; }
input, textarea { width: 100%; box-sizing: border-box; font: inherit; padding: 8px; }
button, .button {
  display: inline-block;
  margin-top: 16px;
  background: var(--brand);
  color: white;
  border: none;
  border-radius: 3px 8px 4px 7px;
  padding: 10px 20px;
  font: inherit;
  font-weight: bold;
  text-decoration: none;
  box-shadow: 3px 3px 0 rgba(0, 0, 0, 0.2);
}
.loading-overlay[hidden] { display: none; }
.loading-overlay {
  position: fixed;
  z-index: 1000;
  inset: 0;
  display: grid;
  place-items: center;
  padding: 24px;
  background: rgba(10, 11, 10, 0.88);
}
.loading-card {
  width: min(100%, 380px);
  box-sizing: border-box;
  padding: 28px;
  background: white;
  color: #000000;
  border: 1px solid rgba(0, 0, 0, 0.25);
  border-radius: 4px 12px 5px 10px;
  box-shadow: 5px 5px 0 rgba(0, 0, 0, 0.35);
  text-align: center;
}
.loading-card h2 { margin: 0 0 8px; }
.loading-card p { margin: 0; }
.loading-logo {
  position: relative;
  display: block;
  width: 112px;
  height: 152px;
  margin: 0 auto 18px;
  animation: loading-logo-nudge 1.8s ease-in-out 1.35s infinite;
}
.loading-logo-base, .loading-logo-fill {
  position: absolute;
  inset: 0;
  width: 100%;
  height: 100%;
  object-fit: contain;
}
.loading-logo-base {
  filter: grayscale(1);
  opacity: 0.24;
}
.loading-logo-fill {
  clip-path: inset(100% 0 0 0);
  animation: loading-logo-fill 1.35s cubic-bezier(0.22, 0.7, 0.25, 1) forwards;
}
@keyframes loading-logo-fill { to { clip-path: inset(0); } }
@keyframes loading-logo-nudge {
  0%, 100% { transform: translateY(0) rotate(0); }
  35% { transform: translateY(-2px) rotate(-1.5deg); }
  70% { transform: translateY(1px) rotate(1deg); }
}
@media (prefers-reduced-motion: reduce) {
  .loading-logo, .loading-logo-fill {
    animation: none;
  }
  .loading-logo-fill { clip-path: inset(0); }
}
.answer { font-size: 18px; white-space: pre-wrap; border-left: 6px solid var(--brand); }

/* Step 4. One card per chunk, with a small score label */
.chunk {
  background: white;
  color: #000000;
  border: 1px solid #e5e7eb;
  border-radius: 10px;
  padding: 12px 16px;
  margin-bottom: 12px;
}
.chunk p { margin: 8px 0 0; color: #0F0F0F; font-size: 14px; }
.chunk .note { color: #0F0F0F; }
.score { background: var(--brand); color: white; border-radius: 10px; padding: 2px 8px; font-size: 12px; }

/* Small notes */
.note { color: var(--muted); font-size: 14px; }

/* Consistent site navigation */
.site-nav {
  display: flex;
  align-items: center;
  gap: 8px;
}
.graffiti-home {
  position: relative;
  display: inline-flex;
  align-items: center;
  min-height: 58px;
  box-sizing: border-box;
  padding: 10px 18px 10px 22px;
  color: var(--text);
  font-size: 1.15rem;
  font-weight: 900;
  letter-spacing: 0.18em;
  text-decoration: none;
  text-transform: uppercase;
  isolation: isolate;
  transform: rotate(-2deg);
}
.graffiti-home span { color: #83c69c; }
.graffiti-home::before {
  position: absolute;
  z-index: -1;
  inset: -1px -5px -3px -8px;
  border: 3px solid #83c69c;
  border-right-width: 7px;
  border-bottom-width: 1px;
  border-radius: 54% 46% 58% 42% / 43% 61% 39% 57%;
  box-shadow:
    -4px 2px 0 rgba(61, 138, 96, 0.16),
    5px -3px 0 rgba(242, 241, 235, 0.08);
  content: "";
  transform: rotate(3deg) skewX(-4deg);
}
.graffiti-callout {
  position: absolute;
  z-index: 5;
  left: -48px;
  top: 64px;
  display: flex;
  align-items: center;
  gap: 4px;
  color: #83c69c;
  font-size: 0.58rem;
  font-weight: 900;
  letter-spacing: 0.08em;
  line-height: 1;
  text-transform: uppercase;
  transform: rotate(-4deg);
  white-space: nowrap;
  pointer-events: none;
}
.graffiti-arrow {
  display: inline-block;
  font-size: 1.25rem;
  line-height: 0.8;
}
.green-outline-action {
  color: #83c69c;
  background: rgba(61, 138, 96, 0.08);
  border: 2px solid #83c69c;
  box-shadow: 3px 3px 0 rgba(131, 198, 156, 0.18);
  backdrop-filter: blur(4px);
}
.green-outline-action:hover {
  background: rgba(61, 138, 96, 0.16);
  border-color: #a1dab3;
}
.green-outline-action:focus-visible {
  outline: 2px solid #a1dab3;
  outline-offset: 3px;
}
@media (max-width: 520px) {
  .graffiti-callout {
    left: -14px;
    top: 60px;
    max-width: 150px;
    white-space: normal;
  }
  .graffiti-home {
    min-height: 52px;
    padding-left: 14px;
    padding-right: 12px;
    font-size: 0.92rem;
  }
  .site-nav {
    gap: 5px;
  }
  .site-nav .header-link {
    padding: 5px 8px;
  }
}
"""

BUTTON_SOUND_SCRIPT = """<script>
  const actionSounds = [
    new Audio("/skate_pop_1.wav"),
    new Audio("/skate_pop_2.wav")
  ];
  const subtleSound = new Audio("/skate_wheel_tick.wav");
  let nextActionSound = 0;

  actionSounds.forEach((sound) => {
    sound.preload = "auto";
    sound.volume = 0.3;
  });
  subtleSound.preload = "auto";
  subtleSound.volume = 0.16;

  document.addEventListener("click", (event) => {
    const target = event.target;
    if (!(target instanceof Element) || !target.closest("button, .button, .header-link, input[type='button'], input[type='submit'], input[type='reset'], input[type='file'], [role='button']")) return;

    const control = target.closest("button, .button, .header-link, input[type='button'], input[type='submit'], input[type='reset'], input[type='file'], [role='button']");
    const fileInput = document.querySelector("#file");
    const isPrimaryAction = control.matches(".landing-cta, .results-actions .button");
    const isFileSearch =
      control.matches(".upload-submit") &&
      fileInput &&
      fileInput.files &&
      fileInput.files.length > 0;
    let sound = subtleSound;

    if (isPrimaryAction || isFileSearch) {
      sound = actionSounds[nextActionSound];
      nextActionSound = (nextActionSound + 1) % actionSounds.length;
      sound.volume = 0.3;
    } else {
      sound.volume = 0.16;
    }

    sound.currentTime = 0;
    sound.play().catch((error) => {
      console.error("Could not play the button click sound.", error);
    });
  });
</script>"""

# Landing page
INDEX_PAGE = """<!doctype html>
<html lang="en">
  <head>
    <meta charset="utf-8">
    <title>Grind Guide | Skateboarding Q&amp;A</title>
    <style>""" + STYLE + """
      body.landing-page {
        max-width: 1120px;
        padding: 0 clamp(16px, 3vw, 32px) 48px;
      }
      .landing-masthead {
        display: flex;
        align-items: center;
        justify-content: space-between;
        margin: 18px 4px 28px;
      }
      .landing-wordmark {
        color: var(--text);
        font-size: 1.15rem;
        font-weight: 900;
        letter-spacing: 0.18em;
        text-decoration: none;
        text-transform: uppercase;
      }
      .landing-wordmark span { color: #83c69c; }
      .landing-hero {
        position: relative;
        display: grid;
        grid-template-columns: minmax(0, 1.1fr) minmax(290px, 0.9fr);
        align-items: center;
        gap: clamp(28px, 5vw, 72px);
        min-height: 570px;
        box-sizing: border-box;
        overflow: hidden;
        padding: clamp(28px, 6vw, 76px);
        background:
          radial-gradient(circle at 84% 20%, rgba(61, 138, 96, 0.2), transparent 32%),
          repeating-linear-gradient(165deg, transparent 0 24px, rgba(255, 255, 255, 0.025) 25px, transparent 26px 48px),
          rgba(10, 11, 10, 0.72);
        border: 1px solid rgba(242, 241, 235, 0.2);
        border-radius: 7px 26px 9px 20px;
        box-shadow: 8px 8px 0 rgba(0, 0, 0, 0.32), inset 0 0 0 1px rgba(255, 255, 255, 0.035);
      }
      .landing-copy { position: relative; z-index: 1; }
      .landing-kicker {
        margin: 0 0 16px;
        color: #83c69c;
        font-size: 0.85rem;
        font-weight: 900;
        letter-spacing: 0.2em;
        text-transform: uppercase;
      }
      .landing-title {
        margin: 0 0 20px;
        color: var(--text);
        font-size: clamp(3.8rem, 8vw, 6.7rem);
        line-height: 0.86;
        letter-spacing: -0.07em;
        text-shadow: 4px 4px 0 rgba(0, 0, 0, 0.45);
      }
      .landing-copy > p:not(.landing-kicker, .landing-note) {
        max-width: 34rem;
        margin: 0;
        color: #e4e3dc;
        font-size: clamp(1.05rem, 2vw, 1.3rem);
      }
      .landing-cta { margin-top: 24px; padding: 14px 22px; font-size: 1.05rem; }
      .landing-footer { margin: 32px 4px 0; }
      .landing-note {
        max-width: 900px;
        margin: 0 auto;
        padding: 12px 14px;
        color: var(--muted);
        background: rgba(255, 255, 255, 0.05);
        border-left: 3px solid var(--brand);
        font-size: 0.9rem;
      }
      .landing-emblem { position: relative; z-index: 1; }
      .landing-logo-frame {
        position: relative;
        display: flex;
        width: min(100%, 350px);
        aspect-ratio: 0.78;
        box-sizing: border-box;
        flex-direction: column;
        align-items: center;
        justify-content: space-between;
        margin: 0 auto;
        padding: 30px 28px 24px;
        overflow: visible;
        color: #171916;
        background: #f2f1eb;
        border: 4px solid #111310;
        border-radius: 7px 28px 10px 20px;
        outline: 2px dashed var(--brand);
        outline-offset: -14px;
        box-shadow: 10px 12px 0 rgba(0, 0, 0, 0.42), inset 0 0 0 2px rgba(0, 0, 0, 0.12);
        transform: rotate(2deg);
      }
      .landing-logo-frame::before {
        position: absolute;
        inset: 12px;
        border: 1px solid rgba(23, 25, 22, 0.22);
        border-radius: 4px 20px 6px 14px;
        content: "";
        pointer-events: none;
      }
      .landing-logo-frame::after {
        position: absolute;
        top: -12px;
        left: 22%;
        width: 92px;
        height: 23px;
        background: rgba(61, 138, 96, 0.82);
        border: 1px solid rgba(20, 45, 30, 0.5);
        content: "";
        transform: rotate(-5deg);
      }
      .landing-logo-label {
        z-index: 1;
        font-size: 0.78rem;
        font-weight: 900;
        letter-spacing: 0.16em;
        text-align: center;
      }
      .landing-logo-frame img {
        display: block;
        width: 82%;
        height: 72%;
        object-fit: contain;
        filter: drop-shadow(3px 4px 0 rgba(0, 0, 0, 0.13));
      }
      @media (max-width: 720px) {
        .landing-masthead { margin-top: 12px; }
        .landing-hero {
          grid-template-columns: 1fr;
          gap: 34px;
          min-height: 0;
          padding: 36px 22px;
          text-align: center;
        }
        .landing-emblem { grid-row: 1; }
        .landing-logo-frame { width: min(74vw, 290px); }
        .landing-copy > p:not(.landing-kicker, .landing-note) { margin: 0 auto; }
        .landing-title { font-size: clamp(3.6rem, 16vw, 5.2rem); }
      }
    </style>
  </head>
  <body class="landing-page">
    <header class="landing-masthead">
      <a class="landing-wordmark" href="/" aria-label="Grind Guide home"><span>Grind</span> Guide</a>
      <nav class="site-nav" aria-label="Page navigation">
        <a class="header-link" href="/upload">Upload</a>
        <a class="header-link" href="/about">About</a>
      </nav>
    </header>
    <main class="landing-hero">
      <section class="landing-copy">
        <p class="landing-kicker">The place for all your learning needs.</p>
        <h1 class="landing-title">Grind<br>Guide</h1>
        <p>Input manuals, glossaries, or any other file. Get practical answers found in your own files, with passages you can check.</p>
        <a class="button landing-cta green-outline-action" href="/upload">Upload files and ask a question</a>
      </section>
      <div class="landing-emblem">
        <div class="landing-logo-frame">
          <span class="landing-logo-label"></span>
          <img src="/Skating.png" alt="Skateboarder silhouette">
          <span class="landing-logo-label">SKATE FAST &middot; LEARN FASTER</span>
        </div>
      </div>
    </main>
    <footer class="landing-footer">
      <p class="note landing-note"><strong>Privacy &amp; limits:</strong> Do not upload real names, email addresses, phone numbers, IDs, passwords, or other private information. The text of each uploaded file and your question is sent to GPT-5.4 through BearcatGPT. AI answers can be wrong or incomplete, so check them against the file.</p>
    </footer>
    """ + BUTTON_SOUND_SCRIPT + """
  </body>
</html>"""

# Upload form and loading experience.
UPLOAD_PAGE = """<!doctype html>
<html lang="en">
  <head>
    <meta charset="utf-8">
    <title>Grind Guide | Upload &amp; Ask</title>
    <style>""" + STYLE + """
      body.upload-page {
        max-width: 1120px;
        padding: 0 clamp(16px, 3vw, 32px) 48px;
      }
      .upload-masthead {
        display: flex;
        align-items: center;
        justify-content: space-between;
        margin: 18px 4px 28px;
      }
      .upload-wordmark {
        color: var(--text);
        font-size: 1.15rem;
        font-weight: 900;
        letter-spacing: 0.18em;
        text-decoration: none;
        text-transform: uppercase;
      }
      .upload-wordmark span { color: #83c69c; }
      .upload-nav { display: flex; gap: 8px; }
      .upload-nav .header-link {
        min-width: 150px;
        box-sizing: border-box;
        padding: 9px 22px;
        text-align: center;
      }
      .upload-workbench {
        position: relative;
        display: grid;
        grid-template-columns: minmax(210px, 0.7fr) minmax(400px, 1.3fr);
        min-height: 610px;
        box-sizing: border-box;
        overflow: hidden;
        background:
          radial-gradient(circle at 18% 82%, rgba(61, 138, 96, 0.16), transparent 24%),
          repeating-linear-gradient(165deg, transparent 0 24px, rgba(255, 255, 255, 0.025) 25px, transparent 26px 48px),
          rgba(10, 11, 10, 0.72);
        border: 1px solid rgba(242, 241, 235, 0.2);
        border-radius: 7px 26px 9px 20px;
        box-shadow: 8px 8px 0 rgba(0, 0, 0, 0.32), inset 0 0 0 1px rgba(255, 255, 255, 0.035);
      }
      .upload-intro {
        display: flex;
        flex-direction: column;
        justify-content: space-between;
        padding: clamp(28px, 5vw, 52px) clamp(24px, 4vw, 44px);
        border-right: 1px solid rgba(242, 241, 235, 0.14);
      }
      .upload-kicker {
        margin: 0 0 14px;
        color: #83c69c;
        font-size: 0.78rem;
        font-weight: 900;
        letter-spacing: 0.18em;
        text-transform: uppercase;
      }
      .upload-title {
        margin: 0;
        font-size: clamp(3.2rem, 6.2vw, 5.7rem);
        line-height: 0.86;
        letter-spacing: -0.07em;
        text-shadow: 4px 4px 0 rgba(0, 0, 0, 0.45);
      }
      .upload-title span { color: #83c69c; }
      .upload-steps {
        display: grid;
        gap: 12px;
        margin: 32px 0 0;
      }
      .upload-step {
        display: grid;
        grid-template-columns: 34px 1fr;
        align-items: center;
        gap: 10px;
        color: #d8d7cf;
        font-size: 0.88rem;
        font-weight: 800;
      }
      .upload-step-number {
        display: grid;
        width: 34px;
        height: 34px;
        place-items: center;
        color: #171916;
        background: #f2f1eb;
        border: 1px solid #111310;
        border-radius: 50%;
        box-shadow: 2px 2px 0 rgba(0, 0, 0, 0.32);
      }
      .upload-step:last-child .upload-step-number {
        color: white;
        background: var(--brand);
      }
      .upload-form-panel {
        display: flex;
        align-items: center;
        box-sizing: border-box;
        padding: clamp(24px, 5vw, 54px);
      }
      #ask-form.upload-form {
        width: 100%;
        box-sizing: border-box;
        margin: 0;
        padding: clamp(22px, 4vw, 38px);
        color: #171916;
        background: #f2f1eb;
        border: 2px solid #111310;
        border-radius: 5px 22px 8px 16px;
        box-shadow: 7px 8px 0 rgba(0, 0, 0, 0.38);
      }
      .upload-form label {
        display: flex;
        align-items: baseline;
        justify-content: space-between;
        margin: 0 0 8px;
        font-size: 0.78rem;
        letter-spacing: 0.12em;
        text-transform: uppercase;
      }
      .upload-form label span {
        color: #65685f;
        font-size: 0.68rem;
        letter-spacing: 0.06em;
        text-transform: none;
      }
      .file-drop {
        position: relative;
        display: grid;
        min-height: 146px;
        place-items: center;
        box-sizing: border-box;
        margin-bottom: 24px;
        padding: 18px;
        overflow: hidden;
        background:
          repeating-linear-gradient(135deg, rgba(61, 138, 96, 0.05) 0 10px, transparent 10px 20px),
          #e5e7df;
        border: 2px dashed #3d4a40;
        border-radius: 4px 16px 6px 12px;
        text-align: center;
        cursor: pointer;
      }
      .file-drop:hover { background-color: #dde3d8; }
      .file-drop:focus-within {
        outline: 3px solid rgba(61, 138, 96, 0.38);
        outline-offset: 3px;
      }
      .file-drop input {
        position: absolute;
        width: 1px;
        height: 1px;
        opacity: 0;
      }
      .file-drop-mark {
        display: grid;
        width: 52px;
        height: 52px;
        margin: 0 auto 10px;
        place-items: center;
        color: white;
        background: var(--brand);
        border: 2px solid #111310;
        border-radius: 50%;
        box-shadow: 3px 3px 0 rgba(0, 0, 0, 0.22);
        font-size: 1.7rem;
        font-weight: 900;
        line-height: 1;
      }
      .file-drop strong { display: block; font-size: 1rem; }
      .file-drop small {
        display: block;
        margin-top: 4px;
        color: #65685f;
      }
      .upload-form textarea {
        min-height: 112px;
        box-sizing: border-box;
        resize: vertical;
        margin: 0 0 18px;
        padding: 14px;
        color: #171916;
        background: white;
        border: 1px solid #777c72;
        border-radius: 4px 12px 5px 10px;
        outline: none;
      }
      .upload-form textarea:focus {
        border-color: var(--brand);
        box-shadow: 0 0 0 3px rgba(61, 138, 96, 0.18);
      }
      .upload-submit {
        width: 100%;
        box-sizing: border-box;
        margin: 0;
        padding: 15px 20px;
        cursor: pointer;
        text-transform: uppercase;
        letter-spacing: 0.08em;
      }
      .upload-submit:disabled { cursor: wait; opacity: 0.72; }
      .upload-note {
        max-width: 820px;
        margin: 22px auto 0;
        text-align: center;
      }
      .upload-loading {
        background:
          radial-gradient(circle at 50% 45%, rgba(61, 138, 96, 0.22), transparent 32%),
          rgba(10, 11, 10, 0.94);
      }
      .upload-loading .loading-card {
        position: relative;
        border: 2px solid #111310;
        border-radius: 5px 22px 8px 16px;
      }
      .upload-loading .loading-card::before {
        position: absolute;
        top: 12px;
        left: 12px;
        right: 12px;
        height: 4px;
        background: repeating-linear-gradient(90deg, var(--brand) 0 18px, transparent 18px 26px);
        content: "";
      }
      @media (max-width: 820px) {
        .upload-masthead { margin-top: 12px; }
        .upload-workbench {
          grid-template-columns: 1fr;
        }
        .upload-intro {
          min-height: 250px;
          border-right: 0;
          border-bottom: 1px solid rgba(242, 241, 235, 0.14);
        }
        .upload-title { font-size: clamp(3.4rem, 14vw, 5.2rem); }
        .upload-steps {
          grid-template-columns: repeat(3, 1fr);
        }
        .upload-step {
          grid-template-columns: 34px 1fr;
        }
      }
      @media (max-width: 520px) {
        .upload-intro { min-height: 220px; }
        .upload-steps { gap: 6px; }
        .upload-step {
          grid-template-columns: 1fr;
          justify-items: start;
          font-size: 0.75rem;
        }
        .upload-form-panel { padding: 16px; }
      }
    </style>
  </head>
  <body class="upload-page">
    <header class="upload-masthead">
      <div style="position: relative;">
        <a class="graffiti-home" href="/" aria-label="Grind Guide home"><span>Grind</span> Guide</a>
        <span class="graffiti-callout" aria-hidden="true">Click me to go home <span class="graffiti-arrow">↗</span></span>
      </div>
      <nav class="site-nav upload-nav" aria-label="Page navigation">
        <a class="header-link" href="/about">About</a>
      </nav>
    </header>
    <main class="upload-workbench">
      <section class="upload-intro" aria-labelledby="upload-heading">
        <div>
          <p class="upload-kicker">Upload Page</p>
          <h1 class="upload-title" id="upload-heading">Drop in.<br><span>Ask your questions.</span><br></h1>
        </div>
        <div class="upload-steps" aria-label="How it works">
          <div class="upload-step"><span class="upload-step-number">1</span><span>Load your files</span></div>
          <div class="upload-step"><span class="upload-step-number">2</span><span>Ask your question</span></div>
          <div class="upload-step"><span class="upload-step-number">3</span><span>Roll away, informed</span></div>
        </div>
      </section>
      <section class="upload-form-panel">
        <form id="ask-form" class="upload-form" action="/ask" method="post" enctype="multipart/form-data">
          <label for="file">Your files <span>.txt, .csv, .md, .pdf, .docx</span></label>
          <label class="file-drop" for="file">
            <input type="file" id="file" name="file" accept=".txt,.csv,.md,.pdf,.docx" multiple>
            <span>
              <span class="file-drop-mark" aria-hidden="true">+</span>
              <strong id="file-drop-title">Choose your files</strong>
              <small id="file-drop-detail">supported files found in top right of this box.</small>
            </span>
          </label>
          <label for="prompt">Your question <span>What are you trying to learn?</span></label>
          <textarea id="prompt" name="prompt" rows="3">What is an ollie?</textarea>
          <button class="upload-submit green-outline-action" type="submit">Find the useful bits</button>
        </form>
      </section>
    </main>
    <div id="loading-overlay" class="loading-overlay upload-loading" role="status" aria-live="polite" aria-atomic="true" tabindex="-1" hidden>
      <div class="loading-card">
        <div class="loading-logo" aria-hidden="true">
          <img class="loading-logo-base" src="/Skating.png" alt="">
          <img class="loading-logo-fill" src="/Skating.png" alt="">
        </div>
        <h2>Searching your files...</h2>
        <p>Grind Guide is finding useful passages and building your answer. Keep this page open.</p>
      </div>
    </div>
    <p class="note upload-note">Built for skaters and anyone curious. The three closest passages appear with every answer so you can check the source.</p>
    <script>
      const askForm = document.getElementById("ask-form");
      const loadingOverlay = document.getElementById("loading-overlay");
      const fileInput = document.getElementById("file");
      const fileDropTitle = document.getElementById("file-drop-title");
      const fileDropDetail = document.getElementById("file-drop-detail");
      const fileDrop = document.querySelector(".file-drop");

      fileInput.addEventListener("change", () => {
        const files = fileInput.files;
        if (!files.length) {
          fileDropTitle.textContent = "Choose your files";
          fileDropDetail.textContent = "supported files found in top right";
        } else if (files.length === 1) {
          fileDropTitle.textContent = files[0].name;
          fileDropDetail.textContent = "1 file loaded";
        } else {
          fileDropTitle.textContent = files.length + " files ready";
          fileDropDetail.textContent = "Your session is locked in";
        }
      });

      ["dragenter", "dragover"].forEach((eventName) => {
        fileDrop.addEventListener(eventName, (event) => {
          event.preventDefault();
          fileDrop.style.backgroundColor = "#d4e1d5";
        });
      });
      ["dragleave", "drop"].forEach((eventName) => {
        fileDrop.addEventListener(eventName, () => {
          fileDrop.style.backgroundColor = "";
        });
      });
      fileDrop.addEventListener("drop", (event) => {
        event.preventDefault();
        if (!event.dataTransfer.files.length) return;
        fileInput.files = event.dataTransfer.files;
        fileInput.dispatchEvent(new Event("change"));
      });

      askForm.addEventListener("submit", () => {
        const prompt = askForm.elements.namedItem("prompt").value.trim();
        const files = askForm.elements.namedItem("file").files;
        if (!prompt || files.length === 0) return;

        loadingOverlay.hidden = false;
        loadingOverlay.focus();
        askForm.setAttribute("aria-busy", "true");
        askForm.querySelector('button[type="submit"]').disabled = true;
      });
    </script>
    """ + BUTTON_SOUND_SCRIPT + """
  </body>
</html>"""

ABOUT_PAGE = """<!doctype html>
<html lang="en">
  <head>
    <meta charset="utf-8">
    <title>About Grind Guide</title>
    <style>""" + STYLE + """
      body.about-page {
        max-width: 1120px;
        padding: 0 clamp(16px, 3vw, 32px) 48px;
      }
      .about-masthead {
        display: flex;
        align-items: center;
        justify-content: space-between;
        margin: 18px 4px 28px;
      }
      .about-wordmark {
        color: var(--text);
        font-size: 1.15rem;
        font-weight: 900;
        letter-spacing: 0.18em;
        text-decoration: none;
        text-transform: uppercase;
      }
      .about-wordmark span { color: #83c69c; }
      .about-nav { display: flex; gap: 8px; }
      .about-hero {
        position: relative;
        overflow: hidden;
        min-height: 560px;
        box-sizing: border-box;
        padding: clamp(28px, 6vw, 64px);
        background:
          radial-gradient(circle at 82% 18%, rgba(61, 138, 96, 0.22), transparent 30%),
          repeating-linear-gradient(165deg, transparent 0 24px, rgba(255, 255, 255, 0.025) 25px, transparent 26px 48px),
          rgba(10, 11, 10, 0.72);
        border: 1px solid rgba(242, 241, 235, 0.2);
        border-radius: 7px 26px 9px 20px;
        box-shadow: 8px 8px 0 rgba(0, 0, 0, 0.32), inset 0 0 0 1px rgba(255, 255, 255, 0.035);
      }
      .about-hero::after {
        position: absolute;
        right: -70px;
        bottom: -120px;
        width: 310px;
        height: 310px;
        border: 1px solid rgba(131, 198, 156, 0.16);
        border-radius: 50%;
        box-shadow: 0 0 0 36px rgba(131, 198, 156, 0.025), 0 0 0 72px rgba(131, 198, 156, 0.018);
        content: "";
      }
      .about-heading {
        position: relative;
        z-index: 1;
        max-width: 760px;
        margin: 0 0 10px;
        font-size: clamp(3.2rem, 7vw, 6.2rem);
        line-height: 0.92;
        letter-spacing: -0.06em;
        text-shadow: 4px 4px 0 rgba(0, 0, 0, 0.45);
      }
      .about-subhead {
        position: relative;
        z-index: 1;
        max-width: 620px;
        margin: 0 0 38px;
        color: #83c69c;
        font-size: 1rem;
        font-weight: 900;
        letter-spacing: 0.16em;
        text-transform: uppercase;
      }
      .about-grid {
        position: relative;
        z-index: 1;
        display: grid;
        grid-template-columns: repeat(3, minmax(0, 1fr));
        gap: 16px;
      }
      .about-feature {
        min-height: 250px;
        box-sizing: border-box;
        padding: 24px;
        color: #171916;
        background: #f2f1eb;
        border: 2px solid #111310;
        border-radius: 5px 18px 8px 14px;
        box-shadow: 5px 6px 0 rgba(0, 0, 0, 0.38);
      }
      .about-feature:nth-child(2) { transform: rotate(-1deg); }
      .about-feature:nth-child(3) { transform: rotate(1deg); }
      .about-feature-number {
        display: block;
        width: 42px;
        margin-bottom: 20px;
        padding: 5px 8px;
        color: white;
        background: var(--brand);
        border: 1px solid #111310;
        border-radius: 3px 8px 4px 7px;
        box-shadow: 2px 2px 0 rgba(0, 0, 0, 0.22);
        font-size: 0.78rem;
        font-weight: 900;
        letter-spacing: 0.12em;
        text-align: center;
      }
      .about-feature h2 {
        margin: 0 0 10px;
        font-size: 1.35rem;
        line-height: 1.1;
      }
      .about-feature p {
        margin: 0;
        color: #343632;
        font-size: 0.98rem;
      }
      .about-actions { margin-top: 32px; text-align: center; }
      .about-actions .button { margin-top: 0; padding: 14px 22px; }
      @media (max-width: 720px) {
        .about-masthead { margin-top: 12px; }
        .about-hero {
          min-height: 0;
          padding: 34px 20px;
        }
        .about-heading { font-size: clamp(3.2rem, 16vw, 4.8rem); }
        .about-subhead { line-height: 1.6; }
        .about-grid { grid-template-columns: 1fr; }
        .about-feature { min-height: 0; }
        .about-feature:nth-child(2), .about-feature:nth-child(3) { transform: none; }
      }
    </style>
  </head>
  <body class="about-page">
    <header class="about-masthead">
      <div style="position: relative;">
        <a class="graffiti-home" href="/" aria-label="Grind Guide home"><span>Grind</span> Guide</a>
        <span class="graffiti-callout" aria-hidden="true">Click me to go home <span class="graffiti-arrow">↗</span></span>
      </div>
      <nav class="site-nav about-nav" aria-label="Page navigation">
        <a class="header-link" href="/upload">Upload</a>
        <a class="header-link" href="/about">About</a>
      </nav>
    </header>
    <main class="about-hero">
      <h1 class="about-heading">About<br>Grind Guide</h1>
      <p class="about-subhead">Useful answers straight from your docs.</p>
      <section class="about-grid" aria-label="About Grind Guide">
        <article class="about-feature">
          <span class="about-feature-number">01</span>
          <h2>What it does</h2>
          <p>Grind Guide helps skaters or curious individuals find answers in their own documents. Upload one or more files, ask a question, and get a concise response with matching passages to check.</p>
        </article>
        <article class="about-feature">
          <span class="about-feature-number">02</span>
          <h2>How it works</h2>
          <p>The app extracts text from your uploaded files, finds relevant chunks, and sends the full text with your question to the configured AI service. Supported formats are .txt, .csv, .md, .pdf, and .docx.</p>
        </article>
        <article class="about-feature">
          <span class="about-feature-number">03</span>
          <h2>Keep it safe</h2>
          <p>AI answers can be incomplete or mistaken, so check the source passages. File contents are sent to the configured AI service for processing; upload only public or fictional material.</p>
        </article>
      </section>
      <div class="about-actions">
        <a class="button" href="/upload">Upload files and ask a question</a>
      </div>
    </main>
    """ + BUTTON_SOUND_SCRIPT + """
  </body>
</html>"""

# The answer page. {{ name }} prints a value from Python; {% for %} repeats one block per chunk.
RESULT_PAGE = """<!doctype html>
<html lang="en">
  <head>
    <meta charset="utf-8">
    <title>Grind Guide | Answer</title>
    <style>""" + STYLE + """
      body.results-page {
        max-width: 1120px;
        padding: 0 clamp(16px, 3vw, 32px) 48px;
      }
      .results-masthead {
        display: flex;
        align-items: center;
        justify-content: space-between;
        margin: 18px 4px 28px;
      }
      .results-wordmark {
        color: var(--text);
        font-size: 1.15rem;
        font-weight: 900;
        letter-spacing: 0.18em;
        text-decoration: none;
        text-transform: uppercase;
      }
      .results-wordmark span { color: #83c69c; }
      .results-nav { display: flex; gap: 8px; }
      .results-workbench {
        position: relative;
        display: grid;
        grid-template-columns: minmax(250px, 0.72fr) minmax(420px, 1.28fr);
        box-sizing: border-box;
        overflow: hidden;
        background:
          radial-gradient(circle at 80% 14%, rgba(61, 138, 96, 0.18), transparent 26%),
          repeating-linear-gradient(165deg, transparent 0 24px, rgba(255, 255, 255, 0.025) 25px, transparent 26px 48px),
          rgba(10, 11, 10, 0.72);
        border: 1px solid rgba(242, 241, 235, 0.2);
        border-radius: 7px 26px 9px 20px;
        box-shadow: 8px 8px 0 rgba(0, 0, 0, 0.32), inset 0 0 0 1px rgba(255, 255, 255, 0.035);
      }
      .results-sidebar {
        display: flex;
        min-height: 310px;
        box-sizing: border-box;
        flex-direction: column;
        justify-content: space-between;
        padding: clamp(24px, 4vw, 42px);
        border-right: 1px solid rgba(242, 241, 235, 0.14);
      }
      .results-kicker {
        margin: 0 0 12px;
        color: #83c69c;
        font-size: 0.78rem;
        font-weight: 900;
        letter-spacing: 0.18em;
        text-transform: uppercase;
      }
      .results-title {
        margin: 0;
        font-size: clamp(3.2rem, 6vw, 5.4rem);
        line-height: 0.86;
        letter-spacing: -0.07em;
        text-shadow: 4px 4px 0 rgba(0, 0, 0, 0.45);
      }
      .results-meta {
        display: grid;
        gap: 12px;
        margin-top: 32px;
      }
      .results-meta-item {
        padding-left: 10px;
        border-left: 3px solid var(--brand);
        color: #d8d7cf;
        font-size: 0.82rem;
      }
      .results-meta-item strong {
        display: block;
        margin-bottom: 2px;
        color: #83c69c;
        font-size: 0.68rem;
        letter-spacing: 0.12em;
        text-transform: uppercase;
      }
      .answer-panel {
        display: flex;
        align-items: center;
        box-sizing: border-box;
        padding: clamp(24px, 5vw, 54px);
      }
      .answer-card {
        position: relative;
        width: 100%;
        box-sizing: border-box;
        margin: 0;
        padding: clamp(24px, 4vw, 38px);
        color: #171916;
        background: #f2f1eb;
        border: 2px solid #111310;
        border-left: 8px solid var(--brand);
        border-radius: 5px 22px 8px 16px;
        box-shadow: 7px 8px 0 rgba(0, 0, 0, 0.38);
      }
      .answer-card::before {
        display: block;
        margin-bottom: 14px;
        color: #777c72;
        content: "GRIND GUIDE / ANSWER";
        font-size: 0.68rem;
        font-weight: 900;
        letter-spacing: 0.16em;
      }
      .answer-card.answer {
        font-size: clamp(1.05rem, 2vw, 1.2rem);
        line-height: 1.65;
        white-space: pre-wrap;
      }
      .evidence-section {
        margin-top: 32px;
      }
      .evidence-heading {
        display: flex;
        align-items: end;
        justify-content: space-between;
        gap: 20px;
        margin-bottom: 16px;
      }
      .evidence-heading h2 {
        margin: 0;
        font-size: clamp(2rem, 4vw, 3.2rem);
        line-height: 1;
        letter-spacing: -0.04em;
      }
      .evidence-summary {
        margin: 0 0 4px;
        color: var(--muted);
        text-align: right;
        font-size: 0.82rem;
      }
      .evidence-grid {
        display: grid;
        grid-template-columns: repeat(3, minmax(0, 1fr));
        gap: 16px;
      }
      .evidence-card {
        position: relative;
        min-height: 220px;
        box-sizing: border-box;
        padding: 22px;
        color: #171916;
        background: #f2f1eb;
        border: 2px solid #111310;
        border-radius: 5px 18px 8px 14px;
        box-shadow: 5px 6px 0 rgba(0, 0, 0, 0.38);
      }
      .evidence-card:nth-child(2) { transform: rotate(-1deg); }
      .evidence-card:nth-child(3) { transform: rotate(1deg); }
      .evidence-topline {
        display: flex;
        align-items: center;
        justify-content: space-between;
        gap: 8px;
        margin-bottom: 14px;
      }
      .evidence-id {
        font-size: 0.72rem;
        font-weight: 900;
        letter-spacing: 0.1em;
      }
      .evidence-card .score {
        flex: 0 0 auto;
        border: 1px solid #111310;
        border-radius: 3px 8px 4px 7px;
        box-shadow: 2px 2px 0 rgba(0, 0, 0, 0.18);
        text-transform: uppercase;
      }
      .evidence-file {
        display: block;
        overflow: hidden;
        margin-bottom: 12px;
        color: #65685f;
        font-size: 0.74rem;
        text-overflow: ellipsis;
        white-space: nowrap;
      }
      .evidence-card p {
        margin: 0;
        color: #343632;
        font-size: 0.92rem;
        line-height: 1.55;
      }
      .score-help {
        margin-top: 28px;
        color: var(--text);
        background: rgba(10, 11, 10, 0.58);
        border: 1px solid rgba(131, 198, 156, 0.48);
        border-radius: 5px 18px 8px 14px;
        box-shadow: 4px 5px 0 rgba(0, 0, 0, 0.24);
      }
      .score-help summary {
        position: relative;
        padding: 18px 52px 18px 22px;
        color: #a1dab3;
        font-weight: 900;
        letter-spacing: 0.04em;
        cursor: pointer;
        list-style: none;
      }
      .score-help summary::-webkit-details-marker { display: none; }
      .score-help summary::marker { content: ""; }
      .score-help summary::after {
        position: absolute;
        top: 50%;
        right: 20px;
        content: "+";
        font-size: 1.5rem;
        line-height: 1;
        transform: translateY(-50%);
      }
      .score-help[open] summary::after { content: "-"; }
      .score-help summary:focus-visible {
        outline: 2px solid #a1dab3;
        outline-offset: -4px;
        border-radius: inherit;
      }
      .score-help-content {
        padding: 0 22px 22px;
        border-top: 1px solid rgba(131, 198, 156, 0.24);
      }
      .score-help-content h3 {
        margin: 20px 0 6px;
        color: #a1dab3;
        font-size: 1rem;
      }
      .score-help-content p,
      .score-help-content li {
        color: #d8d7cf;
        font-size: 0.92rem;
        line-height: 1.6;
      }
      .score-help-content p { margin: 6px 0; }
      .score-help-content ul,
      .score-help-content ol {
        margin: 8px 0 0;
        padding-left: 22px;
      }
      .score-help-content strong { color: var(--text); }
      .results-actions {
        display: flex;
        justify-content: center;
        gap: 8px;
        margin-top: 30px;
      }
      .results-actions .button { margin: 0; padding: 14px 22px; }
      @media (max-width: 820px) {
        .results-masthead { margin-top: 12px; }
        .results-workbench { grid-template-columns: 1fr; }
        .results-sidebar {
          min-height: 0;
          border-right: 0;
          border-bottom: 1px solid rgba(242, 241, 235, 0.14);
        }
        .results-title { font-size: clamp(3.4rem, 14vw, 5.2rem); }
        .evidence-grid { grid-template-columns: 1fr; }
        .evidence-card { min-height: 0; }
        .evidence-card:nth-child(2), .evidence-card:nth-child(3) { transform: none; }
      }
      @media (max-width: 520px) {
        .evidence-heading {
          align-items: start;
          flex-direction: column;
        }
        .evidence-summary { text-align: left; }
        .results-actions { align-items: stretch; flex-direction: column; }
      }
    </style>
  </head>
  <body class="results-page">
    <header class="results-masthead">
      <div style="position: relative;">
        <a class="graffiti-home" href="/" aria-label="Grind Guide home"><span>Grind</span> Guide</a>
        <span class="graffiti-callout" aria-hidden="true">Click me to go home <span class="graffiti-arrow">↗</span></span>
      </div>
      <nav class="site-nav results-nav" aria-label="Page navigation">
        <a class="header-link" href="/upload">Upload</a>
        <a class="header-link" href="/about">About</a>
      </nav>
    </header>
    <main>
      <section class="results-workbench" aria-label="Answer results">
        <aside class="results-sidebar">
          <div>
            <p class="results-kicker">Session Report</p>
            <h1 class="results-title">Land<br>the answer.</h1>
          </div>
          <div class="results-meta">
            <div class="results-meta-item">
              <strong>Files</strong>
              {{ files|join(", ") if files else "No files selected" }}
            </div>
            <div class="results-meta-item">
              <strong>Question</strong>
              {{ prompt if prompt else "No question provided" }}
            </div>
          </div>
        </aside>
        <div class="answer-panel">
          <div class="card answer answer-card">{{ answer }}</div>
        </div>
      </section>

      <section class="evidence-section" aria-labelledby="evidence-heading">
        <div class="evidence-heading">
          <h2 id="evidence-heading">The best spots</h2>
          {% if total %}<p class="evidence-summary">{{ words }} words &rarr; {{ total }} chunks<br>The model read them all; these {{ chunks|length }} matched best.</p>{% endif %}
        </div>
        <div class="evidence-grid">
          {% for chunk in chunks %}
            <article class="evidence-card">
              <div class="evidence-topline">
                <strong class="evidence-id">{{ chunk.id }}</strong>
                <span class="score">score {{ chunk.score }}</span>
              </div>
              <span class="evidence-file">{{ chunk.file }}</span>
              <p>{{ chunk.text }}</p>
            </article>
          {% endfor %}
        </div>
      </section>

      <details class="score-help">
        <summary>How chunk scores work &mdash; and what to try if you can&rsquo;t find an answer</summary>
        <div class="score-help-content">
          <h3>How the score is made</h3>
          <ol>
            <li>Each file is converted to text, then split into consecutive blocks of up to 70 words. These blocks are called chunks; they do not overlap.</li>
            <li>The question is split into words. Common function words—articles, pronouns, helper verbs, and prepositions such as “the”, “how”, “is”, “between”, and “during”—are ignored so they do not crowd out the topic words. Very short words are also ignored, except for common negations (“no”, “not”, “nor”) and recognized skate trick terms such as “pop”, “tre”, “180”, “360”, “5-0”, and “50-50”.</li>
            <li>For each chunk, the app counts how many distinct remaining question terms it can match. A term can add at most one point to a chunk, even if it appears several times. Some simple singular/plural forms are matched too.</li>
            <li>Chunks are ranked by that count. The three highest-ranked chunks across all uploaded files are shown here. Equal scores can remain tied; the score is a keyword-match count, not a percentage, confidence rating, or judgment of answer quality.</li>
          </ol>
          <h3>Important: scores do not limit what the AI reads</h3>
          <p>Chunk ranking is used to find and show passages that may help you verify an answer. The AI request receives the full extracted text of every uploaded file along with your question, not just the three displayed chunks. A low score therefore does not prove that the files contain no answer, and a high score does not guarantee that a passage answers it.</p>
          <h3>If the answer or passages are not useful</h3>
          <ul>
            <li><strong>Ask a focused question.</strong> Include the key subject and terms likely to appear in the documents. Try an exact phrase or a specific synonym from the source; keyword matching does not understand meaning or all synonyms.</li>
            <li><strong>Check the files themselves.</strong>Scanned PDFs, unusual formatting, tables, or image-only pages may not extract into searchable text properly.</li>
            <li><strong>Read the evidence cards.</strong> They show the highest keyword matches, not necessarily every relevant passage. The fixed 70-word chunks do not overlap, so context near a chunk boundary may be split between cards.</li>
            <li><strong>Try fewer or more targeted files.</strong> Clear, text-based source material makes it easier to assess whether the answer is grounded in the right information.</li>
            <li><strong>Verify important details in the original file.</strong> AI answers can miss context or be mistaken, even when matching passages are shown.</li>
          </ul>
        </div>
      </details>

      <div class="results-actions">
        <a class="button green-outline-action" href="/upload">Ask another question</a>
      </div>
    </main>
    """ + BUTTON_SOUND_SCRIPT + """
  </body>
</html>"""


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "terminal":
        run_in_terminal()
    else:
        app.run(debug=True, port=5001)   # 5001, not 5000: on a Mac, AirPlay already uses 5000


# ---------- 8. Notes: test questions and help ----------
# Questions the template handbook can answer (type one in the app, or put it on line 14 for the terminal):
#   1. How long can I keep a loaner laptop?
#   2. When do the access points restart?
#   3. How many devices can one account connect to the Wi-Fi?
#   4. What does a ticket need to include?
#   5. How do I escalate a ticket?
# A question it cannot answer (the answer should be: The file does not answer this question.):
#   6. What is the helpdesk phone number?
#
# Your own files (recommended; fictional or public only): in the app, upload one or more.
#   For the terminal version, put its name on line 13 and your question on line 14.
#
# Stuck?
#   No module named 'pypdf'      -> python3 -m pip install flask requests pypdf python-docx
#   The API said no (status 401) -> BEARCAT_KEY may be invalid or expired
#   The API said no (status 413, 500, or 504) -> your files are too long for one question: try one shorter file
#   Address already in use       -> another app (Week 9?) is still running: press Control+C in its terminal
#   Page looks the same after a change -> save app.py; Flask restarts by itself; then Cmd+Shift+R (Windows: Ctrl+F5)
#   FileNotFoundError            -> terminal only: put app.py and your file in the same folder, and open that folder
#   Windows: use py instead of python3.
# Set BEARCAT_KEY in your environment before asking questions.

# IT2025C Week 10 - Retrieve, Then Ask. The whole app is in this one file, design included. Help: end of file.
# Web app:   python3 app.py              then open http://127.0.0.1:5001
# Terminal:  python3 app.py terminal     prints the matching chunks, asks, saves chunks.txt and answer.txt
# Needs:     python3 -m pip install flask requests pypdf python-docx

import io
import sys
from flask import Flask, jsonify, render_template_string, request, send_from_directory
import requests

# ---------- 1. Settings: the lines you change ----------
key = "***REMOVED***"   # your course API key. Never commit or screenshot this line.
FILE_NAME = "TEMPLATE_it_support_handbook.pdf"   # terminal only. In the web app, you upload the file.
QUESTION = "How long can I keep a loaner laptop?"   # terminal only. In the web app, you type it.
CHUNK_SIZE = 70               # words per chunk. Lab 10: try 40 or 120.
TOP = 3                       # how many matching chunks are shown on the answer page

url = "https://apim-azr-ue2-bgpt-prd-ucin.azure-api.net/openai/deployments/gpt-5.4-ptu/chat/completions?api-version=2024-10-21"
NO_ANSWER = "The file does not answer this question."   # one fixed sentence, so a script can spot it later
instructions = (
    "Answer the question in plain sentences, using the files below. You may summarize, explain, and combine parts of them.\n"
    "Only if nothing in the files is related to the question, reply with exactly this sentence: " + NO_ANSWER
)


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
    """How many of the question's words (4+ letters) appear in this chunk?"""
    chunk_lower = chunk_text.lower()
    points = 0
    for word in question.lower().split():
        word = word.strip("?.,!\"'")
        if len(word) >= 4 and word in chunk_lower:
            points = points + 1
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
    context = ""
    for name, text in file_texts:
        context = context + "File: " + name + "\n" + text + "\n\n"
    payload = {
        "model": "gpt-5.4-ptu",
        "messages": [{"role": "system", "content": instructions}, {"role": "user", "content": "Files:\n" + context + "Question: " + prompt}],
        "max_completion_tokens": 2000
    }
    response = requests.post(url, headers={"api-key": key}, json=payload)
    data = response.json() if "json" in response.headers.get("Content-Type", "") else {}   # some errors are not JSON
    if "choices" not in data:
        return "The API said no (status " + str(response.status_code) + "): " + (str(data) if data else response.text[:300])
    return data["choices"][0]["message"]["content"]


# ---------- 5. The web app (Week 9's routes; /ask now takes one or more files; the pages are in Part 7) ----------
app = Flask(__name__)


@app.route("/Skating.png")
def skating_button_image():
  return send_from_directory(app.root_path, "Skating.png")


@app.route("/")
def index():
    return render_template_string(INDEX_PAGE)                # the form: Part 7


@app.route("/health")
def health():
    return jsonify({"status": "ok", "message": "Week 10 app is running."})


@app.route("/ask", methods=["POST"])
def ask():
    prompt = request.form.get("prompt", "").strip()
    uploads = [u for u in request.files.getlist("file") if u.filename != ""]   # one or more files
    if prompt == "" or uploads == []:
        return render_template_string(RESULT_PAGE, files=[], prompt=prompt, chunks=[],
                                      answer="Choose at least one file and type a question first.")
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
    if key == "PASTE-YOUR-KEY-HERE":
        print("No key yet: chunks.txt is saved, but nothing was sent. Put your key on line 12 to get an answer.")
        return
    answer = ask_files([(FILE_NAME, text)], QUESTION)                    # 4. the model reads the whole file
    print("Answer:", answer)
    with open("answer.txt", "w", encoding="utf-8") as file:
        file.write(answer)
    print("Saved chunks.txt and answer.txt. Check the answer against chunks.txt.")


# ---------- 7. The page: how it looks (STYLE) and what it shows (two pages) ----------
# Live coding happens here: change STYLE or a page, save, and refresh the browser.
# Asking BearcatGPT for help? Copy only this part, never the whole file: your key is on line 12.

STYLE = """
/* Make it yours: change these values first. */
:root {
  --brand: #3D8A60;      /* your project's color: header, button, score labels */
  --page: #838A85;       /* the page background */
  --text: #000000;       /* normal text */
  --muted: #0F0F0F;      /* small, less important text */
}

/* Step 1. One readable column in the middle of the page */
body {
  font-family: Arial, sans-serif;
  color: var(--text);
  background: var(--page);
  max-width: 760px;
  margin: 0 auto;
  padding: 0 16px 40px;
  line-height: 1.5;
}

/* Step 2. A header bar: the biggest thing on the page says what the app is */
.header {
  background: var(--brand) url("/Skating.png") center / cover no-repeat;
  color: white;
  padding: 20px 24px;
  border-radius: 0 0 12px 12px;
  margin-bottom: 24px;
}
.header h1 { margin: 0 0 4px; }
.header p { margin: 0; }

/* Step 3. Cards: a white box groups things that belong together */
.card {
  background: white;
  border-radius: 12px;
  padding: 20px 24px;
  margin-bottom: 24px;
  box-shadow: 0 1px 4px rgba(0, 0, 0, 0.1);
}
label { display: block; font-weight: bold; margin: 12px 0 6px; }
input, textarea { width: 100%; box-sizing: border-box; font: inherit; padding: 8px; }
button, .button {
  display: inline-block;
  margin-top: 16px;
  background: var(--brand);
  color: white;
  border: none;
  border-radius: 8px;
  padding: 10px 20px;
  font: inherit;
  font-weight: bold;
  text-decoration: none;
}
.answer { font-size: 18px; white-space: pre-wrap; border-left: 6px solid var(--brand); }

/* Step 4. One card per chunk, with a small score label */
.chunk {
  background: white;
  border: 1px solid #e5e7eb;
  border-radius: 10px;
  padding: 12px 16px;
  margin-bottom: 12px;
}
.chunk p { margin: 8px 0 0; color: var(--muted); font-size: 14px; }
.score { background: var(--brand); color: white; border-radius: 10px; padding: 2px 8px; font-size: 12px; }

/* Small notes */
.note { color: var(--muted); font-size: 14px; }
"""

# The form. The <style> line puts STYLE into the page.
INDEX_PAGE = """<!doctype html>
<html lang="en">
  <head>
    <meta charset="utf-8">
    <title>Chat With Your File</title>
    <style>""" + STYLE + """</style>
  </head>
  <body>
    <header class="header">
      <h1>Chat With Your File</h1>
      <p>Upload a file, ask one question, and check the answer against its chunks.</p>
    </header>
    <form class="card" action="/ask" method="post" enctype="multipart/form-data">
      <label for="file">Your files: one or more (.txt, .csv, .md, .pdf, .docx)</label>
      <input type="file" id="file" name="file" accept=".txt,.csv,.md,.pdf,.docx" multiple>
      <label for="prompt">Your question</label>
      <textarea id="prompt" name="prompt" rows="3">How long can I keep a loaner laptop?</textarea>
      <button type="submit">Click here to learn the answer!</button>
    </form>
    <p class="note">Use fictional or public files only. The model reads all your files; the three chunks that best match your question are shown under the answer.</p>
  </body>
</html>"""

# The answer page. {{ name }} prints a value from Python; {% for %} repeats one block per chunk.
RESULT_PAGE = """<!doctype html>
<html lang="en">
  <head>
    <meta charset="utf-8">
    <title>Answer</title>
    <style>""" + STYLE + """</style>
  </head>
  <body>
    <header class="header">
      <h1>Answer</h1>
      <p><strong>Files:</strong> {{ files|join(", ") }} &middot; <strong>Question:</strong> {{ prompt }}</p>
    </header>
    <div class="card answer">{{ answer }}</div>
    <h2>Chunks that match your question</h2>
    {% if total %}<p class="note">{{ words }} words &rarr; {{ total }} chunks. The model read all of them; the {{ chunks|length }} that match best are below.</p>{% endif %}
    {% for chunk in chunks %}
      <div class="chunk">
        <strong>{{ chunk.id }}</strong> <span class="score">score {{ chunk.score }}</span> <span class="note">{{ chunk.file }}</span>
        <p>{{ chunk.text }}</p>
      </div>
    {% endfor %}
    <a class="button" href="/">Ask another question</a>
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
#   The API said no (status 401) -> the key on line 12 is wrong or old
#   The API said no (status 413, 500, or 504) -> your files are too long for one question: try one shorter file
#   Address already in use       -> another app (Week 9?) is still running: press Control+C in its terminal
#   Page looks the same after a change -> save app.py; Flask restarts by itself; then Cmd+Shift+R (Windows: Ctrl+F5)
#   FileNotFoundError            -> terminal only: put app.py and your file in the same folder, and open that folder
#   Windows: use py instead of python3.
# Before you submit, put PASTE-YOUR-KEY-HERE back on line 12.

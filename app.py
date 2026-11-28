from flask import Flask, render_template, request, jsonify, redirect, url_for, session
from google import genai
from google.genai import types
import os
import json
import base64
import hashlib
import re
from dotenv import load_dotenv
from functools import wraps

load_dotenv()

app = Flask(__name__)
app.secret_key = os.getenv("SECRET_KEY", "qcraft-ai-secret-2024")

api_key = os.getenv("GOOGLE_API_KEY")
client = genai.Client(api_key=api_key) if api_key else None
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-3.8-flash")

# Vercel has a read-only filesystem except /tmp
BASE_DIR   = os.path.dirname(os.path.abspath(__file__))
SEED_FILE  = os.path.join(BASE_DIR, "users.json")
USERS_FILE = "/tmp/users.json" if os.environ.get("VERCEL") else SEED_FILE


def _init_users_file():
    """On Vercel, copy bundled users.json to /tmp on first cold start."""
    if USERS_FILE != SEED_FILE and not os.path.exists(USERS_FILE):
        import shutil
        if os.path.exists(SEED_FILE):
            shutil.copy(SEED_FILE, USERS_FILE)


def load_users():
    _init_users_file()
    target = USERS_FILE if os.path.exists(USERS_FILE) else SEED_FILE
    if os.path.exists(target):
        with open(target, "r") as f:
            return json.load(f)
    return {}


def save_users(users):
    _init_users_file()
    with open(USERS_FILE, "w") as f:
        json.dump(users, f, indent=2)


def hash_password(password):
    return hashlib.sha256(password.encode()).hexdigest()


def get_json_payload():
    if request.is_json:
        try:
            payload = request.get_json(silent=True)
        except Exception:
            payload = None
        if isinstance(payload, dict):
            return payload

    if request.form:
        return request.form.to_dict()

    if request.values:
        return request.values.to_dict()

    return {}


def login_required(f):
    @wraps(f)
    def decorated_function(*args, **kwargs):
        if "user" not in session:
            return redirect(url_for("login_page"))
        return f(*args, **kwargs)
    return decorated_function


PAPER_PROMPT = """You are an expert educational question paper generator for university/college exams.

Generate a structured question paper based on the following content:

---
{content}
---

Subject: {subject}
Difficulty Level: {difficulty}

Requirements:
- Generate questions ONLY from the provided content
- Difficulty adjustments:
  * Easy: Remember/Understand level — factual, definitional questions
  * Medium: Apply/Analyze level — explanatory questions
  * Hard: Evaluate/Create level — critical thinking questions

Generate questions in exactly 3 sections with these counts:

SECTION A — {a_total} questions (students answer any {a_answer}, {a_marks} marks each):
- Short answer questions: Define, Write, Mention, List out, What is, Write down
- CO1 level, BL1-BL2

SECTION B — {b_total} questions (students answer any {b_answer}, {b_marks} marks each):
- Elaborate/explain/discuss type questions
- CO1 & 2 or CO1 & 3 level, BL3-BL4

SECTION C — {c_total} questions (students answer any {c_answer}, {c_marks} marks each):
- Evaluate/summarize/analyze type questions
- CO1 & 2 or CO1 & 3 level, BL5-BL6

Return ONLY a valid JSON object — no markdown, no code blocks, no extra text:
{{
  "section_a": [
    {{"q": "question text here", "co": "CO1", "bl": "BL1"}}
    ... exactly {a_total} items
  ],
  "section_b": [
    {{"q": "question text here", "co": "CO1 & 2", "bl": "BL3"}}
    ... exactly {b_total} items
  ],
  "section_c": [
    {{"q": "question text here", "co": "CO1 & 2", "bl": "BL5"}}
    ... exactly {c_total} items
  ]
}}"""

OCR_PROMPT = "Extract all the text content from this image. Return only the extracted text, preserving the original structure as much as possible."


# Auth routes
@app.route("/login", methods=["GET"])
def login_page():
    if "user" in session:
        return redirect(url_for("index"))
    return render_template("login.html")


@app.route("/login", methods=["POST"])
def login():
    data = get_json_payload()
    email = str(data.get("email", "")).strip().lower()
    phone = str(data.get("phone", "")).strip()
    password = str(data.get("password", ""))

    if not email or not phone or not password:
        return jsonify({"error": "All fields are required"}), 400

    if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email):
        return jsonify({"error": "Please enter a valid email address"}), 400

    users = load_users()

    if email not in users:
        return jsonify({"error": "Account not found. Please sign up first."}), 401

    user = users[email]

    if user.get("phone") != phone:
        return jsonify({"error": "Phone number does not match"}), 401

    if user.get("password") != hash_password(password):
        return jsonify({"error": "Incorrect password"}), 401

    session["user"] = {
        "email": email,
        "firstName": user["firstName"],
        "lastName": user["lastName"]
    }

    return jsonify({"message": "Login successful"})


@app.route("/signup", methods=["GET"])
def signup_page():
    if "user" in session:
        return redirect(url_for("index"))
    return render_template("signup.html")


@app.route("/signup", methods=["POST"])
def signup():
    data = get_json_payload()
    first_name = str(data.get("firstName", "")).strip()
    last_name = str(data.get("lastName", "")).strip()
    email = str(data.get("email", "")).strip().lower()
    phone = str(data.get("phone", "")).strip()
    password = str(data.get("password", ""))
    confirm_password = str(data.get("confirmPassword", ""))

    if not all([first_name, last_name, email, phone, password]):
        return jsonify({"error": "All fields are required"}), 400

    if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email):
        return jsonify({"error": "Please enter a valid email address"}), 400

    if len(password) < 6:
        return jsonify({"error": "Password must be at least 6 characters"}), 400

    if password != confirm_password:
        return jsonify({"error": "Passwords do not match"}), 400

    users = load_users()

    if email in users:
        return jsonify({"error": "An account with this email already exists"}), 400

    for existing in users.values():
        if existing.get("phone") == phone:
            return jsonify({"error": "An account with this phone number already exists"}), 400

    users[email] = {
        "firstName": first_name,
        "lastName": last_name,
        "email": email,
        "phone": phone,
        "password": hash_password(password)
    }

    save_users(users)

    return jsonify({"message": "Account created successfully"})


@app.route("/logout")
def logout():
    session.pop("user", None)
    return redirect(url_for("login_page"))


@app.route("/")
@login_required
def index():
    return render_template("index.html", user=session.get("user"))


@app.route("/generate-paper", methods=["POST"])
@login_required
def generate_paper():
    data = get_json_payload()
    if not data:
        return jsonify({"error": "Request body is required"}), 400

    content = str(data.get("content", "")).strip()
    image_data = data.get("image", "")
    subject = str(data.get("subject", "General")).strip()
    difficulty = str(data.get("difficulty", "Medium")).strip()

    if not content and not image_data:
        return jsonify({"error": "Please provide text content or upload an image"}), 400

    if client is None:
        return jsonify({"error": "Google API key is not configured."}), 503

    try:
        # If image provided, extract text via Gemini vision
        if image_data:
            # Strip data URL prefix if present
            if "," in image_data:
                raw = image_data.split(",", 1)[1]
                mime = image_data.split(";")[0].split(":")[1]
            else:
                raw = image_data
                mime = "image/jpeg"

            try:
                image_bytes = base64.b64decode(raw)
            except (TypeError, ValueError):
                return jsonify({"error": "The uploaded image is invalid."}), 400

            image_part = types.Part.from_bytes(data=image_bytes, mime_type=mime)

            ocr_response = client.models.generate_content(
                model=GEMINI_MODEL,
                contents=[image_part, OCR_PROMPT]
            )
            extracted_text = ocr_response.text.strip()
            # Combine with any manually entered content
            content = extracted_text + ("\n\n" + content if content else "")

        if len(content) < 30:
            return jsonify({"error": "Content is too short to generate questions. Please provide more text."}), 400

        # Section config from frontend, fallback to 25-mark defaults
        sec = data.get("section_config", {
            "a": {"totalQ": 7,  "answerQ": 5, "marks": 2},
            "b": {"totalQ": 2,  "answerQ": 1, "marks": 5},
            "c": {"totalQ": 2,  "answerQ": 1, "marks": 10}
        })
        a, b, c = sec.get("a", {}), sec.get("b", {}), sec.get("c", {})

        prompt = PAPER_PROMPT.format(
            content=content,
            subject=subject,
            difficulty=difficulty,
            a_total=a.get("totalQ", 7),   a_answer=a.get("answerQ", 5),  a_marks=a.get("marks", 2),
            b_total=b.get("totalQ", 2),   b_answer=b.get("answerQ", 1),  b_marks=b.get("marks", 5),
            c_total=c.get("totalQ", 2),   c_answer=c.get("answerQ", 1),  c_marks=c.get("marks", 10)
        )

        response = client.models.generate_content(
            model=GEMINI_MODEL,
            contents=prompt
        )

        raw_text = response.text.strip()

        # Strip markdown code blocks if present
        raw_text = re.sub(r"^```[a-z]*\n?", "", raw_text)
        raw_text = re.sub(r"\n?```$", "", raw_text)
        raw_text = raw_text.strip()

        questions = json.loads(raw_text)

        # Validate structure
        if not all(k in questions for k in ["section_a", "section_b", "section_c"]):
            return jsonify({"error": "AI returned unexpected format. Please try again."}), 500

        return jsonify({"questions": questions})

    except json.JSONDecodeError:
        return jsonify({"error": "Failed to parse AI response. Please try again."}), 500
    except Exception as e:
        error_msg = str(e)
        if "API_KEY_INVALID" in error_msg or "invalid" in error_msg.lower():
            return jsonify({"error": "Invalid API key. Please check your configuration."}), 401
        return jsonify({"error": error_msg}), 500


if __name__ == "__main__":
    app.run(debug=True, port=5000)

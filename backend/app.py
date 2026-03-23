from flask import Flask, request, jsonify, render_template, Response, redirect, url_for, session
from werkzeug.security import generate_password_hash, check_password_hash
import sqlite3
from pathlib import Path
from datetime import datetime
from functools import wraps
import random
import os
import smtplib
from email.message import EmailMessage
import logging
from collections import defaultdict, deque
import webbrowser
from model import predict_salary as predict_salary_ml

app = Flask(__name__, template_folder='../frontend/templates',
            static_folder='../frontend/static')
app.secret_key = os.getenv("APP_SECRET_KEY", "dev_change_me")

USD_TO_INR = 83.5
MIN_WORK_YEAR = 2020
MAX_WORK_YEAR = 2030
ALLOWED_EXPERIENCE_LEVELS = {
    "Fresher/Intern", "Entry-level", "Mid-level", "Senior-level", "Executive-level"
}
ALLOWED_EMPLOYMENT_TYPES = {"Full-time", "Part-time", "Contract", "Freelance"}
ALLOWED_WORK_MODELS = {"On-site", "Hybrid", "Remote"}
ALLOWED_COMPANY_SIZES = {"Small", "Medium", "Large"}
ROLE_OPTIONS = ["candidate", "employer", "interviewer", "coach", "mentor", "others"]
BASE_DIR = Path(__file__).resolve().parent
DB_PATH = BASE_DIR / "data" / "app.db"
LOG_PATH = BASE_DIR / "data" / "app.log"


def get_db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    with get_db() as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                email TEXT NOT NULL UNIQUE,
                role TEXT NOT NULL,
                password_hash TEXT NOT NULL,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                last_login_at TEXT
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS password_reset_codes (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                email TEXT NOT NULL,
                code TEXT NOT NULL,
                expires_at TEXT NOT NULL,
                used INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL
            )
        """)
        conn.commit()


def get_user_by_email(email):
    with get_db() as conn:
        row = conn.execute("SELECT * FROM users WHERE email = ?", (email,)).fetchone()
        return dict(row) if row else None


def create_user(name, email, role, password):
    now = datetime.utcnow().isoformat(timespec='seconds')
    password_hash = generate_password_hash(password)
    with get_db() as conn:
        conn.execute(
            """
            INSERT INTO users (name, email, role, password_hash, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (name, email, role, password_hash, now, now)
        )
        conn.commit()


def update_user_password(email, new_password):
    now = datetime.utcnow().isoformat(timespec='seconds')
    password_hash = generate_password_hash(new_password)
    with get_db() as conn:
        conn.execute(
            "UPDATE users SET password_hash = ?, updated_at = ? WHERE email = ?",
            (password_hash, now, email)
        )
        conn.commit()


def mark_last_login(email):
    now = datetime.utcnow().isoformat(timespec='seconds')
    with get_db() as conn:
        conn.execute(
            "UPDATE users SET last_login_at = ?, updated_at = ? WHERE email = ?",
            (now, now, email)
        )
        conn.commit()


init_db()

LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
logging.basicConfig(
    filename=str(LOG_PATH),
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s",
)
logger = logging.getLogger("salary-predictor")

# Basic sliding-window rate limiter
RATE_LIMITS = {
    "auth": (10, 60),          # 10 requests / 60s
    "assistant": (30, 60),     # 30 requests / 60s
}
RATE_BUCKETS = defaultdict(deque)


def login_required(fn):
    @wraps(fn)
    def wrapper(*args, **kwargs):
        if not session.get('auth_user_email'):
            return redirect(url_for('signin'))
        return fn(*args, **kwargs)
    return wrapper


def admin_required(fn):
    @wraps(fn)
    def wrapper(*args, **kwargs):
        if not session.get('auth_user_email'):
            return redirect(url_for('signin'))
        if session.get('auth_user_role') != 'employer':
            return redirect(url_for('home'))
        return fn(*args, **kwargs)
    return wrapper


def get_client_key():
    forwarded = (request.headers.get("X-Forwarded-For") or "").strip()
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.remote_addr or "unknown"


def is_rate_limited(scope):
    limit, window = RATE_LIMITS[scope]
    key = f"{scope}:{get_client_key()}"
    now = datetime.utcnow().timestamp()
    q = RATE_BUCKETS[key]
    while q and now - q[0] > window:
        q.popleft()
    if len(q) >= limit:
        return True
    q.append(now)
    return False


def log_event(event, **fields):
    try:
        logger.info("%s | %s", event, fields)
    except Exception:
        pass


@app.context_processor
def inject_site_config():
    return {
        "site_year": datetime.utcnow().year,
        "ga_id": os.getenv("GA_MEASUREMENT_ID", ""),
        "adsense_client": os.getenv("ADSENSE_CLIENT_ID", ""),
    }


def create_password_reset_code(email):
    code = f"{random.randint(0, 999999):06d}"
    now = datetime.utcnow()
    expires_at = now.timestamp() + (15 * 60)
    with get_db() as conn:
        conn.execute(
            """
            INSERT INTO password_reset_codes (email, code, expires_at, used, created_at)
            VALUES (?, ?, ?, 0, ?)
            """,
            (email, code, str(expires_at), now.isoformat(timespec='seconds'))
        )
        conn.commit()
    return code


def send_reset_code_email(email, code):
    smtp_host = os.getenv("SMTP_HOST", "").strip()
    smtp_port = safe_int(os.getenv("SMTP_PORT", "587"), 587)
    smtp_user = os.getenv("SMTP_USER", "").strip()
    smtp_pass = os.getenv("SMTP_PASS", "").strip()
    from_email = os.getenv("SMTP_FROM", smtp_user).strip()

    if not (smtp_host and smtp_user and smtp_pass and from_email):
        return False, "SMTP is not configured. Set SMTP_HOST, SMTP_PORT, SMTP_USER, SMTP_PASS, SMTP_FROM."

    msg = EmailMessage()
    msg["Subject"] = "Salary Predictor Password Reset OTP"
    msg["From"] = from_email
    msg["To"] = email
    msg.set_content(
        f"Your OTP code is: {code}\n"
        "This code is valid for 15 minutes.\n"
        "If you did not request this, please ignore this email."
    )

    try:
        with smtplib.SMTP(smtp_host, smtp_port, timeout=15) as server:
            server.starttls()
            server.login(smtp_user, smtp_pass)
            server.send_message(msg)
        return True, "OTP sent to your email."
    except Exception as e:
        return False, f"Failed to send OTP email: {e}"


def verify_password_reset_code(email, code):
    now_ts = datetime.utcnow().timestamp()
    with get_db() as conn:
        row = conn.execute(
            """
            SELECT * FROM password_reset_codes
            WHERE email = ? AND code = ? AND used = 0
            ORDER BY id DESC LIMIT 1
            """,
            (email, code)
        ).fetchone()
        if not row:
            return False
        if float(row["expires_at"]) < now_ts:
            return False
        conn.execute("UPDATE password_reset_codes SET used = 1 WHERE id = ?", (row["id"],))
        conn.commit()
        return True


def list_users():
    with get_db() as conn:
        rows = conn.execute(
            "SELECT id, name, email, role, created_at, updated_at, last_login_at FROM users ORDER BY id DESC"
        ).fetchall()
        return [dict(r) for r in rows]

INDIA_STATES = [
    "Andhra Pradesh", "Arunachal Pradesh", "Assam", "Bihar", "Chhattisgarh",
    "Goa", "Gujarat", "Haryana", "Himachal Pradesh", "Jharkhand", "Karnataka",
    "Kerala", "Madhya Pradesh", "Maharashtra", "Manipur", "Meghalaya", "Mizoram",
    "Nagaland", "Odisha", "Punjab", "Rajasthan", "Sikkim", "Tamil Nadu",
    "Telangana", "Tripura", "Uttar Pradesh", "Uttarakhand", "West Bengal",
    "Delhi", "Jammu & Kashmir", "Ladakh", "Puducherry", "Chandigarh"
]

INDIA_CITIES = {
    "Karnataka": ["Bengaluru", "Mysuru", "Hubballi", "Mangaluru", "Belagavi", "Shivamogga"],
    "Maharashtra": ["Mumbai", "Pune", "Nagpur", "Nashik", "Aurangabad", "Thane"],
    "Tamil Nadu": ["Chennai", "Coimbatore", "Madurai", "Salem", "Tiruchirappalli", "Tirunelveli"],
    "Telangana": ["Hyderabad", "Warangal", "Nizamabad", "Karimnagar", "Khammam"],
    "Delhi": ["New Delhi", "Noida", "Gurugram", "Faridabad", "Ghaziabad"],
    "West Bengal": ["Kolkata", "Howrah", "Durgapur", "Asansol", "Siliguri"],
    "Gujarat": ["Ahmedabad", "Surat", "Vadodara", "Rajkot", "Gandhinagar"],
    "Uttar Pradesh": ["Lucknow", "Kanpur", "Agra", "Varanasi", "Noida", "Prayagraj"],
    "Rajasthan": ["Jaipur", "Jodhpur", "Udaipur", "Kota", "Ajmer"],
    "Haryana": ["Gurugram", "Faridabad", "Ambala", "Rohtak", "Panipat"],
    "Punjab": ["Chandigarh", "Ludhiana", "Amritsar", "Jalandhar", "Patiala"],
    "Kerala": ["Thiruvananthapuram", "Kochi", "Kozhikode", "Thrissur", "Kollam"],
    "Andhra Pradesh": ["Visakhapatnam", "Vijayawada", "Guntur", "Tirupati", "Kakinada"],
    "Madhya Pradesh": ["Bhopal", "Indore", "Gwalior", "Jabalpur", "Ujjain"],
    "Bihar": ["Patna", "Gaya", "Bhagalpur", "Muzaffarpur", "Darbhanga"],
    "Odisha": ["Bhubaneswar", "Cuttack", "Rourkela", "Sambalpur"],
    "Assam": ["Guwahati", "Dibrugarh", "Silchar", "Jorhat"],
    "Jharkhand": ["Ranchi", "Jamshedpur", "Dhanbad", "Bokaro"],
    "Chhattisgarh": ["Raipur", "Bhilai", "Bilaspur", "Korba"],
    "Uttarakhand": ["Dehradun", "Haridwar", "Rishikesh", "Haldwani"],
    "Himachal Pradesh": ["Shimla", "Manali", "Dharamshala", "Solan"],
    "Goa": ["Panaji", "Margao", "Vasco da Gama", "Mapusa"],
    "Puducherry": ["Puducherry"],
    "Chandigarh": ["Chandigarh"],
    "Jammu & Kashmir": ["Srinagar", "Jammu", "Anantnag"],
    "Ladakh": ["Leh", "Kargil"],
    "Sikkim": ["Gangtok"],
    "Tripura": ["Agartala"],
    "Arunachal Pradesh": ["Itanagar"],
    "Meghalaya": ["Shillong"],
    "Mizoram": ["Aizawl"],
    "Nagaland": ["Kohima"],
    "Manipur": ["Imphal"]
}

US_STATES = [
    "Alabama","Alaska","Arizona","Arkansas","California","Colorado",
    "Connecticut","Delaware","Florida","Georgia","Hawaii","Idaho",
    "Illinois","Indiana","Iowa","Kansas","Kentucky","Louisiana",
    "Maine","Maryland","Massachusetts","Michigan","Minnesota",
    "Mississippi","Missouri","Montana","Nebraska","Nevada",
    "New Hampshire","New Jersey","New Mexico","New York",
    "North Carolina","North Dakota","Ohio","Oklahoma","Oregon",
    "Pennsylvania","Rhode Island","South Carolina","South Dakota",
    "Tennessee","Texas","Utah","Vermont","Virginia","Washington",
    "West Virginia","Wisconsin","Wyoming","Washington D.C."
]

UK_CITIES  = ["London","Manchester","Birmingham","Leeds","Glasgow",
               "Liverpool","Bristol","Edinburgh","Sheffield","Cardiff",
               "Belfast","Leicester","Coventry","Nottingham","Newcastle"]
CANADA_CITIES = ["Toronto","Vancouver","Montreal","Calgary","Ottawa",
                  "Edmonton","Winnipeg","Quebec City","Hamilton",
                  "Mississauga","Brampton","Surrey","Halifax","Victoria"]

SKILLS_LIST = [
    "Python","SQL","Machine Learning","Deep Learning","NLP",
    "Computer Vision","TensorFlow","PyTorch","Scikit-learn",
    "Power BI","Tableau","Excel","R","Spark","Hadoop",
    "AWS","GCP","Azure","Docker","Kubernetes","Git",
    "LangChain","HuggingFace","OpenCV","FastAPI","Flask",
    "Pandas","NumPy","Statistics","Data Visualization",
    "Feature Engineering","MLOps","Prompt Engineering"
]

# ── Real 2026 India market data (INR/year) ──────────────────────────────────
INDIA_SALARY_DATA = {
    "ML Engineer": {
        "Fresher/Intern": 480000,  "Entry-level": 900000,
        "Mid-level": 1800000,      "Senior-level": 3500000,
        "Executive-level": 6500000
    },
    "Data Scientist": {
        "Fresher/Intern": 450000,  "Entry-level": 850000,
        "Mid-level": 1600000,      "Senior-level": 3200000,
        "Executive-level": 6000000
    },
    "AI Engineer": {
        "Fresher/Intern": 500000,  "Entry-level": 950000,
        "Mid-level": 1900000,      "Senior-level": 3800000,
        "Executive-level": 7000000
    },
    "NLP Engineer": {
        "Fresher/Intern": 480000,  "Entry-level": 920000,
        "Mid-level": 1850000,      "Senior-level": 3600000,
        "Executive-level": 6800000
    },
    "Computer Vision Engineer": {
        "Fresher/Intern": 480000,  "Entry-level": 900000,
        "Mid-level": 1800000,      "Senior-level": 3500000,
        "Executive-level": 6500000
    },
    "MLOps Engineer": {
        "Fresher/Intern": 460000,  "Entry-level": 880000,
        "Mid-level": 1750000,      "Senior-level": 3400000,
        "Executive-level": 6200000
    },
    "Data Engineer": {
        "Fresher/Intern": 420000,  "Entry-level": 780000,
        "Mid-level": 1500000,      "Senior-level": 2800000,
        "Executive-level": 5500000
    },
    "Data Analyst": {
        "Fresher/Intern": 350000,  "Entry-level": 600000,
        "Mid-level": 1100000,      "Senior-level": 2000000,
        "Executive-level": 4000000
    },
    "BI Developer": {
        "Fresher/Intern": 320000,  "Entry-level": 550000,
        "Mid-level": 1000000,      "Senior-level": 1800000,
        "Executive-level": 3500000
    },
    "Software Engineer": {
        "Fresher/Intern": 400000,  "Entry-level": 700000,
        "Mid-level": 1400000,      "Senior-level": 2800000,
        "Executive-level": 5500000
    },
    "Full Stack Developer": {
        "Fresher/Intern": 380000,  "Entry-level": 680000,
        "Mid-level": 1300000,      "Senior-level": 2600000,
        "Executive-level": 5000000
    },
    "Backend Developer": {
        "Fresher/Intern": 360000,  "Entry-level": 650000,
        "Mid-level": 1250000,      "Senior-level": 2500000,
        "Executive-level": 4800000
    },
    "DevOps Engineer": {
        "Fresher/Intern": 400000,  "Entry-level": 750000,
        "Mid-level": 1500000,      "Senior-level": 2900000,
        "Executive-level": 5500000
    },
    "Cloud/Architect": {
        "Fresher/Intern": 450000,  "Entry-level": 850000,
        "Mid-level": 1700000,      "Senior-level": 3200000,
        "Executive-level": 6000000
    },
    "Product Manager": {
        "Fresher/Intern": 400000,  "Entry-level": 800000,
        "Mid-level": 1600000,      "Senior-level": 3000000,
        "Executive-level": 6000000
    },
    "Manager/Lead": {
        "Fresher/Intern": 500000,  "Entry-level": 1000000,
        "Mid-level": 2000000,      "Senior-level": 4000000,
        "Executive-level": 8000000
    },
    "Database Administrator": {
        "Fresher/Intern": 320000,  "Entry-level": 580000,
        "Mid-level": 1100000,      "Senior-level": 2000000,
        "Executive-level": 3800000
    },
    "Data Science Intern":  {"Fresher/Intern": 300000, "Entry-level": 420000,
                              "Mid-level": 600000, "Senior-level": 900000, "Executive-level": 1200000},
    "ML Intern":            {"Fresher/Intern": 320000, "Entry-level": 450000,
                              "Mid-level": 650000, "Senior-level": 950000, "Executive-level": 1300000},
    "Software Intern":      {"Fresher/Intern": 280000, "Entry-level": 400000,
                              "Mid-level": 580000, "Senior-level": 850000, "Executive-level": 1100000},
    "Data Analyst Intern":  {"Fresher/Intern": 260000, "Entry-level": 380000,
                              "Mid-level": 550000, "Senior-level": 800000, "Executive-level": 1000000},
}

# ── Real 2026 US market data (USD/year) ────────────────────────────────────
US_SALARY_DATA = {
    "ML Engineer":              {"Fresher/Intern": 85000,  "Entry-level": 130000,
                                  "Mid-level": 175000,      "Senior-level": 230000, "Executive-level": 320000},
    "Data Scientist":           {"Fresher/Intern": 80000,  "Entry-level": 120000,
                                  "Mid-level": 160000,      "Senior-level": 210000, "Executive-level": 290000},
    "AI Engineer":              {"Fresher/Intern": 90000,  "Entry-level": 140000,
                                  "Mid-level": 190000,      "Senior-level": 250000, "Executive-level": 350000},
    "NLP Engineer":             {"Fresher/Intern": 85000,  "Entry-level": 130000,
                                  "Mid-level": 175000,      "Senior-level": 235000, "Executive-level": 320000},
    "Computer Vision Engineer": {"Fresher/Intern": 85000,  "Entry-level": 128000,
                                  "Mid-level": 172000,      "Senior-level": 228000, "Executive-level": 310000},
    "MLOps Engineer":           {"Fresher/Intern": 82000,  "Entry-level": 125000,
                                  "Mid-level": 168000,      "Senior-level": 222000, "Executive-level": 305000},
    "Data Engineer":            {"Fresher/Intern": 78000,  "Entry-level": 115000,
                                  "Mid-level": 155000,      "Senior-level": 205000, "Executive-level": 280000},
    "Data Analyst":             {"Fresher/Intern": 60000,  "Entry-level": 85000,
                                  "Mid-level": 115000,      "Senior-level": 155000, "Executive-level": 210000},
    "Software Engineer":        {"Fresher/Intern": 75000,  "Entry-level": 110000,
                                  "Mid-level": 150000,      "Senior-level": 200000, "Executive-level": 275000},
    "Full Stack Developer":     {"Fresher/Intern": 70000,  "Entry-level": 105000,
                                  "Mid-level": 140000,      "Senior-level": 185000, "Executive-level": 255000},
    "DevOps Engineer":          {"Fresher/Intern": 72000,  "Entry-level": 108000,
                                  "Mid-level": 148000,      "Senior-level": 195000, "Executive-level": 265000},
    "Cloud/Architect":          {"Fresher/Intern": 80000,  "Entry-level": 120000,
                                  "Mid-level": 165000,      "Senior-level": 220000, "Executive-level": 300000},
    "Manager/Lead":             {"Fresher/Intern": 90000,  "Entry-level": 130000,
                                  "Mid-level": 175000,      "Senior-level": 240000, "Executive-level": 340000},
    "Product Manager":          {"Fresher/Intern": 82000,  "Entry-level": 120000,
                                  "Mid-level": 160000,      "Senior-level": 215000, "Executive-level": 295000},
    "BI Developer":             {"Fresher/Intern": 58000,  "Entry-level": 80000,
                                  "Mid-level": 110000,      "Senior-level": 148000, "Executive-level": 200000},
}

# ── Company data by role ────────────────────────────────────────────────────
COMPANY_DATA = {
    "ML Engineer":    {
        "india": [("Google India","₹45-80L"), ("Microsoft India","₹40-70L"),
                  ("Amazon India","₹35-65L"), ("Flipkart","₹30-55L"), ("Swiggy","₹25-45L")],
        "us":    [("Google","$200-350K"), ("Meta","$210-370K"),
                  ("OpenAI","$250-400K"), ("Microsoft","$180-300K"), ("Amazon","$160-280K")]
    },
    "Data Scientist": {
        "india": [("Google India","₹40-75L"), ("Amazon India","₹35-60L"),
                  ("Walmart Labs","₹30-55L"), ("Razorpay","₹25-45L"), ("PhonePe","₹22-40L")],
        "us":    [("Google","$180-320K"), ("Netflix","$200-350K"),
                  ("Meta","$190-330K"), ("Airbnb","$170-300K"), ("Stripe","$175-310K")]
    },
    "AI Engineer":    {
        "india": [("Google India","₹50-90L"), ("Microsoft India","₹45-80L"),
                  ("Amazon India","₹40-75L"), ("Meesho","₹30-55L"), ("CRED","₹28-50L")],
        "us":    [("OpenAI","$280-450K"), ("Anthropic","$260-420K"),
                  ("Google DeepMind","$250-400K"), ("Meta AI","$230-380K"), ("Microsoft","$200-340K")]
    },
    "Software Engineer": {
        "india": [("Google India","₹35-70L"), ("Microsoft India","₹30-60L"),
                  ("Amazon India","₹28-55L"), ("Infosys","₹8-18L"), ("TCS","₹7-15L")],
        "us":    [("Google","$170-300K"), ("Meta","$180-310K"),
                  ("Apple","$165-290K"), ("Netflix","$190-330K"), ("Stripe","$160-280K")]
    },
    "Data Engineer":  {
        "india": [("Flipkart","₹25-50L"), ("Amazon India","₹28-55L"),
                  ("Zomato","₹20-40L"), ("Ola","₹18-35L"), ("Paytm","₹16-32L")],
        "us":    [("LinkedIn","$155-270K"), ("Uber","$150-260K"),
                  ("Airbnb","$148-255K"), ("Twitter/X","$145-250K"), ("Lyft","$140-245K")]
    },
    "Data Analyst":   {
        "india": [("Deloitte","₹8-16L"), ("EY","₹7-14L"),
                  ("Accenture","₹6-13L"), ("Cognizant","₹5-11L"), ("Wipro","₹5-10L")],
        "us":    [("McKinsey","$95-160K"), ("Deloitte","$88-150K"),
                  ("JPMorgan","$85-145K"), ("Goldman Sachs","$90-155K"), ("IBM","$80-135K")]
    },
}

DEFAULT_COMPANIES = {
    "india": [("TCS","₹6-14L"), ("Infosys","₹7-15L"),
              ("Wipro","₹6-13L"), ("HCL","₹6-12L"), ("Tech Mahindra","₹5-11L")],
    "us":    [("Amazon","$120-200K"), ("Microsoft","$130-210K"),
              ("IBM","$100-180K"), ("Accenture","$95-170K"), ("Salesforce","$110-190K")]
}

SKILL_PREMIUMS = {
    "LangChain": 0.12, "HuggingFace": 0.11, "MLOps": 0.12,
    "PyTorch": 0.09,   "TensorFlow": 0.08,  "Prompt Engineering": 0.13,
    "AWS": 0.08,       "GCP": 0.07,         "Azure": 0.07,
    "Kubernetes": 0.09,"Docker": 0.06,      "Spark": 0.07,
    "Deep Learning": 0.10, "NLP": 0.09,     "Computer Vision": 0.09,
    "Machine Learning": 0.07
}

CITY_MULTIPLIERS = {
    "Bengaluru": 1.20, "Mumbai": 1.15, "Gurugram": 1.15,
    "Hyderabad": 1.12, "Pune": 1.10,  "Chennai": 1.08,
    "Noida": 1.10,     "Delhi": 1.12, "New Delhi": 1.12,
    "Kolkata": 0.92,   "Ahmedabad": 0.90,
    "California": 1.25,"New York": 1.20,"Washington D.C.": 1.18,
    "Washington": 1.15,"Texas": 1.05,  "Florida": 1.02,
    "London": 1.20,    "Toronto": 1.05,"Vancouver": 1.02
}

WORK_MODEL_MULTIPLIERS = {
    "Remote": 1.08, "Hybrid": 1.03, "On-site": 1.0
}

COMPANY_SIZE_MULTIPLIERS = {
    "Large": 1.15, "Medium": 1.0, "Small": 0.88
}

SIMILAR_ROLES = {
    "ML Engineer":    ["AI Engineer", "Data Scientist", "MLOps Engineer"],
    "Data Scientist": ["ML Engineer", "Data Analyst", "AI Engineer"],
    "AI Engineer":    ["ML Engineer", "NLP Engineer", "MLOps Engineer"],
    "Data Engineer":  ["Data Analyst", "Cloud/Architect", "DevOps Engineer"],
    "Data Analyst":   ["BI Developer", "Data Scientist", "Data Engineer"],
    "Software Engineer": ["Full Stack Developer", "Backend Developer", "DevOps Engineer"],
}

SALARY_TIPS = {
    "Fresher/Intern": [
        "🎓 Build 3-4 strong GitHub projects to stand out",
        "📜 Get AWS/GCP certified — adds ₹2-5L premium",
        "🤝 Contribute to open-source AI projects for visibility",
        "💡 Learn LangChain & HuggingFace — highest demand skills in 2026"
    ],
    "Entry-level": [
        "🚀 Specialize in GenAI/LLMs to command 30% higher salary",
        "☁️ Cloud certifications (AWS/Azure) add significant premium",
        "📊 Add end-to-end ML projects with deployment to resume",
        "🎯 Target product companies over service companies for 2x salary"
    ],
    "Mid-level": [
        "👑 Move into tech lead role for 40-60% salary jump",
        "🌐 Apply for remote roles at US companies for USD salary",
        "📝 Get PMP or ML certifications for senior roles",
        "🏢 Lateral move to FAANG can give 80-100% hike"
    ],
    "Senior-level": [
        "💼 Consider Principal/Staff Engineer roles for next level",
        "🌍 Remote US/EU roles can triple your current salary",
        "🎤 Speaking at conferences builds brand & increases offers",
        "📈 Equity/ESOPs at startups can be very lucrative"
    ],
    "Executive-level": [
        "🏆 Board advisory roles add significant compensation",
        "🌐 Global roles at MNCs offer relocation packages",
        "💡 Consulting rates at executive level are very high",
        "📊 Equity compensation can exceed base salary"
    ]
}

DEMAND_DATA = {
    "ML Engineer": {"demand": "Very High", "reason": "GenAI boom driving 45% YoY growth in ML roles"},
    "AI Engineer": {"demand": "Very High", "reason": "Highest demand role of 2026 — every company needs AI"},
    "Data Scientist": {"demand": "High", "reason": "Core analytics role with steady 30% growth"},
    "NLP Engineer": {"demand": "Very High", "reason": "LLM explosion creating massive NLP demand"},
    "Data Engineer": {"demand": "High", "reason": "Data infrastructure critical for AI pipelines"},
    "MLOps Engineer": {"demand": "Very High", "reason": "ML deployment gap creating huge MLOps demand"},
    "Software Engineer": {"demand": "High", "reason": "Always in demand — backbone of tech industry"},
    "Data Analyst": {"demand": "Medium", "reason": "Stable demand but being augmented by AI tools"},
    "DevOps Engineer": {"demand": "High", "reason": "Cloud migration driving DevOps demand globally"},
    "Cloud/Architect": {"demand": "High", "reason": "Cloud adoption at all-time high in 2026"},
    "Product Manager": {"demand": "Medium", "reason": "Stable role with good growth in tech companies"},
    "Manager/Lead": {"demand": "Medium", "reason": "Leadership always valued in growing teams"},
}


def get_salary_prediction(job_title, experience_level, employment_type,
                           work_model, work_year, company_location,
                           company_size, skills, ml_salary_usd=None):

    is_india = "India" in company_location
    is_us    = "United States" in company_location
    is_uk    = "United Kingdom" in company_location
    is_canada= "Canada" in company_location

    # Get base salary
    if ml_salary_usd is not None:
        if is_india:
            base = ml_salary_usd * USD_TO_INR
        else:
            base = ml_salary_usd
    elif is_india:
        role_data = INDIA_SALARY_DATA.get(job_title, INDIA_SALARY_DATA["Data Analyst"])
        base = role_data.get(experience_level, role_data["Entry-level"])
    else:
        role_data = US_SALARY_DATA.get(job_title, US_SALARY_DATA["Data Analyst"])
        base = role_data.get(experience_level, role_data["Entry-level"])
        if is_uk:    base = base * 0.75
        if is_canada:base = base * 0.82

    # Apply multipliers
    city_mult = 1.0
    for city, mult in CITY_MULTIPLIERS.items():
        if city in company_location:
            city_mult = mult
            break

    work_mult    = WORK_MODEL_MULTIPLIERS.get(work_model, 1.0)
    size_mult    = COMPANY_SIZE_MULTIPLIERS.get(company_size, 1.0)

    skill_boost  = sum(SKILL_PREMIUMS.get(s, 0) for s in (skills or []))
    skill_boost  = min(skill_boost, 0.45)

    year_boost   = 1.0 + (max(0, work_year - 2024) * 0.05)

    final_salary = base * city_mult * work_mult * size_mult * (1 + skill_boost) * year_boost

    if is_india:
        salary_inr = round(final_salary)
        salary_usd = round(final_salary / USD_TO_INR)
    else:
        salary_usd = round(final_salary)
        salary_inr = round(final_salary * USD_TO_INR)

    # Market range
    market_low_inr  = round(salary_inr * 0.80)
    market_high_inr = round(salary_inr * 1.22)
    market_low_usd  = round(salary_usd * 0.80)
    market_high_usd = round(salary_usd * 1.22)

    # Companies
    comp_key = "india" if is_india else "us"
    companies_raw = COMPANY_DATA.get(job_title, DEFAULT_COMPANIES).get(comp_key, DEFAULT_COMPANIES[comp_key])
    top_companies  = [c[0] for c in companies_raw]
    top_salaries   = [c[1] for c in companies_raw]

    # Similar roles with salaries
    sim_roles = SIMILAR_ROLES.get(job_title, ["Data Scientist", "ML Engineer", "Data Engineer"])
    sim_salaries = []
    for role in sim_roles:
        if is_india:
            rd = INDIA_SALARY_DATA.get(role, INDIA_SALARY_DATA["Data Analyst"])
            s  = rd.get(experience_level, rd["Entry-level"])
            sim_salaries.append(f"₹{round(s/100000, 1)}L/yr")
        else:
            rd = US_SALARY_DATA.get(role, US_SALARY_DATA["Data Analyst"])
            s  = rd.get(experience_level, rd["Entry-level"])
            sim_salaries.append(f"${s:,}/yr")

    # Skills premium text
    matched_skills = [s for s in (skills or []) if s in SKILL_PREMIUMS]
    if matched_skills:
        total_pct  = round(min(skill_boost, 0.45) * 100)
        skills_prem = f"{', '.join(matched_skills[:3])} adding +{total_pct}% salary premium"
    else:
        skills_prem = "Add in-demand skills like LangChain, PyTorch to boost salary"

    demand_info = DEMAND_DATA.get(job_title, {"demand": "Medium", "reason": "Stable demand in tech market"})
    tips        = SALARY_TIPS.get(experience_level, SALARY_TIPS["Entry-level"])

    return {
        "salary_usd":              salary_usd,
        "salary_inr":              salary_inr,
        "salary_inr_lakh":         round(salary_inr / 100000, 2),
        "confidence":              95,
        "market_low_usd":          market_low_usd,
        "market_high_usd":         market_high_usd,
        "market_low_inr":          market_low_inr,
        "market_high_inr":         market_high_inr,
        "market_low_inr_lakh":     round(market_low_inr / 100000, 1),
        "market_high_inr_lakh":    round(market_high_inr / 100000, 1),
        "top_companies":           top_companies,
        "top_companies_salaries":  top_salaries,
        "skills_premium":          skills_prem,
        "market_demand":           demand_info["demand"],
        "demand_reason":           demand_info["reason"],
        "salary_tips":             tips,
        "similar_roles":           sim_roles,
        "similar_roles_salaries":  sim_salaries,
        "is_india":                is_india,
        "usd_to_inr":              USD_TO_INR
    }


def safe_int(value, default):
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def safe_float(value, default):
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def clamp_work_year(work_year):
    return max(MIN_WORK_YEAR, min(MAX_WORK_YEAR, work_year))


def json_error(message, status=400, details=None):
    payload = {"ok": False, "error": {"message": message}}
    if details:
        payload["error"]["details"] = details
    return jsonify(payload), status


def build_openapi_spec():
    return {
        "openapi": "3.0.3",
        "info": {
            "title": "Salary Predictor API",
            "version": "1.0.0",
            "description": "API for salary prediction and profile comparison."
        },
        "servers": [{"url": "/"}],
        "components": {
            "schemas": {
                "ProfileInput": {
                    "type": "object",
                    "required": [
                        "job_title", "experience_level", "employment_type",
                        "work_model", "work_year", "company_location", "company_size"
                    ],
                    "properties": {
                        "job_title": {"type": "string", "example": "Data Scientist"},
                        "experience_level": {
                            "type": "string",
                            "enum": ["Fresher/Intern", "Entry-level", "Mid-level", "Senior-level", "Executive-level"]
                        },
                        "employment_type": {
                            "type": "string",
                            "enum": ["Full-time", "Part-time", "Contract", "Freelance"]
                        },
                        "work_model": {"type": "string", "enum": ["On-site", "Hybrid", "Remote"]},
                        "work_year": {"type": "integer", "minimum": MIN_WORK_YEAR, "maximum": MAX_WORK_YEAR},
                        "company_location": {"type": "string", "example": "India"},
                        "company_name": {"type": "string", "example": "Google"},
                        "company_size": {"type": "string", "enum": ["Small", "Medium", "Large"]},
                        "skills": {"type": "array", "items": {"type": "string"}, "example": ["Python", "SQL"]}
                    }
                }
            }
        },
        "paths": {
            "/api/health": {
                "get": {
                    "summary": "Service health check",
                    "responses": {
                        "200": {"description": "Healthy service"}
                    }
                }
            },
            "/api/v1/predict": {
                "post": {
                    "summary": "Predict salary for one profile",
                    "requestBody": {
                        "required": True,
                        "content": {
                            "application/json": {
                                "schema": {"$ref": "#/components/schemas/ProfileInput"}
                            }
                        }
                    },
                    "responses": {
                        "200": {"description": "Prediction generated"},
                        "400": {"description": "Validation error"},
                        "500": {"description": "Server error"}
                    }
                }
            },
            "/api/v1/compare": {
                "post": {
                    "summary": "Compare salaries for two profiles",
                    "requestBody": {
                        "required": True,
                        "content": {
                            "application/json": {
                                "schema": {
                                    "type": "object",
                                    "required": ["profiles"],
                                    "properties": {
                                        "profiles": {
                                            "type": "array",
                                            "minItems": 2,
                                            "maxItems": 2,
                                            "items": {"$ref": "#/components/schemas/ProfileInput"}
                                        }
                                    }
                                }
                            }
                        }
                    },
                    "responses": {
                        "200": {"description": "Comparison generated"},
                        "400": {"description": "Validation error"},
                        "500": {"description": "Server error"}
                    }
                }
            }
        }
    }


def validate_profile_payload(profile):
    errors = []
    required = [
        "job_title", "experience_level", "employment_type",
        "work_model", "work_year", "company_location", "company_size"
    ]

    for field in required:
        if profile.get(field) in (None, ""):
            errors.append(f"{field} is required")

    if errors:
        return None, errors

    work_year = safe_int(profile.get("work_year"), None)
    if work_year is None:
        errors.append("work_year must be an integer")
    elif work_year < MIN_WORK_YEAR or work_year > MAX_WORK_YEAR:
        errors.append(f"work_year must be between {MIN_WORK_YEAR} and {MAX_WORK_YEAR}")

    experience_level = profile.get("experience_level")
    if experience_level not in ALLOWED_EXPERIENCE_LEVELS:
        errors.append("experience_level is invalid")

    employment_type = profile.get("employment_type")
    if employment_type not in ALLOWED_EMPLOYMENT_TYPES:
        errors.append("employment_type is invalid")

    work_model = profile.get("work_model")
    if work_model not in ALLOWED_WORK_MODELS:
        errors.append("work_model is invalid")

    company_size = profile.get("company_size")
    if company_size not in ALLOWED_COMPANY_SIZES:
        errors.append("company_size is invalid")

    skills = profile.get("skills", [])
    if not isinstance(skills, list):
        errors.append("skills must be a list")

    normalized = {
        "job_title": str(profile.get("job_title", "")).strip() or "Other",
        "experience_level": experience_level,
        "employment_type": employment_type,
        "work_model": work_model,
        "work_year": clamp_work_year(work_year) if work_year is not None else 2026,
        "company_location": str(profile.get("company_location", "")).strip(),
        "company_name": str(profile.get("company_name", "")).strip(),
        "company_size": company_size,
        "skills": [str(s).strip() for s in skills if str(s).strip()],
    }

    return normalized, errors


def generate_assistant_reply(message, persona=None):
    text = (message or "").strip()
    lowered = text.lower()
    persona_text = (persona or "user").strip().lower()
    role_prefix = f"As a {persona_text}, "
    if not text:
        return "Ask me about salary growth, in-demand skills, interview prep, or role transitions."

    if any(k in lowered for k in ["skill", "skills", "learn", "roadmap"]):
        return (
            role_prefix + "focus on Python, SQL, and one cloud stack first. Then add one specialization: "
            "GenAI/LLMs (LangChain, HuggingFace), MLOps (Docker, Kubernetes), or analytics (Power BI/Tableau). "
            "Build 3 production-style projects and publish them with clear READMEs."
        )

    if any(k in lowered for k in ["salary", "hike", "raise", "increment", "ctc"]):
        return (
            role_prefix + "the fastest salary growth pattern is to choose a niche, ship measurable impact, and switch to product-focused teams "
            "every 2-3 years if growth plateaus. Track your impact with numbers (latency reduced, revenue influenced, "
            "cost saved) and use those metrics in negotiations."
        )

    if any(k in lowered for k in ["interview", "resume", "cv", "preparation"]):
        return (
            role_prefix + "use this interview plan: 1) role-specific fundamentals, 2) 2 strong project deep-dives, 3) mock interviews weekly, "
            "4) quantified resume bullets. Keep one-page resume and tailor it per role."
        )

    if any(k in lowered for k in ["switch", "transition", "move", "career"]):
        return (
            "For role transition, close skill gaps with a 60-day plan: 30 days learning + 30 days project execution. "
            "Target adjacent roles first (Data Analyst -> Data Scientist, Software Engineer -> ML Engineer)."
        )

    if any(k in lowered for k in ["hello", "hi", "hey"]):
        return "Hi. I am your 24/7 career assistant. Ask about salaries, skills, interviews, and career planning."

    return (
        "I can help with salary strategy, skill planning, interview preparation, and role transitions. "
        "Share your target role, current experience level, and location for focused guidance."
    )


def build_negotiation_plan(current_ctc, offered_ctc, target_ctc, role, experience_level, location):
    base_offer = max(offered_ctc, current_ctc)
    target = max(target_ctc, base_offer)
    stretch = round(target * 1.08, 2)
    walk_away = round(max(current_ctc * 1.18, offered_ctc * 1.05), 2)

    gap_pct = 0.0
    if base_offer > 0:
        gap_pct = round(((target - base_offer) / base_offer) * 100, 1)

    script_1 = (
        f"Thanks for the offer for {role} in {location}. I am excited about the role. "
        f"Based on my {experience_level} profile and market benchmarks, I was targeting around {target} LPA."
    )
    script_2 = (
        f"If base cannot move fully, I would like to discuss a structure near {target} LPA via "
        "joining bonus, performance bonus, or an early review cycle."
    )
    script_3 = (
        f"I can close quickly if we can align around {target} LPA. "
        "I can also share impact examples from my recent work to support this range."
    )

    proof_points = [
        f"Current CTC: {current_ctc} LPA",
        f"Offered CTC: {offered_ctc} LPA",
        f"Requested CTC: {target} LPA ({gap_pct}% above current offer)",
        "Impact proof to include: revenue influenced, cost saved, latency reduced, automation delivered",
        "Market proof to include: role-wise salary snapshots for same location and experience",
    ]

    return {
        "anchor_ctc": stretch,
        "target_ctc": target,
        "walk_away_ctc": walk_away,
        "gap_percent": gap_pct,
        "scripts": [script_1, script_2, script_3],
        "proof_points": proof_points,
    }


def progressive_tax(amount, slabs):
    tax = 0.0
    remaining = max(0.0, amount)
    prev_cap = 0.0
    for cap, rate in slabs:
        if remaining <= 0:
            break
        taxable = min(remaining, cap - prev_cap)
        if taxable > 0:
            tax += taxable * rate
            remaining -= taxable
        prev_cap = cap
    if remaining > 0:
        tax += remaining * slabs[-1][1]
    return round(tax, 2)


def estimate_annual_tax(country, gross_annual):
    country = (country or "").strip()
    gross_annual = max(0.0, gross_annual)

    # Practical estimator slabs, not legal filing advice.
    if country == "India":
        # INR slabs (simplified)
        return progressive_tax(gross_annual, [
            (300000, 0.00),
            (700000, 0.05),
            (1000000, 0.10),
            (1200000, 0.15),
            (1500000, 0.20),
            (float("inf"), 0.30),
        ])
    if country == "United States":
        # USD federal-like approximation (single filer style, simplified)
        return progressive_tax(gross_annual, [
            (11600, 0.10),
            (47150, 0.12),
            (100525, 0.22),
            (191950, 0.24),
            (243725, 0.32),
            (609350, 0.35),
            (float("inf"), 0.37),
        ])
    if country == "United Kingdom":
        # GBP-style approximation
        return progressive_tax(gross_annual, [
            (12570, 0.00),
            (50270, 0.20),
            (125140, 0.40),
            (float("inf"), 0.45),
        ])
    if country == "Canada":
        # CAD federal-style approximation
        return progressive_tax(gross_annual, [
            (55867, 0.15),
            (111733, 0.205),
            (173205, 0.26),
            (246752, 0.29),
            (float("inf"), 0.33),
        ])

    # Fallback for other countries
    return round(gross_annual * 0.24, 2)


def build_net_wealth_projection(country, gross_annual, monthly_living_cost,
                                esop_grant_value, vesting_years, other_annual_expenses):
    tax = estimate_annual_tax(country, gross_annual)
    net_after_tax = max(0.0, gross_annual - tax)

    annual_living = max(0.0, monthly_living_cost) * 12
    annual_other = max(0.0, other_annual_expenses)
    annual_esop_vested = 0.0
    if vesting_years > 0:
        annual_esop_vested = max(0.0, esop_grant_value) / vesting_years

    final_take_home = max(0.0, net_after_tax - annual_living - annual_other + annual_esop_vested)

    return {
        "gross_annual": round(gross_annual, 2),
        "estimated_tax": round(tax, 2),
        "net_after_tax": round(net_after_tax, 2),
        "annual_living_cost": round(annual_living, 2),
        "annual_other_expenses": round(annual_other, 2),
        "annual_esop_vested": round(annual_esop_vested, 2),
        "real_take_home_annual": round(final_take_home, 2),
        "real_take_home_monthly": round(final_take_home / 12, 2),
        "savings_rate_percent": round((final_take_home / gross_annual) * 100, 1) if gross_annual > 0 else 0.0,
        "disclaimer": "Estimated real-world projection using simplified tax assumptions; actual tax depends on local law and deductions.",
    }


def build_company_location(data):
    company_location = data.get('company_location', '').strip()
    if company_location == 'India':
        state = data.get('india_state', '').strip()
        city = data.get('india_city', '').strip()
        if city and state:
            return f"{city}, {state}, India"
        if state:
            return f"{state}, India"
        return "India"
    if company_location == 'United States':
        state = data.get('us_state', '').strip()
        if state:
            return f"{state}, United States"
        return "United States"
    if company_location == 'United Kingdom':
        city = data.get('uk_city', '').strip()
        if city:
            return f"{city}, United Kingdom"
        return "United Kingdom"
    if company_location == 'Canada':
        city = data.get('canada_city', '').strip()
        if city:
            return f"{city}, Canada"
        return "Canada"
    return company_location or "Other"


def normalize_country_for_model(company_location):
    if not company_location:
        return "Other"
    if "India" in company_location:
        return "India"
    if "United States" in company_location:
        return "United States"
    if "United Kingdom" in company_location:
        return "United Kingdom"
    if "Canada" in company_location:
        return "Canada"
    return company_location


def try_ml_salary(job_title, experience_level, employment_type,
                  work_model, work_year, company_location, company_size):
    try:
        ml_location = normalize_country_for_model(company_location)
        predicted = predict_salary_ml(
            job_title=job_title,
            experience_level=experience_level,
            employment_type=employment_type,
            work_model=work_model,
            work_year=work_year,
            company_location=ml_location,
            company_size=company_size,
        )
        # Guardrail: ignore non-positive predictions.
        if predicted is None or predicted <= 0:
            return None
        return float(predicted)
    except Exception:
        return None


def get_career_progression(salary_inr, salary_usd, experience_level):
    multipliers = {
        "Fresher/Intern":  {"2_years": 2.2,  "5_years": 3.8,  "10_years": 6.5},
        "Entry-level":     {"2_years": 1.40, "5_years": 2.00, "10_years": 3.00},
        "Mid-level":       {"2_years": 1.30, "5_years": 1.70, "10_years": 2.50},
        "Senior-level":    {"2_years": 1.20, "5_years": 1.50, "10_years": 2.00},
        "Executive-level": {"2_years": 1.10, "5_years": 1.30, "10_years": 1.60}
    }
    m = multipliers.get(experience_level, multipliers["Entry-level"])
    return {
        "current_inr":   salary_inr,
        "current_usd":   salary_usd,
        "2_years_inr":   round(salary_inr * m["2_years"]),
        "2_years_usd":   round(salary_usd * m["2_years"]),
        "5_years_inr":   round(salary_inr * m["5_years"]),
        "5_years_usd":   round(salary_usd * m["5_years"]),
        "10_years_inr":  round(salary_inr * m["10_years"]),
        "10_years_usd":  round(salary_usd * m["10_years"]),
        "2_years_lakh":  round(salary_inr * m["2_years"]  / 100000, 1),
        "5_years_lakh":  round(salary_inr * m["5_years"]  / 100000, 1),
        "10_years_lakh": round(salary_inr * m["10_years"] / 100000, 1),
        "current_lakh":  round(salary_inr / 100000, 1)
    }


@app.route('/')
def home():
    years = list(range(MIN_WORK_YEAR, MAX_WORK_YEAR + 1))
    return render_template('index.html',
                           years=years,
                           india_states=INDIA_STATES,
                           india_cities=INDIA_CITIES,
                           us_states=US_STATES,
                           uk_cities=UK_CITIES,
                           canada_cities=CANADA_CITIES,
                           skills_list=SKILLS_LIST)


@app.route('/about')
def about():
    return render_template('about.html')


@app.route('/privacy')
def privacy():
    return render_template('privacy.html')


@app.route('/terms')
def terms():
    return render_template('terms.html')


@app.route('/faq')
def faq():
    return render_template('faq.html')


@app.route('/contact', methods=['GET', 'POST'])
def contact():
    message = None
    if request.method == 'POST':
        name = (request.form.get('name') or '').strip()
        email = (request.form.get('email') or '').strip()
        inquiry = (request.form.get('inquiry') or '').strip()
        if name and email and inquiry:
            message = "Thanks. Your message has been received."
            log_event("contact_message", name=name, email=email)
        else:
            message = "Please fill all fields."
    return render_template('contact.html', message=message)


@app.route('/blog')
def blog():
    posts = [
        {"slug": "salary-negotiation-2026", "title": "Salary Negotiation Guide for 2026", "excerpt": "Practical steps to negotiate better offers using data."},
        {"slug": "top-ai-skills-2026", "title": "Top AI Skills That Raise Salary in 2026", "excerpt": "Skills with highest compensation impact across roles."},
    ]
    return render_template('blog.html', posts=posts)


@app.route('/blog/<slug>')
def blog_post(slug):
    content = {
        "salary-negotiation-2026": {
            "title": "Salary Negotiation Guide for 2026",
            "body": "Use market ranges, role benchmarks, and quantified impact to negotiate effectively. Prepare anchor, target, and walk-away numbers before the call."
        },
        "top-ai-skills-2026": {
            "title": "Top AI Skills That Raise Salary in 2026",
            "body": "GenAI tooling, MLOps, and cloud deployment skills are consistently adding compensation premiums across AI and data roles."
        },
    }.get(slug)
    if not content:
        return redirect(url_for('blog'))
    return render_template('blog_post.html', post=content)


@app.route('/robots.txt')
def robots_txt():
    host = request.host_url.rstrip("/")
    text = f"User-agent: *\nAllow: /\nSitemap: {host}/sitemap.xml\n"
    return Response(text, mimetype="text/plain")


@app.route('/sitemap.xml')
def sitemap_xml():
    host = request.host_url.rstrip("/")
    urls = [
        "/", "/compare", "/negotiate", "/wealth", "/about", "/privacy",
        "/terms", "/faq", "/contact", "/blog", "/signin", "/signup"
    ]
    body = "".join([f"<url><loc>{host}{u}</loc></url>" for u in urls])
    xml = f'<?xml version="1.0" encoding="UTF-8"?><urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">{body}</urlset>'
    return Response(xml, mimetype="application/xml")


@app.route('/signin', methods=['GET', 'POST'])
def signin():
    message = None
    message_type = None
    if request.method == 'POST':
        if is_rate_limited("auth"):
            return render_template('signin.html',
                                   role_options=ROLE_OPTIONS,
                                   message="Too many attempts. Please try again shortly.",
                                   message_type="error")
        email = (request.form.get('email') or '').strip().lower()
        password = request.form.get('password') or ''
        user = get_user_by_email(email)
        if not user or not check_password_hash(user.get('password_hash', ''), password):
            log_event("signin_failed", email=email)
            message = "Invalid email or password."
            message_type = "error"
        else:
            mark_last_login(email)
            session['auth_user_email'] = email
            session['auth_user_name'] = user.get('name', '')
            session['auth_user_role'] = user.get('role', 'candidate')
            log_event("signin_success", email=email, role=user.get('role'))
            return redirect(url_for('home'))
    return render_template('signin.html',
                           role_options=ROLE_OPTIONS,
                           message=message,
                           message_type=message_type)


@app.route('/logout')
def logout():
    log_event("logout", email=session.get('auth_user_email', 'unknown'))
    session.clear()
    return redirect(url_for('signin'))


@app.route('/signup', methods=['GET', 'POST'])
def signup():
    message = None
    message_type = None
    if request.method == 'POST':
        if is_rate_limited("auth"):
            return render_template('signup.html',
                                   role_options=ROLE_OPTIONS,
                                   message="Too many attempts. Please try again shortly.",
                                   message_type="error")
        name = (request.form.get('name') or '').strip()
        email = (request.form.get('email') or '').strip().lower()
        role = (request.form.get('role') or 'candidate').strip().lower()
        password = request.form.get('password') or ''
        confirm_password = request.form.get('confirm_password') or ''

        if not name or not email or not password:
            message = "Name, email, and password are required."
            message_type = "error"
        elif '@' not in email:
            message = "Please enter a valid email."
            message_type = "error"
        elif role not in ROLE_OPTIONS:
            message = "Invalid role selected."
            message_type = "error"
        elif password != confirm_password:
            message = "Passwords do not match."
            message_type = "error"
        elif get_user_by_email(email):
            log_event("signup_exists", email=email)
            message = "Account already exists. Please sign in."
            message_type = "error"
        else:
            create_user(name=name, email=email, role=role, password=password)
            session['auth_user_email'] = email
            session['auth_user_name'] = name
            session['auth_user_role'] = role
            log_event("signup_success", email=email, role=role)
            return redirect(url_for('home'))

    return render_template('signup.html',
                           role_options=ROLE_OPTIONS,
                           message=message,
                           message_type=message_type)


@app.route('/forgot-password', methods=['GET', 'POST'])
def forgot_password():
    message = None
    message_type = None
    otp_sent = False
    email_value = ""
    if request.method == 'POST':
        if is_rate_limited("auth"):
            return render_template('forgot_password.html',
                                   otp_sent=False,
                                   email_value="",
                                   message="Too many attempts. Please try again shortly.",
                                   message_type="error")
        email = (request.form.get('email') or '').strip().lower()
        email_value = email
        reset_code = (request.form.get('reset_code') or '').strip()
        new_password = request.form.get('new_password') or ''
        confirm_password = request.form.get('confirm_password') or ''
        user = get_user_by_email(email)

        if not email:
            message = "Email is required."
            message_type = "error"
        elif not user:
            log_event("forgot_password_user_missing", email=email)
            message = "No account found for this email."
            message_type = "error"
        elif not reset_code:
            otp_sent = True
            code = create_password_reset_code(email)
            ok, msg = send_reset_code_email(email, code)
            log_event("forgot_password_otp_requested", email=email, otp_sent=ok)
            message = msg
            message_type = "success" if ok else "error"
        elif not verify_password_reset_code(email, reset_code):
            otp_sent = True
            log_event("forgot_password_otp_invalid", email=email)
            message = "Invalid or expired OTP code."
            message_type = "error"
        elif not new_password:
            otp_sent = True
            message = "Please enter a new password."
            message_type = "error"
        elif new_password != confirm_password:
            otp_sent = True
            message = "Passwords do not match."
            message_type = "error"
        else:
            update_user_password(email=email, new_password=new_password)
            log_event("forgot_password_updated", email=email)
            message = "Password updated successfully. You can sign in now."
            message_type = "success"

    return render_template('forgot_password.html',
                           otp_sent=otp_sent,
                           email_value=email_value,
                           message=message,
                           message_type=message_type)


@app.route('/wealth', methods=['GET', 'POST'])
@login_required
def wealth():
    result = None
    payload = {}
    if request.method == 'POST':
        data = request.form
        country = data.get('country', 'India')
        gross_annual = max(0.0, safe_float(data.get('gross_annual'), 0.0))
        monthly_living_cost = max(0.0, safe_float(data.get('monthly_living_cost'), 0.0))
        esop_grant_value = max(0.0, safe_float(data.get('esop_grant_value'), 0.0))
        vesting_years = max(1, safe_int(data.get('vesting_years'), 4))
        other_annual_expenses = max(0.0, safe_float(data.get('other_annual_expenses'), 0.0))

        payload = {
            "country": country,
            "gross_annual": gross_annual,
            "monthly_living_cost": monthly_living_cost,
            "esop_grant_value": esop_grant_value,
            "vesting_years": vesting_years,
            "other_annual_expenses": other_annual_expenses,
        }
        result = build_net_wealth_projection(
            country=country,
            gross_annual=gross_annual,
            monthly_living_cost=monthly_living_cost,
            esop_grant_value=esop_grant_value,
            vesting_years=vesting_years,
            other_annual_expenses=other_annual_expenses,
        )

    return render_template('wealth.html', result=result, payload=payload)


@app.route('/admin/users')
@admin_required
def admin_users():
    log_event("admin_users_view", email=session.get('auth_user_email'))
    users = list_users()
    return render_template('admin_users.html', users=users)


@app.route('/predict', methods=['POST'])
def predict():
    try:
        data             = request.form
        job_title        = data.get('job_title')
        if job_title == 'Other':
            job_title    = data.get('custom_job_title', 'Other')
        experience_level = data.get('experience_level')
        employment_type  = data.get('employment_type')
        work_model       = data.get('work_model')
        work_year        = clamp_work_year(safe_int(data.get('work_year'), 2026))
        company_size     = data.get('company_size')
        company_name     = data.get('company_name', '').strip()
        skills           = request.form.getlist('skills')
        company_location = build_company_location(data)
        ml_salary_usd    = try_ml_salary(job_title, experience_level,
                                         employment_type, work_model,
                                         work_year, company_location,
                                         company_size)

        result      = get_salary_prediction(job_title, experience_level,
                                            employment_type, work_model,
                                            work_year, company_location,
                                            company_size, skills,
                                            ml_salary_usd=ml_salary_usd)
        progression = get_career_progression(result['salary_inr'],
                                             result['salary_usd'],
                                             experience_level)

        return render_template('result.html',
                               result=result,
                               progression=progression,
                               job_title=job_title,
                               experience_level=experience_level,
                               employment_type=employment_type,
                               work_model=work_model,
                               work_year=work_year,
                               company_location=company_location,
                               company_name=company_name,
                               company_size=company_size,
                               skills=skills,
                               usd_to_inr=USD_TO_INR)
    except Exception as e:
        return jsonify({'error': str(e)}), 500


@app.route('/api/health', methods=['GET'])
def api_health():
    return jsonify({
        "ok": True,
        "service": "salary-predictor",
        "version": "v1"
    })


@app.route('/api/openapi.json', methods=['GET'])
def api_openapi():
    return jsonify(build_openapi_spec())


@app.route('/api/docs', methods=['GET'])
def api_docs():
    html = """
<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>Salary Predictor API Docs</title>
  <link rel="stylesheet" href="https://unpkg.com/swagger-ui-dist@5/swagger-ui.css" />
</head>
<body>
  <div id="swagger-ui"></div>
  <script src="https://unpkg.com/swagger-ui-dist@5/swagger-ui-bundle.js"></script>
  <script>
    window.ui = SwaggerUIBundle({
      url: "/api/openapi.json",
      dom_id: "#swagger-ui",
      presets: [SwaggerUIBundle.presets.apis],
      layout: "BaseLayout"
    });
  </script>
</body>
</html>
"""
    return Response(html, mimetype='text/html')


@app.route('/api/v1/predict', methods=['POST'])
def api_predict():
    try:
        payload = request.get_json(silent=True)
        if payload is None:
            return json_error("Expected JSON body", 400)

        profile, errors = validate_profile_payload(payload)
        if errors:
            return json_error("Validation failed", 400, errors)

        ml_salary_usd = try_ml_salary(
            profile["job_title"],
            profile["experience_level"],
            profile["employment_type"],
            profile["work_model"],
            profile["work_year"],
            profile["company_location"],
            profile["company_size"],
        )

        result = get_salary_prediction(
            profile["job_title"],
            profile["experience_level"],
            profile["employment_type"],
            profile["work_model"],
            profile["work_year"],
            profile["company_location"],
            profile["company_size"],
            profile["skills"],
            ml_salary_usd=ml_salary_usd,
        )
        progression = get_career_progression(
            result["salary_inr"], result["salary_usd"], profile["experience_level"]
        )

        return jsonify({
            "ok": True,
            "data": {
                "profile": profile,
                "prediction": result,
                "career_progression": progression,
            }
        })
    except Exception as e:
        return json_error(str(e), 500)


@app.route('/api/v1/compare', methods=['POST'])
def api_compare():
    try:
        payload = request.get_json(silent=True)
        if payload is None:
            return json_error("Expected JSON body", 400)

        profiles = payload.get("profiles")
        if not isinstance(profiles, list) or len(profiles) != 2:
            return json_error("profiles must be an array of exactly 2 items", 400)

        output = []
        for idx, profile_payload in enumerate(profiles, start=1):
            profile, errors = validate_profile_payload(profile_payload)
            if errors:
                return json_error(f"Validation failed for profile_{idx}", 400, errors)

            ml_salary_usd = try_ml_salary(
                profile["job_title"],
                profile["experience_level"],
                profile["employment_type"],
                profile["work_model"],
                profile["work_year"],
                profile["company_location"],
                profile["company_size"],
            )

            result = get_salary_prediction(
                profile["job_title"],
                profile["experience_level"],
                profile["employment_type"],
                profile["work_model"],
                profile["work_year"],
                profile["company_location"],
                profile["company_size"],
                profile["skills"],
                ml_salary_usd=ml_salary_usd,
            )
            output.append({"profile": profile, "prediction": result})

        usd_diff = output[0]["prediction"]["salary_usd"] - output[1]["prediction"]["salary_usd"]
        return jsonify({
            "ok": True,
            "data": {
                "profiles": output,
                "difference": {
                    "salary_usd": usd_diff,
                    "winner": "profile_1" if usd_diff > 0 else ("profile_2" if usd_diff < 0 else "tie")
                }
            }
        })
    except Exception as e:
        return json_error(str(e), 500)


@app.route('/api/v1/assistant', methods=['POST'])
def api_assistant():
    try:
        if is_rate_limited("assistant"):
            return json_error("Rate limit exceeded. Please wait and retry.", 429)
        payload = request.get_json(silent=True)
        if payload is None:
            return json_error("Expected JSON body", 400)

        message = payload.get("message", "")
        persona = payload.get("persona", "candidate")
        if not isinstance(message, str):
            return json_error("message must be a string", 400)

        reply = generate_assistant_reply(message, persona=persona)
        return jsonify({
            "ok": True,
            "data": {
                "reply": reply
            }
        })
    except Exception as e:
        return json_error(str(e), 500)


@app.route('/compare', methods=['GET', 'POST'])
def compare():
    years   = list(range(MIN_WORK_YEAR, MAX_WORK_YEAR + 1))
    results = None
    if request.method == 'POST':
        data    = request.form
        results = []
        for i in range(1, 3):
            jt = data.get(f'job_title_{i}')
            if jt == 'Other':
                jt = data.get(f'custom_job_title_{i}', 'Other')
            r = get_salary_prediction(
                jt,
                data.get(f'experience_level_{i}'),
                data.get(f'employment_type_{i}', 'Full-time'),
                data.get(f'work_model_{i}', 'On-site'),
                clamp_work_year(safe_int(data.get(f'work_year_{i}'), 2026)),
                data.get(f'company_location_{i}'),
                data.get(f'company_size_{i}', 'Medium'), []
                ,
                ml_salary_usd=try_ml_salary(
                    jt,
                    data.get(f'experience_level_{i}'),
                    data.get(f'employment_type_{i}', 'Full-time'),
                    data.get(f'work_model_{i}', 'On-site'),
                    clamp_work_year(safe_int(data.get(f'work_year_{i}'), 2026)),
                    data.get(f'company_location_{i}'),
                    data.get(f'company_size_{i}', 'Medium')
                )
            )
            results.append({
                'job_title':        jt,
                'experience_level': data.get(f'experience_level_{i}'),
                'company_location': data.get(f'company_location_{i}'),
                'company_name':     data.get(f'company_name_{i}', '').strip(),
                'salary_usd':       r['salary_usd'],
                'salary_inr':       r['salary_inr'],
                'salary_inr_lakh':  r['salary_inr_lakh']
            })
    return render_template('compare.html', results=results, years=years)


@app.route('/negotiate', methods=['GET', 'POST'])
@login_required
def negotiate():
    result = None
    payload = {}
    if request.method == 'POST':
        data = request.form
        role = data.get('role', 'Software Engineer').strip() or "Software Engineer"
        experience_level = data.get('experience_level', 'Entry-level')
        location = data.get('location', 'India').strip() or "India"

        current_ctc = max(0.0, safe_float(data.get('current_ctc', 0), 0.0))
        offered_ctc = max(0.0, safe_float(data.get('offered_ctc', 0), 0.0))
        target_ctc = max(0.0, safe_float(data.get('target_ctc', 0), 0.0))
        if target_ctc == 0:
            target_ctc = round(max(offered_ctc, current_ctc) * 1.2, 2)

        payload = {
            "role": role,
            "experience_level": experience_level,
            "location": location,
            "current_ctc": current_ctc,
            "offered_ctc": offered_ctc,
            "target_ctc": target_ctc,
        }
        result = build_negotiation_plan(
            current_ctc=current_ctc,
            offered_ctc=offered_ctc,
            target_ctc=target_ctc,
            role=role,
            experience_level=experience_level,
            location=location,
        )

    return render_template('negotiate.html', result=result, payload=payload)


@app.route('/api/cities')
def get_cities():
    state  = request.args.get('state', '')
    cities = INDIA_CITIES.get(state, [])
    return jsonify(cities)


if __name__ == '__main__':
    init_db()
    url = "http://127.0.0.1:5000/"
    print(f"Open in browser: {url}")
    try:
        webbrowser.open(url)
    except Exception:
        pass
    app.run(debug=True)

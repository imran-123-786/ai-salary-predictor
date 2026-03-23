# 💼 AI-Powered Salary Predictor

An end-to-end AI + ML salary intelligence platform that predicts Data Science & Tech salaries in INR and USD using market-aware modeling, role-based insights, and dashboard analytics.

## 🚀 Live Demo
Run locally at: `http://127.0.0.1:5000`

## 📌 Project Overview
This is a full-stack salary intelligence system that includes:

- ML-assisted salary prediction with rule-based market adjustments
- Salary comparison between two profiles
- Negotiation simulator (anchor, target, walk-away)
- Net wealth calculator (tax + ESOP vesting + living cost + take-home)
- Role-aware AI assistant (Candidate / Employer / Interviewer / Coach / Mentor / Others)
- Authentication system (Sign Up / Sign In / Logout / Forgot Password with OTP)
- Admin users dashboard (role-restricted)
- Tableau salary dashboard integration
- SEO + monetization readiness (Contact, Blog, robots.txt, sitemap.xml, GA/AdSense placeholders)

## 🗂️ Project Structure
```text
salary-predictor/
├── backend/
│   ├── data/
│   │   ├── data_science_salaries.csv
│   │   ├── cleaned_salary_data.csv
│   │   ├── tableau_data.csv
│   │   ├── app.db
│   │   └── app.log
│   ├── notebooks/
│   │   ├── data_cleaning.ipynb
│   │   ├── model_training.ipynb
│   │   ├── eda.ipynb
│   │   └── tableau_prep.ipynb
│   ├── models/
│   │   ├── salary_model.pkl
│   │   ├── feature_columns.pkl
│   │   └── label_encoders.pkl
│   ├── app.py
│   ├── model.py
│   ├── preprocess.py
│   ├── wsgi.py
│   └── requirements.txt
├── frontend/
│   ├── templates/
│   │   ├── index.html
│   │   ├── result.html
│   │   ├── compare.html
│   │   ├── negotiate.html
│   │   ├── wealth.html
│   │   ├── signin.html / signup.html / forgot_password.html
│   │   ├── about.html / privacy.html / terms.html / faq.html
│   │   ├── contact.html / blog.html / blog_post.html
│   │   └── admin_users.html
│   ├── static/
│   │   ├── css/style.css
│   │   ├── js/main.js
│   │   └── favicon.ico
│   └── dashboard/
│       ├── Data Science & AI Salary Intelligence Dashboard — 2026.twb
│       └── salary_dashboard.pbix
├── tests/
│   └── test_api.py
├── .env.example
├── .gitignore
└── README.md
```

## 🔄 Project Phases

### Phase 1 — Dataset
- Source: Kaggle (Data Science Salaries Dataset)
- Raw file: `data_science_salaries.csv`
- Raw size: 6,599 rows × 11 columns

### Phase 2 — Data Cleaning (`data_cleaning.ipynb`)
- Cleaned and transformed salary features
- Job title grouping + categorical encoding
- One-hot encoding for role/location
- Outlier removal via IQR
- Final cleaned data: ~6,200 rows

### Phase 3 — Model Training (`model_training.ipynb`)
Models tested: Linear Regression, Random Forest, XGBoost, tuned RF.

Observed (shared benchmark):
- MAE ~ 40K USD range
- RMSE ~ 50K USD range
- R² ~ 0.31–0.32

Final selected model: **Linear Regression** (`salary_model.pkl`) with stored feature columns.

### Phase 4 — Flask Backend
Core routes:
- `/` home prediction page
- `/predict` prediction result
- `/compare` profile comparison
- `/negotiate` salary negotiation simulator
- `/wealth` net wealth calculator
- `/signin`, `/signup`, `/forgot-password`, `/logout`
- `/admin/users` admin user directory (employer-only)
- `/about`, `/privacy`, `/terms`, `/faq`, `/contact`, `/blog`

API routes:
- `/api/health`
- `/api/v1/predict`
- `/api/v1/compare`
- `/api/v1/assistant`
- `/api/docs`, `/api/openapi.json`

Additional:
- `/robots.txt`
- `/sitemap.xml`

### Phase 5 — Frontend
- Glassmorphism + gradient UI
- Dynamic city/state selectors
- INR/USD display and salary breakdown
- Similar roles, top hiring companies, growth tips
- Assistant widget with role selection before chat
- Hamburger menu with policy pages and account actions

### Phase 6 — Tableau Dashboard
Dashboard: **Data Science & AI Salary Intelligence Dashboard — 2026**

Key visual insights covered:
- Salary distribution histogram
- Global salary heatmap
- Remote vs On-site vs Hybrid comparison
- Experience-level salary growth
- Average salary by role

## 📊 Why Dashboard for This Project?
1. Shows two skills in one project (ML + analytics)
2. Makes resume stand out (ML app + dashboard)
3. Tableau itself is a hiring skill
4. Strong interview proof (visual insights > code-only demo)
5. Improves GitHub project quality with visual storytelling

## 💰 Monetization Paths
1. Freelance implementation services (salary tools / dashboards)
2. SaaS premium reports (Razorpay + feature gating)
3. AdSense after traffic growth
4. LinkedIn visibility for internships and job opportunities

## 🛠️ Tech Stack

| Layer | Technology |
|---|---|
| Language | Python 3.11 |
| Web Framework | Flask |
| ML/Data | scikit-learn, XGBoost, Pandas, NumPy |
| Model Persistence | Pickle |
| DB | SQLite (`backend/data/app.db`) |
| Auth Security | Werkzeug password hashing |
| Frontend | HTML5, CSS3, JavaScript |
| Templates | Jinja2 |
| BI | Tableau |
| Production Server | Waitress (`wsgi.py`) |
| Testing | unittest |
| Version Control | Git, GitHub |

## 🔐 Security & Production Features
- Password hashing for all accounts
- OTP-based password reset with expiry + one-time use
- Basic rate limiting on auth + assistant APIs
- Audit logging (`backend/data/app.log`)
- Session-based auth with role guard for admin
- `.env` based secrets/config support

## ⚙️ Environment Variables
Use `.env.example`:

- `APP_SECRET_KEY`
- `SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASS`, `SMTP_FROM`
- `GA_MEASUREMENT_ID` (optional)
- `ADSENSE_CLIENT_ID` (optional)

## ▶️ How to Run Locally
```bash
# 1) Install dependencies
pip install -r backend/requirements.txt

# 2) Run in development
cd backend
python app.py

# 3) Run in production style
python wsgi.py
```

## ✅ Tests
```bash
python -m unittest discover -s tests -p "test_*.py" -v
```

Current automated checks include:
- Health, predict, compare, assistant APIs
- Signup/signin flow
- Forgot-password flow
- Admin guard

## ✨ Feature Highlights
- Predict salary for multiple data/AI/software roles
- Fresher/intern support
- City-level impact + work-model multipliers
- Skills premium engine
- Career progression projections
- Negotiation strategy generator
- Net wealth projection (tax + ESOP + living cost)
- Role-aware assistant chat
- Tableau dashboard-backed analytics

## 👨‍💻 Author
**Imran Ahamad**  
BE — Artificial Intelligence & Machine Learning  
Sambhram Institute of Technology, Bengaluru  


## 📄 License
MIT License

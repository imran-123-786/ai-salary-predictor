import pickle
from pathlib import Path
from preprocess import preprocess_input

BASE_DIR = Path(__file__).resolve().parent
MODEL_PATH = BASE_DIR / "models" / "salary_model.pkl"
_MODEL = None


def load_model():
    global _MODEL
    if _MODEL is None:
        with open(MODEL_PATH, 'rb') as f:
            _MODEL = pickle.load(f)
    return _MODEL

def predict_salary(job_title, experience_level, employment_type,
                   work_model, work_year, company_location, company_size):

    input_df = preprocess_input(
        job_title, experience_level, employment_type,
        work_model, work_year, company_location, company_size
    )

    model = load_model()
    prediction = model.predict(input_df)[0]

    return round(float(prediction), 2)

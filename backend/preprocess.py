import pandas as pd
import pickle
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
FEATURE_COLUMNS_PATH = BASE_DIR / "models" / "feature_columns.pkl"


def load_feature_columns():
    with open(FEATURE_COLUMNS_PATH, 'rb') as f:
        return pickle.load(f)

def preprocess_input(job_title, experience_level, employment_type,
                     work_model, work_year, company_location, company_size):

    feature_columns = load_feature_columns()

    experience_map = {
        'Entry-level': 1,
        'Mid-level': 2,
        'Senior-level': 3,
        'Executive-level': 4
    }
    employment_map = {
        'Full-time': 1,
        'Part-time': 2,
        'Contract': 3,
        'Freelance': 4
    }
    work_model_map = {
        'On-site': 1,
        'Hybrid': 2,
        'Remote': 3
    }
    company_size_map = {
        'Small': 1,
        'Medium': 2,
        'Large': 3
    }

    input_dict = {col: 0 for col in feature_columns}

    input_dict['experience_level'] = experience_map.get(experience_level, 2)
    input_dict['employment_type'] = employment_map.get(employment_type, 1)
    input_dict['work_models'] = work_model_map.get(work_model, 1)
    input_dict['work_year'] = work_year
    input_dict['company_size'] = company_size_map.get(company_size, 2)

    job_col = f'job_title_{job_title}'
    if job_col in input_dict:
        input_dict[job_col] = 1

    location_col = f'company_location_{company_location}'
    if location_col in input_dict:
        input_dict[location_col] = 1
    else:
        input_dict['company_location_Other'] = 1

    input_df = pd.DataFrame([input_dict])
    return input_df

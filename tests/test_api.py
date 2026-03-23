import sys
import unittest
from pathlib import Path
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'backend'))

from app import app


class ApiTests(unittest.TestCase):
    def setUp(self):
        self.client = app.test_client()

    def test_health(self):
        res = self.client.get('/api/health')
        self.assertEqual(res.status_code, 200)
        payload = res.get_json()
        self.assertTrue(payload['ok'])

    def test_predict_validation_error(self):
        res = self.client.post('/api/v1/predict', json={})
        self.assertEqual(res.status_code, 400)
        payload = res.get_json()
        self.assertFalse(payload['ok'])
        self.assertIn('details', payload['error'])

    def test_predict_success(self):
        body = {
            'job_title': 'Data Scientist',
            'experience_level': 'Entry-level',
            'employment_type': 'Full-time',
            'work_model': 'Hybrid',
            'work_year': 2026,
            'company_location': 'India',
            'company_size': 'Medium',
            'skills': ['Python', 'SQL']
        }
        res = self.client.post('/api/v1/predict', json=body)
        self.assertEqual(res.status_code, 200)
        payload = res.get_json()
        self.assertTrue(payload['ok'])
        self.assertIn('prediction', payload['data'])

    def test_compare_success(self):
        body = {
            'profiles': [
                {
                    'job_title': 'Data Scientist',
                    'experience_level': 'Entry-level',
                    'employment_type': 'Full-time',
                    'work_model': 'Hybrid',
                    'work_year': 2026,
                    'company_location': 'India',
                    'company_size': 'Medium',
                    'skills': ['Python']
                },
                {
                    'job_title': 'Data Analyst',
                    'experience_level': 'Entry-level',
                    'employment_type': 'Full-time',
                    'work_model': 'On-site',
                    'work_year': 2026,
                    'company_location': 'India',
                    'company_size': 'Medium',
                    'skills': ['Excel']
                }
            ]
        }
        res = self.client.post('/api/v1/compare', json=body)
        self.assertEqual(res.status_code, 200)
        payload = res.get_json()
        self.assertTrue(payload['ok'])
        self.assertIn('difference', payload['data'])

    def test_assistant_success(self):
        res = self.client.post('/api/v1/assistant', json={'message': 'How to increase salary?'})
        self.assertEqual(res.status_code, 200)
        payload = res.get_json()
        self.assertTrue(payload['ok'])
        self.assertIn('reply', payload['data'])

    def test_assistant_validation_error(self):
        res = self.client.post('/api/v1/assistant', json={'message': 123})
        self.assertEqual(res.status_code, 400)
        payload = res.get_json()
        self.assertFalse(payload['ok'])

    def test_signup_signin_flow(self):
        email = f"test_user_{int(time.time()*1000)}@example.com"
        signup_res = self.client.post('/signup', data={
            'name': 'Test User',
            'email': email,
            'role': 'candidate',
            'password': 'Secret123!',
            'confirm_password': 'Secret123!'
        }, follow_redirects=False)
        self.assertIn(signup_res.status_code, [302, 303])

        self.client.get('/logout')
        signin_res = self.client.post('/signin', data={
            'email': email,
            'password': 'Secret123!'
        }, follow_redirects=False)
        self.assertIn(signin_res.status_code, [302, 303])

    def test_forgot_password_flow(self):
        self.client.post('/signup', data={
            'name': 'Reset User',
            'email': 'reset_user@example.com',
            'role': 'candidate',
            'password': 'OldPass123!',
            'confirm_password': 'OldPass123!'
        }, follow_redirects=False)
        res = self.client.post('/forgot-password', data={
            'email': 'reset_user@example.com'
        })
        self.assertEqual(res.status_code, 200)
        self.assertIn(b'OTP', res.data)

    def test_admin_guard_redirect(self):
        self.client.post('/signup', data={
            'name': 'Candidate User',
            'email': 'cand_user@example.com',
            'role': 'candidate',
            'password': 'Secret123!',
            'confirm_password': 'Secret123!'
        }, follow_redirects=False)
        res = self.client.get('/admin/users', follow_redirects=False)
        self.assertIn(res.status_code, [302, 303])


if __name__ == '__main__':
    unittest.main()

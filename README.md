# ToyBox Store (Python Flask)

## Run Locally
1. `pip install -r requirements.txt`
2. `python app.py`
3. Open `http://127.0.0.1:5000`

## Deploy Live for Free on Render
1. Upload these files to a GitHub repository.
2. Go to https://render.com -> New + -> Web Service -> Connect your GitHub repo.
3. Build Command: `pip install -r requirements.txt`
4. Start Command: `gunicorn app:app`
5. Click Create Web Service to get your live HTTPS URL.

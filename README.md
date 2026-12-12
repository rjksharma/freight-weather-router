# Freight Weather & Load Router

A React + Django web app for planning truck routes around weather forecasts, cargo weight, and drive time. Built for the Spotter full-stack coding assessment.

## What It Does
- Looks up up to 3 driving routes between an origin and destination (with address suggestions as you type).
- Samples weather every **10, 25, or 50 miles** along each route using the truck's estimated arrival time (ETA) at each checkpoint.
- Scores wind, rain, and snow against the assessment rules and applies load-weight overrides (`>= 55 mph` -> No Travel for any load; `45-54 mph + > 30,000 lb` -> No Travel; `35-44 mph + > 40,000 lb` -> Severe).
- Picks a recommended route by fewest Severe miles, fewest High miles, lowest average risk score, and shortest drive time, and shows why it won along with time/risk differences vs. alternatives.
- Plots routes, checkpoints, ETAs, and a **0-48 hour** corridor forecast heatmap (including play/pause) on an interactive map, plus a Go/Caution/Hold dispatch status and one-click CSV summary download.

---

## Running Locally

### Backend (Django)
```bash
cd backend
python -m venv venv
venv\Scripts\activate        # macOS/Linux: source venv/bin/activate
pip install -r requirements.txt
python manage.py test
python manage.py runserver 8000
```

### Frontend (React + Vite)
```bash
cd frontend
npm install
npm run dev
```
Open `http://localhost:5173`.

---

## Notes & Deployment
- Uses OpenStreetMap / Nominatim for geocoding and address suggestions, OSRM for routing, and Open-Meteo for hourly forecasts. Because public endpoints rate-limit heavy traffic, geocoding and weather responses are cached in memory (`LocMemCache`) and weather coordinates are batched.
- **Backend hosting (Render / Railway):** Root `backend/`, start command `gunicorn config.wsgi:application`, set `DJANGO_SECRET_KEY` and `DEBUG=False`.
- **Frontend hosting (Vercel / Netlify):** Root `frontend/`, build command `npm run build`, output `dist`, set `VITE_API_URL=https://<your-backend-url>/api`.

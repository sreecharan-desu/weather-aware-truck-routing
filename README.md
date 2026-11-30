# weather-aware-truck-routing

[![CI](https://github.com/sreecharan-desu/weather-aware-truck-routing/actions/workflows/ci.yml/badge.svg)](https://github.com/sreecharan-desu/weather-aware-truck-routing/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)

React + Django route planner that ranks driving options by weather risk, load weight, and travel time.

**Live:** [wx-truck-routing.vercel.app](https://wx-truck-routing.vercel.app) · **API:** [wx-truck-routing-api.vercel.app](https://wx-truck-routing-api.vercel.app)

`GET /api/health/` returns `{"status":"ok"}`. `POST /api/plan/` plans a trip.

## Run locally

**Backend**

```bash
cd backend
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
python manage.py migrate
python manage.py runserver 8000
```

**Frontend**

```bash
cd frontend
npm install
cp .env.example .env   # VITE_API_URL=http://127.0.0.1:8000
npm run dev
```

## Stack

Vite + React + TypeScript + Leaflet · Django + DRF · Nominatim · OSRM · Open-Meteo

## Tests

```bash
cd backend
source .venv/bin/activate
pytest
```

Covers wind/rain/snow thresholds, load rules, and recommendation ordering. CI runs the backend tests and builds the frontend.

## License

MIT — see [LICENSE](LICENSE).

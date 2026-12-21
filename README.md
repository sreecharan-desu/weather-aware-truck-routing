# weather-aware-truck-routing

[![CI](https://github.com/sreecharan-desu/weather-aware-truck-routing/actions/workflows/ci.yml/badge.svg)](https://github.com/sreecharan-desu/weather-aware-truck-routing/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)

A route planner for trucks that compares up to three driving routes between two places by forecast weather along the way, adjusted for the weight of the load. It returns a ranked recommendation, per-checkpoint risk, and a 48-hour risk heatmap for the corridor.

**Live:** [wx-truck-routing.vercel.app](https://wx-truck-routing.vercel.app) · **API:** [wx-truck-routing-api.vercel.app](https://wx-truck-routing-api.vercel.app)

## How it works

```
React + Leaflet  ──►  Django REST API  ──►  Nominatim   (geocoding)
 (frontend/)           (backend/)      ├─►  OSRM        (routes + alternatives)
                                       └─►  Open-Meteo  (hourly wind, rain, snow)
```

`POST /api/plan/` runs this pipeline (`backend/routing/services/planner.py`):

1. Geocode origin and destination (`geocoding.py`).
2. Fetch OSRM alternatives; if fewer than three distinct routes come back, try lateral waypoint detours (`osrm.py`).
3. Sample each route every 10, 25 or 50 miles and estimate an ETA per checkpoint from the departure time (`geo.py`).
4. Fetch hourly weather for all checkpoints in batches and pick the forecast hour nearest each ETA (`weather.py`).
5. Classify each checkpoint and rank the routes (`risk.py`).

### Risk rules

Overall risk is the worst of the wind, rain and snow levels, then raised by load:

| Level | Wind (mph) | Rain (in/hr) | Snow (in/hr) |
|---|---|---|---|
| Low | < 25 | < 0.10 | < 0.5 |
| Moderate | 25–34 | 0.10–0.25 | 0.5–1.0 |
| High | 35–44 | 0.25–0.50 | 1.0–2.0 |
| Severe | 45–54 | 0.50–1.00 | 2.0–3.0 |
| No Travel | ≥ 55 | > 1.00 | > 3.0 |

Load rules: wind ≥ 55 mph is No Travel for any load; 45–54 mph with a load over 30,000 lb is No Travel; 35–44 mph with a load over 40,000 lb is at least Severe.

Routes are ordered by fewest No Travel miles, then Severe miles, then High miles, then lowest average risk, then shortest duration.

### Fallbacks

If Nominatim, OSRM or Open-Meteo is unreachable, the backend logs a warning and falls back to built-in Dallas/Denver fixtures (and synthetic weather) instead of failing. Set `USE_DEMO_FIXTURES=true` to use the fixtures always, with no outbound requests. The response's `meta.demo_fixtures` flag reports which mode ran. Note that the fallback weather is synthetic, so treat results as a demo whenever it is active.

## API

`GET /api/health/` → `{"status": "ok"}`

`GET /api/geocode/?q=Denver` → `{"query", "display_name", "lat", "lon"}`

`POST /api/plan/`

```bash
curl -X POST http://127.0.0.1:8000/api/plan/ \
  -H 'Content-Type: application/json' \
  -d '{
    "origin": "Dallas, TX",
    "destination": "Denver, CO",
    "departure": "2030-01-15T08:00:00Z",
    "load_lb": 35000,
    "sample_interval_miles": 25
  }'
```

| Field | Notes |
|---|---|
| `origin`, `destination` | Free-text place names. |
| `departure` | ISO 8601 datetime; a missing timezone is treated as UTC. Forecasts cover 48 hours. |
| `load_lb` | Non-negative, finite number. |
| `sample_interval_miles` | Optional; 10, 25 (default) or 50. |

The response contains `routes` (geometry, checkpoints, summary), `recommendation` (`best_route_id`, `order`), `heatmap` (`scores_by_hour[hour][point]`, risk 0–4) and `meta`. Invalid input returns `400` with a `detail` message; upstream failures return `502` with a generic message (details go to the server log).

## Local setup

Requirements: Python 3.12+, Node 20+.

```bash
# Backend
cd backend
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env        # optional; set USE_DEMO_FIXTURES=true to work offline
python manage.py runserver 8000

# Frontend (new terminal)
cd frontend
npm install
cp .env.example .env        # VITE_API_URL=http://127.0.0.1:8000
npm run dev
```

## Tests and checks

```bash
cd backend && source .venv/bin/activate
ruff check .
pytest

cd ../frontend
npm run lint
npm run build               # tsc -b && vite build
```

Backend tests run fully offline: HTTP calls to Nominatim, OSRM and Open-Meteo are replaced with fakes, and the end-to-end `/api/plan/` tests use the demo fixtures. They cover risk thresholds and load rules, route ranking, polyline decoding and sampling, unit conversion and batching, fallbacks, and API validation and error mapping. CI runs all of the above on every pull request and on pushes to `main`.

## Configuration

Backend environment variables (see `backend/.env.example`):

| Variable | Purpose |
|---|---|
| `DJANGO_DEBUG` | `true` by default. |
| `DJANGO_SECRET_KEY` | Required when `DJANGO_DEBUG` is not true; the app refuses to start without it. |
| `DJANGO_ALLOWED_HOSTS` | Comma-separated hosts, added to the built-in defaults. |
| `CORS_ALLOWED_ORIGINS` | Comma-separated frontend origins, added to the built-in defaults. |
| `USE_DEMO_FIXTURES` | `true` forces offline fixtures. |

Frontend: `VITE_API_URL` is the API origin without a trailing slash.

## Deployment

- **Vercel (current):** `backend/` and `frontend/` are separate projects. The backend entrypoint is `backend/api/index.py` (WSGI app) with rewrites in `backend/vercel.json`; set `DJANGO_SECRET_KEY` and `DJANGO_DEBUG=false` in the project environment.
- **Render:** `render.yaml` defines a web service running gunicorn from `backend/` with a generated secret key. Set `CORS_ALLOWED_ORIGINS` to your frontend origin.

Public Nominatim and OSRM are demo-grade services with usage limits (Nominatim requests are throttled to about one per second here). For real traffic, point the code at your own instances or a commercial provider.

## License

MIT. See [LICENSE](LICENSE).

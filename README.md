# # DefexHunter Backend

Multi-module Monolith designed for Microservice splitting.

## Project Structure

- `app/api/`: Routing layer and versioning.
- `app/core/`: Application-wide configuration and security.
- `app/db/`: Database connectivity and base models.
- `app/modules/`: Domain libraries (business logic). Each folder here is a potential future microservice.
- `app/main.py`: Entry point.

## Setup

1. Create a virtual environment: `python -m venv venv`
2. Install dependencies: `pip install -r requirements.txt`
3. Configure `.env` from `.env.example`.
4. Run locally: `uvicorn app.main:app --reload`

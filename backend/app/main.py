"""Punto de entrada de la API. Ejecutar: uvicorn app.main:app --reload"""
import logging

from fastapi import FastAPI

from app.api import auth, contacts, guests, health, host_names, ingestion, participations, export, program_hosts, search, staging, videos
from app.api.catalogs import CATALOG_ROUTERS

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
)

app = FastAPI(title="X Live Medios API")
app.include_router(health.router)
app.include_router(auth.router)
for catalog_router in CATALOG_ROUTERS:
    app.include_router(catalog_router)
app.include_router(program_hosts.router)
app.include_router(host_names.router)
app.include_router(guests.router)
app.include_router(contacts.router)
app.include_router(videos.router)
app.include_router(participations.guest_router)
app.include_router(participations.video_router)
app.include_router(search.router)
app.include_router(export.router)
app.include_router(staging.router)
app.include_router(ingestion.router)

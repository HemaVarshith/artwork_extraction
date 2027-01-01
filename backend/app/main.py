from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from .core.config import CORS_ORIGINS, OUTPUT_DIR
from .routers import upload_router, extraction_router, artwork_router, gmail_router

app = FastAPI(title="Universal Artwork PDF Extractor", version="1.0.0",
              description="Dynamic artwork catalogue PDF analysis and extraction API.")

app.add_middleware(CORSMiddleware, allow_origins=CORS_ORIGINS,
                   allow_credentials=True, allow_methods=["*"], allow_headers=["*"])
app.mount("/media", StaticFiles(directory=OUTPUT_DIR), name="media")
app.include_router(upload_router.router, prefix="/api")
app.include_router(extraction_router.router, prefix="/api")
app.include_router(artwork_router.router, prefix="/api")
app.include_router(gmail_router.router, prefix="/api")

@app.get("/")
def root():
    return {"message": "Universal Artwork PDF Extractor API", "docs": "/docs", "health": "/api/health"}

@app.get("/api/health")
def health():
    return {"status": "ok"}

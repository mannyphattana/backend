from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.database import init_db
from app.routers import health, products, branches, upload, stock, sales, po, compare

app = FastAPI(
    title="Stock Management Demo API",
    description="Backend API for Stock Comparison & Management App",
    version="1.0.0",
)

# CORS — allow frontend dev server
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:3000", "http://localhost:3001", "http://localhost:3002"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Initialize database on startup
@app.on_event("startup")
def startup():
    init_db()

# Routers
app.include_router(health.router, prefix="/api")
app.include_router(products.router)
app.include_router(branches.router)
app.include_router(upload.router)
app.include_router(stock.router)
app.include_router(sales.router)
app.include_router(po.router)
app.include_router(compare.router)


@app.get("/")
async def root():
    return {"message": "Stock Management Demo API"}

import os
from pathlib import Path

from dotenv import load_dotenv

BACKEND_DIR = Path(__file__).resolve().parent.parent
ROOT_DIR = BACKEND_DIR.parent
load_dotenv(BACKEND_DIR / ".env")

# contract terms (Shared_Contract_Rules.pdf). Per-vendor table in production.
FUEL_CAP_PCT = 0.08
SLA_CREDIT_PCT = 0.02
SLA_PERIOD_HOURS = 24
GST_RATE = 0.18

ROUNDING_TOLERANCE_INR = 1.0
LLM_CONFIDENCE_THRESHOLD = 0.7
ML_RISK_THRESHOLD = 0.15

# dev default only; set JWT_SECRET in backend/.env for anything real
JWT_SECRET = os.getenv("JWT_SECRET", "dev-only-secret-change-me-in-backend-env")
JWT_EXPIRE_MINUTES = int(os.getenv("JWT_EXPIRE_MINUTES", "480"))

LLM_MODEL = os.getenv("LLM_MODEL", "gemini-2.5-flash")
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "")

DATA_DIR = ROOT_DIR / "data"
INVOICES_DIR = DATA_DIR / "invoices"
MASTER_XLSX = DATA_DIR / "master" / "Vendor_PO_Shipment_Data.xlsx"
CONTRACT_PDF = DATA_DIR / "master" / "Shared_Contract_Rules.pdf"
DB_PATH = Path(os.getenv("DB_PATH", BACKEND_DIR / "invoices.db"))

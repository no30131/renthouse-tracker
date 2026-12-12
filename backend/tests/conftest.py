import os

# Settings() 在 import 時就讀環境變數；測試一律用假值，確保不會拿真金鑰打到外部服務
os.environ["DATABASE_URL"] = "postgresql://test:test@localhost:5432/test"
os.environ["ADMIN_USERNAME"] = "admin"
os.environ["ADMIN_PASSWORD_HASH"] = "x"
os.environ["JWT_SECRET_KEY"] = "test"
os.environ["GOOGLE_API_KEY"] = "test"
os.environ["MAPBOX_TOKEN"] = "test"
os.environ["WEBHOOK_SECRET"] = "test"
os.environ["GEMINI_API_KEY"] = ""
os.environ["CRAWLER_ENABLED"] = "false"

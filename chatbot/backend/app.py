import os
from fastapi import FastAPI, Request, Form
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.templating import Jinja2Templates
from fastapi.staticfiles import StaticFiles
from dotenv import load_dotenv
from .hbna_ai2 import get_chat_response

# Load environment variables
load_dotenv()

_required = ["AZURE_OPENAI_ENDPOINT", "AZURE_OPENAI_API_KEY"]
for var in _required:
    if not os.getenv(var):
        print(f"⚠️ Warning: {var} not set in .env")

# Initialize FastAPI app
app = FastAPI()

# Get the absolute path to the backend directory
BASE_DIR = os.path.dirname(os.path.abspath(__file__))

# Serve static files from backend/static directory
static_dir = os.path.join(BASE_DIR, "static")
if os.path.exists(static_dir):
    app.mount("/static", StaticFiles(directory=static_dir), name="static")
else:
    print(f"⚠️ Warning: Static directory not found at {static_dir}")

# Templates
templates_dir = os.path.join(BASE_DIR, "templates")
templates = Jinja2Templates(directory=templates_dir)

@app.get("/", response_class=HTMLResponse)
async def home(request: Request):
    return templates.TemplateResponse("index.html", {"request": request})

@app.post("/send")
async def chat(message: str = Form(...)):
    try:
        reply = get_chat_response(message)
    except Exception as e:
        reply = f"⚠️ Error: {e}"
    return JSONResponse(content={"reply": reply})